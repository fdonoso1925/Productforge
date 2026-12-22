"""Composición de anuncios: HTML/CSS (Jinja2) → PDF (WeasyPrint) → PNG (pdfium).

El texto de la imagen lo pone el HTML, no la IA de imágenes: tildes y ortografía siempre
correctas, y cambiar un texto y volver a renderizar tarda ~1 s y no cuesta nada. Las plantillas
viven en `ad_templates/<id>/` (datos + HTML); las medidas y zonas seguras de Meta, en
`ad_templates/specs.json`. Los colores y tipografías salen de la plantilla del producto, para
que el anuncio sea coherente con el ebook.
"""

import base64
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape
from pydantic import BaseModel

from app.ads.marks import MARK, strip_marks
from app.ads.schemas import ImageCopy, Ratio
from app.content.schemas import Market
from app.generators.cover_image import contrast, hex_rgb, luminance
from app.generators.mockups import mockup_info
from app.generators.render import html_to_pdf, pdf_document, pdf_page_to_png
from app.templates_engine.fonts import font_path
from app.templates_engine.model import Template

LANG = {"pt-BR": "pt-BR", "es-LATAM": "es"}
# Rótulos fijos de las plantillas de comparación (el texto de la IA va en las listas).
LABELS = {
    "es-LATAM": {
        "before": "Antes",
        "after": "Después",
        "usual": "Lo de siempre",
        "method": "Con el método",
        "myth": "Mito",
        "truth": "Verdad",
        "doubt": "La duda",
        "answer": "La respuesta",
        "step": "Paso",
    },
    "pt-BR": {
        "before": "Antes",
        "after": "Depois",
        "usual": "O de sempre",
        "method": "Com o método",
        "myth": "Mito",
        "truth": "Verdade",
        "doubt": "A dúvida",
        "answer": "A resposta",
        "step": "Passo",
    },
}
MIN_VEIL, MAX_VEIL = 0.4, 0.92
FULL_BLEED = 0.9  # un objeto de imagen que cubre tanto de la página es el fondo, no contenido
SUCCESS, DANGER = "#16A34A", "#DC2626"
MIN_TEXT_CONTRAST = 4.5
# Sobre una foto la textura (papel, dibujos, hojas) estorba más que un color liso: se exige AAA.
PHOTO_TEXT_CONTRAST = 7.0
LARGE_TEXT_CONTRAST = 3.0
MIN_ACCENT_CONTRAST = 2.0  # botones y marcas de color deben distinguirse del fondo
A4_RATIO = 210 / 297
SHRINKS = (1.0, 0.92, 0.84, 0.76, 0.68, 0.6)  # reintentos si el contenido no cabe en la zona segura
# Alto del producto bajo el texto. Si no cabe se achica y, si aun así no cabe, se quita: antes
# que achicar el titular (el 1:1 no tiene lugar: ahí el producto va en `product_mockup`).
PRODUCT_HEIGHT = {"4x5": 560, "9x16": 720}  # el más grande que quepa: llena el espacio libre
PRODUCT_STEPS = (1.0, 0.86, 0.74, 0.64, 0.54, 0.44, 0.36)
SAFE_TOLERANCE_PX = 6
PT_PER_PX = 0.75  # el PDF mide en puntos: 1 px CSS = 0,75 pt


@dataclass(frozen=True)
class RatioSpec:
    id: str
    label: str
    width: int
    height: int
    safe_top: float
    safe_bottom: float
    safe_sides: float
    folder: str

    @property
    def pad(self) -> dict[str, int]:
        return {
            "top": round(self.height * self.safe_top),
            "bottom": round(self.height * self.safe_bottom),
            "side": round(self.width * self.safe_sides),
        }


@dataclass(frozen=True)
class RenderReport:
    shrink: float  # 1.0 = a tamaño completo
    outside: list[
        str
    ]  # qué quedó fuera de la zona segura aun después de reducir (idealmente vacío)


class MissingImage(ValueError):
    """La plantilla necesita una foto de fondo y no se entregó ninguna."""


class AdTemplate(BaseModel):
    id: str
    name: str
    description: str
    uses_image: bool  # EXIGE una foto de fondo (sin ella no se puede componer)
    supports_image: bool = True  # admite una foto de fondo opcional detrás del texto
    uses_mockup: bool
    # Muestra el producto (mockup de la portada) debajo del texto cuando hay lugar (4:5 y 9:16):
    # en un producto digital lo que vende es VER lo que se recibe, no solo leerlo.
    shows_product: bool = False
    scheme: str


def load_specs(root: Path) -> tuple[dict[str, RatioSpec], dict]:
    raw = json.loads((root / "specs.json").read_text(encoding="utf-8"))
    ratios = {
        rid: RatioSpec(
            id=rid,
            label=r["label"],
            width=r["width"],
            height=r["height"],
            safe_top=r["safe"]["top"],
            safe_bottom=r["safe"]["bottom"],
            safe_sides=r["safe"]["sides"],
            folder=r["folder"],
        )
        for rid, r in raw["ratios"].items()
    }
    return ratios, raw


def list_ad_templates(root: Path) -> list[AdTemplate]:
    return [
        AdTemplate(**json.loads(p.read_text(encoding="utf-8")))
        for p in sorted(root.glob("*/template.json"))
    ]


# ───────────────────────────── colores ─────────────────────────────


def readable(fg: str, bg: str, *candidates: str, minimum: float = MIN_TEXT_CONTRAST) -> str:
    """`fg` si se lee sobre `bg`; si no, el primer candidato (o blanco/casi negro) que sí."""
    options = [fg, *candidates, "#FFFFFF", "#111827"]
    bg_l = luminance(hex_rgb(bg))
    for option in options:
        if contrast(luminance(hex_rgb(option)), bg_l) >= minimum:
            return option
    return max(options, key=lambda o: contrast(luminance(hex_rgb(o)), bg_l))


VEIL_DARKEN = 0.72  # cuánto se oscurece el color de marca para el velo
VEIL_EDGE = 0.6  # fuera de la zona del texto el velo baja a este factor: la foto se ve viva


def veil_color(brand: str) -> str:
    """El color de marca mezclado con negro: contrasta más con el texto claro, así el velo
    necesita menos opacidad y la foto se ve más viva (sin perder la identidad del color)."""
    r, g, b = hex_rgb(brand)
    k = 1 - VEIL_DARKEN
    return f"#{round(r * k):02X}{round(g * k):02X}{round(b * k):02X}"


def trimmed_uri(png: bytes, pad: int = 20) -> str:
    """El mockup recortado a lo que se ve (trae mucho margen transparente para la sombra): así
    el alto que se le da es producto y no aire."""
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGBA")
    box = image.getchannel("A").point(lambda a: 255 if a > 12 else 0).getbbox()
    if box:
        x0, y0, x1, y1 = box
        image = image.crop(
            (
                max(0, x0 - pad),
                max(0, y0 - pad),
                min(image.width, x1 + pad),
                min(image.height, y1 + pad),
            )
        )
    out = io.BytesIO()
    image.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def rgba(color: str, alpha: float) -> str:
    r, g, b = hex_rgb(color)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def photo_veil(jpeg: bytes, bg: str, fg: str, spec: RatioSpec) -> float:
    """Opacidad mínima del velo (color `bg`) para que el texto `fg` se lea sobre la foto.

    Se mira la banda donde va el texto (la zona segura) y se exige contraste con el 97 % de sus
    píxeles más claros (o más oscuros si el texto es oscuro): una mancha clara (papel, cuaderno,
    ventana) detrás de una palabra la vuelve ilegible aunque el promedio sea oscuro."""
    from PIL import Image

    w, h = 108, round(108 * spec.height / spec.width)
    image = Image.open(io.BytesIO(jpeg)).convert("RGB").resize((w, h), Image.Resampling.BOX)
    pad = spec.pad
    y0 = round(h * pad["top"] / spec.height)
    y1 = round(h * (spec.height - pad["bottom"]) / spec.height)
    pixels = list(image.crop((0, y0, w, max(y1, y0 + 1))).get_flattened_data())
    text_l, veil = luminance(hex_rgb(fg)), hex_rgb(bg)

    def worst(alpha: float) -> float:
        lums = sorted(
            luminance(
                tuple(round((1 - alpha) * c + alpha * v) for c, v in zip(px, veil, strict=True))
            )
            for px in pixels
        )
        probe = lums[int(len(lums) * 0.97)] if text_l > 0.5 else lums[int(len(lums) * 0.03)]
        return contrast(text_l, probe)

    alpha = MIN_VEIL
    while alpha < MAX_VEIL and worst(alpha) < PHOTO_TEXT_CONTRAST:
        alpha = round(alpha + 0.05, 2)
    return min(alpha, MAX_VEIL)


def scheme_colors(template: Template, scheme: str, on: str | None = None) -> dict[str, str]:
    """Paleta del anuncio a partir de la plantilla del producto, con el contraste garantizado.

    `on`: el color REAL detrás del texto cuando hay foto (el velo, la marca oscurecida). Todo se
    mide contra él: el texto pensado para el color de marca (p. ej. azul marino sobre naranja)
    desaparecería sobre el velo oscuro, así que pasa al claro de la paleta o a blanco."""
    p = template.palette
    if on is not None:
        bg, fg = on, readable(p.on_primary, on, p.background)
    elif scheme == "bold":
        bg, fg = p.primary, p.on_primary
    else:
        bg, fg = p.background, p.text
    fg = readable(fg, bg)
    accent = p.accent
    if contrast(luminance(hex_rgb(accent)), luminance(hex_rgb(bg))) < MIN_ACCENT_CONTRAST:
        accent = (
            fg  # el acento se confunde con el fondo (p. ej. dorado sobre dorado): botones visibles
        )
    return {
        "bg": bg,
        "fg": fg,
        "accent": accent,
        "accent_fg": readable(bg, accent, fg),  # texto sobre botones y marcas de color
        "accent_text": readable(accent, bg, fg, minimum=LARGE_TEXT_CONTRAST),  # kicker y precio
        "border": p.muted
        if contrast(luminance(hex_rgb(p.muted)), luminance(hex_rgb(bg))) >= 1.5
        else fg,
    }


NBSP = "\u00a0"
UNITS = (
    "minutos?", "min", "horas?", "h", "dias?", "días?", "semanas?", "mes(?:es)?", "meses",
    "anos?", "años?", "páginas?", "paginas?", "itens", "ítems?", "items?", "passos?", "pasos?",
    "lições", "lição", "lecciones", "lección", "aulas?", "clases?", "folhas?", "hojas?",
    "receitas?", "recetas?", "ideias?", "ideas?", "modelos?", "%",
)  # fmt: skip
# Lo que nunca debe partirse en dos líneas: «R$ / 33,90», «US$ / 5,90», «30 / minutos».
UNBREAKABLE = re.compile(
    r"(?<=[$€£])[ \t]+(?=\d)"  # moneda + número
    r"|(?<=\b(?:COP|MXN|USD|BRL|ARS|CLP|PEN|EUR))[ \t]+(?=\d)"  # código de moneda + número
    r"|(?<=\d)[ \t]+(?=(?:" + "|".join(UNITS) + r")\b)"  # número + unidad: «30 minutos»
)


def keep_together(value):
    """`finalize` de Jinja: une con espacio duro lo que no debe cortarse al final de una línea.
    Solo cambia espacios por U+00A0 (el escape del texto no cambia)."""
    if isinstance(value, Markup):
        return Markup(UNBREAKABLE.sub(NBSP, str(value)))  # noqa: S704 - solo espacios
    if isinstance(value, str):
        return UNBREAKABLE.sub(NBSP, value)
    return value


def highlight(text: str) -> Markup:
    """Escapa el texto y dibuja las palabras entre asteriscos sobre el bloque de acento:
    `Cocina *natural*` → `Cocina <mark>natural</mark>`. Un asterisco suelto queda tal cual."""
    # Seguro: todo el texto se escapa ANTES; lo único que se agrega sin escapar es <mark>.
    return Markup(MARK.sub(lambda m: f"<mark>{m.group(1)}</mark>", str(escape(text))))  # noqa: S704


# ───────────────────────────── tamaños de texto ─────────────────────────────


def _fit(length: int, steps: list[tuple[int, float]]) -> float:
    for limit, factor in steps:
        if length <= limit:
            return factor
    return steps[-1][1]


def font_sizes(
    template_id: str, copy: ImageCopy, spec: RatioSpec, shrink: float = 1.0
) -> dict[str, int]:
    """Tamaños que escalan con el largo del texto para que nunca se desborde la zona segura."""
    w = spec.width
    wide = spec.id == "1x1"
    steps = [(16, 1.0), (26, 0.86), (40, 0.72), (56, 0.60), (80, 0.52), (999, 0.46)]
    base = {
        "headline_bold": 0.118,
        "photo_headline": 0.108,
        "product_mockup": 0.078,
        "checklist": 0.084,
        "note": 0.1,
        "text_post": 0.085,
        "notification": 0.062,
        "before_after": 0.072,
        "comparison": 0.07,
        "question": 0.115,
        "testimonial": 0.07,
        "offer_stack": 0.078,
        "how": 0.092,
        "myth": 0.08,
        "objection": 0.082,
    }[template_id]
    if wide:
        base *= 0.9
    if template_id == "product_mockup" and wide:
        base *= 0.78
    headline = round(w * base * _fit(len(strip_marks(copy.headline)), steps))
    note_len = len(copy.note or strip_marks(copy.headline))
    note = round(w * 0.092 * _fit(note_len, [(40, 1.0), (80, 0.84), (130, 0.7), (999, 0.58)]))
    if wide:
        note = round(note * 0.85)
    longest = max([len(b) for b in copy.bullets] or [0])
    sizes = {
        "headline": max(headline, 44),
        "sub": round(w * 0.036),
        "kicker": round(w * 0.03),
        "cta": round(w * 0.034),
        "price": round(w * 0.052),
        "bullet": round(w * (0.034 if wide else 0.038) * _fit(longest, [(30, 1.0), (999, 0.88)])),
        "item": round(w * 0.05 * _fit(longest, [(26, 1.0), (40, 0.86), (999, 0.74)])),
        "note": max(note, 44),
        "sign": round(w * 0.04),
    }
    return {k: max(round(v * shrink), 22) for k, v in sizes.items()}


def mock_size(
    spec: RatioSpec, shrink: float = 1.0, aspect: float | None = None
) -> dict[str, int | bool]:
    """Caja del mockup en el anuncio. Con `aspect` (alto / ancho de un mockup con transparencia,
    que trae su propia sombra) se respeta su forma; sin él, es la portada plana de siempre."""
    img_w = round({"4x5": 280, "9x16": 250, "1x1": 330}[spec.id] * shrink)
    if aspect is None:
        return {"w": img_w + 28, "h": round(img_w / A4_RATIO) + 28, "real": False}
    height = round(img_w / A4_RATIO * 1.12)  # alto de referencia: el de la portada, algo mayor
    room = (
        spec.width - 2 * spec.pad["side"] - (420 if spec.id == "1x1" else 0)
    )  # y el texto al lado
    width = min(round(height / aspect), room)
    return {"w": width, "h": round(width * aspect), "real": True}


# ───────────────────────────── medición ─────────────────────────────


def content_outside_safe_zone(pdf: bytes, spec: RatioSpec) -> list[str]:
    """Textos e imágenes que caen fuera de la zona segura (medido en el PDF, no estimado)."""
    import pypdfium2.raw as pdfium_c

    pad = spec.pad
    left, right = pad["side"] - SAFE_TOLERANCE_PX, spec.width - pad["side"] + SAFE_TOLERANCE_PX
    top, bottom = pad["top"] - SAFE_TOLERANCE_PX, spec.height - pad["bottom"] + SAFE_TOLERANCE_PX
    with pdf_document(pdf) as document:
        page = document[0]
        height_pt = page.get_height()
        boxes: list[tuple[str, tuple[float, float, float, float]]] = []
        textpage = page.get_textpage()
        for i in range(textpage.count_rects()):
            boxes.append(("texto", textpage.get_rect(i)))
        page_area = page.get_width() * height_pt
        for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
            bx0, by0, bx1, by1 = obj.get_bounds()
            if (bx1 - bx0) * (by1 - by0) >= FULL_BLEED * page_area:
                continue  # la foto de fondo ocupa toda la página a propósito
            boxes.append(("imagen", (bx0, by0, bx1, by1)))
        out = []
        for kind, (x_min, y_min, x_max, y_max) in boxes:
            x0, x1 = x_min / PT_PER_PX, x_max / PT_PER_PX
            y0, y1 = (height_pt - y_max) / PT_PER_PX, (height_pt - y_min) / PT_PER_PX
            if x0 < left or x1 > right or y0 < top or y1 > bottom:
                out.append(f"{kind} ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f})")
        return out


# ───────────────────────────── compositor ─────────────────────────────


class AdRenderer:
    def __init__(self, ad_templates_dir: Path, templates_dir: Path) -> None:
        self.root = ad_templates_dir
        self.templates_dir = templates_dir
        self.ratios, self.specs = load_specs(ad_templates_dir)
        self.templates = {t.id: t for t in list_ad_templates(ad_templates_dir)}
        self._env = Environment(
            loader=FileSystemLoader([str(ad_templates_dir), str(ad_templates_dir / "_base")]),
            autoescape=select_autoescape(["html", "j2"], default_for_string=True),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
            finalize=keep_together,
        )
        self._env.filters["hl"] = highlight

    def available_ids(self) -> list[str]:
        return list(self.templates)

    def render(self, **kwargs) -> bytes:
        return self.render_with_report(**kwargs)[0]

    def render_with_report(self, *, hires: bool = False, **kwargs) -> tuple[bytes, RenderReport]:
        pdf, report = self.compose(**kwargs)
        spec = self.ratios[kwargs["ratio"]]
        scale = self.specs["hires_scale"] if hires else 1.0
        return pdf_page_to_png(pdf, 0, round(spec.width * scale)), report

    def compose(
        self,
        *,
        template_id: str,
        copy: ImageCopy,
        ratio: Ratio | str,
        product_template: Template,
        market: Market,
        product_name: str = "",
        mockup_png: bytes | None = None,
        bg_jpeg: bytes | None = None,
    ) -> tuple[bytes, RenderReport]:
        """PDF de una página del anuncio y un informe.

        Si algo se sale de la zona segura del formato (un titular
        largo, un mockup grande), se reduce el contenido y se reintenta hasta que quepa."""
        if template_id not in self.templates:
            raise KeyError(f"plantilla de anuncio desconocida: {template_id}")
        spec = self.ratios[ratio]
        tpl = self.templates[template_id]
        if tpl.uses_image and bg_jpeg is None:
            raise MissingImage(template_id)
        # Con foto de fondo, el texto va sobre un velo del color de marca: siempre esquema «bold».
        photo = bg_jpeg is not None and tpl.supports_image
        c = scheme_colors(product_template, "bold" if photo else tpl.scheme)
        veil_hex = veil_color(c["bg"])
        if photo:  # el texto va sobre el velo, no sobre el color de marca
            c = scheme_colors(product_template, "bold", on=veil_hex)
        c["mk"] = DANGER if copy.mark == "cross" else SUCCESS
        faces = product_template.font_faces()
        caveat = font_path(self.templates_dir / "_fonts", "Caveat", 700)
        faces.append({"family": "Caveat", "weight": 700, "url": caveat.as_uri()})
        fonts = product_template.fonts
        mockup_uri = (
            "data:image/png;base64," + base64.b64encode(mockup_png).decode() if mockup_png else None
        )  # portada plana (opaca) o mockup con transparencia: la plantilla los trata distinto
        bg_uri = "data:image/jpeg;base64," + base64.b64encode(bg_jpeg).decode() if bg_jpeg else None
        veil = photo_veil(bg_jpeg, veil_hex, c["fg"], spec) if bg_jpeg else 0.0
        page = self._env.get_template("page.html.j2")
        pdf = b""
        outside: list[str] = []
        shrink = SHRINKS[0]
        aspect = None
        if mockup_png:
            width, height, opaque = mockup_info(mockup_png)
            aspect = None if opaque else height / width
        # El producto debajo del texto: solo un mockup con transparencia (el realista) y si el
        # formato tiene lugar. Primero a tamaño completo, después más chico, después sin él.
        product = (
            trimmed_uri(mockup_png)
            if mockup_png and tpl.shows_product and aspect is not None and spec.id in PRODUCT_HEIGHT
            else None
        )
        attempts = (
            [(1.0, round(PRODUCT_HEIGHT[spec.id] * k)) for k in PRODUCT_STEPS] if product else []
        )
        attempts += [(k, 0) for k in SHRINKS]
        for shrink, product_h in attempts:
            mock = mock_size(spec, shrink, aspect)
            html = page.render(
                W=spec.width,
                H=spec.height,
                pad=spec.pad,
                c=c,
                mk_color=c["mk"],
                f={
                    "body": fonts.body.family,
                    "heading": fonts.heading.family,
                    "heading_weight": fonts.heading.weights[0],
                },
                fs=font_sizes(template_id, copy, spec, shrink),
                faces=faces,
                copy=copy,
                ratio=spec.id,
                template_id=template_id,
                mockup_uri=mockup_uri,
                bg_uri=bg_uri,
                veil=veil,
                veil_edge=round(veil * VEIL_EDGE, 2),
                veil_rgba=lambda alpha: rgba(veil_hex, alpha),
                veil_color=veil_hex,
                product_uri=product if product_h else None,
                product_h=product_h,
                labels=LABELS[market],
                danger=DANGER,
                success=SUCCESS,
                mock=mock,
                col_w=spec.width - 2 * spec.pad["side"] - mock["w"] - 40,
                product_name=product_name,
                lang=LANG[market],
            )
            pdf = html_to_pdf(html, self.root)
            outside = content_outside_safe_zone(pdf, spec)
            if not outside:
                break
        return pdf, RenderReport(shrink=shrink, outside=outside)


def product_mockup(
    product_template: Template, market: Market, title: str, subtitle: str = "", name: str = ""
) -> bytes:
    """La portada del producto como imagen (para la plantilla de mockup), con su plantilla."""
    from app.generators.base import RenderContext
    from app.generators.epub import cover_png

    ctx = RenderContext(market=market, role="main", slug="mockup", product_name=name or title)
    return cover_png(product_template, ctx, {"title": title, "subtitle": subtitle}, width=600)


def png_info(png: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(png)) as image:
        return image.size

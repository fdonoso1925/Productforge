"""Marca del usuario (logo + nombre) y la marca de agua que se estampa en las imágenes.

Se guarda en Storage, sin tablas: `<user>/brand/logo.png` (PNG con transparencia) y
`<user>/brand/brand.json` (`{"name", "watermark", "style": "color"|"mono"}`). Se sube en Ajustes.

El logo es entrada no confiable: se valida como las portadas propias (tipo real por el contenido,
tamaño, píxeles) y se reencodea a PNG sin metadatos. Si llega con fondo blanco (un JPG), se le
quita el blanco que toca los bordes para que el logo flote sobre cualquier imagen.

La marca de agua va chica, semitransparente y en la esquina más «tranquila» de la imagen (la que
tiene menos bordes y detalle), así nunca tapa el titular ni el producto. Siempre con Inter
(incluida en el proyecto): la marca se ve igual en todas las plantillas.
"""

from __future__ import annotations

import io
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from PIL import (
    Image,
    ImageChops,
    ImageDraw,
    ImageFilter,
    ImageFont,
    ImageOps,
    ImageStat,
    UnidentifiedImageError,
)

from app.templates_engine.fonts import font_path

logger = logging.getLogger("productforge.brand")

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
MIN_SIDE = 120
LOGO_MAX_SIDE = 600
ALLOWED = {"JPEG", "PNG", "WEBP"}
NAME_MAX = 60
WHITE_TOLERANCE = 28  # qué tan «blanco» puede ser el fondo que se quita
FONTS_DIR = Path(__file__).resolve().parents[2] / "templates" / "_fonts"

# Tamaño de la marca respecto del lado menor de la imagen y margen a los bordes.
MARK_HEIGHT = 0.06
MARK_MARGIN = 0.035
MARK_OPACITY = 0.9
# Estilo «mono»: marca de agua de verdad, sin colores ni pastilla: logo y nombre en blanco
# translúcido (el logo conserva sus detalles en tonos claros) con una sombra suave que la deja
# ver también sobre fondos claros.
STYLES = ("color", "mono")
MONO_OPACITY = 0.6
MONO_SHADOW = 70  # alfa de la sombra (0–255)


class InvalidLogo(ValueError):
    """El logo no sirve; el mensaje es apto para mostrarlo al usuario."""


@dataclass
class Brand:
    name: str = ""
    logo: Image.Image | None = None  # RGBA
    # Segunda imagen (opcional): la versión del logo para la marca de agua sin colores. Si está,
    # el estilo «mono» la usa en vez de quitarle los colores al logo principal.
    alt_logo: Image.Image | None = None
    watermark: bool = True
    style: str = "color"  # "color" (pastilla con el logo a color) | "mono" (blanco translúcido)

    def active(self) -> bool:
        return self.watermark and (
            self.logo is not None or self.alt_logo is not None or bool(self.name.strip())
        )


def logo_path(user_id: UUID | str) -> str:
    return f"{user_id}/brand/logo.png"


def alt_logo_path(user_id: UUID | str) -> str:
    return f"{user_id}/brand/logo-alt.png"


def settings_path(user_id: UUID | str) -> str:
    return f"{user_id}/brand/brand.json"


def clean_style(style: Any) -> str:
    return style if style in STYLES else "color"


def clean_name(name: str) -> str:
    return " ".join(name.split())[:NAME_MAX]


def _remove_white_background(image: Image.Image) -> Image.Image:
    """Quita el blanco (o casi) conectado con los bordes; el blanco DENTRO del logo se queda."""
    rgb = image.convert("RGB")
    w, h = rgb.size
    r, g, b = (c.point(lambda v: 255 if v >= 255 - WHITE_TOLERANCE else 0) for c in rgb.split())
    flood = ImageChops.multiply(ImageChops.multiply(r, g), b)  # 255 = casi blanco
    seeds = [(x, y) for x in range(0, w, max(1, w // 40)) for y in (0, h - 1)]
    seeds += [(x, y) for y in range(0, h, max(1, h // 40)) for x in (0, w - 1)]
    for seed in seeds:
        if flood.getpixel(seed) == 255:
            ImageDraw.floodfill(flood, seed, 128)
    background = flood.point(lambda v: 255 if v == 128 else 0)
    if not background.getbbox():
        return image.convert("RGBA")
    # Borde suave: se agranda y difumina apenas el fondo para que no quede un halo blanco.
    background = background.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(1))
    out = image.convert("RGBA")
    out.putalpha(ImageChops.multiply(out.getchannel("A"), ImageOps.invert(background)))
    return out


def process_logo(raw: bytes) -> bytes:
    """Valida el logo subido y lo devuelve como PNG transparente recortado (≤ 600 px)."""
    if not raw:
        raise InvalidLogo("el archivo está vacío")
    if len(raw) > MAX_BYTES:
        raise InvalidLogo(f"el logo pesa más de {MAX_BYTES // (1024 * 1024)} MB")
    try:
        image = Image.open(io.BytesIO(raw))
        if image.format not in ALLOWED:
            raise InvalidLogo("usa una imagen JPG, PNG o WebP")
        width, height = image.size
        if width * height > MAX_PIXELS:
            raise InvalidLogo("la imagen tiene demasiados píxeles")
        if min(width, height) < MIN_SIDE:
            raise InvalidLogo(f"el logo es muy chico (mínimo {MIN_SIDE} px de lado)")
        image = ImageOps.exif_transpose(image)
        has_alpha = image.mode in ("RGBA", "LA", "PA") or (
            image.mode == "P" and "transparency" in image.info
        )
        image = image.convert("RGBA")
    except InvalidLogo:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise InvalidLogo("no se pudo leer la imagen") from exc
    alpha_min = image.getchannel("A").getextrema()[0]
    if not has_alpha or alpha_min == 255:
        image = _remove_white_background(image)
    bbox = image.getchannel("A").point(lambda v: 255 if v > 12 else 0).getbbox()
    if not bbox:
        raise InvalidLogo("el logo quedó vacío: usa una imagen con el logo sobre fondo liso")
    image = image.crop(bbox)
    image.thumbnail((LOGO_MAX_SIDE, LOGO_MAX_SIDE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


async def load_brand(storage: Any, user_id: UUID | str) -> Brand | None:
    """La marca guardada del usuario, o None si no configuró nada (o está apagada)."""
    if storage is None:
        return None
    brand = Brand()
    found = False
    try:
        data = json.loads(await storage.download(settings_path(user_id)))
        brand.name = clean_name(str(data.get("name") or ""))
        brand.watermark = bool(data.get("watermark", True))
        brand.style = clean_style(data.get("style"))
        found = True
    except Exception:  # noqa: S110 — sin ajustes guardados
        pass
    try:
        brand.logo = Image.open(io.BytesIO(await storage.download(logo_path(user_id)))).convert(
            "RGBA"
        )
        found = True
    except Exception:  # noqa: S110 — sin logo
        pass
    try:
        brand.alt_logo = Image.open(
            io.BytesIO(await storage.download(alt_logo_path(user_id)))
        ).convert("RGBA")
        found = True
    except Exception:  # noqa: S110 — sin segunda imagen
        pass
    return brand if found and brand.active() else None


def _font(size: int) -> ImageFont.FreeTypeFont:
    path = font_path(FONTS_DIR, "Inter", 700)
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size)


def _badge(brand: Brand, height: int) -> Image.Image:
    return _mono_badge(brand, height) if brand.style == "mono" else _color_badge(brand, height)


def _mono_logo(logo: Image.Image) -> Image.Image:
    """El logo sin color: blanco, con sus detalles en grises claros y la misma transparencia."""
    gray = logo.convert("L").point(lambda v: round(185 + v * 70 / 255))
    return Image.merge("RGBA", (gray, gray, gray, logo.getchannel("A")))


def _mono_badge(brand: Brand, height: int) -> Image.Image:
    """Logo + nombre en blanco translúcido, sin fondo: una marca de agua."""
    pad = max(3, round(height * 0.12))
    logo = None
    source = brand.alt_logo if brand.alt_logo is not None else brand.logo
    if source is not None:
        inner = height - 2 * pad
        scale = inner / source.height
        logo = _mono_logo(source).resize(
            (max(1, round(source.width * scale)), inner), Image.Resampling.LANCZOS
        )
    name = brand.name.strip()
    font = _font(max(8, round(height * 0.44)))
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    text_w = round(probe.textlength(name, font=font)) if name else 0
    gap = round(height * 0.22) if logo is not None and name else 0
    width = pad + (logo.width if logo else 0) + gap + text_w + pad
    mark = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    x = pad
    if logo is not None:
        mark.alpha_composite(logo, (x, (height - logo.height) // 2))
        x += logo.width + gap
    if name:
        top, bottom = font.getbbox(name)[1], font.getbbox(name)[3]
        y = (height - (bottom - top)) // 2 - top
        ImageDraw.Draw(mark).text((x, y), name, font=font, fill=(255, 255, 255, 255))
    alpha = mark.getchannel("A")
    shadow = Image.new("RGBA", mark.size, (0, 0, 0, 0))
    shadow.putalpha(
        alpha.filter(ImageFilter.GaussianBlur(max(1, height * 0.06))).point(
            lambda v: round(v * MONO_SHADOW / 255)
        )
    )
    out = Image.new("RGBA", mark.size, (0, 0, 0, 0))
    out.alpha_composite(shadow, (max(1, height // 30), max(1, height // 30)))
    mark.putalpha(alpha.point(lambda v: round(v * MONO_OPACITY)))
    out.alpha_composite(mark)
    return out


def _color_badge(brand: Brand, height: int) -> Image.Image:
    """Logo + nombre sobre una pastilla oscura translúcida (legible sobre cualquier fondo)."""
    pad = max(4, round(height * 0.22))
    logo = None
    if brand.logo is not None:
        inner = height - 2 * pad
        scale = inner / brand.logo.height
        logo = brand.logo.resize(
            (max(1, round(brand.logo.width * scale)), inner), Image.Resampling.LANCZOS
        )
    name = brand.name.strip()
    font = _font(max(8, round(height * 0.42)))
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    text_w = round(probe.textlength(name, font=font)) if name else 0
    gap = pad if logo is not None and name else 0
    width = pad + (logo.width if logo else 0) + gap + text_w + pad + (pad // 2 if name else 0)
    badge = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(badge)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=height // 2, fill=(0, 0, 0, 96))
    x = pad
    if logo is not None:
        badge.alpha_composite(logo, (x, (height - logo.height) // 2))
        x += logo.width + gap
    if name:
        top, bottom = font.getbbox(name)[1], font.getbbox(name)[3]
        y = (height - (bottom - top)) // 2 - top
        draw.text((x, y), name, font=font, fill=(255, 255, 255, 240))
    if MARK_OPACITY < 1:
        alpha = badge.getchannel("A").point(lambda v: round(v * MARK_OPACITY))
        badge.putalpha(alpha)
    return badge


def _busyness(edges: Image.Image, box: tuple[int, int, int, int]) -> float:
    """Cuánto detalle (bordes) hay en esa zona: texto y producto dan mucho; un fondo liso, poco.
    `edges` se calcula UNA vez sobre la imagen entera (filtrar un recorte marca sus propios
    bordes como detalle)."""
    return ImageStat.Stat(edges.crop(box)).mean[0]


def corner_boxes(size: tuple[int, int], mark: tuple[int, int], margin: int, safe=None):
    """Las 4 esquinas donde podría ir la marca. `safe` = (izq, arriba, der, abajo) como fracción
    del ancho o del alto que hay que respetar (zonas seguras de Meta); se suma al margen."""
    w, h = size
    fl, ft, fr, fb = safe or (0.0, 0.0, 0.0, 0.0)
    left, top, right, bottom = round(fl * w), round(ft * h), round(fr * w), round(fb * h)
    mw, mh = mark
    xs = (margin + left, w - margin - right - mw)
    ys = (margin + top, h - margin - bottom - mh)
    order = ("bottom-right", "bottom-left", "top-right", "top-left")
    spots = {
        "top-left": (xs[0], ys[0]),
        "top-right": (xs[1], ys[0]),
        "bottom-left": (xs[0], ys[1]),
        "bottom-right": (xs[1], ys[1]),
    }
    return [(name, spots[name]) for name in order]


def apply_watermark(
    image: Image.Image,
    brand: Brand | None,
    *,
    safe: tuple[float, float, float, float] | None = None,
    corner: str | None = None,
) -> Image.Image:
    """La imagen con la marca en la esquina más tranquila (o en `corner`). Sin marca, igual."""
    if brand is None or not brand.active():
        return image
    w, h = image.size
    side = min(w, h)
    badge = _badge(brand, max(18, round(side * MARK_HEIGHT)))
    if badge.width > w * 0.6:  # nombre muy largo: se achica para no cruzar la imagen
        scale = w * 0.6 / badge.width
        badge = badge.resize(
            (round(badge.width * scale), max(1, round(badge.height * scale))),
            Image.Resampling.LANCZOS,
        )
    margin = round(side * MARK_MARGIN)
    spots = corner_boxes((w, h), badge.size, margin, safe)
    if corner:
        spots = [s for s in spots if s[0] == corner] or spots

    # A igual detalle se prefiere abajo a la derecha (el orden de `corner_boxes`).
    edges = image.convert("L").filter(ImageFilter.FIND_EDGES)

    def cost(index: int) -> float:
        x, y = spots[index][1]
        return _busyness(edges, (x, y, x + badge.width, y + badge.height)) + index * 0.5

    x, y = spots[min(range(len(spots)), key=cost)][1]
    out = image.convert("RGBA")
    out.alpha_composite(badge, (max(0, x), max(0, y)))
    return out.convert(image.mode) if image.mode in ("RGB", "RGBA") else out.convert("RGB")


def video_mark_size(width: int, height: int) -> tuple[int, int]:
    """Alto del sello y margen para un video de ese tamaño (para reservarle su franja)."""
    side = min(width, height)
    return max(18, round(side * MARK_HEIGHT)), round(side * MARK_MARGIN)


def video_mark(
    frames: list[Image.Image], brand: Brand | None, *, safe=None, top_only: bool = False
) -> tuple[Image.Image, tuple[int, int]] | None:
    """La marca para un video: el mismo sello de las imágenes, en UNA esquina fija para todo el
    video (que no salte entre escenas), la que tiene menos detalle sumando un cuadro de cada
    escena y siempre dentro de la zona segura. Sin marca, None."""
    if brand is None or not brand.active() or not frames:
        return None
    w, h = frames[0].size
    mark_h, margin = video_mark_size(w, h)
    badge = _badge(brand, mark_h)
    if badge.width > w * 0.6:
        scale = w * 0.6 / badge.width
        badge = badge.resize(
            (round(badge.width * scale), max(1, round(badge.height * scale))),
            Image.Resampling.LANCZOS,
        )
    spots = corner_boxes((w, h), badge.size, margin, safe)
    if top_only:  # la franja reservada está arriba
        spots = [s for s in spots if s[0].startswith("top")]
    edges = [f.convert("L").filter(ImageFilter.FIND_EDGES) for f in frames]

    def cost(index: int) -> float:
        x, y = spots[index][1]
        box = (x, y, x + badge.width, y + badge.height)
        return sum(_busyness(e, box) for e in edges) + index * 0.5

    x, y = spots[min(range(len(spots)), key=cost)][1]
    return badge, (max(0, x), max(0, y))


def watermark_bytes(
    data: bytes, brand: Brand | None, fmt: str = "JPEG", *, quality: int = 92, safe=None
) -> bytes:
    """Lo mismo sobre una imagen ya codificada (JPEG o PNG)."""
    if brand is None or not brand.active():
        return data
    image = Image.open(io.BytesIO(data))
    image.load()
    marked = apply_watermark(image.convert("RGB") if fmt == "JPEG" else image, brand, safe=safe)
    out = io.BytesIO()
    if fmt == "JPEG":
        marked.convert("RGB").save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    else:
        marked.save(out, "PNG", optimize=True)
    return out.getvalue()

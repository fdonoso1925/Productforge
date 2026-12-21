"""Banner para el encabezado del checkout de Hotmart, en versión escritorio y celular.

Hotmart no publica la medida del banner del checkout (sí la de su área de miembros: 1920×640,
proporción 3:1). Se entregan dos JPEG: escritorio 1920×640 (3:1) y celular 1080×540 (2:1, más
bajo para que el formulario de pago siga a la vista). Si Hotmart pidiera otra medida, basta con
cambiar `SIZES`: la composición se calcula sobre el alto y el ancho.

Solo Pillow y datos del producto: la foto del tema (o un degradado) bajo un velo de la marca más
denso del lado del texto, el nombre del producto y su promesa en blanco (contraste ≥ 4,5 por
`veil_color`), cuántos bonus incluye y el pack con la portada REAL a la derecha. Sin precios,
descuentos, sellos, estrellas ni urgencia: nada que el usuario no haya dado. El texto se mide con
la tipografía real y se achica o se corta con «…» para que nunca se salga.
"""

import logging
from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from app.brand import Brand, apply_watermark
from app.generators.cover_image import contrast, hex_rgb, luminance
from app.generators.hotmart_image import WHITE, _ellipsis, _wrap, veil_color
from app.templates_engine.model import Template
from app.video.style import VideoFonts, mix, palette_from

logger = logging.getLogger("productforge.checkout_banner")

SIZES: dict[str, tuple[int, int]] = {"desktop": (1920, 640), "mobile": (1080, 540)}
QUALITY = 90
PHOTO_BLUR = 4
TEXT_SHARE = 0.56  # ancho para el texto (el resto es del producto)
BONUS_LABEL = {
    "pt-BR": ("+ {n} bônus incluso", "+ {n} bônus inclusos"),
    "es-LATAM": ("+ {n} bono incluido", "+ {n} bonos incluidos"),
}


def _veil_mask(size: tuple[int, int], stops: list[tuple[float, float]]) -> Image.Image:
    """Máscara horizontal (L) que interpola la opacidad entre (x relativa, opacidad)."""
    width, height = size
    row = Image.new("L", (width, 1))
    for x in range(width):
        t = x / (width - 1)
        for (t0, a0), (t1, a1) in zip(stops, stops[1:], strict=False):
            if t0 <= t <= t1:
                k = 0 if t1 == t0 else (t - t0) / (t1 - t0)
                row.putpixel((x, 0), round(255 * (a0 + (a1 - a0) * k)))
                break
    return row.resize(size)


# Denso donde va el texto (se lee el blanco), suave del lado del producto (la foto se ve viva).
VEIL = [(0.0, 0.9), (TEXT_SHARE - 0.06, 0.86), (TEXT_SHARE + 0.14, 0.42), (1.0, 0.38)]


def banner_background(size: tuple[int, int], base: str, photo: bytes | None) -> Image.Image:
    veil = Image.new("RGB", size, hex_rgb(veil_color(base)))
    if photo is not None:
        try:
            image = ImageOps.fit(Image.open(BytesIO(photo)).convert("RGB"), size)
            image = image.filter(ImageFilter.GaussianBlur(PHOTO_BLUR))
            return Image.composite(veil, image, _veil_mask(size, VEIL))
        except Exception:  # foto ilegible: degradado de la marca
            logger.warning("banner del checkout: foto ilegible, se usa el degradado")
    light = Image.new("RGB", size, hex_rgb(mix(base, "#FFFFFF", 0.12)))
    return Image.composite(veil, light, _veil_mask(size, [(0.0, 1.0), (0.55, 0.92), (1.0, 0.55)]))


def fit_lines(
    text: str, font_at, sizes: list[int], width: int, max_lines: int
) -> tuple[object, list[str]]:
    """El tamaño más grande que deja el texto en hasta `max_lines`; si ni el más chico alcanza,
    la última línea se corta con «…». Devuelve (fuente, líneas)."""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    text = " ".join(text.split())
    for size in sizes:
        font = font_at(size)
        lines = _wrap(probe, text, font, width)
        if len(lines) <= max_lines and all(
            probe.textlength(li, font=font) <= width for li in lines
        ):
            return font, lines
    font = font_at(sizes[-1])
    lines = _wrap(probe, text, font, width)
    kept = lines[:max_lines]
    if len(lines) > max_lines or probe.textlength(kept[-1], font=font) > width:
        kept[-1] = _ellipsis(probe, kept[-1], font, width)
    return font, kept


def short_promise(text: str, font, width: int, max_lines: int) -> list[str]:
    """La promesa entera si cabe en `max_lines`; si no, hasta la última coma o punto que deje la
    frase completa; si tampoco, nada. Nunca se corta una idea a la mitad con «…»."""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    text = " ".join(text.split())
    candidates = [text]
    for cut in (",", ";", ".", " — ", " - "):
        idx = text.rfind(cut)
        while idx > 20:
            candidates.append(text[:idx].rstrip(" ,;—-"))
            idx = text.rfind(cut, 0, idx)
    for candidate in candidates:
        lines = _wrap(probe, candidate, font, width)
        if len(lines) <= max_lines and all(
            probe.textlength(li, font=font) <= width for li in lines
        ):
            return lines
    return []


def bonus_text(market: str, count: int) -> str:
    if count <= 0:
        return ""
    one, many = BONUS_LABEL.get(market, BONUS_LABEL["es-LATAM"])
    return (one if count == 1 else many).format(n=count)


def render_checkout_banner(
    product_png: bytes | Image.Image,
    template: Template,
    fonts: VideoFonts,
    title: str,
    subtitle: str,
    *,
    variant: str = "desktop",
    bonus: str = "",
    photo: bytes | None = None,
    brand: Brand | None = None,
) -> bytes:
    """JPEG del banner (`variant` = «desktop» | «mobile»): texto a la izquierda y el producto a la
    derecha, todo dentro de márgenes proporcionales al alto."""
    width, height = SIZES[variant]
    palette = palette_from(template)
    image = banner_background((width, height), palette.bg, photo)
    draw = ImageDraw.Draw(image)

    margin = round(height * 0.1)
    text_w = round(width * TEXT_SHARE) - margin - round(height * 0.04)
    h = height / 640  # escala de las tipografías (diseñadas para 640 de alto)
    title_font, title_lines = fit_lines(
        title, fonts.heading_at, [round(s * h) for s in (78, 70, 62, 56, 50, 44)], text_w, 3
    )
    # En el celular la promesa se leería diminuta: solo nombre y bonus.
    sub_font = fonts.regular_at(round(30 * h))
    sub_lines = (
        short_promise(subtitle, sub_font, text_w, 2)
        if subtitle.strip() and variant == "desktop"
        else []
    )
    chip_font = fonts.bold_at(round(26 * h))
    title_lh = round(title_font.size * 1.1)
    sub_lh = round(sub_font.size * 1.3)
    chip_h = round(chip_font.size * 1.9) if bonus else 0
    gap = round(22 * h)
    block = len(title_lines) * title_lh
    block += (gap + len(sub_lines) * sub_lh) if sub_lines else 0
    block += (gap + chip_h) if bonus else 0
    y = max(margin, (height - block) // 2)

    veil = veil_color(palette.bg)
    accent = palette.accent
    if contrast(luminance(hex_rgb(accent)), luminance(hex_rgb(veil))) < 3:
        accent = WHITE  # un acento oscuro no se vería sobre el velo
    bar_w = max(6, round(8 * h))
    draw.rectangle((margin, y + round(title_lh * 0.12), margin + bar_w, y + block), fill=accent)
    x = margin + bar_w + round(28 * h)
    for i, line in enumerate(title_lines):
        draw.text((x, y + i * title_lh), line, font=title_font, fill=WHITE)
    y += len(title_lines) * title_lh
    if sub_lines:
        y += gap
        soft = mix(WHITE, veil, 0.12)
        for i, line in enumerate(sub_lines):
            draw.text((x, y + i * sub_lh), line, font=sub_font, fill=soft)
        y += len(sub_lines) * sub_lh
    if bonus:
        y += gap
        pad = round(chip_font.size * 0.75)
        chip_w = round(draw.textlength(bonus, font=chip_font)) + 2 * pad
        draw.rounded_rectangle((x, y, x + chip_w, y + chip_h), radius=chip_h // 2, fill=WHITE)
        draw.text(
            (x + pad, y + (chip_h - chip_font.size) // 2 - round(chip_font.size * 0.08)),
            bonus,
            font=chip_font,
            fill=veil,
        )

    product = (
        product_png.convert("RGBA")
        if isinstance(product_png, Image.Image)
        else Image.open(BytesIO(product_png)).convert("RGBA")
    )
    bbox = product.getchannel("A").getbbox()
    if bbox:
        product = product.crop(bbox)
    area = (round(width * (0.98 - TEXT_SHARE)) - margin, height - round(margin * 1.2))
    scale = min(area[0] / product.width, area[1] / product.height)
    product = product.resize(
        (max(1, round(product.width * scale)), max(1, round(product.height * scale))),
        Image.Resampling.LANCZOS,
    )
    px = round(width * (TEXT_SHARE + 0.02)) + (area[0] - product.width) // 2
    py = (height - product.height) // 2
    shadow = Image.new("L", (width, height), 0)
    floor = py + product.height
    ImageDraw.Draw(shadow).ellipse(
        (px + product.width * 0.1, floor - 14 * h, px + product.width * 0.9, floor + 14 * h),
        fill=140,
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(round(18 * h)))
    image = Image.composite(Image.new("RGB", (width, height), (0, 0, 0)), image, shadow)
    image.paste(product, (px, py), product)

    # Arriba a la derecha: nunca sobre el texto ni tapando la portada del producto.
    image = apply_watermark(image, brand, corner="top-right")
    out = BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()

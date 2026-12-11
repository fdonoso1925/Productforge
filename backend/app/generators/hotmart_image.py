"""Imagen del producto para Hotmart: cuadrada, con la portada REAL del producto en su pack.

Hotmart pide «JPG, PNG o GIF (máximo de 5 MB)» para la imagen del producto (Central de Ayuda,
«Como cadastrar meu produto na Hotmart?») y la muestra cuadrada en la vitrina y en el checkout.
Sale a 1200×1200 en JPEG (nítida y muy por debajo del tope).

Solo Pillow y datos del producto: fondo con el color de la marca (degradado y halo suave), el
mockup «pack» (libro + tablet + celular) dibujado con la portada del paquete y, opcional, el
título. Sin sellos, estrellas, precios, descuentos ni promesas: nada que el usuario no haya dado
y nada que Hotmart pueda leer como engañoso. El texto se mide con la tipografía real y se achica
o se corta con «…» para que nunca se salga.
"""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter

from app.generators.bump_preview import text_on
from app.generators.cover_image import hex_rgb
from app.templates_engine.model import Template
from app.video.style import VideoFonts, mix, palette_from

SIZE = 1200
MARGIN = 84  # margen lateral del texto
TITLE_MAX_LINES = 3
TITLE_SIZES = (88, 80, 72, 64, 58, 52)
QUALITY = 92
# Hotmart, para el producto de un order bump: «JPG o PNG, máximo 5 MB. Dimensiones recomendadas:
# 600x600 píxeles». El principal se entrega a 1200 (más nítido en la vitrina).
BUMP_SIZE = 600


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _ellipsis(draw: ImageDraw.ImageDraw, line: str, font, width: int) -> str:
    while line and draw.textlength(f"{line}…", font=font) > width:
        line = line[:-1].rstrip()
    return f"{line}…"


def fit_title(title: str, fonts: VideoFonts, width: int = SIZE - 2 * MARGIN):
    """El tamaño más grande que deja el título en hasta 3 líneas; si ni el más chico alcanza,
    la última línea se corta con «…». Devuelve (fuente, líneas)."""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    text = " ".join(title.split())
    for size in TITLE_SIZES:
        font = fonts.heading_at(size)
        lines = _wrap(probe, text, font, width)
        if len(lines) <= TITLE_MAX_LINES and all(
            probe.textlength(line, font=font) <= width for line in lines
        ):
            return font, lines
    font = fonts.heading_at(TITLE_SIZES[-1])
    lines = _wrap(probe, text, font, width)
    kept = lines[:TITLE_MAX_LINES]
    if len(lines) > TITLE_MAX_LINES or probe.textlength(kept[-1], font=font) > width:
        kept[-1] = _ellipsis(probe, kept[-1], font, width)
    return font, kept


def _background(base: str) -> Image.Image:
    """Degradado vertical del color de marca (más oscuro abajo) con un halo claro detrás del
    producto, para que el pack se despegue del fondo."""
    top, bottom = hex_rgb(mix(base, "#FFFFFF", 0.06)), hex_rgb(mix(base, "#000000", 0.28))
    column = Image.new("RGB", (1, SIZE))
    for y in range(SIZE):
        t = y / (SIZE - 1)
        column.putpixel(
            (0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom, strict=True))
        )
    image = column.resize((SIZE, SIZE))
    glow = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(glow).ellipse((170, 420, SIZE - 170, SIZE - 60), fill=150)
    glow = glow.filter(ImageFilter.GaussianBlur(140))
    light = Image.new("RGB", (SIZE, SIZE), hex_rgb(mix(base, "#FFFFFF", 0.35)))
    return Image.composite(light, image, glow)


def _fit(product: Image.Image, box: tuple[int, int]) -> Image.Image:
    scale = min(box[0] / product.width, box[1] / product.height)
    size = (max(1, round(product.width * scale)), max(1, round(product.height * scale)))
    return product.resize(size, Image.Resampling.LANCZOS)


def render_hotmart_image(
    bundle_png: bytes | Image.Image,
    template: Template,
    fonts: VideoFonts,
    title: str,
    *,
    with_title: bool = True,
    background: str | None = None,
    size: int = SIZE,
) -> bytes:
    """JPEG 1200×1200: fondo de marca + el producto (pack, páginas o planilla) + título arriba si
    `with_title`. `background` cambia el color de fondo (los order bumps usan otro que el
    principal); el título siempre se elige legible sobre él."""
    palette = palette_from(template)
    bg = background or palette.bg
    text_color = palette.text if background is None else text_on(bg, palette.text)
    image = _background(bg)
    draw = ImageDraw.Draw(image)
    top = 96
    if with_title and title.strip():
        font, lines = fit_title(title, fonts)
        line_height = round(font.size * 1.12)
        for i, line in enumerate(lines):
            width = draw.textlength(line, font=font)
            draw.text(((SIZE - width) / 2, top + i * line_height), line, font=font, fill=text_color)
        top += len(lines) * line_height + 40
    product = (
        bundle_png.convert("RGBA")
        if isinstance(bundle_png, Image.Image)
        else Image.open(BytesIO(bundle_png)).convert("RGBA")
    )
    bbox = product.getchannel("A").getbbox()  # sin el margen transparente del mockup
    if bbox:
        product = product.crop(bbox)
    box = (SIZE - 2 * 70, SIZE - top - 70)
    product = _fit(product, box)
    x = (SIZE - product.width) // 2
    y = top + (box[1] - product.height) // 2
    image.paste(product, (x, y), product)
    if size != SIZE:  # se dibuja siempre a 1200 y se reduce: misma composición, más nítida
        image = image.resize((size, size), Image.Resampling.LANCZOS)
    out = BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()

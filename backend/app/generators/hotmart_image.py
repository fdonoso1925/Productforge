"""Imagen del producto para Hotmart: cuadrada, con la portada REAL del producto en su pack.

Hotmart pide «JPG, PNG o GIF (máximo de 5 MB)» para la imagen del producto (Central de Ayuda,
«Como cadastrar meu produto na Hotmart?») y la muestra cuadrada en la vitrina y en el checkout.
Sale a 1200×1200 en JPEG (nítida y muy por debajo del tope).

Solo Pillow y datos del producto: de fondo una FOTO del tema (personas, aulas, escritorios…,
de Pixabay) bajo un velo del color de la marca, o, sin foto, un degradado de ese color; el mockup
«pack» (libro + tablet + celular) dibujado con la portada del paquete y, opcional, el título. Con
marca guardada en Ajustes, su logo y su nombre van chicos en la esquina más tranquila. Sin
sellos, estrellas, precios, descuentos ni promesas: nada que el usuario no haya dado y nada que
Hotmart pueda leer como engañoso. El texto se mide con la tipografía real y se achica o se corta
con «…» para que nunca se salga.
"""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from app.brand import Brand, apply_watermark
from app.generators.bump_preview import text_on
from app.generators.cover_image import contrast, hex_rgb, luminance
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


WHITE = "#FFFFFF"
PHOTO_BLUR = 3  # la foto queda apenas desenfocada: profundidad de campo, el producto manda


def veil_color(base: str) -> str:
    """El color de marca oscurecido hasta que el blanco se lea sobre él (contraste ≥ 4,5)."""
    for amount in (0.45, 0.55, 0.65, 0.75, 0.85):
        color = mix(base, "#000000", amount)
        if contrast(luminance(hex_rgb(WHITE)), luminance(hex_rgb(color))) >= 4.5:
            return color
    return mix(base, "#000000", 0.9)


def _ramp(stops: list[tuple[float, float]]) -> Image.Image:
    """Máscara vertical (L, SIZE×SIZE) que interpola la opacidad entre (y relativa, opacidad)."""
    column = Image.new("L", (1, SIZE))
    for y in range(SIZE):
        t = y / (SIZE - 1)
        for (t0, a0), (t1, a1) in zip(stops, stops[1:], strict=False):
            if t0 <= t <= t1:
                k = 0 if t1 == t0 else (t - t0) / (t1 - t0)
                column.putpixel((0, y), round(255 * (a0 + (a1 - a0) * k)))
                break
    return column.resize((SIZE, SIZE))


def photo_background(photo: bytes, base: str, *, title_bottom: int | None) -> Image.Image:
    """La foto del tema a sangre, apenas desenfocada, bajo un velo del color de la marca: denso
    donde va el título (el texto blanco se lee), suave en el medio (la foto se ve viva) y un poco
    más denso abajo (piso para el producto)."""
    image = ImageOps.fit(Image.open(BytesIO(photo)).convert("RGB"), (SIZE, SIZE))
    image = image.filter(ImageFilter.GaussianBlur(PHOTO_BLUR))
    if title_bottom is not None:
        top = min(0.6, title_bottom / SIZE)
        stops = [(0.0, 0.9), (top, 0.86), (min(1.0, top + 0.2), 0.36), (0.8, 0.36), (1.0, 0.6)]
    else:
        stops = [(0.0, 0.42), (0.35, 0.28), (0.8, 0.3), (1.0, 0.55)]
    veil = Image.new("RGB", (SIZE, SIZE), hex_rgb(veil_color(base)))
    return Image.composite(veil, image, _ramp(stops))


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
    photo: bytes | None = None,
    brand: Brand | None = None,
) -> bytes:
    """JPEG 1200×1200: fondo (foto del tema bajo un velo de la marca, o el color de marca) + el
    producto (pack, páginas o planilla) + título arriba si `with_title` + la marca de agua.
    `background` cambia el color (los order bumps usan otro que el principal); el título siempre
    se elige legible sobre él."""
    palette = palette_from(template)
    bg = background or palette.bg
    text_color = palette.text if background is None else text_on(bg, palette.text)
    show_title = with_title and bool(title.strip())
    lines: list[str] = []
    font = None
    if show_title:
        font, lines = fit_title(title, fonts)
    line_height = round(font.size * 1.12) if font else 0
    title_bottom = 96 + len(lines) * line_height + 20 if show_title else None
    if photo is not None:
        try:
            image = photo_background(photo, bg, title_bottom=title_bottom)
            text_color = WHITE
        except Exception:  # foto ilegible: el fondo de color de siempre
            image = _background(bg)
    else:
        image = _background(bg)
    draw = ImageDraw.Draw(image)
    top = 96
    if show_title and font is not None:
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
    image = apply_watermark(image, brand)
    if size != SIZE:  # se dibuja siempre a 1200 y se reduce: misma composición, más nítida
        image = image.resize((size, size), Image.Resampling.LANCZOS)
    out = BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()


def render_scene(
    product_png: bytes | Image.Image,
    photo: bytes,
    base: str,
    *,
    brand: Brand | None = None,
    share: float = 0.8,
) -> bytes:
    """El mockup puesto en una escena real (JPEG 1200×1200): la foto del tema desenfocada bajo un
    velo suave de la marca y el producto grande al centro, con su sombra. Para redes, anuncios y
    la página: se ve como una foto de producto y no como un recorte sobre un color."""
    image = photo_background(photo, base, title_bottom=None)
    product = (
        product_png.convert("RGBA")
        if isinstance(product_png, Image.Image)
        else Image.open(BytesIO(product_png)).convert("RGBA")
    )
    bbox = product.getchannel("A").getbbox()
    if bbox:
        product = product.crop(bbox)
    product = _fit(product, (round(SIZE * share), round(SIZE * share)))
    x = (SIZE - product.width) // 2
    y = (SIZE - product.height) // 2 + round(SIZE * 0.03)
    # Sombra de piso propia: el producto «apoya» en la escena.
    shadow = Image.new("L", (SIZE, SIZE), 0)
    floor = y + product.height
    ImageDraw.Draw(shadow).ellipse(
        (x + product.width * 0.08, floor - 26, x + product.width * 0.92, floor + 26), fill=150
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(28))
    image = Image.composite(Image.new("RGB", (SIZE, SIZE), (0, 0, 0)), image, shadow)
    image.paste(product, (x, y), product)
    image = apply_watermark(image, brand)
    out = BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()

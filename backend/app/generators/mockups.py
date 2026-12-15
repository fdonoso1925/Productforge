"""Mockups realistas de la portada de un producto: libro, tablet, celular y pack.

Todo se dibuja con Pillow a partir de la portada real del producto (la que ya genera la
plantilla), sin fotos ni recursos externos: PNG con fondo transparente, listo para ponerlo
sobre un anuncio, una página de ventas o una vitrina. Se dibuja al doble de tamaño y se reduce
para que los bordes salgan limpios.

No inventa nada: ni sellos de «best seller», ni estrellas, ni autor. Solo la portada.
"""

import io
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

MockupKind = Literal["book", "tablet", "phone", "bundle"]
MOCKUP_KINDS: tuple[str, ...] = ("book", "tablet", "phone", "bundle")

SS = 2  # supersampling: se dibuja a SS veces y se reduce
BOOK_RATIO = 1.414  # alto / ancho de una portada A4
PAD = 36  # aire alrededor del recorte final


@dataclass(frozen=True)
class Spine:
    """Lomo visible del libro (portada editorial): el título en vertical, como un libro impreso."""

    title: str
    paper: str  # color del lomo
    ink: str
    gold: str
    font: str  # ruta del .ttf de títulos de la plantilla


def _rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _spine_face(spine: Spine, size: tuple[int, int]) -> Image.Image:
    """El lomo plano (luego se pone en perspectiva): título en vertical entre filetes dorados y
    un rombo abajo, con sombra hacia los bordes para que se vea redondeado."""
    w, h = size
    face = Image.new("RGBA", size, _rgb(spine.paper) + (255,))
    draw = ImageDraw.Draw(face)
    gold, ink = _rgb(spine.gold) + (255,), _rgb(spine.ink) + (255,)
    title = " ".join(spine.title.upper().split())
    room = round(h * 0.62)
    size_px = round(w * 0.5)
    font = ImageFont.truetype(spine.font, size_px)
    while size_px > w * 0.22 and font.getlength(title) > room:
        size_px -= max(1, size_px // 20)
        font = ImageFont.truetype(spine.font, size_px)
    while len(title) > 3 and font.getlength(title) > room:
        title = title[:-2].rstrip() + "…"
    left, top, right, bottom = font.getbbox(title)
    text = Image.new("RGBA", (right - left + 4, bottom - top + 4), (0, 0, 0, 0))
    ImageDraw.Draw(text).text((2 - left, 2 - top), title, font=font, fill=ink)
    text = text.rotate(-90, expand=True, resample=Image.Resampling.BICUBIC)
    ty = round(h * 0.47 - text.height / 2)
    face.alpha_composite(text, ((w - text.width) // 2, max(0, ty)))
    cx, line = w // 2, max(1, w // 40)
    gap = round(h * 0.035)
    draw.rectangle((cx - line, round(h * 0.05), cx + line, max(0, ty - gap)), fill=gold)
    end = min(h, ty + text.height + gap)
    draw.rectangle((cx - line, end, cx + line, round(h * 0.83)), fill=gold)
    d = round(w * 0.16)
    cy = round(h * 0.9)
    diamond = [(cx, cy - d), (cx + d, cy), (cx, cy + d), (cx - d, cy)]
    draw.polygon(diamond, outline=gold, width=line * 2)
    # Volumen: más oscuro en los bordes, claro al centro.
    shade = Image.new("L", size, 0)
    shade.paste(_gradient((w // 2, h), 90, 0), (0, 0))
    shade.paste(_gradient((w - w // 2, h), 0, 110), (w // 2, 0))
    dark = Image.new("RGBA", size, (0, 0, 0, 0))
    dark.putalpha(shade)
    return Image.alpha_composite(face, dark)


# ───────────────────────────── utilidades ─────────────────────────────


def _open(cover_png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(cover_png)).convert("RGBA")


def _to_png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def _perspective_coeffs(
    dst: list[tuple[float, float]], src: list[tuple[float, float]]
) -> list[float]:
    """Coeficientes para `Image.transform(..., PERSPECTIVE)`: lleva el cuadrilátero `dst` del lienzo
    de salida al rectángulo `src` de la imagen de origen (resuelve el sistema 8x8 por Gauss)."""
    rows: list[list[float]] = []
    for (x, y), (u, v) in zip(dst, src, strict=True):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    n = 8
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        div = rows[col][col] or 1e-12
        rows[col] = [value / div for value in rows[col]]
        for r in range(n):
            if r != col:
                factor = rows[r][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[col], strict=True)]
    return [rows[i][n] for i in range(n)]


def _warp(
    image: Image.Image, quad: list[tuple[float, float]], size: tuple[int, int]
) -> Image.Image:
    """Pega `image` deformada en el cuadrilátero `quad` (TL, TR, BR, BL) sobre un lienzo vacío."""
    w, h = image.size
    coeffs = _perspective_coeffs(quad, [(0, 0), (w, 0), (w, h), (0, h)])
    return image.transform(size, Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)


def _shade(color: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    """Oscurece (<1) o aclara (>1) un color."""
    if factor <= 1:
        return tuple(round(c * factor) for c in color)  # type: ignore[return-value]
    return tuple(round(c + (255 - c) * (factor - 1)) for c in color)  # type: ignore[return-value]


def _edge_color(cover: Image.Image) -> tuple[int, int, int]:
    """Color medio del borde izquierdo de la portada: el del lomo del libro."""
    strip = (
        cover.convert("RGB").crop((0, 0, max(2, cover.width // 40), cover.height)).resize((1, 1))
    )
    return strip.getpixel((0, 0))  # type: ignore[return-value]


def _gradient(size: tuple[int, int], left: int, right: int, vertical: bool = False) -> Image.Image:
    """Degradado de gris (máscara) entre dos valores 0-255."""
    w, h = size
    line = Image.linear_gradient("L")  # 256x256: negro arriba → blanco abajo
    if not vertical:
        line = line.rotate(90, expand=True)  # el arriba pasa a la izquierda: negro → blanco
    line = line.resize((w, h))
    span = right - left
    return line.point(lambda v: round(left + span * v / 255))


def _shadow(shape: Image.Image, blur: int, opacity: float, offset: tuple[int, int]) -> Image.Image:
    """Sombra suave de la silueta (canal alfa) de `shape`, en un lienzo del mismo tamaño."""
    alpha = shape.getchannel("A").filter(ImageFilter.GaussianBlur(blur))
    alpha = alpha.point(lambda v: round(v * opacity))
    layer = Image.new("RGBA", shape.size, (0, 0, 0, 0))
    layer.putalpha(ImageChops.offset(alpha, *offset))
    return layer


def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius, fill=255)
    return mask


def _cover_fit(cover: Image.Image, size: tuple[int, int], *, top: bool = False) -> Image.Image:
    """La portada llenando `size` sin deformarla (recorta lo que sobre)."""
    w, h = size
    scale = max(w / cover.width, h / cover.height)
    resized = cover.resize(
        (max(1, round(cover.width * scale)), max(1, round(cover.height * scale))),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - w) // 2
    upper = 0 if top else (resized.height - h) // 2
    return resized.crop((left, upper, left + w, upper + h))


def _trim(image: Image.Image, pad: int = PAD) -> Image.Image:
    """Recorta el transparente sobrante y deja `pad` px de aire."""
    box = image.getbbox()
    if box is None:
        return image
    cropped = image.crop(box)
    out = Image.new("RGBA", (cropped.width + 2 * pad, cropped.height + 2 * pad), (0, 0, 0, 0))
    out.alpha_composite(cropped, (pad, pad))
    return out


def _down(image: Image.Image) -> Image.Image:
    return image.resize((image.width // SS, image.height // SS), Image.Resampling.LANCZOS)


# ───────────────────────────── libro ─────────────────────────────


def _plain_spine(cover: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Lomo sin título (cuando no hay `Spine`): el color del borde de la portada, redondeado."""
    w, h = size
    face = Image.new("RGBA", size, _shade(_edge_color(cover), 0.82) + (255,))
    shade = Image.new("L", size, 0)
    shade.paste(_gradient((w // 2, h), 110, 10), (0, 0))
    shade.paste(_gradient((w - w // 2, h), 10, 120), (w // 2, 0))
    dark = Image.new("RGBA", size, (0, 0, 0, 0))
    dark.putalpha(shade)
    return Image.alpha_composite(face, dark)


def _book(cover: Image.Image, width: int = 760, spine: Spine | None = None) -> Image.Image:
    """Libro de tapa dura en tres cuartos: lomo a la izquierda (con el título si hay `Spine`),
    tapa en perspectiva con la bisagra marcada, luz desde la izquierda, brillo de laminado, canto
    de la tapa y sombras de contacto y de piso."""
    front_w = round(width * 0.74) * SS
    front_h = round(front_w * BOOK_RATIO)
    spine_w = round(front_w * 0.085)  # ancho del lomo ya en perspectiva
    near = round(front_h * 0.012)  # la bisagra es lo más cercano: casi sin recorte
    far = round(front_h * 0.055)  # el borde derecho, más lejos, se acorta
    back = round(front_h * 0.022)  # el borde de atrás del lomo
    margin = 90 * SS
    size = (spine_w + front_w + 2 * margin, front_h + 2 * margin)
    x_spine, x0, y0 = margin, margin + spine_w, margin

    # Tapa: la portada con la bisagra (surco oscuro + filo de luz) y la luz de izquierda a derecha.
    face = _cover_fit(cover, (front_w, front_h))
    groove_x = round(front_w * 0.035)
    light = Image.new("RGBA", face.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(light)
    ld.rectangle((0, 0, groove_x, front_h), fill=(0, 0, 0, 46))
    ld.rectangle((groove_x, 0, groove_x + 3 * SS, front_h), fill=(0, 0, 0, 70))
    ld.rectangle((groove_x + 3 * SS, 0, groove_x + 6 * SS, front_h), fill=(255, 255, 255, 60))
    face = Image.alpha_composite(face, light)
    far_side = Image.new("RGBA", face.size, (0, 0, 0, 0))
    far_side.putalpha(_gradient(face.size, 0, 46))  # lo que se aleja recibe menos luz
    face = Image.alpha_composite(face, far_side)
    # Brillo de laminado: una franja diagonal muy suave.
    gloss = Image.new("L", face.size, 0)
    gd = ImageDraw.Draw(gloss)
    gd.polygon(
        [
            (round(front_w * 0.18), 0),
            (round(front_w * 0.42), 0),
            (round(front_w * 0.02), front_h),
            (-round(front_w * 0.22), front_h),
        ],
        fill=34,
    )
    gloss = gloss.filter(ImageFilter.GaussianBlur(front_w // 14))
    shine = Image.new("RGBA", face.size, (255, 255, 255, 0))
    shine.putalpha(gloss)
    face = Image.alpha_composite(face, shine)

    tl, tr = (x0, y0 + near), (x0 + front_w, y0 + far)
    br, bl = (x0 + front_w, y0 + front_h - far), (x0, y0 + front_h - near)
    body = Image.new("RGBA", size, (0, 0, 0, 0))
    # Canto de la tapa trasera y de las hojas: asoma apenas por la derecha y por abajo.
    edge = ImageDraw.Draw(body)
    lip = round(front_w * 0.008)
    edge.polygon(
        [tr, (tr[0] + lip, tr[1] + lip), (br[0] + lip, br[1] + lip // 2), br],
        fill=(236, 232, 222, 255),
    )
    # Lomo.
    flat = (
        _spine_face(spine, (round(front_w * 0.15), front_h))
        if spine
        else _plain_spine(cover, (round(front_w * 0.15), front_h))
    )
    sq = [(x_spine, y0 + back), tl, bl, (x_spine, y0 + front_h - back)]
    body = Image.alpha_composite(body, _warp(flat, sq, size))
    # El lomo, más de costado a la luz, un poco más oscuro.
    dim = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(dim).polygon(sq, fill=(0, 0, 0, 40))
    body = Image.alpha_composite(body, dim)
    body = Image.alpha_composite(body, _warp(face, [tl, tr, br, bl], size))
    # Filos: luz arriba, sombra fina en el borde lejano.
    rim = Image.new("RGBA", size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    rd.line([tl, tr], fill=(255, 255, 255, 80), width=SS * 2)
    rd.line([(x_spine, y0 + back), tl], fill=(255, 255, 255, 60), width=SS * 2)
    rd.line([tr, br], fill=(0, 0, 0, 60), width=SS * 2)
    body = Image.alpha_composite(body, rim)

    # Sombras: una de contacto, corta y oscura, y otra larga y suave hacia la derecha.
    floor = Image.new("RGBA", size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(floor)
    base_y = y0 + front_h
    fd.polygon(
        [
            (x_spine + 4 * SS, base_y - back - 3 * SS),
            (x0, base_y - near - 3 * SS),
            (x0 + front_w, base_y - far - 3 * SS),
            (x0 + front_w, base_y - far + 4 * SS),
            (x0, base_y - near + 6 * SS),
            (x_spine + 4 * SS, base_y - back + 4 * SS),
        ],
        fill=(0, 0, 0, 170),
    )
    contact = floor.filter(ImageFilter.GaussianBlur(5 * SS))
    cast = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(cast).polygon(
        [
            (x_spine + 30 * SS, base_y - 30 * SS),
            (x0 + front_w, base_y - far - 30 * SS),
            (x0 + front_w + 70 * SS, base_y + 22 * SS),
            (x_spine + 70 * SS, base_y + 34 * SS),
        ],
        fill=(0, 0, 0, 70),
    )
    cast = cast.filter(ImageFilter.GaussianBlur(30 * SS))
    out = Image.alpha_composite(Image.alpha_composite(cast, contact), body)
    return _trim(_down(out))


# ───────────────────────────── tablet y celular ─────────────────────────────


def _screen(cover: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Lo que muestra la pantalla: si la portada calza, la llena; si no (el celular), se ve como en
    un lector: la portada entera al centro, con sombra, sobre su propia imagen difuminada."""
    w, h = size
    if abs(w / h - cover.width / cover.height) < 0.12:
        return _cover_fit(cover, size, top=True)
    tone = cover.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    top, bottom = _shade(tone, 0.55), _shade(tone, 0.3)  # type: ignore[arg-type]
    backdrop = Image.new("RGBA", size, top + (255,))
    backdrop.alpha_composite(
        Image.merge(
            "RGBA",
            (*Image.new("RGB", size, bottom).split(), _gradient(size, 0, 255, vertical=True)),
        )
    )
    cw = round(w * 0.84)
    ch = round(cw * cover.height / cover.width)
    if ch > h * 0.8:
        ch = round(h * 0.8)
        cw = round(ch * cover.width / cover.height)
    page = cover.resize((cw, ch), Image.Resampling.LANCZOS)
    x, y = (w - cw) // 2, round((h - ch) * 0.46)
    holder = Image.new("RGBA", size, (0, 0, 0, 0))
    holder.alpha_composite(page, (x, y))
    shadow = _shadow(holder, blur=max(4, w // 40), opacity=0.55, offset=(0, max(2, w // 70)))
    return Image.alpha_composite(Image.alpha_composite(backdrop, shadow), holder)


def _device(
    cover: Image.Image,
    screen: tuple[int, int],
    bezel: int,
    radius: int,
    *,
    island: Literal["camera", "pill"],
    buttons: list[tuple[str, float, float]],
    turn: float,
) -> Image.Image:
    """Dispositivo moderno: marco de aluminio con canto visible, botones, vidrio con reflejo y un
    leve giro en perspectiva (`turn`: cuánto se acorta el borde derecho, 0–0,1)."""
    sw, sh = screen
    W, H = sw + 2 * bezel, sh + 2 * bezel
    rim = max(3 * SS, bezel // 6)
    pad = 40 * SS
    flat = Image.new("RGBA", (W + 2 * pad, H + 2 * pad), (0, 0, 0, 0))
    fd = ImageDraw.Draw(flat)
    metal = (176, 180, 188, 255)
    # Botones (asoman por los costados del marco).
    bw = max(3 * SS, rim)
    for side, start, length in buttons:
        y1, y2 = pad + round(H * start), pad + round(H * (start + length))
        x = pad - bw if side == "left" else pad + W - 2
        fd.rounded_rectangle((x, y1, x + bw + 2, y2), bw // 2, fill=(140, 144, 152, 255))
    # Marco: aluminio con degradado y, dentro, el vidrio negro.
    frame = Image.new("RGBA", (W, H), metal)
    frame = Image.alpha_composite(
        frame,
        Image.merge(
            "RGBA", (*Image.new("RGB", (W, H), (60, 63, 70)).split(), _gradient((W, H), 0, 120))
        ),
    )
    frame.putalpha(_round_mask((W, H), radius))
    glass = Image.new("RGBA", (W - 2 * rim, H - 2 * rim), (10, 11, 14, 255))
    glass.putalpha(_round_mask(glass.size, max(2, radius - rim)))
    frame.alpha_composite(glass, (rim, rim))
    shot = _screen(cover, (sw, sh))
    mask = _round_mask((sw, sh), max(2, radius - bezel))
    frame.paste(shot, (bezel, bezel), mask)
    fdraw = ImageDraw.Draw(frame)
    if island == "camera":
        r = max(3, (bezel - rim) // 5)
        cy = rim + (bezel - rim) // 2
        fdraw.ellipse((W // 2 - r, cy - r, W // 2 + r, cy + r), fill=(38, 42, 52, 255))
    else:
        pw, ph = round(sw * 0.28), round(sw * 0.075)
        top = bezel + round(sw * 0.03)
        fdraw.rounded_rectangle(
            (W // 2 - pw // 2, top, W // 2 + pw // 2, top + ph), ph // 2, fill=(0, 0, 0, 255)
        )
    # Reflejo del vidrio: una diagonal clara muy suave sobre la pantalla.
    glare = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(glare).polygon([(0, 0), (round(sw * 0.62), 0), (0, round(sh * 0.48))], fill=30)
    glare = ImageChops.multiply(glare.filter(ImageFilter.GaussianBlur(sw // 20)), mask)
    sheen = Image.new("RGBA", (sw, sh), (255, 255, 255, 0))
    sheen.putalpha(glare)
    frame.alpha_composite(sheen, (bezel, bezel))
    flat.alpha_composite(frame, (pad, pad))

    # Giro: el borde derecho se aleja; el canto izquierdo del marco queda a la vista.
    fw, fh = flat.size
    shrink = round(fh * turn)
    squeeze = round(fw * turn * 0.9)
    thick = round(W * 0.018)
    out_size = (fw + thick + 2 * pad, fh + 2 * pad)
    ox, oy = pad + thick, pad
    quad = [
        (ox, oy),
        (ox + fw - squeeze, oy + shrink),
        (ox + fw - squeeze, oy + fh - shrink),
        (ox, oy + fh),
    ]
    turned = _warp(flat, quad, out_size)
    side = Image.new("RGBA", out_size, (0, 0, 0, 0))
    alpha = turned.getchannel("A")
    for i in range(1, thick + 1):
        side.paste((112, 116, 124, 255), (-i, 0), ImageChops.offset(alpha, 0, 0))
    side.putalpha(ImageChops.offset(alpha, -thick, 0))
    side = Image.alpha_composite(
        Image.new("RGBA", out_size, (0, 0, 0, 0)),
        Image.merge(
            "RGBA", (*Image.new("RGB", out_size, (96, 100, 108)).split(), side.getchannel("A"))
        ),
    )
    body = Image.alpha_composite(side, turned)
    shadow = _shadow(body, blur=28 * SS, opacity=0.42, offset=(18 * SS, 30 * SS))
    contact = _shadow(body, blur=6 * SS, opacity=0.35, offset=(4 * SS, 6 * SS))
    return _trim(_down(Image.alpha_composite(Image.alpha_composite(shadow, contact), body)))


def _tablet(cover: Image.Image) -> Image.Image:
    screen = (640 * SS, round(640 * SS * 1.34))
    return _device(
        cover,
        screen,
        bezel=30 * SS,
        radius=46 * SS,
        island="camera",
        buttons=[("right", 0.08, 0.06), ("right", 0.15, 0.06)],
        turn=0.035,
    )


def _phone(cover: Image.Image) -> Image.Image:
    screen = (430 * SS, round(430 * SS * 2.1))
    return _device(
        cover,
        screen,
        bezel=16 * SS,
        radius=78 * SS,
        island="pill",
        buttons=[("left", 0.2, 0.07), ("left", 0.3, 0.07), ("right", 0.24, 0.11)],
        turn=0.04,
    )


# ───────────────────────────── pack ─────────────────────────────


def _scaled(image: Image.Image, factor: float) -> Image.Image:
    return image.resize(
        (round(image.width * factor), round(image.height * factor)), Image.Resampling.LANCZOS
    )


def _bundle(cover: Image.Image, spine: Spine | None = None) -> Image.Image:
    """El «pack digital» con profundidad: la tablet detrás a la derecha, el libro al frente a la
    izquierda y el celular delante de los dos, todos apoyados en el mismo piso."""
    book = _scaled(_book(cover, 700, spine), 1.0)
    tablet = _scaled(_tablet(cover), 0.84)
    phone = _scaled(_phone(cover), 0.5)
    W = round(book.width * 0.62 + tablet.width + phone.width * 0.1)
    floor = max(book.height, tablet.height + round(book.height * 0.04))
    H = floor + 10
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.alpha_composite(
        tablet, (W - tablet.width, floor - tablet.height - round(book.height * 0.05))
    )
    canvas.alpha_composite(book, (0, floor - book.height))
    px = round(book.width * 0.58)
    canvas.alpha_composite(phone, (px, floor - phone.height + round(phone.height * 0.02)))
    return _trim(canvas, PAD // 2)


_BUILDERS: dict[str, Callable[[Image.Image], Image.Image]] = {
    "book": _book,
    "tablet": _tablet,
    "phone": _phone,
    "bundle": _bundle,
}


def render_mockup(kind: str, cover_png: bytes, spine: Spine | None = None) -> bytes:
    """PNG transparente del mockup `kind` con la portada dada. `ValueError` si el tipo no existe.
    `spine` (portada editorial) dibuja el lomo con el título en el libro y en el pack."""
    if kind not in _BUILDERS:
        raise ValueError(f"mockup desconocido: {kind}")
    cover = _open(cover_png)
    if spine and kind == "book":
        return _to_png(_book(cover, spine=spine))
    if spine and kind == "bundle":
        return _to_png(_bundle(cover, spine))
    return _to_png(_BUILDERS[kind](cover))


@lru_cache(maxsize=12)
def cached_mockup(kind: str, cover_png: bytes, spine: Spine | None = None) -> bytes:
    """Lo mismo que `render_mockup`, recordando los últimos: un lote de anuncios pide el mismo
    mockup (mismo tipo y misma portada) decenas de veces."""
    return render_mockup(kind, cover_png, spine)


def mockup_info(png: bytes) -> tuple[int, int, bool]:
    """Ancho, alto y si la imagen es opaca (una portada plana) o trae transparencia (un mockup)."""
    with Image.open(io.BytesIO(png)) as image:
        rgba = image.convert("RGBA")
        return rgba.width, rgba.height, rgba.getchannel("A").getextrema()[0] == 255

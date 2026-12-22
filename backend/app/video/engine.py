"""Motor de motion graphics: 5 escenas animadas cuadro a cuadro con Pillow.

Cada escena es una lista de elementos (sprites ya dibujados) con su posición, el momento en que
entra y cómo entra (sube con fade, aparece con rebote, se revela de izquierda a derecha). Los
sprites se dibujan UNA vez fuera del bucle; cada cuadro solo los compone. La misma lista da la
línea de tiempo de efectos de sonido (pop, golpe, ding, whoosh) para que el audio quede en sync.

Reglas de la skill: el gancho está completo antes de los 2 s, entradas escalonadas de 0,3–0,4 s,
fade-out de 0,22 s al final de cada escena, botón que late, fondo vivo con formas que flotan,
todo dentro de la zona segura de Meta (la misma de los anuncios: `ad_templates/specs.json`).
"""

import math
import random
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.generators.cover_image import contrast, hex_rgb, luminance
from app.video.schemas import VideoRatio, VideoScript
from app.video.style import VideoFonts, VideoPalette

FPS = 30
FADE_OUT = 0.22
# Duraciones alineadas a pulsos de 0,5 s (120 bpm): la música y los cortes coinciden.
SCENES: tuple[tuple[str, float], ...] = (
    ("hook", 3.0),
    ("problem", 4.0),
    ("solution", 3.5),
    ("benefits", 3.5),
    ("cta", 3.5),
)
DURATION = sum(d for _, d in SCENES)
SIZES: dict[str, tuple[int, int]] = {"9x16": (1080, 1920), "4x5": (1080, 1350)}
# Zona segura (fracción del alto arriba/abajo): la de Meta para Reels y un margen prudente en Feed.
SAFE: dict[str, tuple[float, float]] = {"9x16": (0.14, 0.35), "4x5": (0.06, 0.06)}
SIDE = 90
VISIBLE_ALPHA = 48  # por debajo de esta opacidad (sombra tenue) no tapa nada
ARROW_ROOM = 120  # margen derecho del botón del CTA, donde se mueve la flecha
WIPE = 0.26  # barrido de color entre escenas (cubre al final de una y destapa al inicio de otra)
WIPE_SLANT = 0.14  # inclinación del borde del barrido (fracción del ancho)
PHOTO_ZOOM = 0.1  # acercamiento lento de la foto de fondo durante su escena (Ken Burns)
PHOTO_VEIL = 0.74  # opacidad mínima del velo sobre la foto (sube según la foto: `veil_alpha`)
PHOTO_TEXT_CONTRAST = 7.0  # sobre una foto (textura) se exige AAA, como en los anuncios
# Todas las escenas llevan la foto del tema de fondo (nunca un color plano), bajo el velo.
PHOTO_SCENES = tuple(name for name, _ in SCENES)

WORD_STEP = 0.09  # pausa entre palabras del gancho (entran una por una)
HOOK_DONE = 1.9  # el gancho se lee completo antes de esto (detener el scroll en < 2 s)
FAN_SPREAD = 0.62  # cuánto se abren las páginas reales a cada lado del libro (anchos de hoja)


@dataclass(frozen=True)
class Look:
    """Variante visual de un video, elegida por su id: dos videos del mismo lote no salen
    calcados. Solo cambia la decoración y el ritmo visual, nunca colores ni contraste."""

    deco: Literal["shapes", "soft", "lines"] = "shapes"
    highlight: Literal["block", "underline"] = "block"
    wipe: Literal["up", "side"] = "up"


LOOKS: tuple[Look, ...] = tuple(
    Look(deco, highlight, wipe)  # type: ignore[arg-type]
    for deco in ("shapes", "soft", "lines")
    for highlight in ("block", "underline")
    for wipe in ("up", "side")
)


def choose_look(seed: str) -> Look:
    """Siempre la misma variante para el mismo video (volver a componer no lo cambia)."""
    return LOOKS[zlib.crc32(seed.encode()) % len(LOOKS)]


Anim = Literal["up", "pop", "fade", "reveal", "fan"]
Sound = Literal["pop", "thud", "ding", "whoosh"]


# ───────────────────────────── utilidades de animación ─────────────────────────────


def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return max(a, min(b, x))


def prog(t: float, start: float, dur: float) -> float:
    return clamp((t - start) / dur)


def ease_out(p: float) -> float:
    return 1 - (1 - p) ** 3


def ease_back(p: float, s: float = 1.7) -> float:
    p -= 1
    return 1 + (s + 1) * p**3 + s * p**2


def rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    return (*hex_rgb(hex_color), alpha)


def put(frame: Image.Image, sprite: Image.Image, cx: float, cy: float, scale=1.0, alpha=1.0):
    """Compone `sprite` centrado en (cx, cy) con escala y opacidad."""
    if alpha <= 0.01 or scale <= 0.01:
        return
    s = sprite
    if abs(scale - 1) > 0.005:
        size = (max(1, int(sprite.width * scale)), max(1, int(sprite.height * scale)))
        s = sprite.resize(size, Image.Resampling.BICUBIC)
    if alpha < 0.999:
        s = s.copy()
        s.putalpha(s.getchannel("A").point(lambda v: int(v * alpha)))
    x, y = int(cx - s.width / 2), int(cy - s.height / 2)
    frame.alpha_composite(s, (max(0, x), max(0, y)), (max(0, -x), max(0, -y)))


# ───────────────────────────── sprites ─────────────────────────────


def visible_box(im: Image.Image, threshold: int = VISIBLE_ALPHA) -> tuple[int, int, int, int]:
    """Recuadro de lo que se ve de un sprite: sin el margen transparente ni la cola casi
    invisible de la sombra difuminada."""
    mask = im.getchannel("A").point(lambda v: 255 if v > threshold else 0)
    return mask.getbbox() or (0, 0, im.width, im.height)


def wrap(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if font.getlength(trial) <= max_w or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def fit_font(make, text: str, size: int, max_w: int, max_lines: int, minimum: int = 26):
    """La fuente más grande (desde `size`) en la que el texto entra en `max_lines` líneas y
    ninguna palabra sola se pasa del ancho."""
    while True:
        font = make(size)
        lines = wrap(text, font, max_w)
        widest = max((font.getlength(w) for w in text.split()), default=0)
        if (len(lines) <= max_lines and widest <= max_w) or size <= minimum:
            return font, lines
        size = max(minimum, int(size * 0.92))


def text_sprite(
    lines: list[str], font: ImageFont.FreeTypeFont, color: str, align: str = "center"
) -> Image.Image:
    """Texto en un lienzo transparente ajustado, línea por línea."""
    ascent, descent = font.getmetrics()
    line_h = int((ascent + descent) * 1.08)
    widths = [int(font.getlength(line)) for line in lines] or [1]
    w, h = max(widths) + 8, line_h * max(1, len(lines)) + 8
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, line in enumerate(lines):
        x = 4 if align == "left" else (w - widths[i]) // 2
        d.text((x, 4 + i * line_h), line, font=font, fill=rgba(color))
    return im


def hi(size: tuple[int, int], draw_fn) -> Image.Image:
    """Dibuja al doble de tamaño y reduce: bordes limpios en formas."""
    w, h = size
    im = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(im), 2)
    return im.resize((w, h), Image.Resampling.LANCZOS)


def icon(kind: Literal["cross", "check"], color: str, size: int = 76) -> Image.Image:
    """Círculo con ✕ o ✓ dibujados como formas (sin depender de glifos de la fuente)."""

    def draw(d: ImageDraw.ImageDraw, k: int) -> None:
        s = size * k
        d.ellipse((0, 0, s - 1, s - 1), fill=rgba(color))
        width = max(3, round(s * 0.11))
        white = (255, 255, 255, 255)
        if kind == "cross":
            a, b = s * 0.32, s * 0.68
            d.line([(a, a), (b, b)], fill=white, width=width)
            d.line([(a, b), (b, a)], fill=white, width=width)
        else:
            d.line([(s * 0.27, s * 0.52), (s * 0.44, s * 0.68), (s * 0.74, s * 0.34)],
                   fill=white, width=width, joint="curve")  # fmt: skip

    return hi((size, size), draw)


def with_shadow(
    sprite: Image.Image, blur: int = 18, opacity: int = 70, dy: int = 12
) -> Image.Image:
    """El sprite con sombra suave, con margen suficiente para que la sombra no se corte."""
    margin = blur * 3
    w, h = sprite.width + 2 * margin, sprite.height + 2 * margin
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    alpha = Image.new("L", (w, h), 0)
    alpha.paste(sprite.getchannel("A"), (margin, margin + dy))
    alpha = alpha.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: v * opacity // 255)
    shadow.putalpha(alpha)
    shadow.alpha_composite(sprite, (margin, margin))
    return shadow


def card(
    width: int, rows: list[tuple[Image.Image, int]], pal: VideoPalette, icon_im=None
) -> Image.Image:
    """Tarjeta blanca redondeada: ícono a la izquierda y filas de texto apiladas."""
    pad_x, pad_y, gap = 34, 24, 4
    text_x = pad_x + (icon_im.width + 26 if icon_im else 0)
    text_h = sum(im.height for im, _ in rows) + gap * (len(rows) - 1)
    h = max(text_h, icon_im.height if icon_im else 0) + 2 * pad_y

    def draw(d: ImageDraw.ImageDraw, k: int) -> None:
        d.rounded_rectangle((0, 0, width * k - 1, h * k - 1), 30 * k, fill=rgba(pal.card))

    im = hi((width, h), draw)
    if icon_im:
        im.alpha_composite(icon_im, (pad_x, (h - icon_im.height) // 2))
    y = (h - text_h) // 2
    for row, _ in rows:
        im.alpha_composite(row, (text_x - 4, y))
        y += row.height + gap
    return with_shadow(im)


def pill(
    text_im: Image.Image, color: str, pad_x: int = 30, pad_y: int = 14, pad_right: int | None = None
) -> Image.Image:
    """Píldora de color con el texto; `pad_right` deja sitio a la flecha del botón."""
    right = pad_x if pad_right is None else pad_right
    w, h = text_im.width + pad_x + right, text_im.height + 2 * pad_y

    def draw(d: ImageDraw.ImageDraw, k: int) -> None:
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), h * k // 2, fill=rgba(color))

    im = hi((w, h), draw)
    im.alpha_composite(text_im, (pad_x, pad_y))
    return im


def block(w: int, h: int, color: str) -> Image.Image:
    def draw(d: ImageDraw.ImageDraw, k: int) -> None:
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), 14 * k, fill=rgba(color))

    return hi((w, h), draw)


def arrow(color: str, size: int = 40) -> Image.Image:
    def draw(d: ImageDraw.ImageDraw, k: int) -> None:
        s = size * k
        d.polygon([(s * 0.1, s * 0.42), (s * 0.55, s * 0.42), (s * 0.55, s * 0.18),
                   (s * 0.95, s * 0.5), (s * 0.55, s * 0.82), (s * 0.55, s * 0.58),
                   (s * 0.1, s * 0.58)], fill=rgba(color))  # fmt: skip

    return hi((size, size), draw)


# ───────────────────────────── escenas ─────────────────────────────


@dataclass
class Element:
    sprite: Image.Image
    cx: float
    cy: float
    start: float
    anim: Anim = "up"
    sound: Sound | None = "pop"
    pulse: bool = False  # el botón del CTA late después de entrar
    extra: Image.Image | None = None  # la flecha que se mueve dentro del botón
    float_: bool = (
        False  # el producto «respira» después de entrar (nunca crece: no sale de la zona)
    )
    from_x: float | None = None  # "fan": la hoja sale de detrás del libro (x de partida)


@dataclass
class Scene:
    name: str
    dur: float
    elements: list[Element] = field(default_factory=list)
    backdrop: Image.Image | None = None  # foto de fondo (ya velada) con acercamiento lento


@dataclass
class Layout:
    W: int
    H: int
    top: int
    bottom: int

    @property
    def content_w(self) -> int:
        return self.W - 2 * SIDE

    @property
    def room(self) -> int:
        """Alto útil de la zona segura."""
        return self.bottom - self.top

    def stack(self, items: list[tuple[Image.Image, bool]], gaps: list[int]) -> list[float]:
        """Centros verticales de una pila de sprites centrada en la zona segura.

        `(sprite, trim)`: con `trim` (tarjetas y mockups, que traen margen para la sombra) se
        apila por lo VISIBLE del sprite, así los espacios son reales y nada visible cae fuera; el
        texto se apila con su caja completa (el interlineado es parte del diseño). Si no cabe, se
        aprietan los espacios (los sprites ya se dibujaron para caber)."""
        boxes = []
        for im, trim in items:
            _, top, _, bottom = visible_box(im) if trim else (0, 0, im.width, im.height)
            boxes.append((top, bottom, im.height))
        visible = [bottom - top for top, bottom, _ in boxes]
        gaps = [max(0, g) for g in gaps]
        total = sum(visible) + sum(gaps)
        if total > self.room and sum(gaps):
            shrink = max(0.0, 1 - (total - self.room) / sum(gaps))
            gaps = [round(g * shrink) for g in gaps]
            total = sum(visible) + sum(gaps)
        y = self.top + max(0, (self.room - total) / 2)
        centers = []
        for i, (top, bottom, height) in enumerate(boxes):
            centers.append(y - top + height / 2)  # el borde visible de arriba cae en `y`
            y += bottom - top + (gaps[i] if i < len(gaps) else 0)
        return centers


def build_scenes(
    script: VideoScript,
    *,
    product_name: str,
    pal: VideoPalette,
    fonts: VideoFonts,
    ratio: VideoRatio = "9x16",
    mockup_book: Image.Image | None = None,
    mockup_bundle: Image.Image | None = None,
    photo: Image.Image | None = None,
    sheets: list[Image.Image] | None = None,
    look: Look | None = None,
    reserve_top: int = 0,
) -> tuple[Layout, list[Scene]]:
    """`reserve_top`: alto (px) que se deja libre arriba de la zona segura para la marca del
    usuario; el contenido de todas las escenas empieza debajo y nunca la tapa."""
    look = look or Look()
    W, H = SIZES[ratio]
    top_f, bottom_f = SAFE[ratio]
    lay = Layout(W, H, round(H * top_f) + reserve_top, round(H * (1 - bottom_f)))
    cw = lay.content_w
    tall = ratio == "9x16"
    k = 1.0 if tall else 0.92  # el 4:5 tiene un poco menos de alto útil por escena
    cx = W / 2
    scenes: list[Scene] = []

    def title(text: str, size: int, color: str, lines: int = 2) -> Image.Image:
        font, wrapped = fit_font(fonts.heading_at, text, round(size * k), cw, lines)
        return text_sprite(wrapped, font, color)

    # 1. Gancho: etiqueta + 2-3 líneas; la destacada sobre un bloque de acento que crece.
    hook = Scene("hook", SCENES[0][1])
    tag_font, tag_lines = fit_font(
        fonts.bold_at, script.hook_tag.upper(), round(38 * k), cw - 60, 1
    )
    tag = pill(text_sprite(tag_lines, tag_font, pal.on_accent), pal.accent)
    lines = [ln for ln in script.hook_lines if ln.strip()][:3]
    highlight = script.hook_highlight if 0 <= script.hook_highlight < len(lines) else -1
    boxed = look.highlight == "block"
    line_sprites, line_fonts = [], []
    for i, line in enumerate(lines):
        size = 128 if i == highlight else 92
        # Con subrayado la frase clave va en el color del texto (el acento queda debajo).
        color = pal.on_accent if i == highlight and boxed else pal.text
        font, wrapped = fit_font(fonts.heading_at, line, round(size * k), cw - 60, 1)
        line_sprites.append(text_sprite(wrapped, font, color))
        line_fonts.append((font, wrapped, color))
    padded = [_padded(s, 26, 14) if i == highlight else s for i, s in enumerate(line_sprites)]
    ys = lay.stack([(tag, False), *[(s, False) for s in padded]], [44, *[18] * (len(padded) - 1)])
    hook.elements.append(Element(tag, cx, ys[0], 0.1, "pop"))
    for i, sprite in enumerate(line_sprites):
        start = 0.35 + 0.35 * i
        y = ys[i + 1]
        if i == highlight:
            if boxed:
                back = block(padded[i].width, padded[i].height, pal.accent)
                hook.elements.append(Element(back, cx, y, start, "reveal", None))
            else:
                bar = block(sprite.width, 16, pal.accent)
                below = y + sprite.height / 2 + 4
                hook.elements.append(Element(bar, cx, below, start + 0.3, "reveal", None))
            hook.elements.append(Element(sprite, cx, y, start + 0.12, "pop"))
            continue
        font, wrapped, color = line_fonts[i]
        words = wrapped[0].split() if len(wrapped) == 1 else []
        if len(words) < 2:
            hook.elements.append(Element(sprite, cx, y, start, "up"))
            continue
        # Palabra por palabra, en su lugar exacto dentro de la línea (misma fuente y espacio).
        step = min(WORD_STEP, max(0.03, (HOOK_DONE - 0.42 - start) / (len(words) - 1)))
        left = cx - font.getlength(wrapped[0]) / 2
        for j, word in enumerate(words):
            before = font.getlength(" ".join(words[:j]) + " ") if j else 0.0
            wx = left + before + font.getlength(word) / 2
            hook.elements.append(
                Element(
                    text_sprite([word], font, color), wx, y, start + step * j, "up",
                    "pop" if j == 0 else None,
                )
            )  # fmt: skip
    scenes.append(hook)

    # 2. Problema: título + 3 tarjetas con ✕.
    problem = Scene("problem", SCENES[1][1])
    head = title(script.problem_title, 82, pal.text)
    cross = icon("cross", pal.bad)
    cards = []
    for item in script.problems[:3]:
        font, wrapped = fit_font(fonts.bold_at, item, round(50 * k), cw - 190, 2)
        cards.append(card(cw, [(text_sprite(wrapped, font, pal.ink, "left"), 0)], pal, cross))
    ys = lay.stack([(head, False), *[(c, True) for c in cards]], [34, *[22] * (len(cards) - 1)])
    problem.elements.append(Element(head, cx, ys[0], 0.15, "up"))
    for i, c in enumerate(cards):
        problem.elements.append(Element(c, cx, ys[i + 1], 0.8 + 0.4 * i, "pop", "thud"))
    scenes.append(problem)

    # 3. Solución: frase + palabra clave grande + mockup de la portada + qué logra.
    solution = Scene("solution", SCENES[2][1])
    open_line = title(script.solution_title, 80, pal.text, 1)
    big = title(script.solution_big, 118, pal.accent, 1)
    if big.height < 84 * k * 1.1:  # en una línea quedaría chica: mejor dos
        big = title(script.solution_big, 118, pal.accent, 2)
    caption_font, caption_lines = fit_font(
        fonts.regular_at, script.solution_caption, round(44 * k), cw - 40, 3
    )
    caption = text_sprite(caption_lines, caption_font, pal.sub)
    stack: list[tuple[Image.Image, bool]] = [(open_line, False), (big, False)]
    visual = None
    if mockup_book is not None:
        # El mockup ocupa lo que dejan los textos (nunca empuja nada fuera de la zona segura).
        room = lay.room - open_line.height - big.height - caption.height - 58
        visual = fit_height(mockup_book, min(round((680 if tall else 440) * k), room))
        stack.append((visual, True))
    stack.append((caption, False))
    ys = lay.stack(stack, [10, *([24] if visual else []), 24])
    solution.elements.append(Element(open_line, cx, ys[0], 0.15, "up"))
    solution.elements.append(Element(big, cx, ys[1], 0.6, "pop"))
    if visual is not None:
        for el in fanned_pages(sheets or [], visual, cx, ys[2], cw, start=1.15):
            solution.elements.append(el)
        solution.elements.append(Element(visual, cx, ys[2], 0.9, "pop", float_=True))
    solution.elements.append(Element(caption, cx, ys[-1], 1.4, "fade", None))
    scenes.append(solution)

    # 4. Qué recibes: título + 3 tarjetas con ✓ (título y para qué sirve).
    benefits = Scene("benefits", SCENES[3][1])
    head = title(script.benefits_title, 82, pal.text)
    check = icon("check", pal.good)
    cards = []
    for b in script.benefits[:3]:
        tfont, tlines = fit_font(fonts.bold_at, b.title, round(50 * k), cw - 190, 1)
        dfont, dlines = fit_font(fonts.regular_at, b.detail, round(38 * k), cw - 190, 2)
        rows = [(text_sprite(tlines, tfont, pal.ink, "left"), 0),
                (text_sprite(dlines, dfont, pal.ink_soft, "left"), 0)]  # fmt: skip
        cards.append(card(cw, rows, pal, check))
    ys = lay.stack([(head, False), *[(c, True) for c in cards]], [34, *[20] * (len(cards) - 1)])
    benefits.elements.append(Element(head, cx, ys[0], 0.15, "up"))
    for i, c in enumerate(cards):
        benefits.elements.append(Element(c, cx, ys[i + 1], 0.6 + 0.4 * i, "pop", "ding"))
    scenes.append(benefits)

    # 5. CTA: pack del producto + nombre + botón que late con flecha + línea de confianza.
    cta = Scene("cta", SCENES[4][1])
    name = title(product_name, 68, pal.text, 2)
    bfont, blines = fit_font(fonts.bold_at, script.cta_button.upper(), round(52 * k), cw - 200, 1)
    btn_text = text_sprite(blines, bfont, pal.on_accent)
    button = pill(btn_text, pal.accent, pad_x=64, pad_y=30, pad_right=ARROW_ROOM)
    sub_font, sub_lines = fit_font(fonts.regular_at, script.cta_sub, round(40 * k), cw, 2)
    sub = text_sprite(sub_lines, sub_font, pal.sub)
    stack: list[tuple[Image.Image, bool]] = []
    pack = None
    if mockup_bundle is not None:
        room = lay.room - name.height - button.height - sub.height - 90
        pack = fit_height(mockup_bundle, min(round((520 if tall else 360) * k), room))
        stack.append((pack, True))
    stack += [(name, False), (button, False), (sub, False)]
    gaps = [*([24] if pack else []), 40, 26]
    ys = lay.stack(stack, gaps)
    i = 0
    if pack is not None:
        cta.elements.append(Element(pack, cx, ys[0], 0.1, "pop", float_=True))
        i = 1
    cta.elements.append(Element(name, cx, ys[i], 0.35, "up"))
    cta.elements.append(
        Element(button, cx, ys[i + 1], 1.0, "pop", "ding", pulse=True, extra=arrow(pal.on_accent))
    )
    cta.elements.append(Element(sub, cx, ys[i + 2], 1.4, "fade", None))
    scenes.append(cta)
    if photo is not None:
        backdrop = veiled_photo(photo, lay, pal)
        for scene in scenes:
            if scene.name in PHOTO_SCENES:
                scene.backdrop = backdrop
    return lay, scenes


def fanned_pages(
    sheets: list[Image.Image], book: Image.Image, cx: float, cy: float, width: int, start: float
) -> list[Element]:
    """Las páginas reales del producto salen de detrás del libro y se abren en abanico, una por
    una: el video muestra lo que hay dentro, no solo la tapa. Van antes del libro en la lista
    (se dibujan detrás). Escaladas al alto del libro y sin pasarse del ancho útil."""
    sheets = sheets[:2]  # dos, una a cada lado: la tercera quedaría tapada por el libro
    if not sheets:
        return []
    _, top, _, bottom = visible_box(book)
    height = round((bottom - top) * 0.92)
    out = []
    for i, sheet in enumerate(sheets):
        page = fit_height(sheet, height)
        side = -1 if i == 0 else 1
        page = page.rotate(-side * 8, resample=Image.Resampling.BICUBIC, expand=True)
        x0, _, x1, _ = visible_box(page)
        seen = x1 - x0
        dx = FAN_SPREAD * seen
        # Que el borde de afuera de la hoja no pase del ancho útil.
        dx = min(dx, width / 2 - seen / 2)
        out.append(Element(page, cx + side * dx, cy, start + 0.18 * i, "fan", "pop", from_x=cx))
    return out


def veil_alpha(photo: Image.Image, pal: VideoPalette) -> float:
    """Opacidad mínima del velo para que el texto (claro u oscuro) tenga contraste AAA con el
    97 % de los píxeles de la foto: una mancha clara (papel, ventana) no lo vuelve ilegible."""
    small = photo.convert("RGB").resize((96, 96), Image.Resampling.BOX)
    pixels = list(small.get_flattened_data())
    veil = hex_rgb(pal.bg)
    text_l = luminance(hex_rgb(pal.text))

    def worst(alpha: float) -> float:
        def blend(px: tuple[int, ...]) -> tuple[int, ...]:
            return tuple(round((1 - alpha) * c + alpha * v) for c, v in zip(px, veil, strict=True))

        lums = sorted(luminance(blend(px)) for px in pixels)
        probe = lums[int(len(lums) * 0.97)] if text_l > 0.5 else lums[int(len(lums) * 0.03)]
        return contrast(text_l, probe)

    alpha = PHOTO_VEIL
    while alpha < 0.95 and worst(alpha) < PHOTO_TEXT_CONTRAST:
        alpha = round(alpha + 0.03, 2)
    return min(alpha, 0.95)


def veiled_photo(photo: Image.Image, lay: Layout, pal: VideoPalette) -> Image.Image:
    """La foto recortada al formato (cubre todo) con un velo del color de fondo: el texto se
    diseñó sobre ese color, así que conserva su contraste y la foto se ve viva debajo."""
    src = photo.convert("RGB")
    ratio = max(lay.W / src.width, lay.H / src.height)
    size = (max(lay.W, round(src.width * ratio)), max(lay.H, round(src.height * ratio)))
    src = src.resize(size, Image.Resampling.LANCZOS)
    left, top = (src.width - lay.W) // 2, (src.height - lay.H) // 2
    src = src.crop((left, top, left + lay.W, top + lay.H))
    alpha = veil_alpha(src, pal)
    veil = Image.new("RGBA", (lay.W, lay.H), rgba(pal.bg, round(255 * alpha)))
    return Image.alpha_composite(src.convert("RGBA"), veil)


def fit_height(image: Image.Image, height: int) -> Image.Image:
    """La imagen escalada a `height` px de alto (mínimo 80, para que siga reconociéndose)."""
    height = max(80, height)
    width = max(1, round(image.width * height / image.height))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def _padded(sprite: Image.Image, px: int, py: int) -> Image.Image:
    out = Image.new("RGBA", (sprite.width + 2 * px, sprite.height + 2 * py), (0, 0, 0, 0))
    out.alpha_composite(sprite, (px, py))
    return out


# ───────────────────────────── fondo vivo ─────────────────────────────


DECO_KINDS = {
    "shapes": ("ring", "dot", "plus"),
    "soft": ("blob", "ring", "blob"),
    "lines": ("bar", "dot", "bar"),
}


def background(lay: Layout, pal: VideoPalette, seed: str) -> tuple[Image.Image, list]:
    """Fondo de color y formas decorativas que flotan suave; el juego de formas depende de la
    variante del video (`choose_look`)."""
    base = Image.new("RGBA", (lay.W, lay.H), rgba(pal.bg))
    rnd = random.Random(seed)  # noqa: S311 — decoración, no seguridad
    kinds = DECO_KINDS[choose_look(seed).deco]
    shapes = []
    for i in range(9):
        size = rnd.randint(70, 150) if i < 6 else rnd.randint(150, 240)
        kind = kinds[i % 3]

        def draw(d: ImageDraw.ImageDraw, k: int, kind=kind, size=size) -> None:
            s = size * k
            color = rgba(pal.deco)
            if kind == "blob":
                d.ellipse((0, 0, s - 1, s - 1), fill=rgba(pal.deco, 150))
            elif kind == "bar":
                w = max(10, s // 5)
                d.rounded_rectangle((0, s / 2 - w / 2, s, s / 2 + w / 2), w // 2, fill=color)
            elif kind == "ring":
                d.ellipse((0, 0, s - 1, s - 1), outline=color, width=max(4, s // 9))
            elif kind == "dot":
                d.ellipse((s * 0.2, s * 0.2, s * 0.8, s * 0.8), fill=color)
            else:
                w = max(6, s // 6)
                d.rounded_rectangle((s / 2 - w / 2, 0, s / 2 + w / 2, s), w // 2, fill=color)
                d.rounded_rectangle((0, s / 2 - w / 2, s, s / 2 + w / 2), w // 2, fill=color)

        sprite = hi((size, size), draw)
        if kind == "bar":
            sprite = sprite.rotate(35, resample=Image.Resampling.BICUBIC)
        x = rnd.choice([rnd.uniform(0.03, 0.2), rnd.uniform(0.8, 0.97)]) * lay.W
        y = rnd.uniform(0.06, 0.94) * lay.H
        if i >= 6:  # formas grandes en la franja de abajo (sin texto): que no quede vacía
            x = rnd.uniform(0.1, 0.9) * lay.W
            y = rnd.uniform(lay.bottom + 0.15 * (lay.H - lay.bottom), lay.H * 0.97)
        shapes.append((sprite, x, y, rnd.uniform(0, math.tau), rnd.uniform(0.6, 1.1)))
    return base, shapes


# ───────────────────────────── cuadros y sonido ─────────────────────────────


def zoomed(backdrop: Image.Image, z: float) -> Image.Image:
    """Recorte central de la foto a escala `z` (≥ 1) devuelto al tamaño del cuadro."""
    w, h = backdrop.size
    cw, ch = w / z, h / z
    box = ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2)
    return backdrop.resize((w, h), Image.Resampling.BILINEAR, box=box)


def wipe(
    frame: Image.Image, lay: Layout, color: str, cover: float, rising: bool, side: bool = False
) -> None:
    """Panel de color inclinado. `rising`: entra y cubre (`cover` 0→1); si no, se va
    destapando la escena nueva (`cover` 1→0). Sube desde abajo o, con `side`, cruza de
    izquierda a derecha."""
    if cover <= 0:
        return
    if side:
        slant = WIPE_SLANT * lay.H * 0.5
        span = lay.W + slant
        d = ImageDraw.Draw(frame)
        if rising:  # borde derecho que avanza
            edge = span * cover - slant
            d.polygon([(0, 0), (edge + slant, 0), (edge, lay.H), (0, lay.H)], fill=rgba(color))
        else:  # borde izquierdo que avanza (el panel se va por la derecha)
            edge = lay.W - span * cover + slant
            pts = [(edge, 0), (lay.W, 0), (lay.W, lay.H), (edge - slant, lay.H)]
            d.polygon(pts, fill=rgba(color))
        return
    slant = WIPE_SLANT * lay.W
    span = lay.H + slant
    d = ImageDraw.Draw(frame)
    if rising:  # borde de arriba que sube
        edge = lay.H - span * cover
        d.polygon([(0, edge + slant), (lay.W, edge), (lay.W, lay.H), (0, lay.H)], fill=rgba(color))
    else:  # borde de abajo que sube (el panel se va por arriba)
        edge = span * cover - slant
        d.polygon([(0, 0), (lay.W, 0), (lay.W, edge), (0, edge + slant)], fill=rgba(color))


def frame_at(
    lay: Layout,
    scene: Scene,
    t: float,
    base: Image.Image,
    shapes: list,
    global_t: float,
    *,
    wipe_color: str | None = None,
    wipe_in: bool = False,
    wipe_out: bool = False,
    wipe_side: bool = False,
) -> Image.Image:
    """Un cuadro. `wipe_in`: esta escena empieza destapándose tras el barrido de color;
    `wipe_out`: termina cubierta por el barrido (va otra escena después)."""
    if scene.backdrop is not None:
        frame = zoomed(scene.backdrop, 1 + PHOTO_ZOOM * clamp(t / scene.dur))
    else:
        frame = base.copy()
    for sprite, x, y, phase, speed in shapes:
        put(frame, sprite, x, y + 18 * math.sin(global_t * speed + phase))
    # Con barrido de color no hace falta fundir: el panel tapa la salida.
    fade = 1.0 if wipe_out else clamp((scene.dur - t) / FADE_OUT)
    for el in scene.elements:
        p = prog(t, el.start, 0.42)
        if p <= 0:
            continue
        if el.float_ and p >= 1:
            # Respira: se achica apenas y vuelve (nunca crece, así no sale de la zona segura).
            breath = 1 - 0.035 * (0.5 - 0.5 * math.cos(2.2 * (t - el.start - 0.42)))
            put(frame, el.sprite, el.cx, el.cy, breath, fade)
        elif el.anim == "up":
            e = ease_out(p)
            put(frame, el.sprite, el.cx, el.cy + 60 * (1 - e), 1.0, e * fade)
        elif el.anim == "pop":
            scale = 0.55 + 0.45 * ease_back(p)
            if el.pulse and p >= 1:
                scale = 1 + 0.045 * math.sin(6 * (t - el.start))
            put(frame, el.sprite, el.cx, el.cy, scale, clamp(p * 2) * fade)
            if el.extra is not None and p >= 1:
                dx = 10 * math.sin(7 * t)
                ax = el.cx + el.sprite.width * scale / 2 - ARROW_ROOM / 2 + dx
                put(frame, el.extra, ax, el.cy, scale, fade)
        elif el.anim == "fan":
            # La hoja sale de detrás del libro hacia su lugar y luego se mece apenas.
            e = ease_out(p)
            start_x = el.cx if el.from_x is None else el.from_x
            x = start_x + (el.cx - start_x) * e
            sway = 6 * math.sin(1.8 * (t - el.start)) if p >= 1 else 0.0
            put(frame, el.sprite, x, el.cy + sway, 0.9 + 0.1 * e, clamp(p * 3) * fade)
        elif el.anim == "fade":
            put(frame, el.sprite, el.cx, el.cy, 1.0, ease_out(p) * fade)
        elif el.anim == "reveal":
            e = ease_out(prog(t, el.start, 0.35))
            width = max(1, int(el.sprite.width * e))
            part = el.sprite.crop((0, 0, width, el.sprite.height))
            left = el.cx - el.sprite.width / 2
            put(frame, part, left + width / 2, el.cy, 1.0, fade)
    if wipe_color is not None:
        if wipe_out and t > scene.dur - WIPE:
            cover = ease_out(prog(t, scene.dur - WIPE, WIPE))
            wipe(frame, lay, wipe_color, cover, True, wipe_side)
        if wipe_in and t < WIPE:
            wipe(frame, lay, wipe_color, 1 - ease_out(prog(t, 0, WIPE)), False, wipe_side)
    return frame


def timeline(scenes: list[Scene]) -> list[tuple[float, Sound]]:
    """Efectos de sonido en el segundo exacto en que entra cada elemento; whoosh 0,1 s antes de
    cada cambio de escena."""
    events: list[tuple[float, Sound]] = []
    offset = 0.0
    for i, scene in enumerate(scenes):
        if i > 0:
            events.append((max(0.0, offset - 0.1), "whoosh"))
        for el in scene.elements:
            if el.sound:
                events.append((offset + el.start, el.sound))
        offset += scene.dur
    return sorted(events)


def render_frames(
    lay: Layout, scenes: list[Scene], pal: VideoPalette, seed: str
) -> Iterator[Image.Image]:
    """Todos los cuadros del video, en orden (RGBA)."""
    base, shapes = background(lay, pal, seed)
    side = choose_look(seed).wipe == "side"
    offset = 0.0
    last = len(scenes) - 1
    for i, scene in enumerate(scenes):
        for f in range(round(scene.dur * FPS)):
            t = f / FPS
            yield frame_at(
                lay, scene, t, base, shapes, offset + t,
                wipe_color=pal.accent, wipe_in=i > 0, wipe_out=i < last, wipe_side=side,
            )  # fmt: skip
        offset += scene.dur

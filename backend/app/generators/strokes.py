"""Letras de TRAZO ÚNICO para las hojas de repaso (letra bastão / de imprenta escolar).

Una letra para repasar se dibuja con su línea central, no con el contorno: el niño sigue un solo
trazo. Las formas salen de las fuentes Hershey («futural», paquete `hershey-fonts`, MIT): «a» y «g»
de un piso, como se enseña en alfabetización. Encima se normaliza el orden y la dirección como se
enseña en la escuela (rectas de arriba hacia abajo y de izquierda a derecha; en a/d/g/q primero la
panza y después el palito) y se componen los acentos (Ã, Ç, É, Ñ…), que Hershey no trae.

Coordenadas Hershey: y hacia abajo, mayúsculas en y=-12, x en y=-5, base en y=9, descendente en 16.
"""

import unicodedata
from functools import lru_cache

from HersheyFonts import HersheyFonts

Point = tuple[float, float]
Stroke = list[Point]

CAP, X_LINE, BASE, DESC = -12.0, -5.0, 9.0, 16.0
TRACKING = 2.0  # aire extra entre letras: los niños escriben separado
BOWL_FIRST = set("adgq")  # panza primero, después el palito

# Acentos combinantes → trazos, relativos al centro de la letra y a la altura donde van.
ACCENTS: dict[str, list[Stroke]] = {
    "́": [[(-1.5, 1.5), (1.5, -1.5)]],  # agudo
    "̀": [[(-1.5, -1.5), (1.5, 1.5)]],  # grave
    "̂": [[(-3.0, 1.5), (0.0, -1.5), (3.0, 1.5)]],  # circunflejo
    "̃": [[(-3.5, 0.8), (-2.0, -0.8), (0.0, 0.2), (2.0, 0.8), (3.5, -0.8)]],  # tilde
    "̈": [[(-2.0, 0.0), (-2.0, 0.01)], [(2.0, 0.0), (2.0, 0.01)]],  # diéresis (puntos)
}
CEDILLA = [[(0.0, 0.0), (0.0, 2.0), (1.5, 2.6), (1.5, 4.0), (-1.5, 4.6)]]


@lru_cache(maxsize=1)
def _font() -> HersheyFonts:
    font = HersheyFonts()
    font.load_default_font("futural")
    return font


@lru_cache(maxsize=256)
def _base(char: str) -> tuple[tuple[tuple[Point, ...], ...], float, float]:
    """Trazos de un carácter ASCII de Hershey (x desde 0), ancho y xmin."""
    font = _font()
    glyphs = list(font.glyphs_for_text(char))
    if not glyphs:
        return (), 0.0, 0.0
    glyph = glyphs[0]
    strokes = [list(s) for s in font.strokes_for_text(char)]
    xs = [x for s in strokes for x, _ in s]
    xmin = min(xs) if xs else 0.0
    shifted = tuple(tuple((x - xmin, float(y)) for x, y in s) for s in strokes)
    width = (max(xs) - xmin) if xs else float(glyph.char_width) * 0.6
    return shifted, float(width), float(xmin)


def _school_order(char: str, strokes: list[Stroke]) -> list[Stroke]:
    """Orden y dirección como se enseña: rectas de arriba abajo / de izquierda a derecha."""
    out = []
    for s in strokes:
        if len(s) == 2:
            (x0, y0), (x1, y1) = s
            vertical = abs(y1 - y0) >= abs(x1 - x0) * 0.4
            if (vertical and y1 < y0) or (not vertical and x1 < x0):
                s = [s[1], s[0]]
        out.append(s)
    if char in BOWL_FIRST:
        out.sort(key=lambda s: len(s) == 2)  # la panza (curva) antes que el palito (recta)
    return out


def letter(char: str) -> tuple[list[Stroke], float]:
    """Trazos de una letra (con su acento, si lleva) y su ancho, en unidades Hershey."""
    decomposed = unicodedata.normalize("NFD", char)
    base, marks = decomposed[0], decomposed[1:]
    if not base.isascii():
        return [], 0.0
    raw, width, _ = _base(base)
    strokes = _school_order(base, [list(s) for s in raw])
    if not raw:
        return [], width
    xs = [x for s in raw for x, _ in s]
    ys = [y for s in raw for _, y in s]
    center = (min(xs) + max(xs)) / 2
    top = min(ys)
    for mark in marks:
        if mark == "̧":  # cedilla, debajo
            strokes += [[(center + dx, BASE + dy) for dx, dy in s] for s in CEDILLA]
        elif mark in ACCENTS:
            y = top - 3.2
            strokes += [[(center + dx, y + dy) for dx, dy in s] for s in ACCENTS[mark]]
    return strokes, width


def word(text: str) -> tuple[list[list[Stroke]], float]:
    """Trazos de cada letra ya ubicados en x, y el ancho total."""
    letters: list[list[Stroke]] = []
    x = 0.0
    for char in unicodedata.normalize("NFC", text):
        if char == " ":
            x += 9.0
            continue
        strokes, width = letter(char)
        if not strokes:
            continue
        letters.append([[(px + x, py) for px, py in s] for s in strokes])
        x += width + TRACKING + 3.0
    return letters, max(x - TRACKING - 3.0, 0.0)


def smooth(points: Stroke, k: float = 1.0) -> str:
    """Path SVG suave (Catmull-Rom → Bézier) por los puntos; las rectas quedan rectas."""
    pts = [(x * k, y * k) for x, y in points]
    if len(pts) == 1:
        pts = [pts[0], pts[0]]
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    if len(pts) == 2:
        return d + f" L{pts[1][0]:.1f},{pts[1][1]:.1f}"
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    return d

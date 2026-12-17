"""Letras para repasar y pictogramas de las hojas imprimibles, como SVG dibujado por el código.

- Las letras para repasar son de TRAZO ÚNICO (`strokes.py`, Hershey): la línea central de la
  letra, no su contorno. El modelo va en tinta; las repeticiones, en puntos sobre la misma línea, y
  la primera lleva el punto verde de inicio de cada trazo y, en letras sueltas, su flecha.
  Todo sobre una pauta de caderno (mayúsculas, x punteada, base y descendente).
- Los pictogramas salen de Noto Emoji (OFL), monocromo y de línea: el dibujo se puede pintar. Se
  dibuja el contorno del glifo; no se depende de las fuentes de emoji del sistema (que saldrían a
  color y distintas en cada máquina).

Todo es determinista y sin red; el texto nunca entra al SVG sin pasar por los glifos.
"""

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

from app.generators import strokes

PICTURES = ("Noto Emoji", 400)
VARIATION = {0xFE0E, 0xFE0F}

ROW_MM = 21.0  # alto de una línea de repaso
WIDTH_MM = 182.0  # ancho útil de la hoja A4 con los márgenes de la plantilla
GAP = 16.0  # espacio entre repeticiones de la palabra (unidades Hershey)
# Algunos glifos de Noto Emoji son macizos (oso, manzana): tiñen más de esta fracción de su caja.
# Esos se dibujan en contorno (blanco con borde) para que se puedan pintar; los de línea, tal cual.
SOLID = 0.46


def font_file(fonts_dir: Path, family: str, weight: int) -> Path:
    return fonts_dir / family.replace(" ", "") / f"{weight}.ttf"


@lru_cache(maxsize=4)
def _font(path: str) -> TTFont:
    return TTFont(path)


@dataclass(frozen=True)
class Glyph:
    d: str  # contorno en unidades de la fuente, con y hacia arriba
    advance: int


def _glyph(font: TTFont, char: str) -> Glyph | None:
    name = font.getBestCmap().get(ord(char))
    if name is None:
        return None
    glyphs = font.getGlyphSet()
    pen = SVGPathPen(glyphs)
    glyphs[name].draw(pen)
    return Glyph(pen.getCommands(), glyphs[name].width)


def picture_char(value: str) -> str | None:
    """Un pictograma válido es UN emoji simple (sin combinaciones), quitando el selector de
    variación. Letras, números y signos comunes no cuentan."""
    chars = [c for c in value.strip() if ord(c) not in VARIATION]
    if len(chars) != 1 or ord(chars[0]) < 0x2000:
        return None
    return chars[0]


def picture_svg(value: str, fonts_dir: Path) -> str | None:
    """SVG del pictograma, o None si no es un emoji simple que la fuente tenga."""
    char = picture_char(value)
    if char is None:
        return None
    font = _font(str(font_file(fonts_dir, *PICTURES)))
    glyph = _glyph(font, char)
    if glyph is None or not glyph.d:
        return None
    upm = font["head"].unitsPerEm
    top, bottom = font["hhea"].ascent, font["hhea"].descent
    paint = 'fill="#1f2937"'
    if solidity(font, char) > SOLID:
        paint = (
            f'fill="#ffffff" stroke="#1f2937" stroke-width="{upm // 48}" stroke-linejoin="round"'
        )
    return (
        f'<svg class="pic-svg" viewBox="0 {-top} {glyph.advance} {top - bottom}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img">'
        f'<path d="{glyph.d}" transform="scale(1,-1)" {paint} '
        f'data-upm="{upm}"/></svg>'
    )


def solidity(font: TTFont, char: str) -> float:
    """Fracción de la caja del glifo que queda teñida (los huecos restan)."""
    glyphs = font.getGlyphSet()
    name = font.getBestCmap()[ord(char)]
    area, bounds = AreaPen(glyphs), BoundsPen(glyphs)
    glyphs[name].draw(area)
    glyphs[name].draw(bounds)
    if bounds.bounds is None:
        return 0.0
    x0, y0, x1, y1 = bounds.bounds
    box = (x1 - x0) * (y1 - y0)
    return abs(area.value) / box if box else 0.0


K = 10  # unidades Hershey → unidades del SVG (para enteros con decimales cortos)
TOP, BOTTOM = -17.0, 17.5  # alto de la fila: acentos arriba, descendentes abajo
INK_WIDTH, DOT_WIDTH, DOT_GAP = 2.4, 1.7, 2.7
PAD = 1.6  # margen a los lados: el trazo grueso del modelo no se corta en el borde
START = "#16a34a"  # verde «empieza aquí»
DOTTED = "#6b7280"


def _row_width(width: float) -> tuple[float, list[float]]:
    """Ancho de la fila (en unidades Hershey) y dónde empieza cada copia de la palabra. Una
    palabra larga se achica (hasta 1,5×) para llevar el modelo y dos repeticiones; si no, una."""
    view = WIDTH_MM / ROW_MM * (BOTTOM - TOP)
    base = view
    for copies, limit in ((3, 1.5), (2, 2.0)):
        need = copies * width + (copies - 1) * GAP
        if need <= base * limit:
            view = max(base, need)
            break
    else:
        view = max(base, width)
    starts = [0.0]
    while width and starts[-1] + 2 * width + GAP <= view + 0.01:
        starts.append(starts[-1] + width + GAP)
    return view, starts


def _marker(stroke: list[tuple[float, float]], guided: bool) -> str:
    """Punto verde de inicio y, en las filas de letras sueltas, una flecha con la dirección del
    trazo, a un costado del comienzo para no tapar los puntos. (Sin números de orden: en letras
    como E o B varios trazos empiezan casi en el mismo lugar y se amontonaban.)"""
    (x0, y0) = stroke[0]
    far = next(
        (p for p in stroke[1:] if math.dist(p, stroke[0]) >= 2.5),
        stroke[-1] if len(stroke) > 1 else None,
    )
    radius = (1.6 if guided else 1.2) * K
    out = f'<circle cx="{x0 * K:.0f}" cy="{y0 * K:.0f}" r="{radius:.0f}" fill="{START}"/>'
    if not guided:
        return out
    if far is not None and math.dist(far, stroke[0]) > 0.5:
        dx, dy = far[0] - x0, far[1] - y0
        n = math.hypot(dx, dy)
        ux, uy = dx / n, dy / n
        px, py = -uy, ux  # perpendicular
        if px > 0 or (px == 0 and py > 0):  # siempre del lado izquierdo/arriba del trazo
            px, py = -px, -py
        bx, by = x0 + px * 3.0, y0 + py * 3.0
        tip = (bx + ux * 4.2, by + uy * 4.2)
        tail = (bx - ux * 0.6, by - uy * 0.6)
        h1 = (tip[0] - ux * 1.6 + px * 1.1, tip[1] - uy * 1.6 + py * 1.1)
        h2 = (tip[0] - ux * 1.6 - px * 1.1, tip[1] - uy * 1.6 - py * 1.1)
        out += (
            f'<path d="M{tail[0] * K:.0f},{tail[1] * K:.0f} L{tip[0] * K:.0f},{tip[1] * K:.0f} '
            f"M{h1[0] * K:.0f},{h1[1] * K:.0f} L{tip[0] * K:.0f},{tip[1] * K:.0f} "
            f'L{h2[0] * K:.0f},{h2[1] * K:.0f}" fill="none" stroke="{START}" '
            f'stroke-width="{0.7 * K:.0f}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    return out


def trace_svg(text: str, fonts_dir: Path, ink: str, guide: str = "#9ca3af") -> str:
    """Una línea de repaso: la palabra modelo en tinta y, a continuación, la misma palabra en
    puntos (trazo único) repetida hasta llenar el renglón, sobre la pauta de caderno. La primera
    repetición lleva dónde empieza cada trazo, hacia dónde va y en qué orden."""
    letters, width = strokes.word(text.strip())
    # Letras sueltas («D d»): punto de inicio, flecha y número de cada trazo. Palabras: solo el
    # punto de inicio (con todo en cada letra la línea se vuelve ilegible).
    guided = len(text.replace(" ", "")) <= 3
    view, starts = _row_width(width)
    body = []
    for n, x0 in enumerate(starts):
        for letter in letters:
            for s in letter:
                moved = [(x + x0, y) for x, y in s]
                d = strokes.smooth(moved, K)
                if n == 0:
                    body.append(
                        f'<path d="{d}" fill="none" stroke="{ink}" '
                        f'stroke-width="{INK_WIDTH * K:.0f}" stroke-linecap="round" '
                        f'stroke-linejoin="round"/>'
                    )
                    continue
                body.append(
                    f'<path d="{d}" fill="none" stroke="{DOTTED}" '
                    f'stroke-width="{DOT_WIDTH * K:.0f}" stroke-dasharray="0 {DOT_GAP * K:.0f}" '
                    f'stroke-linecap="round" stroke-linejoin="round"/>'
                )
                if n == 1:
                    body.append(_marker(moved, guided))
    return _ruled(view, guide, "".join(body))


def guide_svg(fonts_dir: Path, guide: str = "#9ca3af") -> str:
    """Pauta vacía, del mismo tamaño, para escribir sin modelo."""
    return _ruled(WIDTH_MM / ROW_MM * (BOTTOM - TOP), guide, "")


def _ruled(width: float, guide: str, body: str) -> str:
    w = width * K
    thin = 0.35 * K

    def line(y: float, color: str, stroke: float, extra: str = "") -> str:
        return (
            f'<line x1="0" x2="{w:.0f}" y1="{y * K:.0f}" y2="{y * K:.0f}" stroke="{color}" '
            f'stroke-width="{stroke:.0f}"{extra}/>'
        )

    lines = (
        line(strokes.CAP, guide, thin)
        + line(strokes.X_LINE, guide, thin, f' stroke-dasharray="{K} {K}"')
        + line(strokes.BASE, "#4b5563", thin * 2)
        + line(strokes.DESC, guide, thin, ' opacity="0.6"')
    )
    return (
        f'<svg class="trace-svg" viewBox="{-PAD * K:.0f} {TOP * K:.0f} {w + 2 * PAD * K:.0f} '
        f'{(BOTTOM - TOP) * K:.0f}" '
        f'xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMinYMid meet">'
        f"{lines}{body}</svg>"
    )

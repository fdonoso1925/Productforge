"""Letras para repasar y pictogramas de las hojas imprimibles, como SVG dibujado por el código.

- Las letras salen de Andika (SIL, OFL), la fuente de alfabetización: «a» y «g» de un piso. Se
  toma el contorno de cada glifo con fontTools y se dibuja con trazo de puntos sobre una pauta de
  caderno (línea de las mayúsculas, de la x punteada, base y descendente).
- Los pictogramas salen de Noto Emoji (OFL), monocromo y de línea: el dibujo se puede pintar. Se
  dibuja el contorno del glifo; no se depende de las fuentes de emoji del sistema (que saldrían a
  color y distintas en cada máquina).

Todo es determinista y sin red; el texto nunca entra al SVG sin pasar por los glifos.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

LETTERS = ("Andika", 400)
PICTURES = ("Noto Emoji", 400)
VARIATION = {0xFE0E, 0xFE0F}

ROW_MM = 19.0  # alto de una línea de repaso
WIDTH_MM = 182.0  # ancho útil de la hoja A4 con los márgenes de la plantilla
GAP_EM = 0.55  # espacio entre repeticiones de la palabra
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


@dataclass(frozen=True)
class Metrics:
    upm: int
    cap: int
    x: int
    descent: int


def _metrics(font: TTFont) -> Metrics:
    os2 = font["OS/2"]
    upm = font["head"].unitsPerEm
    cap = getattr(os2, "sCapHeight", 0) or int(upm * 0.7)
    x = getattr(os2, "sxHeight", 0) or int(upm * 0.48)
    return Metrics(upm, cap, x, abs(font["hhea"].descent))


def _word(font: TTFont, text: str) -> tuple[list[tuple[int, Glyph]], int]:
    """Glifos de la palabra con su posición x; los caracteres que la fuente no tiene se saltan."""
    placed: list[tuple[int, Glyph]] = []
    x = 0
    space = _glyph(font, " ")
    for char in text:
        glyph = _glyph(font, char)
        if glyph is None:
            continue
        if char == " " and space:
            x += space.advance
            continue
        placed.append((x, glyph))
        x += glyph.advance
    return placed, x


def trace_svg(text: str, fonts_dir: Path, ink: str, guide: str = "#9ca3af") -> str:
    """Una línea de repaso: la palabra modelo en tinta sólida y, a continuación, la misma palabra
    en letras de puntos repetida hasta llenar el renglón, todo sobre la pauta de caderno."""
    font = _font(str(font_file(fonts_dir, *LETTERS)))
    m = _metrics(font)
    word, width = _word(font, text.strip())
    top = int(m.cap * 1.18)  # aire sobre las mayúsculas y los acentos
    height = top + int(m.descent * 0.9)
    unit_mm = ROW_MM / height
    gap = int(m.upm * GAP_EM)
    view_w = int(WIDTH_MM / unit_mm)
    # Una palabra larga se achica (hasta la mitad) para que quepan el modelo y al menos dos
    # repeticiones de puntos (si no hay que achicarla más de 1,5 veces); si no, el modelo y una.
    base = view_w
    for copies, limit in ((3, 1.5), (2, 2.0)):
        need = copies * width + (copies - 1) * gap + 1
        if need <= base * limit:
            view_w = max(base, need)
            break
    else:
        view_w = max(base, width + 1)
    starts = [0]
    while width and starts[-1] + 2 * width + gap <= view_w:
        starts.append(starts[-1] + width + gap)
    stroke = max(10, m.upm // 42)
    dash = f"0 {m.upm // 26}"
    paths = []
    for n, x0 in enumerate(starts):
        for x, glyph in word:
            if not glyph.d:
                continue
            move = f"translate({x0 + x},{top}) scale(1,-1)"
            if n == 0:
                paths.append(f'<path d="{glyph.d}" transform="{move}" fill="{ink}"/>')
            else:
                paths.append(
                    f'<path d="{glyph.d}" transform="{move}" fill="#eeeeee" stroke="#6b7280" '
                    f'stroke-width="{stroke}" stroke-dasharray="{dash}" stroke-linecap="round" '
                    f'stroke-linejoin="round"/>'
                )
    return _ruled(view_w, height, top, m, guide, "".join(paths))


def guide_svg(fonts_dir: Path, guide: str = "#9ca3af") -> str:
    """Pauta vacía, del mismo tamaño, para escribir sin modelo."""
    font = _font(str(font_file(fonts_dir, *LETTERS)))
    m = _metrics(font)
    top = int(m.cap * 1.18)
    height = top + int(m.descent * 0.9)
    view_w = int(WIDTH_MM / (ROW_MM / height))
    return _ruled(view_w, height, top, m, guide, "")


def _ruled(width: int, height: int, top: int, m: Metrics, guide: str, body: str) -> str:
    thin = max(4, m.upm // 200)
    lines = (
        f'<line x1="0" x2="{width}" y1="{top - m.cap}" y2="{top - m.cap}" stroke="{guide}" '
        f'stroke-width="{thin}"/>'
        f'<line x1="0" x2="{width}" y1="{top - m.x}" y2="{top - m.x}" stroke="{guide}" '
        f'stroke-width="{thin}" stroke-dasharray="{m.upm // 30} {m.upm // 30}"/>'
        f'<line x1="0" x2="{width}" y1="{top}" y2="{top}" stroke="#4b5563" '
        f'stroke-width="{thin * 2}"/>'
        f'<line x1="0" x2="{width}" y1="{height - 2}" y2="{height - 2}" stroke="{guide}" '
        f'stroke-width="{thin}" opacity="0.6"/>'
    )
    return (
        f'<svg class="trace-svg" viewBox="0 0 {width} {height}" '
        f'xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMinYMid meet">'
        f"{lines}{body}</svg>"
    )

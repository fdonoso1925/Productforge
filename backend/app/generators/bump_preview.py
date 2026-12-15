"""Lo que muestra la imagen de Hotmart de un ORDER BUMP: el producto en sí, no la portada.

El principal se muestra con su pack (libro + tablet + celular). Un order bump es otro producto y
tiene que verse distinto y como lo que es, así que se dibuja con sus archivos REALES del paquete:

- PDF (hojas imprimibles, colección, checklist, planner, guía…) → abanico con 3 páginas de
  adentro, tal cual salen (si tiene portada, se saltea: se ven las páginas de contenido).
- Planilla (XLSX) → una ventana de hoja de cálculo con sus columnas y filas reales y las
  pestañas de la planilla.
- Mapa mental (PNG) → la imagen del mapa como una hoja.

Sin IA y sin datos inventados: solo se recorta y se acomoda lo que ya existe. Las celdas con
fórmula se dejan en blanco (no hay valores calculados) y el texto largo se corta con «…».
"""

from io import BytesIO

from openpyxl import load_workbook
from PIL import Image, ImageDraw, ImageFilter

from app.generators.cover_image import contrast, hex_rgb, luminance
from app.generators.render import pdf_page_count, pdf_page_to_png
from app.templates_engine.model import Template
from app.video.style import VideoFonts, mix, palette_from

PAGE_W = 900  # ancho de cada página al dibujarla (después se reduce al lienzo final)
MAX_PAGES = 3
# Formatos cuyo PDF abre con una página que no es contenido (portada, o «cómo usar estas hojas»
# en las imprimibles): en la imagen se ven las páginas de adentro.
COVERED = frozenset({"pdf_guide", "checklist", "blueprint", "planner", "swipe_file", "printable"})


def _distance(a: str, b: str) -> float:
    return sum((x - y) ** 2 for x, y in zip(hex_rgb(a), hex_rgb(b), strict=True)) ** 0.5


def _readable(background: str) -> bool:
    """Que el título blanco o casi negro se lea sobre ese fondo (≥ 4,5)."""
    bg = luminance(hex_rgb(background))
    return any(contrast(luminance(hex_rgb(c)), bg) >= 4.5 for c in ("#FFFFFF", "#111827"))


def bump_background(template: Template, order: int) -> str:
    """Un color de la paleta que NO sea el del principal (cada order bump, otro distinto)."""
    p = template.palette
    main = palette_from(template).bg
    candidates = [
        p.secondary,
        p.accent,
        mix(p.primary, "#000000", 0.55),
        mix(p.accent, "#000000", 0.4),
        mix(p.secondary, "#FFFFFF", 0.3),
        p.text,
        mix(p.secondary, "#000000", 0.45),
    ]
    distinct: list[str] = []
    for color in candidates:
        if (
            _distance(color, main) > 70
            and _readable(color)
            and all(_distance(color, c) > 60 for c in distinct)
        ):
            distinct.append(color)
    if not distinct:
        return mix(main, "#000000", 0.6)
    return distinct[order % len(distinct)]


def text_on(background: str, preferred: str) -> str:
    """El color del título sobre ese fondo, siempre legible (≥ 4,5)."""
    bg = luminance(hex_rgb(background))
    for option in (preferred, "#FFFFFF", "#111827"):
        if contrast(luminance(hex_rgb(option)), bg) >= 4.5:
            return option
    return "#FFFFFF" if bg < 0.5 else "#111827"


# ─────────────────────────────── páginas en abanico ───────────────────────────────


SCAN_PAGES = 8  # se miran las primeras páginas de contenido para elegir las más vistosas


def visual_score(page: Image.Image) -> float:
    """Cuánto «se ve» una página: color y elementos gráficos pesan más que el texto corrido
    (una hoja con casillas, cuadros o íconos gana a la de instrucciones)."""
    small = page.convert("HSV").resize((90, 127))
    pixels = list(small.get_flattened_data())
    colored = sum(1 for _, sat, val in pixels if sat > 60 and val > 60) / len(pixels)
    inked = sum(1 for _, _, val in pixels if val < 200) / len(pixels)
    return colored * 3 + inked


def pdf_pages(pdf: bytes, fmt: str) -> list[Image.Image]:
    """Las 3 páginas de contenido más vistosas del PDF (sin la portada si el formato la lleva),
    la mejor primero: es la que queda al frente del abanico."""
    count = pdf_page_count(pdf)
    start = 1 if fmt in COVERED and count > 1 else 0
    pages = [
        Image.open(BytesIO(pdf_page_to_png(pdf, i, width=PAGE_W))).convert("RGB")
        for i in range(start, min(count, start + SCAN_PAGES))
    ]
    return sorted(pages, key=visual_score, reverse=True)[:MAX_PAGES]


def _paper(page: Image.Image, height: int) -> Image.Image:
    """La página como hoja: borde fino y sombra suave (RGBA, con margen para la sombra)."""
    scale = height / page.height
    page = page.resize((round(page.width * scale), height), Image.Resampling.LANCZOS)
    pad = 60
    sheet = Image.new("RGBA", (page.width + 2 * pad, page.height + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("L", sheet.size, 0)
    ImageDraw.Draw(shadow).rectangle(
        (pad + 6, pad + 14, pad + page.width + 6, pad + page.height + 14), fill=120
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(22))
    sheet.paste((0, 0, 0, 255), (0, 0), shadow)
    sheet.paste(page, (pad, pad))
    ImageDraw.Draw(sheet).rectangle(
        (pad, pad, pad + page.width - 1, pad + page.height - 1), outline=(214, 214, 214, 255)
    )
    return sheet


def page_sheets(pages: list[Image.Image], height: int = 900) -> list[Image.Image]:
    """Las páginas sueltas como hojas (con sombra), para animarlas una por una en el video."""
    return [_paper(p, height) for p in pages[:MAX_PAGES]]


def page_fan(pages: list[Image.Image]) -> Image.Image:
    """Las páginas abiertas en abanico: la primera al frente, las otras detrás, giradas."""
    sheets = [_paper(p, 1300) for p in pages[:MAX_PAGES]]
    w, h = sheets[0].size
    canvas = Image.new("RGBA", (round(w * 1.75), round(h * 1.12)), (0, 0, 0, 0))
    cx, cy = canvas.width // 2, canvas.height // 2
    # (giro en grados, corrimiento horizontal en anchos de hoja) de la 1.ª, 2.ª y 3.ª página
    slots = {1: [(0, 0.0)], 2: [(4, 0.17), (-7, -0.2)], 3: [(0, 0.0), (-9, -0.27), (8, 0.27)]}
    placed = list(zip(sheets, slots[len(sheets)], strict=True))
    for sheet, (angle, dx) in reversed(placed):  # de atrás hacia adelante
        turned = sheet.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        canvas.alpha_composite(
            turned, (cx + round(dx * w) - turned.width // 2, cy - turned.height // 2)
        )
    return canvas


# ─────────────────────────────── planilla ───────────────────────────────


def sheet_table(
    xlsx: bytes, max_rows: int = 13, max_cols: int = 5
) -> tuple[list[str], list[list[str]]]:
    """Pestañas y la tabla más representativa de la planilla (la de más columnas con datos)."""
    book = load_workbook(BytesIO(xlsx), read_only=True, data_only=False)
    tabs = list(book.sheetnames)
    best: list[list[str]] = []
    best_tab = 0
    for i, ws in enumerate(book.worksheets):
        rows: list[list[str]] = []
        for row in ws.iter_rows(max_row=max_rows + 3, values_only=True):
            cells = [
                "" if v is None or (isinstance(v, str) and v.startswith("=")) else str(v)
                for v in row
            ]
            while cells and not cells[-1]:
                cells.pop()
            if any(cells):
                rows.append(cells[:max_cols])
        width = max((len(r) for r in rows), default=0)
        if len(rows) >= 3 and (width, len(rows)) > (
            max((len(r) for r in best), default=0),
            len(best),
        ):
            best, best_tab = rows, i
    book.close()
    if not best:
        return tabs, []
    tabs = [tabs[best_tab], *[t for j, t in enumerate(tabs) if j != best_tab]]
    width = max(len(r) for r in best)
    return tabs, [r + [""] * (width - len(r)) for r in best[:max_rows]]


def _clip(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> str:
    text = " ".join(text.split())
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(f"{text}…", font=font) > width:
        text = text[:-1].rstrip()
    return f"{text}…"


def sheet_window(
    tabs: list[str], rows: list[list[str]], template: Template, fonts: VideoFonts
) -> Image.Image:
    """Ventana de hoja de cálculo con la tabla real: barra, letras de columna, números de fila,
    encabezado con el color de marca y pestañas abajo."""
    p = template.palette
    W, bar, colhead, rowh, tabh, numw = 1500, 64, 40, 58, 58, 56
    cols = max(len(r) for r in rows)
    H = bar + colhead + rowh * len(rows) + tabh
    pad = 70
    canvas = Image.new("RGBA", (W + 2 * pad, H + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(shadow).rounded_rectangle(
        (pad + 8, pad + 20, pad + W + 8, pad + H + 20), 22, fill=140
    )
    canvas.paste((0, 0, 0, 255), (0, 0), shadow.filter(ImageFilter.GaussianBlur(26)))
    win = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    d = ImageDraw.Draw(win)
    d.rectangle((0, 0, W, bar), fill="#EEF0F3")
    for i, color in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
        d.ellipse((24 + i * 30, bar // 2 - 9, 42 + i * 30, bar // 2 + 9), fill=color)
    small, bold, regular = fonts.bold_at(22), fonts.bold_at(26), fonts.regular_at(26)
    # letras de columna y anchos (la primera columna, más ancha: suele ser la descripción)
    inner = W - numw
    widths = [inner // cols] * cols
    if cols > 1:
        first = round(inner * 0.34)
        rest = (inner - first) // (cols - 1)
        widths = [first] + [rest] * (cols - 1)
    xs = [numw]
    for wdt in widths:
        xs.append(xs[-1] + wdt)
    y0 = bar
    d.rectangle((0, y0, W, y0 + colhead), fill="#F6F7F9")
    for c in range(cols):
        label = chr(ord("A") + c)
        tw = d.textlength(label, font=small)
        d.text((xs[c] + (widths[c] - tw) / 2, y0 + 8), label, font=small, fill="#6B7280")
    header_fg = text_on(p.primary, p.on_primary)
    for r, row in enumerate(rows):
        top = y0 + colhead + r * rowh
        if r == 0:
            d.rectangle((numw, top, W, top + rowh), fill=p.primary)
        elif r % 2 == 0:
            d.rectangle((numw, top, W, top + rowh), fill=mix(p.primary, "#FFFFFF", 0.93))
        d.text((14, top + 16), str(r + 1), font=small, fill="#9CA3AF")
        for c, value in enumerate(row):
            font = bold if r == 0 else regular
            color = header_fg if r == 0 else "#1F2937"
            d.text(
                (xs[c] + 14, top + 14), _clip(d, value, font, widths[c] - 28), font=font, fill=color
            )
    grid = "#E3E6EA"
    for x in xs:
        d.line((x, y0, x, y0 + colhead + rowh * len(rows)), fill=grid, width=2)
    for r in range(len(rows) + 1):
        y = y0 + colhead + r * rowh
        d.line((0, y, W, y), fill=grid, width=2)
    d.line((0, y0 + colhead, W, y0 + colhead), fill=grid, width=2)
    # pestañas
    ty = H - tabh
    d.rectangle((0, ty, W, H), fill="#F6F7F9")
    x = numw
    for i, tab in enumerate(tabs[:4]):
        label = _clip(d, tab, small, 300)
        tw = d.textlength(label, font=small) + 40
        if i == 0:
            d.rectangle((x, ty, x + tw, H), fill="#FFFFFF")
            d.line((x, ty + 2, x + tw, ty + 2), fill=p.primary, width=5)
        d.text((x + 20, ty + 16), label, font=small, fill="#111827" if i == 0 else "#6B7280")
        x += tw + 6
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), 22, fill=255)
    canvas.paste(win, (pad, pad), mask)
    return canvas


# ─────────────────────────────── «lo que recibes» ───────────────────────────────


def inside_mockup(fan: Image.Image, book_png: bytes, book_share: float = 0.62) -> bytes:
    """El producto con su interior: las páginas reales abiertas en abanico y el libro (la
    portada) delante, abajo a la izquierda. PNG con transparencia, recortado a lo dibujado.
    `book_share`: alto del libro respecto del abanico (más alto = el libro manda, como en el
    paquete completo, donde lo de atrás son bonus)."""
    book = Image.open(BytesIO(book_png)).convert("RGBA")
    box = book.getchannel("A").getbbox()
    if box:
        book = book.crop(box)
    scale = fan.height * book_share / book.height
    book = book.resize(
        (round(book.width * scale), round(book.height * scale)), Image.Resampling.LANCZOS
    )
    height = max(fan.height, book.height)
    canvas = Image.new("RGBA", (fan.width + book.width // 3, height), (0, 0, 0, 0))
    canvas.alpha_composite(fan, (book.width // 3, height - fan.height))
    canvas.alpha_composite(book, (0, height - book.height))
    box = canvas.getchannel("A").getbbox()
    out = BytesIO()
    (canvas.crop(box) if box else canvas).save(out, "PNG", optimize=True)
    return out.getvalue()

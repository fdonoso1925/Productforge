"""Imagen del producto para Hotmart: cuadrada, JPEG, y el título nunca se sale."""

import io

from PIL import Image

from app.ads.render import product_mockup
from app.config import Settings
from app.generators.hotmart_image import (
    MARGIN,
    SIZE,
    TITLE_MAX_LINES,
    fit_title,
    render_hotmart_image,
)
from app.generators.mockups import render_mockup
from app.templates_engine.model import load_template
from app.video.style import fonts_from

SETTINGS = Settings(_env_file=None)
TEMPLATE = load_template(SETTINGS.templates_dir, "bold-moderno")
FONTS = fonts_from(TEMPLATE, SETTINGS.templates_dir)


def bundle() -> bytes:
    cover = product_mockup(TEMPLATE, "es-LATAM", "Guía de Alimentación Natural", "Menús simples")
    return render_mockup("bundle", cover)


def test_it_is_a_square_jpeg_well_under_the_hotmart_limit() -> None:
    pack = bundle()
    for with_title in (True, False):
        data = render_hotmart_image(
            pack, TEMPLATE, FONTS, "Guía de Alimentación", with_title=with_title
        )
        image = Image.open(io.BytesIO(data))
        assert image.format == "JPEG" and image.size == (SIZE, SIZE)
        assert len(data) < 5 * 1024 * 1024


def test_a_long_title_shrinks_or_is_cut_and_never_overflows() -> None:
    title = "Plan Completo de Organización Financiera Familiar para Salir de Deudas " * 3
    font, lines = fit_title(title, FONTS)
    assert 1 <= len(lines) <= TITLE_MAX_LINES
    assert lines[-1].endswith("…")
    for line in lines:
        assert font.getlength(line) <= SIZE - 2 * MARGIN
    short_font, short = fit_title("Guía breve", FONTS)
    assert short == ["Guía breve"] and short_font.size > font.size


def test_bump_description_is_long_enough_and_built_only_from_the_package() -> None:
    from app.generators.hotmart_text import MIN_CHARS, bump_description

    item = {
        "format": "sheet",
        "promise": "Organiza tus gastos del mes en 10 minutos",
        "table_of_contents": ["Cómo usar la planilla", "Registro de gastos", "Resumen mensual"],
    }
    text = bump_description("es-LATAM", item, "Controla tus gastos sin complicarte", "Guía Base")
    assert len(text) >= MIN_CHARS
    assert "• Registro de gastos" in text and "planilla editable" in text and "«Guía Base»" in text
    pt = bump_description("pt-BR", item, "", "")
    assert "O que você recebe:" in pt and "planilha editável" in pt
    # el texto de checkout que repite la promesa no se duplica
    same = bump_description("es-LATAM", item, "Organiza tus gastos del mes en solo 10 minutos")
    assert same.count("gastos del mes") == 1


def test_a_very_long_index_is_trimmed_to_the_hotmart_limit() -> None:
    from app.generators.hotmart_text import MAX_CHARS, bump_description

    item = {"format": "pdf_guide", "promise": "x " * 50, "table_of_contents": ["y" * 400] * 7}
    assert len(bump_description("es-LATAM", item)) <= MAX_CHARS


def test_each_bump_gets_a_background_different_from_the_main_one() -> None:
    from app.generators.bump_preview import _distance, bump_background, text_on
    from app.generators.cover_image import contrast, hex_rgb, luminance
    from app.templates_engine.model import list_templates
    from app.video.style import palette_from

    for template in list_templates(SETTINGS.templates_dir):
        main = palette_from(template).bg
        colors = [bump_background(template, i) for i in range(3)]
        for color in colors:
            assert _distance(color, main) > 60, template.id
            ink = text_on(color, template.palette.text)
            assert contrast(luminance(hex_rgb(ink)), luminance(hex_rgb(color))) >= 4.5


def test_the_page_fan_and_the_sheet_window_are_drawn() -> None:
    from app.generators.bump_preview import page_fan, sheet_window, visual_score

    blank = Image.new("RGB", (600, 850), "white")
    busy = Image.new("RGB", (600, 850), "#2a7")
    assert visual_score(busy) > visual_score(blank)
    for count in (1, 2, 3):
        fan = page_fan([blank] * count)
        assert fan.mode == "RGBA" and fan.getchannel("A").getbbox()
    window = sheet_window(["Hoja"], [["A", "B"], ["x" * 200, "1"]], TEMPLATE, FONTS)
    assert window.mode == "RGBA" and window.width > window.height

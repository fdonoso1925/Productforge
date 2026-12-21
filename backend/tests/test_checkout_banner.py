"""Banner del checkout de Hotmart: JPEG en las dos medidas, texto que nunca se corta a la mitad."""

import io

from PIL import Image, ImageDraw

from app.ads.render import product_mockup
from app.config import Settings
from app.generators.checkout_banner import (
    SIZES,
    bonus_text,
    fit_lines,
    render_checkout_banner,
    short_promise,
)
from app.generators.mockups import render_mockup
from app.templates_engine.model import load_template
from app.video.style import fonts_from

SETTINGS = Settings(_env_file=None)
TEMPLATE = load_template(SETTINGS.templates_dir, "bold-moderno")
FONTS = fonts_from(TEMPLATE, SETTINGS.templates_dir)


def bundle() -> bytes:
    cover = product_mockup(TEMPLATE, "pt-BR", "Kit de Alfabetização", "Folhas prontas")
    return render_mockup("bundle", cover)


def photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1600, 900), (200, 180, 150)).save(out, "JPEG")
    return out.getvalue()


def test_desktop_and_mobile_are_jpegs_of_their_size_with_or_without_photo() -> None:
    pack = bundle()
    for variant, size in SIZES.items():
        for background in (None, photo()):
            data = render_checkout_banner(
                pack,
                TEMPLATE,
                FONTS,
                "Semestre do Alfabeto: Kit Pré II",
                "Imprima a folha da semana e trabalhe as 26 letras em sequência",
                variant=variant,
                bonus=bonus_text("pt-BR", 3),
                photo=background,
            )
            image = Image.open(io.BytesIO(data))
            assert image.format == "JPEG" and image.size == size
            assert len(data) < 1024 * 1024


def test_the_promise_is_whole_or_cut_at_a_comma_never_mid_idea() -> None:
    font = FONTS.regular_at(30)
    long = "Imprima a folha da semana, trabalhe as 26 letras em sequência " + "e muito mais " * 20
    lines = short_promise(long, font, 700, 2)
    assert " ".join(lines) == "Imprima a folha da semana"
    assert short_promise("Curta e direta", font, 700, 2) == ["Curta e direta"]
    assert short_promise("x" * 400, font, 200, 1) == []


def test_a_long_title_fits_in_three_lines_and_never_overflows() -> None:
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font, lines = fit_lines("Título muito longo " * 12, FONTS.heading_at, [60, 50, 40], 600, 3)
    assert 1 <= len(lines) <= 3 and lines[-1].endswith("…")
    assert all(probe.textlength(line, font=font) <= 600 for line in lines)


def test_bonus_label_is_native_and_empty_without_bonuses() -> None:
    assert bonus_text("pt-BR", 2) == "+ 2 bônus inclusos"
    assert bonus_text("pt-BR", 1) == "+ 1 bônus incluso"
    assert bonus_text("es-LATAM", 2) == "+ 2 bonos incluidos"
    assert bonus_text("es-LATAM", 0) == ""

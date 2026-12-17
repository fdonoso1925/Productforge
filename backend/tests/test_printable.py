"""Hojas imprimibles: sopa de letras correcta, hojas que se dibujan, reglas y paquete."""

import asyncio
import re
from pathlib import Path

import pytest

from app.config import Settings
from app.content.prompts import PromptLibrary
from app.content.rules import check_content_rules, check_package_rules
from app.content.schemas import Format
from app.content.schemas.common import BONUS_FORMATS
from app.content.schemas.formats import PrintableContent, PrintablePage
from app.generators import REGISTRY, RenderContext, generate_files
from app.generators.printable import (
    build_word_search,
    normalize_word,
    prepare,
    render_html,
    shuffled,
    valid_words,
)
from app.generators.samples import PRINTABLE, SAMPLES
from app.templates_engine.model import list_templates, load_template
from tests.fakes import make_outline, make_request

SETTINGS = Settings(_env_file=None)
TEMPLATES = list_templates(SETTINGS.templates_dir)
DEFAULT = load_template(SETTINGS.templates_dir, "minimal-clean")
ROOT = Path(__file__).resolve().parents[2]


def ctx(market: str = "es-LATAM") -> RenderContext:
    return RenderContext(market=market, role="bonus", slug="pack", product_name="Producto")


def page(kind: str, **extra) -> PrintablePage:
    return PrintablePage.model_validate({"kind": kind, "title": f"Hoja {kind}", **extra})


# ───────────────────────────── sopa de letras ─────────────────────────────


def find(grid: list[list[str]], word: str) -> bool:
    size = len(grid)
    for r in range(size):
        for c in range(size):
            for dr, dc in ((0, 1), (1, 0), (1, 1)):
                cells = [(r + dr * i, c + dc * i) for i in range(len(word))]
                if all(
                    y < size and x < size and grid[y][x] == word[i]
                    for i, (y, x) in enumerate(cells)
                ):
                    return True
    return False


WORDS = ["ahorro", "meta", "plan", "deuda", "gasto", "ingreso", "colchón", "presupuesto"]


def test_every_placed_word_is_really_in_the_grid_and_the_rest_is_filler() -> None:
    grid, placed = build_word_search(WORDS, seed=7)
    assert len(placed) == len(WORDS)
    assert all(find(grid, w) for w in placed)
    size = len(grid)
    assert all(len(row) == size for row in grid) and 10 <= size <= 14
    assert all(re.fullmatch(r"[A-Z]", ch) for row in grid for ch in row)


def test_the_same_content_always_gives_the_same_puzzle() -> None:
    assert build_word_search(WORDS, 3) == build_word_search(WORDS, 3)
    assert build_word_search(WORDS, 3)[0] != build_word_search(WORDS, 4)[0]


def test_words_are_normalized_and_bad_ones_dropped() -> None:
    assert normalize_word("Colchón de ahorro!") == "COLCHONDEAHORRO"
    assert valid_words(["Ahorro", "ahorro", "yo", "x" * 13, "Año", "ok ok ok"]) == [
        "AHORRO",
        "ANO",
        "OKOKOK",
    ]
    assert build_word_search([], 1) == ([], [])
    assert build_word_search(["a", "b"], 1) == ([], [])


def test_the_grid_grows_for_a_long_word_and_never_loses_a_placeable_word() -> None:
    grid, placed = build_word_search(["ABCDEFGHIJKL", "ABCDE", "FGHIJ"], 9)
    assert len(grid) >= 12 and "ABCDEFGHIJKL" in placed and all(find(grid, w) for w in placed)


def test_at_most_twelve_words_are_used() -> None:
    many = [f"palabra{chr(97 + i)}" for i in range(20)]
    assert len(valid_words(many)) == 12


# ───────────────────────────── unir y repasar ─────────────────────────────


def test_matching_shuffles_the_right_column_deterministically() -> None:
    values = ["uno", "dos", "tres", "cuatro", "cinco"]
    out = shuffled(values, 11)
    assert sorted(out) == sorted(values) and out != values and out == shuffled(values, 11)
    assert shuffled(["solo"], 1) == ["solo"]
    view = prepare(
        page(
            "matching", items=[{"text": t, "match": m} for t, m in zip("ABCD", "wxyz", strict=True)]
        ),
        {},
        5,
    )
    assert (
        view["left"] == list("ABCD")
        and sorted(view["right"]) == list("wxyz")
        and view["right"] != list("wxyz")
    )


# ───────────────────────────── el PDF ─────────────────────────────


def pdf_text(data: bytes) -> str:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(data)
    return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))


def test_the_printable_generator_is_registered_and_the_sample_renders_every_sheet() -> None:
    assert Format.PRINTABLE in REGISTRY and SAMPLES[Format.PRINTABLE] is PRINTABLE
    [pdf] = generate_files(Format.PRINTABLE, PRINTABLE, DEFAULT, ctx())
    assert pdf.file_type == "pdf" and pdf.content.startswith(b"%PDF")
    text = pdf_text(pdf.content)
    for expected in (
        "Mis gastos de la semana",
        "Presupuesto del mes",
        "Calendario del mes",
        "Sopa de letras del ahorro",
        "Une cada palabra",
        "Repasa las palabras",
        "Lunes",
        "Ingredientes",
        "Nombre",
        "AHORRO",
    ):
        assert expected in text, expected


@pytest.mark.parametrize("template", [t.id for t in TEMPLATES])
def test_printables_render_on_white_paper_with_any_visual_template(template: str) -> None:
    tpl = load_template(SETTINGS.templates_dir, template)
    html = render_html(PRINTABLE, tpl, ctx())
    assert (
        "background: #fff" in html and "background: var(--bg)" not in html
    )  # papel blanco: ahorra tinta
    [pdf] = generate_files(Format.PRINTABLE, PRINTABLE, tpl, ctx())
    assert pdf.content.startswith(b"%PDF")


def test_the_portuguese_pack_uses_portuguese_labels() -> None:
    html = render_html(PRINTABLE, DEFAULT, ctx("pt-BR"))
    assert (
        "Nome:" in html
        and "Data:" in html
        and "Segunda" in html
        and "Como usar estas folhas" in html
    )


def test_text_from_the_ai_is_escaped() -> None:
    evil = PRINTABLE.model_copy(
        update={
            "title": "<script>alert(1)</script>",
            "pages": [
                page(
                    "checklist",
                    title="<img src=x onerror=alert(1)>",
                    items=[{"text": "<b>x</b>"}] * 4,
                ),
                page("tracker", habits=["<i>h</i>"] * 3, days=7),
                page("table", columns=["<u>a</u>", "b"], rows=5),
                *PRINTABLE.pages[:2],
            ],
        }
    )
    html = render_html(evil, DEFAULT, ctx())
    for tag in ("<script>alert", "<img src=x", "<b>x</b>", "<i>h</i>", "<u>a</u>"):
        assert tag not in html
    assert "&lt;script&gt;" in html


def test_a_big_tracker_keeps_its_circles_inside_their_cells() -> None:
    dot = prepare(page("tracker", habits=["a"] * 3, days=31), {}, 1)["dot"]
    assert 2.2 <= dot <= 2.5
    assert prepare(page("tracker", habits=["a"] * 3, days=7), {}, 1)["dot"] == 4.0


def test_a_sheet_that_overflows_continues_on_the_next_page_without_breaking() -> None:
    long = PRINTABLE.model_copy(
        update={
            "pages": [
                page("worksheet", items=[{"text": f"Pregunta {i}", "lines": 4} for i in range(14)]),
                *PRINTABLE.pages[:3],
            ]
        }
    )
    [pdf] = generate_files(Format.PRINTABLE, long, DEFAULT, ctx())
    assert "Pregunta 13" in pdf_text(pdf.content)


# ───────────────────────────── reglas ─────────────────────────────


def with_pages(*pages: PrintablePage) -> PrintableContent:
    return PRINTABLE.model_copy(update={"pages": list(pages)})


def test_the_sample_passes_the_rules() -> None:
    assert check_content_rules(PRINTABLE) == []


def test_each_kind_must_be_drawable_and_completable() -> None:
    four = [
        page("notes", rows=10),
        page("checklist", items=[{"text": str(i)} for i in range(4)]),
        page("table", columns=["a", "b"], rows=6),
    ]
    ok = with_pages(*four, page("calendar"))
    assert check_content_rules(ok) == []

    def errors(extra: PrintablePage) -> str:
        return " ".join(check_content_rules(with_pages(*four, extra)))

    assert "5 palabras" in errors(page("word_search", items=[{"text": "uno"}, {"text": "dos"}]))
    assert "no repitas" in errors(page("word_search", items=[{"text": "Casa"}] * 6))
    assert "pares" in errors(page("matching", items=[{"text": "a", "match": "b"}] * 2))
    assert "days" in errors(page("tracker", habits=["a", "b", "c"], days=10))
    assert "habits" in errors(page("tracker", habits=["a"], days=7))
    assert "columns" in errors(page("table", columns=["solo"], rows=6))
    assert "rows" in errors(page("table", columns=["a", "b"], rows=2))
    assert "ingredients" in errors(page("recipe", ingredients=["a"], steps=["b"]))
    assert "tracing" in errors(page("tracing", items=[{"text": "palabra-demasiado-larga"}] * 3))
    assert "items" in errors(page("worksheet", items=[{"text": "una"}]))


def test_the_pack_must_be_varied_and_the_right_size() -> None:
    same = [page("notes", rows=10) for _ in range(5)]
    assert "3 tipos" in " ".join(check_content_rules(with_pages(*same)))
    assert "entre 4 y 14" in " ".join(check_content_rules(with_pages(page("notes", rows=10))))
    assert "how_to_use" in " ".join(
        check_content_rules(PRINTABLE.model_copy(update={"how_to_use": ["uno"]}))
    )


# ───────────────────────────── paquete, prompts y espejos ─────────────────────────────


def test_a_printable_bonus_is_accepted_by_the_package_rules() -> None:
    assert Format.PRINTABLE in BONUS_FORMATS
    outline = make_outline()
    bonuses = [
        outline.bonuses[0].model_copy(update={"format": Format.PRINTABLE}),
        *outline.bonuses[1:],
    ]
    outline = outline.model_copy(update={"bonuses": bonuses})
    assert not [
        e
        for e in check_package_rules(outline, make_request())
        if "printable" in e or "liviano" in e
    ]


def test_the_ai_is_taught_when_to_add_printables_in_both_markets() -> None:
    library = PromptLibrary(SETTINGS.prompts_dir)
    for market in ("es-LATAM", "pt-BR"):
        guide = library.format_guide(market, Format.PRINTABLE)
        for kind in (
            "worksheet",
            "table",
            "tracker",
            "calendar",
            "recipe",
            "word_search",
            "matching",
            "tracing",
        ):
            assert kind in guide, (market, kind)
        outline = (SETTINGS.prompts_dir / market / "outline.md").read_text(encoding="utf-8")
        assert "printable" in outline


def test_the_frontend_and_the_database_know_the_new_format() -> None:
    types = (ROOT / "frontend" / "lib" / "types.ts").read_text(encoding="utf-8")
    declared = re.findall(
        r'"([a-z_]+)"', re.search(r"FORMATS = \[(.*?)\] as const", types, re.S).group(1)
    )
    assert declared == [f.value for f in Format]  # mismo orden y mismos valores que el backend
    assert '"printable"' in (ROOT / "frontend" / "lib" / "remodel.ts").read_text(encoding="utf-8")
    for lang in ("es", "pt"):
        assert '"printable"' in (ROOT / "frontend" / "messages" / f"{lang}.json").read_text(
            encoding="utf-8"
        )
    migrations = "".join(
        p.read_text(encoding="utf-8") for p in (ROOT / "supabase" / "migrations").glob("*.sql")
    )
    assert "add value if not exists 'printable'" in migrations


def test_a_package_with_a_printable_piece_generates_its_pdf() -> None:
    from app.pipeline.generate import run_generate
    from tests.test_engines import commercial
    from tests.test_pipeline import item_responses, setup

    outline = make_outline()
    bonuses = [
        outline.bonuses[0].model_copy(update={"format": Format.PRINTABLE}),
        *outline.bonuses[1:],
    ]
    outline = outline.model_copy(update={"bonuses": bonuses})
    deps, product, job, _ = setup([*item_responses(outline), commercial("BRL")])
    product["outline"] = outline.model_dump(mode="json")
    asyncio.run(run_generate(job, deps))

    assert product["status"] == "ready"
    printable = next(i for i in deps.items.rows.values() if i["format"] == "printable")
    files = [f for f in deps.files.rows.values() if f["product_item_id"] == printable["id"]]
    assert [f["file_type"] for f in files] == ["pdf"]
    assert printable["content"]["pages"] and printable["status"] == "ready"


def test_ai_schema_marks_every_printable_field_required():
    # La API rechaza ("Schema is too complex") los esquemas con muchos campos opcionales.
    from app.content.schemas.formats import PrintableContent

    schema = PrintableContent.model_json_schema()
    for name in ("PrintableContent", "PrintablePage", "PrintableItem"):
        node = schema if name == "PrintableContent" else schema["$defs"][name]
        assert set(node["required"]) == set(node["properties"])
        assert all("default" not in p for p in node["properties"].values())


def test_a_main_printable_pack_needs_30_to_60_sheets() -> None:
    def pack(n: int) -> PrintableContent:
        sheets = [PRINTABLE.pages[i % len(PRINTABLE.pages)] for i in range(n)]
        return PRINTABLE.model_copy(update={"pages": sheets})

    small = pack(len(PRINTABLE.pages))
    assert check_content_rules(small) == []  # bump o bonus: 4 a 14
    assert "entre 30 y 60" in " ".join(check_content_rules(small, role="main"))
    assert check_content_rules(pack(30), role="main") == []
    assert check_content_rules(pack(60), role="main") == []
    assert "entre 30 y 60" in " ".join(check_content_rules(pack(61), role="main"))
    assert "entre 4 y 14" in " ".join(check_content_rules(pack(30), role="bonus"))


def test_a_long_sheet_is_compacted_to_fit_one_page() -> None:
    from app.generators.printable import fitted_pdf
    from app.generators.render import pdf_page_count

    long_ws = page(
        "worksheet",
        items=[
            {"text": f"Pergunta número {i} com um enunciado um pouco longo", "lines": 3}
            for i in range(6)
        ],
        footer="Uso sugerido: sala, cantinho e tarefa de casa",
    )
    content = with_pages(long_ws, page("notes", rows=10), page("calendar"), page("notes", rows=40))
    pdf = fitted_pdf(content, DEFAULT, ctx())
    assert pdf_page_count(pdf) == 1 + 4  # «cómo usar» + una página por hoja


# ───────────────────── letras de puntos, pictogramas y recuadros ─────────────────────
FONTS = SETTINGS.templates_dir / "_fonts"


def test_a_picture_is_one_simple_emoji_the_font_has() -> None:
    from app.generators.glyphs import picture_char, picture_svg

    assert picture_char("🍇") == "🍇"
    assert picture_char("✈️") == "✈"  # el selector de variación no cuenta
    for bad in ("", "A", "7", "uva", "🍇🍇", "👩‍👩‍👧", "🇧🇷"):
        assert picture_char(bad) is None, bad
    svg = picture_svg("🐻", FONTS)
    assert svg and svg.startswith("<svg") and "<path d=" in svg
    assert picture_svg("🐻🐻", FONTS) is None


def test_tracing_draws_glyphs_not_text() -> None:
    from app.generators.glyphs import trace_svg

    svg = trace_svg("<b>uva</b>", FONTS, "#C2410C")
    assert "<b>" not in svg and "uva" not in svg  # solo trazos, nunca texto
    assert svg.count('stroke="#C2410C"') >= 3  # la palabra modelo, en tinta
    assert 'fill="#C2410C"' not in svg  # trazo único: líneas, no contornos rellenos
    assert "stroke-dasharray" in svg  # las repeticiones, en puntos


def test_sheets_show_pictures_boxes_and_dotted_letters() -> None:
    from app.generators.printable import render_html

    content = with_pages(
        page(
            "worksheet",
            items=[
                {"text": "Pinte o que começa com N", "pictures": ["⛵", "☁️", "nuvem"]},
                {"text": "Desenhe um ninho", "lines": 4, "space": "box"},
            ],
        ),
        page("tracing", items=[{"text": "uva", "pictures": ["🍇"]}] * 3),
        page(
            "matching",
            items=[{"text": f"P{i}", "match": f"M{i}", "pictures": ["🐱"]} for i in range(4)],
        ),
        page("notes", rows=10),
    )
    html = render_html(content, DEFAULT, ctx("pt-BR"))
    assert html.count('class="card"') == 2  # «nuvem» no es un emoji: se descarta
    assert 'class="draw" style="height: 36mm"' in html
    assert html.count('class="trace-svg"') == 3 * 2  # línea con modelo + pauta vacía
    assert html.count('class="pic-svg"') == 2 + 3 + 4


def test_sheet_n_is_page_n() -> None:
    from app.generators.printable import fitted_pdf
    from app.generators.render import pdf_document

    content = with_pages(*(page("notes", rows=10) for _ in range(3)), page("calendar"))
    with pdf_document(fitted_pdf(content, DEFAULT, ctx())) as doc:
        footers = [doc[i].get_textpage().get_text_range().split()[-1] for i in range(len(doc))]
    assert footers[1:] == ["1", "2", "3", "4"]  # la hoja «cómo usar» no lleva número


def test_a_long_word_still_gets_dotted_repeats() -> None:
    from app.generators.glyphs import trace_svg

    for word in ("DINOSSAURO", "BORBOLETA", "UVA"):
        svg = trace_svg(word, FONTS, "#C2410C")
        letters = len(word)
        dotted = svg.count("stroke-dasharray") - 1  # la línea punteada de la x no cuenta
        assert dotted >= letters, word  # al menos una repetición completa en puntos


def test_solid_pictures_are_drawn_as_outlines_to_color() -> None:
    from app.generators.glyphs import picture_svg

    bear, star = picture_svg("🐻", FONTS), picture_svg("⭐", FONTS)
    assert bear and 'fill="#ffffff"' in bear and "stroke=" in bear  # macizo → contorno
    assert star and 'fill="#1f2937"' in star  # ya es de línea → tal cual


def test_a_26_row_table_fits_one_page() -> None:
    from app.generators.printable import overflowing, render_html
    from app.generators.render import html_to_document

    content = with_pages(
        page(
            "table", columns=["Letra", "Aponta", "Diz o nome", "Diz o som", "Observações"], rows=26
        )
    )
    template = load_template(SETTINGS.templates_dir, "playful-infantil")
    ctx = RenderContext(market="pt-BR", role="main", slug="t", product_name="Kit")
    n = len(content.pages)
    doc = html_to_document(render_html(content, template, ctx, {n: 3}), template.base_dir)
    assert n not in overflowing(doc)


def test_school_stroke_order_and_direction() -> None:
    from app.generators.strokes import letter

    strokes, _ = letter("a")
    assert len(strokes[0]) > 2 and len(strokes[-1]) == 2  # primero la panza, después el palito
    (_, y0), (_, y1) = strokes[-1]
    assert y0 < y1  # el palito, de arriba hacia abajo
    for s in letter("E")[0]:
        if len(s) == 2 and abs(s[1][1] - s[0][1]) < 0.1:
            assert s[0][0] < s[1][0]  # las barras, de izquierda a derecha


def test_accented_capitals_are_composed() -> None:
    from app.generators.strokes import letter

    assert len(letter("Ã")[0]) == len(letter("A")[0]) + 1
    assert len(letter("Ç")[0]) == len(letter("C")[0]) + 1
    assert letter("✿")[0] == []  # lo que no es letra no se dibuja


def test_single_letters_get_start_dots_and_arrows_words_only_dots() -> None:
    from app.generators.glyphs import START, trace_svg

    letters = trace_svg("D d", FONTS, "#C2410C")
    word = trace_svg("DADO", FONTS, "#C2410C")
    assert f'fill="{START}"' in letters and f'stroke="{START}"' in letters  # punto + flecha
    assert f'fill="{START}"' in word and f'stroke="{START}"' not in word  # solo el punto


def test_as_main_product_it_opens_with_the_template_cover_and_keeps_the_sheet_numbers() -> None:
    """Como principal lleva la portada de la plantilla (la de los mockups) en UNA página antes de
    las hojas; como bump o bonus, no. La «Folha N» de las hojas no cambia."""
    from app.generators.render import pdf_page_count

    [bonus] = generate_files(Format.PRINTABLE, PRINTABLE, DEFAULT, ctx())
    main_ctx = RenderContext(
        market="es-LATAM", role="main", slug="pack", product_name="Producto", promise="Promesa"
    )
    [main] = generate_files(Format.PRINTABLE, PRINTABLE, DEFAULT, main_ctx)
    assert pdf_page_count(main.content) == pdf_page_count(bonus.content) + 1
    first = pdf_text(main.content).split("Mis gastos de la semana")[0]
    assert PRINTABLE.title in first and "Producto" in first

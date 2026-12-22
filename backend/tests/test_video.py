"""Videos de motion graphics: reglas del guion, motor, audio, render con ffmpeg y API."""

import io
import wave
from uuid import uuid4

import numpy as np
import pytest
from PIL import Image

from app.ads.render import product_mockup
from app.config import Settings
from app.generators.bump_preview import page_sheets
from app.generators.mockups import cached_mockup
from app.templates_engine.model import load_template
from app.video import rules as video_rules
from app.video.audio import PEAK, SR, soundtrack, wav_bytes
from app.video.engine import (
    DURATION,
    FPS,
    SAFE,
    SCENES,
    SIZES,
    WIPE,
    Look,
    background,
    build_scenes,
    choose_look,
    frame_at,
    render_frames,
    timeline,
    visible_box,
)
from app.video.jobs import photo_source
from app.video.render import preview_frames, probe_seconds, render_video
from app.video.schemas import VideoBenefit, VideoScript
from app.video.style import fonts_from, palette_from
from tests.test_ads_strategy import avatar, brief, service
from tests.test_api_ads import planned_world

SETTINGS = Settings(_env_file=None)
TEMPLATES = SETTINGS.templates_dir
BOLD = load_template(TEMPLATES, "bold-moderno")
USER = uuid4()


def script(**over) -> VideoScript:
    data = {
        "hook_tag": "Si trabajas por chat",
        "hook_lines": ["¿Pedidos perdidos", "entre chats", "y correos?"],
        "hook_highlight": 1,
        "problem_title": "Lo que pasa cuando todo llega por chat:",
        "problems": ["Mensajes que se pierden", "Fechas que se olvidan", "Clientes que esperan"],
        "solution_title": "Existe un método",
        "solution_big": "una sola lista",
        "solution_caption": "Registra cada pedido con responsable y fecha en un solo lugar",
        "benefits_title": "Con el método recibes:",
        "benefits": [
            VideoBenefit(title="El método completo", detail="Paso a paso para ordenarte"),
            VideoBenefit(title="Plantilla de captura", detail="Lista para usar hoy"),
            VideoBenefit(title="Revisión semanal", detail="Para no perder fechas"),
        ],
        "cta_button": "Quiero ordenarme",
        "cta_sub": "Acceso inmediato al comprar",
    }
    return VideoScript(**{**data, **over})


# ───────────────────────────── reglas del guion ─────────────────────────────


def test_a_good_script_passes_and_is_green() -> None:
    assert video_rules.check_script(script(), brief()) == []
    assert video_rules.script_policy(script(), brief(), []).status == "green"


@pytest.mark.parametrize(
    ("over", "fragment"),
    [
        ({"hook_lines": ["Una sola línea"]}, "2 o 3 líneas"),
        ({"hook_lines": ["uno dos tres cuatro cinco", "x"]}, "supera 4 palabras"),
        ({"hook_highlight": 5}, "hook_highlight"),
        ({"problems": ["a", "b"]}, "exactamente 3"),
        ({"cta_button": ""}, "no puede estar vacío"),
        ({"solution_big": "una lista *simple*"}, "asteriscos"),
    ],
)
def test_script_rules_explain_what_to_fix(over: dict, fragment: str) -> None:
    errors = video_rules.check_script(script(**over), brief())
    assert any(fragment in e for e in errors), errors


def test_numbers_not_in_the_brief_are_invented_and_rejected() -> None:
    errors = video_rules.check_script(script(cta_sub="Más de 5000 alumnos"), brief())
    assert any("5000" in e and "no está en el brief" in e for e in errors)
    # el precio real del brief sí se puede mostrar
    assert video_rules.check_script(script(cta_sub="Hoy por USD 12"), brief()) == []


def test_the_video_uses_the_same_meta_policy_light_as_static_ads() -> None:
    risky = script(problems=["¿Estás endeudado otra vez?", "Fechas que se olvidan", "x y z"])
    assert video_rules.script_policy(risky, brief(), []).status == "red"


# ───────────────────────────── estrategia (IA simulada) ─────────────────────────────


def test_the_script_is_retried_until_rules_and_policy_pass() -> None:
    import asyncio

    bad = script(cta_sub="Más de 5000 alumnos")
    svc, llm = service(bad, script())
    result = asyncio.run(
        svc.video_script(
            user_id=USER, brief=brief(), avatar=avatar(), angle_id="mecanismo", proofs=[]
        )
    )
    assert result == script()
    assert len(llm.calls) == 2 and "5000" in llm.calls[1].user  # el error vuelve como feedback


def test_an_unavailable_angle_is_refused_before_calling_the_ai() -> None:
    import asyncio

    svc, llm = service()
    with pytest.raises(ValueError, match="no disponible"):
        asyncio.run(
            svc.video_script(
                user_id=USER,
                brief=brief(price_text=""),
                avatar=avatar(),
                angle_id="oferta",
                proofs=[],
            )  # fmt: skip
        )
    assert llm.calls == []


# ───────────────────────────── motor ─────────────────────────────


def pages(n: int = 3) -> list[Image.Image]:
    shades = ["#FFFFFF", "#F3F6FF", "#FFF6EC"]
    return page_sheets([Image.new("RGB", (800, 1131), shades[i % 3]) for i in range(n)])


def scenes(ratio="9x16", cover=True, sheets=None, look=None):
    cover_png = product_mockup(BOLD, "es-LATAM", "Bandeja Única", "Un método") if cover else None
    book = bundle = None
    if cover_png:
        book = Image.open(io.BytesIO(cached_mockup("book", cover_png))).convert("RGBA")
        bundle = Image.open(io.BytesIO(cached_mockup("bundle", cover_png))).convert("RGBA")
    return build_scenes(
        script(),
        product_name="Bandeja Única: el método para ordenar pedidos",
        pal=palette_from(BOLD),
        fonts=fonts_from(BOLD, TEMPLATES),
        ratio=ratio,
        mockup_book=book,
        mockup_bundle=bundle,
        sheets=sheets,
        look=look,
    )


def test_five_fixed_scenes_aligned_to_the_beat() -> None:
    assert [name for name, _ in SCENES] == ["hook", "problem", "solution", "benefits", "cta"]
    assert all((dur / 0.5).is_integer() for _, dur in SCENES)  # pulsos de 0,5 s a 120 bpm
    assert 15 <= DURATION <= 20


def test_the_hook_is_complete_before_two_seconds() -> None:
    _, built = scenes()
    hook = built[0]
    assert all(el.start + 0.42 <= 2.0 for el in hook.elements)


@pytest.mark.parametrize("ratio", ["9x16", "4x5"])
@pytest.mark.parametrize("look", [Look(), Look("soft", "underline", "side")])
def test_everything_visible_stays_inside_the_safe_zone(ratio: str, look: Look) -> None:
    lay, built = scenes(ratio, sheets=pages(), look=look)
    W, H = SIZES[ratio]
    top, bottom = round(H * SAFE[ratio][0]), round(H * (1 - SAFE[ratio][1]))
    for scene in built:
        for el in scene.elements:
            x0, y0, x1, y1 = visible_box(el.sprite)  # lo que se ve (sin la sombra tenue)
            left = el.cx - el.sprite.width / 2 + x0
            upper = el.cy - el.sprite.height / 2 + y0
            assert upper >= top - 2 and upper + (y1 - y0) <= bottom + 2, (scene.name, ratio)
            assert left >= 0 and left + (x1 - x0) <= W, (scene.name, ratio)


def test_sound_effects_follow_the_animation() -> None:
    _, built = scenes()
    events = timeline(built)
    assert events == sorted(events)
    kinds = [k for _, k in events]
    assert kinds.count("whoosh") == len(SCENES) - 1  # uno antes de cada cambio de escena
    assert (
        kinds.count("thud") == 3 and kinds.count("ding") >= 4
    )  # ✕ problemas, ✓ beneficios + botón
    changes = [3.0, 7.0, 10.5, 14.0]
    whooshes = [t for t, k in events if k == "whoosh"]
    assert whooshes == pytest.approx([c - 0.1 for c in changes])


def test_a_video_without_cover_still_renders_every_scene() -> None:
    frames = preview_frames(
        script(), product_name="Bandeja Única", template=BOLD, templates_dir=TEMPLATES
    )
    assert len(frames) == 5 and all(f.size == SIZES["9x16"] for f in frames)


# ───────────────────────────── audio ─────────────────────────────


def test_the_soundtrack_has_the_exact_length_and_safe_levels() -> None:
    track = soundtrack(DURATION, [(0.1, "pop"), (2.9, "whoosh"), (4.0, "thud"), (8.0, "ding")])
    assert len(track) == int(DURATION * SR)
    assert np.max(np.abs(track)) <= PEAK + 1e-6
    rms_db = 20 * np.log10(np.sqrt(np.mean(track**2)))
    assert -17 <= rms_db <= -13  # alrededor de −15 dB
    with wave.open(io.BytesIO(wav_bytes(2.0, []))) as w:
        assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (2, SR, 2)
        assert w.getnframes() == 2 * SR


# ───────────────────────────── render completo ─────────────────────────────


def test_render_produces_an_mp4_with_matching_video_and_thumbnail() -> None:
    cover = product_mockup(BOLD, "es-LATAM", "Bandeja Única", "Un método")
    result = render_video(
        script(),
        product_name="Bandeja Única",
        template=BOLD,
        templates_dir=TEMPLATES,
        cover_png=cover,
        seed="test",
    )
    assert result.mp4[4:8] == b"ftyp" and result.thumbnail.startswith(b"\x89PNG")
    frames, seconds = probe_seconds(result.mp4)
    assert frames == round(DURATION * FPS) and seconds == pytest.approx(DURATION, abs=0.05)
    assert (result.width, result.height) == (1080, 1920)


# ───────────────────────────── API y job ─────────────────────────────


def test_a_video_is_scripted_once_rendered_and_stored() -> None:
    w, batch_id = planned_world()
    w.llm.responses.append(script())
    body = {"angle": "mecanismo", "avatar": avatar().name}
    response = w.client.post(f"/ads/batches/{batch_id}/videos", json=body)
    assert response.status_code == 202, response.text
    video_id = response.json()["video_id"]
    assert w.client.get(f"/ads/videos/{video_id}/url").status_code == 409  # aún no está
    w.run_worker()
    video = w.videos.rows[video_id]
    assert video["status"] == "ready" and video["policy_status"] == "green"
    assert video["filename"].endswith("_mecanismo_video_9x16_v1.mp4")
    assert w.storage.objects[video["storage_path"]][4:8] == b"ftyp"
    assert video["ad_copy"]["headline"]  # el texto del anuncio sale de un creativo del lote
    urls = w.client.get(f"/ads/videos/{video_id}/url").json()
    assert urls["url"].startswith("https://storage.test/") and urls["thumb_url"]
    # Volver a componer no llama a la IA: reutiliza el guion guardado.
    calls = len(w.llm.calls)
    assert w.client.post(f"/ads/videos/{video_id}/render").status_code == 202
    w.run_worker()
    assert len(w.llm.calls) == calls and w.videos.rows[video_id]["status"] == "ready"


def test_editing_the_script_follows_the_same_rules_without_ai() -> None:
    w, batch_id = planned_world()
    w.llm.responses.append(script())
    body = {"angle": "mecanismo", "avatar": avatar().name}
    video_id = w.client.post(f"/ads/batches/{batch_id}/videos", json=body).json()["video_id"]
    w.run_worker()
    bad = script(cta_sub="Más de 5000 alumnos").model_dump(mode="json")
    response = w.client.put(f"/ads/videos/{video_id}/script", json=bad)
    assert response.status_code == 422 and "5000" in str(response.json())
    good = script(cta_button="Quiero empezar").model_dump(mode="json")
    assert w.client.put(f"/ads/videos/{video_id}/script", json=good).status_code == 200
    assert w.videos.rows[video_id]["script"]["cta_button"] == "Quiero empezar"


def test_video_requests_are_validated_and_private() -> None:
    w, batch_id = planned_world()
    url = f"/ads/batches/{batch_id}/videos"
    assert (
        w.client.post(url, json={"angle": "inexistente", "avatar": avatar().name}).status_code
        == 422
    )
    assert w.client.post(url, json={"angle": "mecanismo", "avatar": "Nadie"}).status_code == 422
    stranger = w.as_user(str(uuid4()))
    body = {"angle": "mecanismo", "avatar": avatar().name}
    assert w.client.post(url, json=body, headers=stranger).status_code == 404
    w.llm.responses.append(script())
    video_id = w.client.post(url, json=body).json()["video_id"]
    assert w.client.get(f"/ads/videos/{video_id}/url", headers=stranger).status_code == 404
    w.run_worker()
    assert w.client.delete(f"/ads/videos/{video_id}", headers=stranger).status_code == 404
    assert w.client.delete(f"/ads/videos/{video_id}").status_code == 204
    assert video_id not in w.videos.rows
    assert not [p for p in w.storage.objects if "/videos/" in p]  # se borran también los archivos


# ───────────────────────────── video más dinámico ─────────────────────────────


def test_the_video_takes_the_curated_photo_of_an_ad_with_the_same_angle() -> None:
    video = {"angle": "dolor", "avatar": "Ana", "ratio": "9x16"}

    def ad(angle, avatar, ratio, path, status="rendered"):
        return {"angle": angle, "avatar": avatar, "ratio": ratio, "base_image_path": path,
                "status": status}  # fmt: skip

    creatives = [
        ad("oferta", "Ana", "9x16", "otro-angulo.jpg"),
        ad("dolor", "Luis", "9x16", "otro-avatar.jpg"),
        ad("dolor", "Ana", "1x1", "cuadrada.jpg"),
        ad("dolor", "Ana", "9x16", "descartada.jpg", status="discarded"),
        ad("dolor", "Ana", "4x5", "la-buena.jpg"),
        ad("dolor", "Ana", "9x16", None),
    ]
    assert photo_source(video, creatives) == "la-buena.jpg"
    # Sin anuncio del ángulo, la foto de otro anuncio del lote (todas son del tema): nunca color.
    assert photo_source(video, creatives[:1]) == "otro-angulo.jpg"
    assert photo_source(video, []) is None


def test_with_a_photo_every_scene_shows_it_with_a_slow_zoom() -> None:
    photo = Image.radial_gradient("L").resize((800, 600)).convert("RGB")
    pal = palette_from(BOLD)
    lay, built = build_scenes(
        script(), product_name="Bandeja Única", pal=pal, fonts=fonts_from(BOLD, TEMPLATES),
        photo=photo,
    )  # fmt: skip
    assert all(s.backdrop is not None for s in built)  # nunca un fondo de un solo color
    hook = built[0]
    base, shapes = background(lay, pal, "s")
    start = frame_at(lay, hook, 0.0, base, [], 0.0)
    end = frame_at(lay, hook, hook.dur - 0.01, base, [], hook.dur)
    corner = (0, lay.H - 120, 120, lay.H)  # sin texto: solo la foto
    assert start.crop(corner).tobytes() != end.crop(corner).tobytes()  # la foto se acerca
    middle = frame_at(lay, built[1], 1.0, base, [], 4.0)
    assert middle.crop(corner).getcolors(1) is None  # el problema también lleva la foto


def test_scenes_change_behind_a_color_wipe() -> None:
    lay, built = scenes()
    pal = palette_from(BOLD)
    frames = list(render_frames(lay, built, pal, "s"))
    cut = round(SCENES[0][1] * FPS)  # primer cuadro de la escena 2
    accent = Image.new("RGB", (1, 1), pal.accent).getpixel((0, 0))
    covered = frames[cut - 1].convert("RGB")
    share = sum(1 for p in covered.resize((54, 96)).get_flattened_data() if p == accent) / (54 * 96)
    assert share > 0.8  # el panel tapa el cambio de escena
    assert (
        frames[cut + round(WIPE * FPS) + 2].convert("RGB").resize((54, 96)).getpixel((27, 90))
        != accent
    )  # y se va enseguida


def test_the_product_breathes_without_growing_out_of_the_safe_zone() -> None:
    lay, built = scenes()
    floating = [el for s in built for el in s.elements if el.float_]
    assert len(floating) == 2  # el libro de la solución y el pack del cierre
    sol = built[2]
    el = next(e for e in sol.elements if e.float_)
    base, _ = background(lay, palette_from(BOLD), "s")
    a = frame_at(lay, sol, el.start + 0.6, base, [], 0)
    b = frame_at(lay, sol, el.start + 1.6, base, [], 0)
    assert a.tobytes() != b.tobytes()  # se mueve


def test_the_hook_lines_enter_word_by_word_in_their_place() -> None:
    _, built = scenes()
    hook = built[0]
    # Línea 0 («¿Pedidos perdidos») y 2 («y correos?») van por palabra; la 1 es la destacada.
    words = [el for el in hook.elements if el.anim == "up"]
    assert len(words) == 4
    first_line = sorted(words[:2], key=lambda el: el.start)
    assert first_line[0].start < first_line[1].start  # una después de la otra
    assert first_line[0].cx < first_line[1].cx  # en orden de lectura
    assert first_line[0].cy == first_line[1].cy  # en la misma línea
    assert sum(1 for el in words if el.sound) == 2  # un solo sonido por línea
    assert all(el.start + 0.42 <= 2.0 for el in hook.elements)


def test_a_long_hook_line_still_finishes_before_two_seconds() -> None:
    long = script(hook_lines=["Pedidos", "perdidos", "en chats correos notas y llamadas"])
    _, built = build_scenes(
        long,
        product_name="X",
        pal=palette_from(BOLD),
        fonts=fonts_from(BOLD, TEMPLATES),
    )
    assert all(el.start + 0.42 <= 2.0 for el in built[0].elements)


def test_the_real_pages_fan_out_from_behind_the_book() -> None:
    lay, built = scenes(sheets=pages())
    sol = built[2]
    fan = [el for el in sol.elements if el.anim == "fan"]
    book = next(el for el in sol.elements if el.float_)
    assert len(fan) == 2
    assert sol.elements.index(fan[-1]) < sol.elements.index(book)  # detrás del libro
    assert fan[0].cx < book.cx < fan[1].cx  # una a cada lado
    assert all(el.from_x == book.cx for el in fan)  # salen del libro
    assert all(el.start > book.start for el in fan)
    base, _ = background(lay, palette_from(BOLD), "s")
    early = frame_at(lay, sol, fan[0].start + 0.05, base, [], 0)
    late = frame_at(lay, sol, fan[1].start + 0.8, base, [], 0)
    assert early.tobytes() != late.tobytes()


def test_without_pages_the_solution_shows_only_the_book() -> None:
    _, built = scenes()
    assert not [el for el in built[2].elements if el.anim == "fan"]


def test_each_video_gets_its_own_look_and_keeps_it() -> None:
    seeds = [str(uuid4()) for _ in range(60)]
    assert len({choose_look(s) for s in seeds}) >= 6
    assert all(choose_look(s) == choose_look(s) for s in seeds)


def test_the_underline_look_keeps_the_key_phrase_readable_on_the_background() -> None:
    _, built = scenes(look=Look(highlight="underline"))
    hook = built[0]
    bars = [el for el in hook.elements if el.anim == "reveal"]
    assert len(bars) == 1 and bars[0].sprite.height == 16  # barra de acento bajo la frase
    phrase = next(el for el in hook.elements if el.anim == "pop" and el.cy < bars[0].cy)
    assert bars[0].cy > phrase.cy + phrase.sprite.height / 2 - 1


def test_the_side_wipe_crosses_from_the_left() -> None:
    seed = next(str(i) for i in range(500) if choose_look(str(i)).wipe == "side")
    lay, built = scenes()
    pal = palette_from(BOLD)
    base, shapes = background(lay, pal, seed)
    scene = built[0]
    half = frame_at(
        lay, scene, scene.dur - WIPE / 3, base, shapes, 0,
        wipe_color=pal.accent, wipe_out=True, wipe_side=True,
    ).convert("RGB")  # fmt: skip
    accent = Image.new("RGB", (1, 1), pal.accent).getpixel((0, 0))
    assert half.getpixel((10, lay.H // 2)) == accent  # cubre desde la izquierda


def test_without_any_ad_photo_the_video_fetches_one_of_the_topic() -> None:
    """Ningún anuncio del lote tiene foto todavía: el video pide una del tema con la escena de
    un anuncio del mismo ángulo (no sale con fondo de un solo color)."""
    import asyncio
    from types import SimpleNamespace

    from app.video.jobs import video_photo
    from tests.test_ads_images import Fake, make_router

    w, batch_id = planned_world()
    batch = w.batches.rows[batch_id]
    creatives = list(w.creatives.rows.values())
    provider = Fake("a")
    router, storage, *_ = make_router(provider)
    deps = SimpleNamespace(images=router, creatives=w.creatives, storage=storage)
    video = {"id": "v1", "angle": creatives[0]["angle"], "avatar": "x", "ratio": "9x16"}
    image = asyncio.run(video_photo(deps, batch, video, creatives))
    assert image is not None and provider.calls == 1
    assert provider.requests[0].aspect == "9:16"
    assert provider.requests[0].keywords == tuple(creatives[0]["copy"]["stock_keywords"])


def test_over_a_photo_the_video_text_stays_readable_even_on_white_paper() -> None:
    """Con foto, el fondo del video es la marca oscurecida (no el naranja de la marca) y el
    velo se calcula por foto: texto con contraste AAA aun sobre papel blanco."""
    from app.generators.cover_image import contrast, hex_rgb, luminance
    from app.video.engine import veiled_photo

    pal = palette_from(BOLD, photo=True)
    lum = lambda h: luminance(hex_rgb(h))  # noqa: E731
    assert contrast(lum(pal.text), lum(pal.bg)) >= 7.0
    paper = Image.new("RGB", (800, 1400), (245, 245, 240))
    lay, _ = build_scenes(
        script(), product_name="Bandeja Única", pal=pal, fonts=fonts_from(BOLD, TEMPLATES),
        photo=paper,
    )  # fmt: skip
    backdrop = veiled_photo(paper, lay, pal).convert("RGB")
    behind = luminance(backdrop.getpixel((lay.W // 2, lay.H // 2)))
    assert contrast(lum(pal.text), behind) >= 7.0


def test_the_brand_mark_gets_its_own_band_at_the_top_of_every_scene() -> None:
    """Como en las imágenes, el video lleva el logo y nombre del usuario: en una esquina fija de
    arriba, dentro de la zona segura de Meta, y el contenido de cada escena empieza debajo."""
    from app.brand import Brand, video_mark_size
    from app.video.render import MARK_GAP, brand_mark

    pal = palette_from(BOLD)
    mark_h, margin = video_mark_size(*SIZES["9x16"])
    reserve = margin + mark_h + MARK_GAP
    plain, _ = build_scenes(script(), product_name="X", pal=pal, fonts=fonts_from(BOLD, TEMPLATES))
    lay, built = build_scenes(
        script(), product_name="X", pal=pal, fonts=fonts_from(BOLD, TEMPLATES), reserve_top=reserve
    )
    assert lay.top == plain.top + reserve  # el contenido baja lo justo
    badge, (x, y) = brand_mark(lay, built, pal, "s", Brand(name="Mi Marca"))
    assert y == plain.top + margin  # dentro de la zona segura de Meta (14 % arriba)
    assert y + badge.height + MARK_GAP <= lay.top  # y nunca encima del contenido
    assert brand_mark(lay, built, pal, "s", None) is None  # sin marca, video como siempre

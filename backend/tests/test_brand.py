"""Marca del usuario: logo sin fondo blanco, ajustes en Storage y marca de agua que no tapa nada."""

import io

from PIL import Image, ImageDraw

from app.brand import (
    Brand,
    InvalidLogo,
    alt_logo_path,
    apply_watermark,
    logo_path,
    process_logo,
    watermark_bytes,
)
from tests.test_api_cover import IMAGE_HEADERS
from tests.test_pipeline import USER
from tests.test_remodel import World


def logo_on_white(fmt: str = "JPEG") -> bytes:
    """Un logo «app»: cuadrado redondeado de color sobre blanco, con blanco adentro (un libro)."""
    image = Image.new("RGB", (600, 600), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((100, 100, 500, 500), radius=80, fill="#38bdf8")
    draw.rectangle((220, 220, 380, 330), fill="white")  # blanco DENTRO del logo
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


def test_the_white_background_goes_but_the_white_inside_the_logo_stays() -> None:
    logo = Image.open(io.BytesIO(process_logo(logo_on_white())))
    assert logo.mode == "RGBA"
    assert logo.size[0] < 600  # recortado a lo visible
    alpha = logo.getchannel("A")
    assert alpha.getpixel((0, 0)) < 40  # la esquina (fondo blanco) es transparente
    center = (logo.width // 2, logo.height // 2 - 20)
    assert alpha.getpixel(center) == 255  # el blanco interior sigue opaco
    assert logo.getpixel(center)[:3] == (255, 255, 255)


def test_a_logo_with_transparency_is_kept_as_is() -> None:
    image = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(image).ellipse((50, 50, 250, 250), fill=(255, 255, 255, 255))  # logo BLANCO
    out = io.BytesIO()
    image.save(out, "PNG")
    logo = Image.open(io.BytesIO(process_logo(out.getvalue())))
    assert logo.getchannel("A").getpixel((logo.width // 2, logo.height // 2)) == 255


def test_bad_logos_are_rejected_with_a_message() -> None:
    for raw in (b"", b"no es una imagen", logo_on_white()[:100]):
        try:
            process_logo(raw)
        except InvalidLogo as exc:
            assert str(exc)
        else:
            raise AssertionError("debió rechazarse")
    small = io.BytesIO()
    Image.new("RGB", (60, 60), "red").save(small, "PNG")
    try:
        process_logo(small.getvalue())
    except InvalidLogo as exc:
        assert "chico" in str(exc)


def busy_top_image() -> Image.Image:
    """Mucho detalle arriba (texto) y en el centro (producto); las esquinas de abajo, lisas."""
    image = Image.new("RGB", (1000, 1000), "#1e3a8a")
    draw = ImageDraw.Draw(image)
    for y in range(40, 300, 12):
        draw.line((40, y, 960, y), fill="white", width=3)
    draw.rectangle((300, 350, 700, 800), fill="white", outline="black", width=8)
    for x in range(500, 1000, 9):  # rayas finas en la esquina de abajo a la derecha
        draw.line((x, 850, x, 1000), fill="#fde047", width=2)
    return image


def test_the_watermark_goes_to_the_quietest_corner() -> None:
    logo = Image.open(io.BytesIO(process_logo(logo_on_white())))
    brand = Brand(name="Mi Marca", logo=logo)
    base = busy_top_image()
    marked = apply_watermark(base, brand)
    diff = [
        (x, y)
        for x in range(0, 1000, 10)
        for y in range(0, 1000, 10)
        if marked.getpixel((x, y)) != base.getpixel((x, y))
    ]
    assert diff, "la marca no se estampó"
    xs, ys = [p[0] for p in diff], [p[1] for p in diff]
    assert min(ys) > 800 and max(xs) < 500  # abajo a la izquierda: la única esquina lisa


def test_the_watermark_respects_the_safe_zone() -> None:
    brand = Brand(name="Mi Marca")
    base = Image.new("RGB", (1080, 1920), "#0f172a")
    marked = apply_watermark(base, brand, safe=(0.06, 0.14, 0.06, 0.35))
    rows = [y for y in range(0, 1920, 8) if marked.getpixel((540, y)) != base.getpixel((540, y))]
    changed = [
        y
        for y in range(0, 1920, 8)
        for x in range(0, 1080, 8)
        if marked.getpixel((x, y)) != base.getpixel((x, y))
    ]
    assert changed and max(changed) < 1920 * (1 - 0.35)  # nunca bajo los botones de Reels
    assert min(changed) > 0 or rows


def test_without_brand_nothing_changes() -> None:
    raw = io.BytesIO()
    Image.new("RGB", (400, 400), "red").save(raw, "JPEG")
    assert watermark_bytes(raw.getvalue(), None) == raw.getvalue()
    assert watermark_bytes(raw.getvalue(), Brand(name="X", watermark=False)) == raw.getvalue()


def test_brand_api_saves_name_logo_and_switch() -> None:
    w = World()
    c = w.client
    empty = c.get("/brand").json()
    assert empty == {
        "name": "",
        "watermark": True,
        "style": "color",
        "logo_url": None,
        "alt_logo_url": None,
    }

    saved = c.put("/brand", json={"name": "  Info   Hub ", "watermark": True}).json()
    assert saved["name"] == "Info Hub"

    up = c.post("/brand/logo", content=logo_on_white(), headers=IMAGE_HEADERS)
    assert up.status_code == 200 and up.json()["logo_url"]
    stored = w.deps.storage.objects[logo_path(USER)]
    assert Image.open(io.BytesIO(stored)).mode == "RGBA"

    bad = c.post("/brand/logo", content=b"no", headers=IMAGE_HEADERS)
    assert bad.status_code == 422

    off = c.put("/brand", json={"name": "Info Hub", "watermark": False}).json()
    assert off["watermark"] is False
    assert c.put("/brand", json={"name": "x", "otro": 1}).status_code == 422

    gone = c.delete("/brand/logo").json()
    assert gone["logo_url"] is None


def test_the_mono_style_is_a_real_watermark_without_colours() -> None:
    logo = Image.open(io.BytesIO(process_logo(logo_on_white())))
    base = Image.new("RGB", (1000, 1000), "#7c2d12")
    marked = apply_watermark(base, Brand(name="Mi Marca", logo=logo, style="mono"))
    changed = [
        marked.getpixel((x, y))
        for x in range(0, 1000, 4)
        for y in range(0, 1000, 4)
        if marked.getpixel((x, y)) != base.getpixel((x, y))
    ]
    assert changed
    # Sin el celeste del logo: todo lo estampado es gris/blanco mezclado con el fondo.
    for r, _g, b in changed:
        assert not (b > r + 20)  # el fondo es rojizo; un azul delataría el color del logo
    # Translúcida: nunca llega a blanco puro.
    assert max(sum(p) for p in changed) < 3 * 250


def test_brand_api_saves_the_watermark_style() -> None:
    c = World().client
    assert c.get("/brand").json()["style"] == "color"
    assert c.put("/brand", json={"name": "X", "style": "mono"}).json()["style"] == "mono"
    assert c.put("/brand", json={"name": "X", "style": "neon"}).status_code == 422


def test_the_second_image_is_saved_apart_and_used_by_the_mono_watermark() -> None:
    w = World()
    c = w.client
    assert c.get("/brand").json()["alt_logo_url"] is None
    up = c.post("/brand/logo/alt", content=logo_on_white(), headers=IMAGE_HEADERS)
    assert up.status_code == 200 and up.json()["alt_logo_url"] and up.json()["logo_url"] is None
    assert alt_logo_path(USER) in w.deps.storage.objects
    assert c.post("/brand/logo/alt", content=b"no", headers=IMAGE_HEADERS).status_code == 422
    assert c.delete("/brand/logo/alt").json()["alt_logo_url"] is None


def test_mono_uses_the_second_image_when_there_is_one() -> None:
    main = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(main).rectangle((0, 0, 299, 299), fill=(255, 0, 0, 255))  # cuadrado lleno
    alt = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(alt).ellipse((0, 0, 299, 299), fill=(120, 120, 120, 255))  # círculo
    base = Image.new("RGB", (800, 800), "black")
    only_main = apply_watermark(base, Brand(logo=main, style="mono"), corner="bottom-right")
    with_alt = apply_watermark(
        base, Brand(logo=main, alt_logo=alt, style="mono"), corner="bottom-right"
    )
    assert only_main.tobytes() != with_alt.tobytes()
    # El color nunca usa la segunda imagen.
    color = apply_watermark(base, Brand(logo=main), corner="bottom-right")
    color_alt = apply_watermark(base, Brand(logo=main, alt_logo=alt), corner="bottom-right")
    assert color.tobytes() == color_alt.tobytes()

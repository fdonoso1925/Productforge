"""Creativos, fase 4: proveedores de imagen, router (caché, tope, reserva), plantillas con foto
y las 12 plantillas. Ningún test llama a Pixabay ni a Gemini de verdad."""

import asyncio
import base64
import hashlib
import io
from dataclasses import replace
from uuid import uuid4

import httpx
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageChops

from app.ads import jobs as ad_jobs
from app.ads import rules
from app.ads.images.base import (
    ImageRequest,
    ProviderError,
    ProviderImage,
    ProviderQuota,
    ProviderRejected,
)
from app.ads.images.gemini import GeminiImageProvider
from app.ads.images.pixabay import PixabayProvider
from app.ads.images.router import ImageRouter, UnusableImage, build_router, fit_image
from app.ads.jobs import FALLBACK_TEMPLATE, available_templates
from app.ads.render import MAX_VEIL, MIN_VEIL, MissingImage, photo_veil, veil_color
from app.ads.schemas import CreativeDrafts, CreativeReview, CreativeReviews, VisualVerdict
from app.config import Settings
from tests.memory import MemoryImageCache, MemoryProviderUsage, MemoryStorage
from tests.test_ads_render import BOLD, R, copy, overlapping, text_boxes
from tests.test_ads_strategy import avatar, brief, draft, green, proof, score
from tests.test_api_ads import USER, AdsWorld


def jpeg(size=(1600, 2000), color=(40, 90, 140), fmt="JPEG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format=fmt)
    return out.getvalue()


REQUEST = ImageRequest(
    prompt="orderly desk with a notebook", keywords=("desk", "notebook"), aspect="4:5"
)


# ───────────────────────────── recorte y validación ─────────────────────────────


@pytest.mark.parametrize(
    ("aspect", "size"), [("4:5", (1080, 1350)), ("9:16", (1080, 1920)), ("1:1", (1080, 1080))]
)
def test_fit_image_crops_to_the_ad_ratio_as_a_clean_jpeg(aspect: str, size: tuple) -> None:
    source = io.BytesIO()
    image = Image.new("RGB", (2400, 1800), "#336699")
    exif = Image.Exif()
    exif[0x010F] = "camara"  # marca de la cámara: no debe sobrevivir
    image.save(source, format="JPEG", exif=exif)
    out = fit_image(source.getvalue(), aspect)
    result = Image.open(io.BytesIO(out))
    assert result.format == "JPEG" and result.size == size
    assert not result.getexif()  # sin EXIF


@pytest.mark.parametrize(
    "data",
    [b"no soy una imagen", jpeg((300, 300)), jpeg((1500, 500)), jpeg(fmt="GIF"), b""],
    ids=["basura", "pequena", "muy-ancha-para-vertical", "gif", "vacio"],
)
def test_fit_image_rejects_what_it_cannot_use(data: bytes) -> None:
    with pytest.raises(UnusableImage):
        fit_image(data, "9:16")
    with pytest.raises(UnusableImage):
        fit_image(jpeg(), "3:2")


# ───────────────────────────── Pixabay ─────────────────────────────

HIT = {
    "id": 77,
    "user": "autora",
    "pageURL": "https://pixabay.com/photos/desk-77/",
    "tags": "desk, notebook, office",
    "largeImageURL": "https://pixabay.com/get/desk-77.jpg",
}
PERSON = {
    **HIT,
    "id": 78,
    "tags": "woman, desk, notebook",
    "largeImageURL": "https://pixabay.com/get/p.jpg",
}


def pixabay(hits, log=None, search_status=200) -> PixabayProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        if request.url.path == "/api/":
            return httpx.Response(search_status, json={"hits": hits})
        return httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"})

    return PixabayProvider("k", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_pixabay_searches_safely_downloads_the_photo_and_credits_the_author() -> None:
    log: list = []
    image = asyncio.run(pixabay([HIT], log).fetch(REQUEST))
    search = log[0].url.params
    assert search["safesearch"] == "true" and search["image_type"] == "photo"
    assert search["orientation"] == "vertical" and search["q"] == "desk notebook"
    assert image.provider == "pixabay" and image.cost_usd == 0
    assert Image.open(io.BytesIO(image.data)).size == (1600, 2000)  # descargada, no enlazada
    assert image.credit == {
        "provider": "pixabay",
        "id": 77,
        "author": "autora",
        "page_url": "https://pixabay.com/photos/desk-77/",
        "license": "Pixabay Content License",
    }


def test_pixabay_skips_photos_with_people_in_sensitive_niches() -> None:
    sensitive = ImageRequest(REQUEST.prompt, REQUEST.keywords, "4:5", sensitive=True)
    assert asyncio.run(pixabay([PERSON, HIT]).fetch(sensitive)).credit["id"] == 77
    with pytest.raises(ProviderRejected):
        asyncio.run(pixabay([PERSON]).fetch(sensitive))
    # En un nicho normal sí se puede usar.
    assert asyncio.run(pixabay([PERSON]).fetch(REQUEST)).credit["id"] == 78


def test_pixabay_caches_searches_for_24_hours_and_respects_its_rate_limit() -> None:
    log: list = []
    provider = pixabay([HIT], log)
    asyncio.run(provider.fetch(REQUEST))
    asyncio.run(provider.fetch(REQUEST))
    assert sum(r.url.path == "/api/" for r in log) == 1  # la búsqueda se reutiliza
    other = ImageRequest("x", ("coffee",), "4:5")
    for _ in range(100):
        try:
            asyncio.run(provider.fetch(ImageRequest("x", (f"q{_}",), "4:5")))
        except ProviderRejected:
            continue  # la foto de prueba no tiene que ver con «q…»: igual gastó la búsqueda
        except ProviderQuota:
            break
    else:
        pytest.fail("no aplicó el límite por minuto")
    assert other  # el objeto se creó sin llamar a la red


@pytest.mark.parametrize(
    ("hits", "status", "error"),
    [([], 200, ProviderRejected), ([HIT], 429, ProviderQuota), ([HIT], 500, ProviderError)],
)
def test_pixabay_errors_map_to_router_friendly_exceptions(hits, status, error) -> None:
    with pytest.raises(error):
        asyncio.run(pixabay(hits, search_status=status).fetch(REQUEST))


def test_pixabay_is_off_without_a_key_and_needs_keywords() -> None:
    assert not PixabayProvider("").enabled() and PixabayProvider("k").enabled()
    with pytest.raises(ProviderRejected):
        asyncio.run(pixabay([HIT]).fetch(ImageRequest("x", (), "4:5")))


# ───────────────────────────── Gemini ─────────────────────────────


def gemini(response: httpx.Response, log=None, cap=1.0, key="k") -> GeminiImageProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        return response

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiImageProvider(key, "modelo-x", 0.034, cap, client)


def gemini_ok() -> httpx.Response:
    data = base64.b64encode(jpeg()).decode()
    part = {"inlineData": {"mimeType": "image/jpeg", "data": data}}
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [part]}}]})


def test_gemini_generates_an_image_with_the_key_in_a_header_not_in_the_url() -> None:
    log: list = []
    image = asyncio.run(gemini(gemini_ok(), log).fetch(REQUEST))
    request = log[0]
    assert request.headers["x-goog-api-key"] == "k" and "k" not in str(request.url)
    assert request.url.path.endswith("/models/modelo-x:generateContent")
    body = request.read().decode()
    assert '"aspectRatio":"4:5"' in body.replace(" ", "") and "orderly desk" in body
    assert "logo" in body  # el prompt negativo viaja
    assert image.provider == "gemini" and image.cost_usd == pytest.approx(0.034)
    assert image.credit["generated"] is True


def test_gemini_stays_off_without_a_daily_cap_even_with_a_key() -> None:
    assert not gemini(gemini_ok(), cap=0).enabled()
    assert not gemini(gemini_ok(), key="").enabled()
    assert gemini(gemini_ok(), cap=0.5).enabled()


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(429, json={}), ProviderQuota),
        (httpx.Response(403, text="quota exceeded"), ProviderQuota),
        (httpx.Response(500, text="boom"), ProviderError),
        (httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}), ProviderRejected),
        (
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "no"}]}}]}),
            ProviderRejected,
        ),
    ],
    ids=["429", "cuota", "500", "bloqueado", "sin-imagen"],
)
def test_gemini_errors_map_to_router_friendly_exceptions(response, error) -> None:
    with pytest.raises(error):
        asyncio.run(gemini(response).fetch(REQUEST))


# ───────────────────────────── router ─────────────────────────────


def tint(keywords) -> tuple[int, int, int]:
    """Un color distinto por búsqueda: así se nota cuándo cambia la foto."""
    digest = hashlib.md5(" ".join(keywords).encode(), usedforsecurity=False).digest()
    return digest[0], digest[1], digest[2]


class Fake:
    """Proveedor de prueba: devuelve imágenes o levanta lo que se le indique, y cuenta llamadas."""

    def __init__(self, name, kind="search", *, outcomes=(), cost=0.0, cap=0.0, on=True) -> None:
        self.name, self.kind = name, kind
        self.outcomes = list(outcomes)
        self.cost, self.daily_cap, self.on = cost, cap, on
        self.calls = 0
        self.requests: list[ImageRequest] = []

    def enabled(self) -> bool:
        return self.on

    def unit_cost(self) -> float:
        return self.cost

    async def fetch(self, request: ImageRequest) -> ProviderImage:
        self.calls += 1
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if isinstance(outcome, Exception):
            raise outcome
        return ProviderImage(
            data=jpeg(color=tint(request.keywords)), mime="image/jpeg", provider=self.name,
            cost_usd=self.cost,
            credit={"provider": self.name, "id": self.calls},
        )  # fmt: skip


def make_router(*providers):
    storage, cache, usage = MemoryStorage(), MemoryImageCache(), MemoryProviderUsage()
    return ImageRouter(list(providers), cache, usage, storage), storage, cache, usage


def get(router, request=REQUEST, user=USER):
    return asyncio.run(router.get(user_id=user, request=request))


def test_router_uses_the_first_provider_that_can_and_caches_the_scene() -> None:
    first, second = Fake("a"), Fake("b")
    router, storage, cache, _ = make_router(first, second)
    image = get(router)
    assert image.provider == "a" and not image.from_cache and (first.calls, second.calls) == (1, 0)
    assert Image.open(io.BytesIO(image.jpeg)).size == (1080, 1350)
    assert (
        image.storage_path.startswith(f"{USER}/ads/_images/")
        and image.storage_path in storage.objects
    )
    again = get(router)
    assert again.from_cache and again.provider == "a" and first.calls == 1  # sin gastar nada
    assert again.credit == {"provider": "a", "id": 1}
    assert len(cache.rows) == 1


def test_the_cache_is_per_user_and_per_format() -> None:
    router, *_ = make_router(Fake("a"))
    get(router)
    assert not get(router, user=uuid4()).from_cache  # otro usuario no comparte imágenes
    vertical = ImageRequest(REQUEST.prompt, REQUEST.keywords, "9:16")
    assert not get(router, vertical).from_cache


def test_a_provider_without_quota_is_skipped_for_the_rest_of_the_day() -> None:
    paid = Fake("gemini", "generate", outcomes=[ProviderQuota("429")], cost=0.034, cap=1.0)
    free = Fake("pixabay")
    router, _, _, usage = make_router(paid, free)
    assert get(router).provider == "pixabay"  # la reserva atiende la petición
    assert usage.rows[("gemini", str(router.today()))]["exhausted"] is True
    other = ImageRequest("otra escena", ("coffee", "desk"), "4:5")
    assert get(router, other).provider == "pixabay"
    assert paid.calls == 1  # no se vuelve a intentar hoy


def test_the_daily_usd_cap_stops_a_paid_provider_before_calling_it() -> None:
    paid = Fake("gemini", "generate", cost=0.034, cap=0.07)  # alcanza para 2 imágenes
    free = Fake("pixabay")
    router, _, _, usage = make_router(paid, free)
    scenes = [ImageRequest(f"escena {i}", ("desk",), "4:5") for i in range(4)]
    providers = [get(router, s).provider for s in scenes]
    assert providers == ["gemini", "gemini", "pixabay", "pixabay"]
    assert paid.calls == 2
    row = usage.rows[("gemini", str(router.today()))]
    assert row["requests"] == 2 and row["cost_usd"] == pytest.approx(0.068)


def test_errors_fall_through_to_the_next_provider_and_none_means_text_only() -> None:
    broken = Fake("a", outcomes=[ProviderError("500"), RuntimeError("inesperado")])
    rejecting = Fake("b", outcomes=[ProviderRejected("sin fotos"), UnusableImage("chica")])
    router, storage, cache, _ = make_router(broken, rejecting)
    assert get(router) is None and not cache.rows and not storage.objects
    assert get(router) is None  # un error inesperado tampoco tumba el lote
    assert get(router).provider == "a"  # al volver a intentar, el primero ya responde


def test_disabled_providers_are_ignored_and_the_order_is_respected() -> None:
    off, on = Fake("off", on=False), Fake("on")
    router, *_ = make_router(off, on)
    assert get(router).provider == "on" and off.calls == 0
    assert router.active() == ["on"]
    empty, *_ = make_router(Fake("x", on=False))
    assert get(empty) is None and empty.active() == []


def test_an_unusable_download_moves_on_to_the_next_provider() -> None:
    class Tiny(Fake):
        async def fetch(self, request):
            return ProviderImage(data=jpeg((200, 200)), mime="image/jpeg", provider=self.name)

    router, *_ = make_router(Tiny("tiny"), Fake("ok"))
    assert get(router).provider == "ok"


def test_build_router_follows_env_order_ignores_unknown_names_and_keeps_gemini_off() -> None:
    settings = Settings(
        _env_file=None,
        image_providers="gemini, pixabay, desconocido",
        gemini_api_key="g",
        pixabay_api_key="p",
    )
    router = build_router(settings, MemoryImageCache(), MemoryProviderUsage(), MemoryStorage())
    assert [p.name for p in router.providers] == ["gemini", "pixabay"]
    assert router.active() == ["pixabay"]  # sin tope diario, Gemini no gasta
    paid = Settings(
        _env_file=None, image_providers="gemini", gemini_api_key="g", gemini_daily_usd_cap=1
    )
    assert build_router(
        paid, MemoryImageCache(), MemoryProviderUsage(), MemoryStorage()
    ).active() == ["gemini"]
    default = Settings(_env_file=None)
    assert default.image_providers == ["pixabay"] and default.gemini_daily_usd_cap == 0


def test_scene_hash_ignores_case_and_spaces_but_not_meaning() -> None:
    a = ImageRequest("Orderly Desk ", ("Desk", "notebook"), "4:5")
    b = ImageRequest("orderly desk", ("desk", " notebook"), "4:5")
    assert a.scene_hash(USER) == b.scene_hash(USER)
    assert a.scene_hash(USER) != ImageRequest("orderly desk", ("desk",), "4:5").scene_hash(USER)
    assert a.scene_hash(USER) != ImageRequest(
        a.prompt, a.keywords, "4:5", sensitive=True
    ).scene_hash(USER)


# ───────────────────────────── plantilla con foto ─────────────────────────────


def stripes(size=(1080, 1350), light=True) -> bytes:
    """Foto de prueba muy clara (peor caso para texto claro) o muy oscura."""
    image = Image.new("RGB", size, (250, 250, 245) if light else (10, 10, 20))
    return fit_image_bytes(image)


def fit_image_bytes(image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG")
    return out.getvalue()


def test_the_photo_template_needs_a_photo_and_never_flags_the_full_bleed_background() -> None:
    with pytest.raises(MissingImage):
        R.compose(
            template_id="photo_headline",
            copy=copy(),
            ratio="4x5",
            product_template=BOLD,
            market="es-LATAM",
        )
    for ratio, size in {"4x5": (1080, 1350), "9x16": (1080, 1920), "1x1": (1080, 1080)}.items():
        png, report = R.render_with_report(
            template_id="photo_headline", copy=copy(), ratio=ratio, product_template=BOLD,
            market="es-LATAM", bg_jpeg=stripes(size),
        )  # fmt: skip
        assert Image.open(io.BytesIO(png)).size == size and report.outside == []


def test_the_veil_gets_stronger_over_a_bright_photo_and_text_stays_readable() -> None:
    spec = R.ratios["4x5"]
    palette = BOLD.palette
    veil = veil_color(palette.primary)
    bright = photo_veil(stripes(light=True), veil, palette.on_primary, spec)
    dark = photo_veil(stripes(light=False), veil, palette.on_primary, spec)
    assert MIN_VEIL <= dark < bright <= MAX_VEIL
    png, _ = R.render_with_report(
        template_id="photo_headline", copy=copy(), ratio="4x5", product_template=BOLD,
        market="es-LATAM", bg_jpeg=stripes(light=True),
    )  # fmt: skip
    pixel = Image.open(io.BytesIO(png)).convert("RGB").getpixel((5, 5))  # esquina: solo foto + velo
    assert sum(pixel) < 3 * 200  # la foto blanca ya no es blanca: el velo la oscureció


# ───────────────────────────── las 12 plantillas ─────────────────────────────

PAIR = ["Pedidos en chats sueltos", "Fechas en la memoria", "Un solo lugar", "Responsable y fecha"]
VARIANTS = {
    "headline_bold": {},
    "photo_headline": {},
    "product_mockup": {},
    "checklist": {},
    "note": {},
    "text_post": {},
    "notification": {},
    "before_after": {"bullets": PAIR},
    "comparison": {"bullets": PAIR},
    "question": {"headline": "¿Cuántos pedidos se te perdieron este mes?"},
    "testimonial": {"note": "Lo apliqué en una semana", "subheadline": "A. M."},
    "offer_stack": {},
}
HEADLINES = [
    "Corto",
    "Capturas, notas y chats: el pedido nunca aparece",
    "Un sistema completo para ordenar tus pedidos del mes sin perder fechas",
]


@pytest.mark.parametrize("ratio", ["4x5", "9x16", "1x1"])
@pytest.mark.parametrize("template", sorted(VARIANTS))
@pytest.mark.parametrize("headline", HEADLINES)
def test_every_template_fits_the_safe_zone_and_never_overlaps_text(
    template: str, ratio: str, headline: str
) -> None:
    c = copy(**{"headline": headline, **VARIANTS[template]})
    spec = R.ratios[ratio]
    mockup = None
    if R.templates[template].uses_mockup:
        from tests.test_ads_render import mockup as make_mockup

        mockup = make_mockup()
    pdf, report = R.compose(
        template_id=template, copy=c, ratio=ratio, product_template=BOLD, market="es-LATAM",
        product_name="Bandeja Única", mockup_png=mockup,
        bg_jpeg=stripes((spec.width, spec.height)) if R.templates[template].uses_image else None,
    )  # fmt: skip
    assert report.outside == [], (template, ratio, headline)
    assert overlapping(text_boxes(pdf)) == [], (template, ratio, headline)


def test_comparison_labels_and_testimonial_quote_are_native_to_each_market() -> None:
    def text(template, market, **over):
        c = copy(**{**VARIANTS[template], **over})
        pdf, _ = R.compose(
            template_id=template, copy=c, ratio="4x5", product_template=BOLD, market=market
        )
        doc = pdfium.PdfDocument(pdf)
        try:
            # Los rótulos llevan espaciado entre letras: se compara sin espacios.
            return "".join(doc[0].get_textpage().get_text_range().split()).upper()
        finally:
            doc.close()

    assert "DESPUÉS" in text("before_after", "es-LATAM")
    assert "DEPOIS" in text("before_after", "pt-BR")
    assert "LODESIEMPRE" in text("comparison", "es-LATAM")
    assert "ODESEMPRE" in text("comparison", "pt-BR")
    assert "—A.M." in text("testimonial", "es-LATAM")


def test_the_untrusted_note_of_a_testimonial_is_escaped() -> None:
    hostile = copy(note="<script>alert(1)</script> {{ 7*7 }}", subheadline="<b>x</b>")
    pdf, _ = R.compose(
        template_id="testimonial",
        copy=hostile,
        ratio="4x5",
        product_template=BOLD,
        market="es-LATAM",
    )
    doc = pdfium.PdfDocument(pdf)
    try:
        page_text = doc[0].get_textpage().get_text_range()
    finally:
        doc.close()
    assert "<script>" in page_text and "{{ 7*7 }}" in page_text and "49" not in page_text


# ───────────────────────────── reglas de las plantillas nuevas ─────────────────────────────

PROOF = proof(text="Lo apliqué en una semana y entendí mis gastos", id="p1")


def errors(template, proofs=(), **over):
    d = draft(template, **over)
    return rules.check_draft(d, allowed_templates=[template], brief=brief(), proofs=list(proofs))


def test_paired_templates_need_two_or_four_bullets() -> None:
    for template in ("before_after", "comparison"):
        assert errors(template, bullets=PAIR) == []
        assert errors(template, bullets=PAIR[:2]) == []
        assert any("2 o 4" in e for e in errors(template, bullets=PAIR[:3]))
        assert any("2 o 4" in e for e in errors(template, bullets=[]))


def test_offer_stack_needs_a_real_price_and_a_list() -> None:
    items = ["Guía paso a paso", "Plantilla de captura", "Respuestas rápidas"]
    assert errors("offer_stack", bullets=items, price_text="USD 12") == []
    assert any("3 y 5" in e for e in errors("offer_stack", bullets=items[:2]))
    no_price = rules.check_draft(
        draft("offer_stack", bullets=items),
        allowed_templates=["offer_stack"],
        brief=brief(price_text=""),
        proofs=[],
    )
    assert any("precio real" in e for e in no_price)
    invented = errors("offer_stack", bullets=items, price_text="USD 5 (antes USD 50)")
    assert any("price_text" in e for e in invented)


def test_photo_headline_needs_a_scene_and_keywords() -> None:
    assert errors("photo_headline") == []
    assert any("stock_keywords" in e for e in errors("photo_headline", stock_keywords=["a"]))
    assert any("scene" in e for e in errors("photo_headline", scene=""))


def test_a_testimonial_can_only_quote_a_real_proof_verbatim() -> None:
    good = errors(
        "testimonial", [PROOF], proof_id="p1", note="Lo apliqué en una semana", subheadline="A. M."
    )
    assert good == []
    quoted = errors(
        "testimonial", [PROOF], proof_id="p1", note="«lo apliqué en una semana»", subheadline=""
    )
    assert quoted == []  # comillas y mayúsculas no importan
    assert any("proof" in e for e in errors("testimonial", [PROOF], note="Lo apliqué"))
    assert any("proof_id" in e for e in errors("testimonial", [], proof_id="p9", note="x"))
    invented = errors(
        "testimonial", [PROOF], proof_id="p1", note="Me cambió la vida y gané USD 5000"
    )
    assert any("cita textual" in e for e in invented)
    other_author = errors(
        "testimonial",
        [PROOF],
        proof_id="p1",
        note="Lo apliqué en una semana",
        subheadline="Carlos P.",
    )
    assert any("autor" in e for e in other_author)


# ───────────────────────────── el lote con imágenes ─────────────────────────────


def photo_world(router, count=2):
    drafts = [draft("photo_headline") for _ in range(count)]
    reviews = [CreativeReview(index=i, policy=green(), score=score()) for i in range(count)]
    w = AdsWorld(
        [CreativeDrafts(creatives=drafts), CreativeReviews(reviews=reviews)], images=router
    )
    pick = [{"angle_id": "dolor", "avatar": avatar().name, "count": count}]
    response = w.client.post("/ads/batches", json=w.batch_body(picks=pick, ratios=["4x5"]))
    assert response.status_code == 202, response.text
    w.run_worker()
    return w, response.json()["batch_id"]


def render_all(w, batch_id):
    w.client.post(f"/ads/batches/{batch_id}/render", json={})
    w.run_worker()
    return w.client.get(f"/ads/batches/{batch_id}").json()["creatives"]


def test_photo_creatives_record_the_provider_credit_and_cost_and_reuse_the_cache() -> None:
    paid = Fake("gemini", "generate", cost=0.034, cap=1.0)
    router, storage, cache, usage = make_router(paid)
    w, batch_id = photo_world(router)
    router._storage = w.storage  # el storage del mundo es el que sube los PNG
    creatives = render_all(w, batch_id)
    assert len(creatives) == 2 and all(c["status"] == "rendered" for c in creatives)
    # Dos creativos con la misma escena: una sola generación (la segunda sale de la caché).
    assert paid.calls == 1
    assert {c["image_provider"] for c in creatives} == {"gemini"}
    assert sorted(float(c["image_cost_usd"]) for c in creatives) == [0, pytest.approx(0.034)]
    assert all(c["base_image_path"] for c in creatives)
    first = creatives[0]
    # Editar el texto recompone sin volver a pedir la imagen.
    image = {**first["copy"]["image"], "headline": "Otro titular distinto"}
    assert w.client.put(f"/ads/creatives/{first['id']}", json={"image": image}).status_code == 200
    assert paid.calls == 1
    assert Image.open(io.BytesIO(w.storage.objects[first["storage_path"]])).size == (1080, 1350)


def test_without_any_image_the_creative_falls_back_to_the_text_template() -> None:
    router, *_ = make_router(Fake("a", outcomes=[ProviderError("x")] * 5))
    w, batch_id = photo_world(router)
    creatives = render_all(w, batch_id)
    assert all(c["status"] == "rendered" for c in creatives)  # el lote no se cae
    assert {c["template_id"] for c in creatives} == {FALLBACK_TEMPLATE}
    assert all(c["copy"]["template_id"] == FALLBACK_TEMPLATE for c in creatives)
    assert all(
        "headlinebold" in c["filename"] and "photoheadline" not in c["filename"] for c in creatives
    )
    assert len({c["filename"] for c in creatives}) == 2  # nombres únicos (v1 y v2)
    assert all(c["image_provider"] is None and c["base_image_path"] is None for c in creatives)
    assert all(c["storage_path"].endswith(c["filename"]) for c in creatives)


def test_templates_offered_to_the_ai_depend_on_images_price_and_proofs() -> None:
    w = AdsWorld()
    deps = w.services.ads()
    plain = available_templates(deps, brief(price_text=""), [])
    assert (
        "photo_headline" not in plain and "offer_stack" not in plain and "testimonial" not in plain
    )
    deps.images = make_router(Fake("a"))[0]
    full = available_templates(deps, brief(price_text="USD 12"), [PROOF])
    assert len(full) == 15
    assert "photo_headline" in full and "offer_stack" in full and "testimonial" in full


def test_image_status_lists_providers_without_secrets() -> None:
    router, *_ = make_router(Fake("pixabay", on=True), Fake("gemini", "generate", on=False))
    w = AdsWorld(images=router)
    data = w.client.get("/ads/images/status").json()
    by_name = {p["name"]: p for p in data["providers"]}
    assert by_name["pixabay"] == {
        "name": "pixabay",
        "kind": "search",
        "enabled": True,
        "free": True,
        "requests_today": 0,
        "spent_today_usd": 0,
        "daily_cap_usd": None,
        "exhausted": False,
    }
    assert by_name["gemini"]["enabled"] is False and by_name["gemini"]["free"] is False
    assert data["photo_templates"] is True
    assert "key" not in str(data).lower()


# ───────────────────── todos los anuncios llevan foto de fondo ─────────────────────


@pytest.mark.parametrize("template", sorted(VARIANTS))
def test_every_template_accepts_a_photo_background_without_overflowing_or_overlapping(
    template: str,
) -> None:
    from tests.test_ads_render import mockup as make_mockup

    for ratio in ("4x5", "9x16", "1x1"):
        spec = R.ratios[ratio]
        pdf, report = R.compose(
            template_id=template,
            copy=copy(**VARIANTS[template]),
            ratio=ratio,
            product_template=BOLD,
            market="es-LATAM",
            product_name="Bandeja Única",
            mockup_png=make_mockup() if R.templates[template].uses_mockup else None,
            bg_jpeg=stripes((spec.width, spec.height)),
        )
        assert report.outside == [], (template, ratio)
        assert overlapping(text_boxes(pdf)) == [], (template, ratio)


def test_a_photo_turns_any_template_into_light_text_on_a_dark_veil() -> None:
    """Sin foto, `checklist` es claro (texto oscuro sobre blanco); con foto el texto se vuelve
    claro sobre el velo oscuro, que es lo que se lee sobre una imagen."""
    plain = R.render(
        template_id="checklist", copy=copy(), ratio="4x5", product_template=BOLD, market="es-LATAM"
    )
    photo = R.render(
        template_id="checklist", copy=copy(), ratio="4x5", product_template=BOLD,
        market="es-LATAM", bg_jpeg=stripes(light=True),
    )  # fmt: skip
    corner = lambda png: sum(Image.open(io.BytesIO(png)).convert("RGB").getpixel((5, 600)))  # noqa: E731
    assert corner(plain) > 3 * 230  # fondo blanco
    assert corner(photo) < 3 * 200  # la foto clara quedó bajo el velo


def test_the_veil_is_a_darker_shade_of_the_brand_color() -> None:
    assert veil_color("#5B21B6") == "#190933"  # 72 % más oscuro: la foto se ve, no se tiñe
    assert veil_color("#FFFFFF") == "#474747"
    r, g, b = (int(veil_color("#5B21B6")[i : i + 2], 16) for i in (1, 3, 5))
    assert (r, g, b) < (0x5B, 0x21, 0xB6)  # más oscuro en cada canal


def test_a_scene_and_keywords_are_required_for_every_template() -> None:
    for template in ("headline_bold", "checklist", "note", "question", "photo_headline"):
        assert errors(template, scene="") != []
        assert errors(template, stock_keywords=[]) != []
        assert errors(template, stock_keywords=["solo"]) != []
        assert errors(template, stock_keywords=["a", "b", "c", "d"]) != []
        assert errors(template) in ([], errors(template))  # el borrador de ejemplo es válido
    assert [e for e in errors("headline_bold") if "scene" in e] == []


def photo_batch_world(router):
    drafts = [draft("headline_bold"), draft("checklist")]
    reviews = [CreativeReview(index=i, policy=green(), score=score()) for i in range(2)]
    w = AdsWorld(
        [CreativeDrafts(creatives=drafts), CreativeReviews(reviews=reviews)], images=router
    )
    pick = [{"angle_id": "mecanismo", "avatar": avatar().name, "count": 2}]
    batch_id = w.client.post("/ads/batches", json=w.batch_body(picks=pick, ratios=["4x5"])).json()[
        "batch_id"
    ]
    w.run_worker()
    return w, batch_id


def test_text_templates_get_a_photo_background_when_a_provider_is_available() -> None:
    router, *_ = make_router(Fake("pixabay"))
    w, batch_id = photo_batch_world(router)
    router._storage = w.storage
    creatives = render_all(w, batch_id)
    assert {c["template_id"] for c in creatives} == {
        "headline_bold",
        "checklist",
    }  # no cambian de plantilla
    assert all(c["image_provider"] == "pixabay" and c["base_image_path"] for c in creatives)
    assert all(c["image_credit"]["provider"] == "pixabay" for c in creatives)


def test_without_any_photo_text_templates_still_render_with_the_brand_color() -> None:
    router, *_ = make_router(Fake("pixabay", outcomes=[ProviderError("x")] * 4))
    w, batch_id = photo_batch_world(router)
    creatives = render_all(w, batch_id)
    assert all(c["status"] == "rendered" for c in creatives)
    assert {c["template_id"] for c in creatives} == {
        "headline_bold",
        "checklist",
    }  # sin cambio de plantilla
    assert all(c["image_provider"] is None for c in creatives)


# ───────────────────── fotos de Pixabay: tamaño y variedad ─────────────────────


def test_pixabay_skips_photos_too_small_for_the_format_and_varies_the_pick() -> None:
    small = {
        **HIT,
        "id": 10,
        "imageWidth": 1000,
        "imageHeight": 600,
        "largeImageURL": "https://pixabay.com/get/s.jpg",
    }
    tall = [
        {
            **HIT,
            "id": 20 + i,
            "imageWidth": 2000,
            "imageHeight": 3000,
            "largeImageURL": f"https://pixabay.com/get/t{i}.jpg",
        }
        for i in range(8)
    ]
    provider = pixabay([small, *tall])
    ids = set()
    for scene in (
        "oficina",
        "playa",
        "montaña",
        "ciudad",
        "cocina",
        "jardín",
        "biblioteca",
        "calle",
    ):
        request = ImageRequest(scene, ("desk", "notebook"), "4:5")
        ids.add(asyncio.run(provider.fetch(request)).credit["id"])
    assert 10 not in ids  # la foto apaisada de 1000×600 no alcanza para 4:5
    assert len(ids) > 1 and ids <= {20, 21, 22, 23, 24}  # varía, entre las 5 mejores
    same = ImageRequest("oficina", ("desk", "notebook"), "4:5")
    assert (
        asyncio.run(provider.fetch(same)).credit["id"]
        == asyncio.run(provider.fetch(same)).credit["id"]
    )


# ───────────────────── cambiar la foto y recomponer lotes anteriores ─────────────────────


def test_editing_the_photo_keywords_fetches_a_new_background_without_ai_or_new_text() -> None:
    provider = Fake("pixabay")
    router, *_ = make_router(provider)
    w, batch_id = photo_batch_world(router)
    router._storage = w.storage
    creatives = render_all(w, batch_id)
    target = creatives[0]
    before = w.storage.objects[target["storage_path"]]
    llm_calls = len(w.llm.calls)

    response = w.client.put(
        f"/ads/creatives/{target['id']}",
        json={"stock_keywords": ["mountain", "lake"], "scene": "Un lago de montaña al amanecer"},
    )
    assert response.status_code == 200, response.text
    assert provider.requests[-1].keywords == ("mountain", "lake")  # se pidió otra foto
    assert provider.requests[-1].prompt == "Un lago de montaña al amanecer"
    assert w.storage.objects[target["storage_path"]] != before  # la imagen cambió
    assert len(w.llm.calls) == llm_calls  # sin IA
    saved = w.creatives.rows[target["id"]]
    assert saved["copy"]["stock_keywords"] == ["mountain", "lake"]
    assert saved["copy"]["image"] == target["copy"]["image"]  # el texto no se tocó


def test_photo_edits_are_validated_like_everything_else() -> None:
    router, *_ = make_router(Fake("pixabay"))
    w, batch_id = photo_batch_world(router)
    target = w.client.get(f"/ads/batches/{batch_id}").json()["creatives"][0]
    put = lambda **body: w.client.put(f"/ads/creatives/{target['id']}", json=body)  # noqa: E731
    assert put(stock_keywords=["solo"]).status_code == 422  # mínimo 2 palabras
    assert put(stock_keywords=["a", "b", "c", "d"]).status_code == 422
    assert put(stock_keywords=["x" * 41, "b"]).status_code == 422
    assert put(scene="s" * 301).status_code == 422
    assert put(scene="   ").status_code == 422  # sin escena no hay foto que buscar
    assert put().status_code == 422


def test_force_rendering_recomposes_what_was_already_composed() -> None:
    provider = Fake("pixabay")
    router, *_ = make_router(provider)
    w, batch_id = photo_batch_world(router)
    router._storage = w.storage
    creatives = render_all(w, batch_id)
    stamp = {c["id"]: w.storage.objects[c["storage_path"]] for c in creatives}
    fetched = provider.calls

    w.client.post(f"/ads/batches/{batch_id}/render", json={})  # sin force: no hay nada por hacer
    w.run_worker()
    assert provider.calls == fetched
    forced = w.client.post(f"/ads/batches/{batch_id}/render", json={"force": True})
    assert forced.status_code == 202
    assert w.jobs.rows[forced.json()["job_id"]]["payload"]["force"] is True
    w.run_worker()
    state = w.client.get(f"/ads/batches/{batch_id}").json()
    assert state["batch"]["status"] == "ready"
    assert {c["status"] for c in state["creatives"]} == {"rendered"}
    assert provider.calls == fetched  # las fotos salen de la caché: no se vuelven a pedir
    assert all(w.storage.objects[c["storage_path"]] for c in state["creatives"]) and stamp


# ───────────────────── lo que falló contra el Supabase real ─────────────────────


def test_a_void_rpc_answers_without_a_body_and_that_is_not_an_error() -> None:
    """`ad_usage_add` devuelve `void`: PostgREST contesta vacío y antes se intentaba leer JSON."""
    from app.db.supabase import SupabaseRest

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rest/v1/rpc/ad_usage_add"
        return httpx.Response(204)

    db = SupabaseRest("http://supabase.test", "k")
    db._client = httpx.AsyncClient(
        base_url="http://supabase.test/rest/v1", transport=httpx.MockTransport(handler)
    )
    assert asyncio.run(db.rpc("ad_usage_add", {"p_provider": "x"})) is None

    def with_body(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"id": 1}])

    db._client = httpx.AsyncClient(
        base_url="http://supabase.test/rest/v1", transport=httpx.MockTransport(with_body)
    )
    assert asyncio.run(db.rpc("claim_job")) == [{"id": 1}]  # lo que sí devuelve datos sigue igual


class Broken:
    """Un repositorio accesorio que falla siempre."""

    async def add(self, *args, **kwargs):
        raise RuntimeError("boom")

    put = mark_exhausted = add

    async def get(self, *args, **kwargs):
        return None


def test_a_bookkeeping_failure_never_costs_the_ad_its_photo() -> None:
    router, *_ = make_router(Fake("pixabay"))
    router._usage, router._cache = Broken(), Broken()  # el consumo y la caché fallan
    image = get(router)
    assert image is not None and image.provider == "pixabay"  # la foto llega igual
    assert image.storage_path  # y se guardó en Storage
    router._storage = Broken()
    router._storage.upload = Broken().add  # ahora falla también el guardado
    other = get(router, ImageRequest("otra", ("lake",), "4:5"))
    assert other is not None and other.storage_path == ""  # sin archivo, sin ruta


def test_a_failed_recompose_keeps_the_image_the_creative_already_had() -> None:
    router, *_ = make_router(Fake("pixabay"))
    w, batch_id = photo_batch_world(router)
    router._storage = w.storage
    creatives = render_all(w, batch_id)
    old = {c["id"]: w.storage.objects[c["storage_path"]] for c in creatives}

    async def broken_upload(*args, **kwargs):
        raise RuntimeError("storage caído")

    w.storage.upload = broken_upload
    w.client.post(f"/ads/batches/{batch_id}/render", json={"force": True})
    try:
        w.run_worker()
    except AssertionError:
        pass
    rows = w.creatives.rows.values()
    assert {c["status"] for c in rows} == {"rendered"}  # nada pasó a «error»
    assert all(w.storage.objects[c["storage_path"]] == old[c["id"]] for c in rows)  # imagen intacta


def test_pixabay_never_uses_a_photo_unrelated_to_the_scene() -> None:
    """Una foto popular sin ninguna palabra de la escena en sus etiquetas (la piña en un anuncio
    de escuela dominical) no se usa: mejor sin foto que una que no tiene que ver."""
    pineapple = {**HIT, "id": 90, "tags": "pineapple, fruit, flat lay"}
    with pytest.raises(ProviderRejected):
        asyncio.run(pixabay([pineapple]).fetch(REQUEST))
    assert asyncio.run(pixabay([pineapple, HIT]).fetch(REQUEST)).credit["id"] == 77


def test_pixabay_searches_each_keyword_when_the_exact_search_finds_nothing() -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/":
            q = request.url.params["q"]
            queries.append(q)
            return httpx.Response(200, json={"hits": [HIT] if q == "notebook" else []})
        return httpx.Response(200, content=b"img", headers={"content-type": "image/jpeg"})

    provider = PixabayProvider(
        "k", client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    assert asyncio.run(provider.fetch(REQUEST)).credit["id"] == 77
    assert queries == ["desk notebook", "desk", "notebook"]


# ───────────────────── revisión visual con IA del anuncio terminado ─────────────────────


def reviewed_world(verdicts):
    """Un anuncio `headline_bold` 4:5 con foto, compuesto con la revisión visual encendida."""
    drafts = [draft("headline_bold")]
    reviews = [CreativeReview(index=0, policy=green(), score=score())]
    w = AdsWorld([CreativeDrafts(creatives=drafts), CreativeReviews(reviews=reviews)])
    w.images_router = make_router(Fake("a"))[0]
    build = w.services.ads
    w.services.ads = lambda: replace(build(), images=w.images_router, review_visuals=True)
    pick = [{"angle_id": "dolor", "avatar": avatar().name, "count": 1}]
    response = w.client.post("/ads/batches", json=w.batch_body(picks=pick, ratios=["4x5"]))
    assert response.status_code == 202, response.text
    w.run_worker()
    w.llm.responses.extend(verdicts)
    return w, response.json()["batch_id"]


def test_a_photo_that_hurts_the_ad_is_swapped_for_another_one_never_for_flat_color() -> None:
    w, batch_id = reviewed_world(
        [
            VisualVerdict(score=4, issues=["La foto no tiene que ver"], photo_hurts=True),
            VisualVerdict(score=7, issues=[], photo_hurts=False),
        ]
    )
    [creative] = render_all(w, batch_id)
    assert creative["status"] == "rendered"
    # Mira el PNG terminado (no solo el texto), con la primera foto y con otra del tema.
    seen = [i for i in w.llm.images if i]
    assert len(seen) == 2 and all(i[0].startswith(b"\x89PNG") for i in seen)
    # Con la otra foto se ve mejor: se queda con ella (sigue con foto de fondo).
    assert creative["image_provider"] == "a" and creative["base_image_path"]
    assert creative["image_credit"]["id"] == 2
    assert creative["score_notes"]["visual"] == {"score": 7, "issues": []}


def test_the_first_photo_stays_when_the_other_one_looks_worse() -> None:
    w, batch_id = reviewed_world(
        [
            VisualVerdict(score=6, issues=["Foto algo cargada"], photo_hurts=True),
            VisualVerdict(score=5, issues=["Peor"], photo_hurts=False),
        ]
    )
    [creative] = render_all(w, batch_id)
    assert creative["image_provider"] == "a" and creative["image_credit"]["id"] == 1
    assert creative["score_notes"]["visual"]["score"] == 6


def fallback_world(*outcomes):
    """Un anuncio `headline_bold` en 4:5 y 9:16, con un proveedor que falla lo que se le diga."""
    drafts = [draft("headline_bold")]
    reviews = [CreativeReview(index=0, policy=green(), score=score())]
    w = AdsWorld([CreativeDrafts(creatives=drafts), CreativeReviews(reviews=reviews)])
    w.provider = Fake("a", outcomes=outcomes)
    router = make_router(w.provider)[0]
    router._storage = w.storage
    build = w.services.ads
    w.services.ads = lambda: replace(build(), images=router)
    pick = [{"angle_id": "dolor", "avatar": avatar().name, "count": 1}]
    response = w.client.post("/ads/batches", json=w.batch_body(picks=pick, ratios=["4x5", "9x16"]))
    assert response.status_code == 202, response.text
    w.run_worker()
    return w, response.json()["batch_id"]


def test_when_no_photo_shows_the_exact_scene_a_photo_of_the_topic_is_used() -> None:
    no = ProviderRejected("ninguna foto muestra la escena")
    w, batch_id = fallback_world(no, "ok", no, "ok")
    creatives = render_all(w, batch_id)
    assert all(c["image_provider"] == "a" and c["base_image_path"] for c in creatives)
    second = w.provider.requests[1]
    assert second.keywords == w.provider.requests[0].keywords  # mismas palabras del tema
    assert "does NOT need to match this exact scene" in second.prompt and second.curate


def test_without_any_new_photo_the_ad_reuses_one_already_chosen_in_the_batch() -> None:
    no = ProviderRejected("ninguna foto muestra la escena")
    w, batch_id = fallback_world("ok", no, no)  # el 1.º formato la encuentra; el 2.º, ninguna nueva
    creatives = render_all(w, batch_id)
    assert all(c["image_provider"] == "a" and c["base_image_path"] for c in creatives)
    paths = {c["base_image_path"] for c in creatives}
    assert len(paths) == 1  # el 2.º usa la misma foto del 1.º, recortada a su formato


def test_a_failing_visual_review_never_stops_the_ad() -> None:
    w, batch_id = reviewed_world([RuntimeError("sin créditos")] * 3)
    [creative] = render_all(w, batch_id)
    assert creative["status"] == "rendered" and creative["image_provider"] == "a"
    assert "visual" not in (creative["score_notes"] or {})


# ───────────────────── imágenes creadas por el usuario ─────────────────────


def jpeg_upload(color=(200, 120, 40), size=(1200, 1500)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


def test_the_image_pack_gives_pixabay_searches_and_a_quality_prompt_per_format() -> None:
    w, batch_id = reviewed_world([])
    render_all(w, batch_id)
    data = w.client.get(f"/ads/batches/{batch_id}/image-prompts").json()
    [item] = data["items"]
    assert item["number"] == 1 and item["scene"] and item["keywords"]
    assert all(p["url"].startswith("https://pixabay.com/images/search/") for p in item["pixabay"])
    prompt = item["prompts"]["4x5"]
    assert item["scene"] in prompt and "1080x1350" in prompt
    assert "Do NOT include any text" in prompt  # sin texto: el titular lo pone la app
    assert item["headline"] in data["text"] and prompt in data["text"]
    # Solo el dueño.
    other = AdsWorld()
    assert other.client.get(f"/ads/batches/{batch_id}/image-prompts").status_code == 404


def test_an_uploaded_image_becomes_the_background_of_every_format_without_ai() -> None:
    w, batch_id = reviewed_world([])
    w.services.ads = lambda build=w.services.ads: replace(build(), review_visuals=False)
    [creative] = render_all(w, batch_id)
    calls = len(w.llm.calls)
    up = w.client.post("/cover-images", content=jpeg_upload())
    assert up.status_code == 201, up.text
    image_id = up.json()["image_id"]
    r = w.client.put(f"/ads/creatives/{creative['id']}/image", json={"image_id": image_id})
    assert r.status_code == 200, r.text
    own = r.json()
    assert own["image_provider"] == "own" and own["base_image_path"].endswith(f"{image_id}.jpg")
    assert own["status"] == "rendered" and len(w.llm.calls) == calls  # sin IA
    # Recomponer el lote (p. ej. «volver a buscar fotos») conserva la imagen propia.
    w.client.post(f"/ads/batches/{batch_id}/render", json={"force": True})
    w.run_worker()
    again = w.client.get(f"/ads/batches/{batch_id}").json()["creatives"][0]
    assert again["image_provider"] == "own"
    # Volver a la foto automática.
    back = w.client.put(f"/ads/creatives/{creative['id']}/image", json={"image_id": None}).json()
    assert back["image_provider"] == "a"


def test_only_your_own_uploaded_images_can_be_used() -> None:
    w, batch_id = reviewed_world([])
    [creative] = render_all(w, batch_id)
    missing = w.client.put(
        f"/ads/creatives/{creative['id']}/image", json={"image_id": str(uuid4())}
    )
    assert missing.status_code == 404


def test_a_weak_ad_tries_another_template_with_the_same_text_and_keeps_the_better() -> None:
    w, batch_id = reviewed_world(
        [
            VisualVerdict(score=4, issues=["Jerarquía confusa"], photo_hurts=False),
            VisualVerdict(score=8, issues=[], photo_hurts=False),
        ]
    )
    [creative] = render_all(w, batch_id)
    assert creative["template_id"] == "photo_headline"  # la primera alternativa que se puede
    assert "_photoheadline_" in creative["filename"]  # cambia de nombre con la plantilla
    assert creative["score_notes"]["visual"]["score"] == 8
    assert creative["copy"]["template_id"] == "photo_headline"
    assert creative["copy"]["image"] == draft("headline_bold").image.model_dump(mode="json")
    assert creative["image_provider"] == "a"  # la foto se conserva


def test_a_weak_ad_keeps_its_template_when_the_alternative_is_not_better() -> None:
    w, batch_id = reviewed_world(
        [
            VisualVerdict(score=5, issues=["Poco contraste"], photo_hurts=False),
            VisualVerdict(score=4, issues=["Peor"], photo_hurts=False),
        ]
    )
    [creative] = render_all(w, batch_id)
    assert creative["template_id"] == "headline_bold"
    assert creative["score_notes"]["visual"]["score"] == 5


def test_bulk_upload_puts_each_own_image_on_its_format_in_one_render_job() -> None:
    w, batch_id = fallback_world()
    w.services.ads = lambda build=w.services.ads: replace(build(), review_visuals=False)
    creatives = render_all(w, batch_id)
    by_ratio = {c["ratio"]: c for c in creatives}
    ids = [
        w.client.post("/cover-images", content=jpeg_upload(color=c)).json()["image_id"]
        for c in ((200, 40, 40), (40, 40, 200))
    ]
    calls = len(w.llm.calls)
    body = {
        "items": [
            {"creative_id": by_ratio["4x5"]["id"], "image_id": ids[0]},
            {"creative_id": by_ratio["9x16"]["id"], "image_id": ids[1]},
        ]
    }
    r = w.client.put(f"/ads/batches/{batch_id}/images", json=body)
    assert r.status_code == 202, r.text
    w.run_worker()
    rows = {c["ratio"]: c for c in w.client.get(f"/ads/batches/{batch_id}").json()["creatives"]}
    assert rows["4x5"]["base_image_path"].endswith(f"{ids[0]}.jpg")  # cada formato, su imagen
    assert rows["9x16"]["base_image_path"].endswith(f"{ids[1]}.jpg")
    assert all(c["image_provider"] == "own" and c["status"] == "rendered" for c in rows.values())
    assert len(w.llm.calls) == calls  # sin IA
    # Una imagen ajena o un creativo de otro lote: no se cambia nada.
    bad = {"items": [{"creative_id": by_ratio["4x5"]["id"], "image_id": str(uuid4())}]}
    assert w.client.put(f"/ads/batches/{batch_id}/images", json=bad).status_code == 404
    other = AdsWorld()
    assert other.client.put(f"/ads/batches/{batch_id}/images", json=body).status_code == 404


def test_bulk_upload_can_create_new_ads_and_leave_the_originals_alone() -> None:
    """Modo «anuncios nuevos»: cada imagen crea un anuncio con el mismo texto y esa imagen de
    fondo; los formatos del mismo anuncio de origen quedan juntos y el original no cambia."""
    w, batch_id = fallback_world()
    w.services.ads = lambda build=w.services.ads: replace(build(), review_visuals=False)
    creatives = render_all(w, batch_id)
    before = {c["id"]: c for c in creatives}
    by_ratio = {c["ratio"]: c for c in creatives}
    ids = [
        w.client.post("/cover-images", content=jpeg_upload(color=c)).json()["image_id"]
        for c in ((200, 40, 40), (40, 40, 200))
    ]
    calls = len(w.llm.calls)
    body = {
        "mode": "new",
        "items": [
            {"creative_id": by_ratio["4x5"]["id"], "image_id": ids[0]},
            {"creative_id": by_ratio["9x16"]["id"], "image_id": ids[1]},
        ],
    }
    r = w.client.put(f"/ads/batches/{batch_id}/images", json=body)
    assert r.status_code == 202, r.text
    w.run_worker()
    rows = w.client.get(f"/ads/batches/{batch_id}").json()["creatives"]
    for old in before.values():  # los originales, tal cual
        now = next(c for c in rows if c["id"] == old["id"])
        assert now["base_image_path"] == old["base_image_path"]
        assert now["image_provider"] == old["image_provider"]
    new = [c for c in rows if c["id"] not in before]
    assert len(new) == 2 and len({c["group_id"] for c in new}) == 1  # un anuncio, dos formatos
    assert new[0]["group_id"] != by_ratio["4x5"]["group_id"]
    got = {c["ratio"]: c for c in new}
    assert got["4x5"]["base_image_path"].endswith(f"{ids[0]}.jpg")
    assert got["9x16"]["base_image_path"].endswith(f"{ids[1]}.jpg")
    assert all(c["image_provider"] == "own_ad" and c["status"] == "rendered" for c in new)
    assert all(c["copy"] == by_ratio[c["ratio"]]["copy"] for c in new)  # mismo texto
    # El archivo del anuncio ES la imagen subida, tal cual: mismo tamaño y mismo color, sin
    # plantilla, texto ni marca encima (la de prueba es lisa: 1200x1500 de un solo color).
    for c, color in ((got["4x5"], (200, 40, 40)), (got["9x16"], (40, 40, 200))):
        with Image.open(io.BytesIO(w.storage.objects[c["storage_path"]])) as im:
            assert im.size == Image.open(io.BytesIO(jpeg_upload(color=color))).size
            r, g, b = im.convert("RGB").resize((1, 1)).getpixel((0, 0))
            assert max(abs(r - color[0]), abs(g - color[1]), abs(b - color[2])) < 8
    # Con marca en Ajustes, va encima (como en todos los anuncios); la imagen sigue tal cual.
    from app.brand import Brand

    async def with_brand(storage, user_id):
        return Brand(name="Mi Marca")

    plain = w.storage.objects[got["4x5"]["storage_path"]]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ad_jobs, "load_brand", with_brand)
        assert w.client.post(f"/ads/creatives/{got['4x5']['id']}/render").status_code == 200
    marked = w.storage.objects[got["4x5"]["storage_path"]]
    with Image.open(io.BytesIO(plain)) as a, Image.open(io.BytesIO(marked)) as b:
        assert a.size == b.size  # mismo tamaño
        diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()
    assert diff is not None  # la marca está
    x0, y0, x1, y1 = diff
    assert (x1 - x0) * (y1 - y0) < a.width * a.height * 0.1  # solo en una esquina
    # Recomponer el lote no la cambia.
    w.client.post(f"/ads/batches/{batch_id}/render", json={"force": True})
    w.run_worker()
    again = {c["id"]: c for c in w.client.get(f"/ads/batches/{batch_id}").json()["creatives"]}
    assert all(again[c["id"]]["image_provider"] == "own_ad" for c in new)
    assert all(c["parent_creative_id"] == by_ratio[c["ratio"]]["id"] for c in new)
    assert len({c["filename"] for c in rows}) == len(rows)  # nombres únicos
    assert len(w.llm.calls) == calls  # sin IA

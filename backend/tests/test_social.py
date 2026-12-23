"""Redes sociales: reglas, IA con feedback, composición, aprobación, programación y publicación
(Instagram y Facebook contra una Graph API simulada). Ningún test publica de verdad."""

import asyncio
import io
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.ads.images.router import ImageRouter
from app.ads.jobs import AdDeps
from app.ads.meta.client import MetaClient
from app.ads.render import AdRenderer
from app.ads.schemas import ImageCopy
from app.api.ads import brief_from_product
from app.config import get_settings
from app.content.engines import ContentService, EngineConfig
from app.content.prompts import PromptLibrary
from app.deps import get_services
from app.main import create_app
from app.social import compose, rules
from app.social.jobs import SocialDeps
from app.social.publish import Media, Published, SocialPublisher, captions
from app.social.schemas import CarouselPost, CarouselPosts, ImagePost, ImagePosts, ReelPost, Slide
from app.social.strategy import SocialService, purposes, split_purposes
from app.video.render import VideoResult
from app.worker import enqueue_due_social, run_one
from tests.fakes import FakeLLM, FakeUsage, make_outline, make_problem
from tests.memory import (
    MemoryAdBatches,
    MemoryAdCreatives,
    MemoryAdProofs,
    MemoryImageCache,
    MemoryJobs,
    MemoryProducts,
    MemoryProviderUsage,
    MemorySocialPosts,
    MemorySocialSets,
    MemoryStorage,
)
from tests.test_api_ads import SETTINGS
from tests.test_auth import make_token
from tests.test_pipeline import USER
from tests.test_video import script

CAPTION = (
    "Ordenar la semana no depende de tener más tiempo, sino de decidir antes.\n\n"
    "Elige tres prioridades el domingo y escríbelas donde las veas cada mañana.\n\n"
    "¿Cuál es la tuya esta semana? Cuéntanos en los comentarios."
)
TAGS = ["productividad", "organizacion", "habitos", "planificacion", "rutina"]


def image_post(purpose="value", **over) -> ImagePost:
    data = {
        "topic": "Prioridades de la semana",
        "purpose": purpose,
        "caption": CAPTION,
        "hashtags": TAGS,
        "template_id": "checklist" if purpose == "value" else "product_mockup",
        "image": ImageCopy(
            headline="Tu semana en *orden*",
            bullets=["Elige tres prioridades", "Anótalas a la vista", "Revisa cada viernes"],
            cta_text="Guárdalo",
        ),
        "scene": "tidy desk with a weekly planner and coffee",
        "stock_keywords": ["weekly planner desk", "home office morning"],
    }
    return ImagePost(**{**data, **over})


def carousel_post(purpose="value", **over) -> CarouselPost:
    data = {
        "topic": "Paso a paso para planificar",
        "purpose": purpose,
        "caption": CAPTION,
        "hashtags": TAGS,
        "slides": [
            Slide(title="Planifica tu semana sin estrés", body="Desliza →"),
            Slide(title="1. Vacía tu cabeza", body="Anota todo lo pendiente en una sola lista."),
            Slide(title="2. Elige lo importante", body="Marca solo lo que mueve tu semana."),
            Slide(title="Guárdalo para el domingo", body="Y compártelo con quien lo necesite."),
        ],
        "scene": "notebook and pen on a wooden table",
        "stock_keywords": ["planning notebook", "wooden desk morning"],
    }
    return CarouselPost(**{**data, **over})


def reel_post(purpose="value", **over) -> ReelPost:
    data = {
        "topic": "Pedidos ordenados",
        "purpose": purpose,
        "caption": CAPTION,
        "hashtags": TAGS,
        "script": script(),
        "scene": "small business owner desk with packages",
        "stock_keywords": ["small business packages", "order list desk"],
    }
    return ReelPost(**{**data, **over})


def a_brief(**over):
    product = {
        "niche": "productividad",
        "market": "es-LATAM",
        "outline": make_outline().model_dump(mode="json"),
        "problem": make_problem().model_dump(),
        "main_format": "pdf_guide",
    }
    return brief_from_product({**product, **over})


# ───────────────────────────── reglas ─────────────────────────────


def test_purposes_mix_value_and_sale() -> None:
    assert purposes(1) == ["value"]
    assert purposes(3).count("sale") == 1
    assert purposes(6).count("sale") == 2
    assert purposes(6)[0] == "value"  # nunca se abre vendiendo
    split = split_purposes({"image": 2, "carousel": 1, "reel": 1})
    assert sum(len(v) for v in split.values()) == 4
    assert sum(v.count("sale") for v in split.values()) == 1


def test_a_good_post_of_each_kind_passes() -> None:
    brief = a_brief()
    assert rules.errors_for("image", image_post(), brief) == []
    assert rules.errors_for("image", image_post("sale"), brief) == []
    assert rules.errors_for("carousel", carousel_post(), brief) == []
    assert rules.errors_for("reel", reel_post(), brief) == []


@pytest.mark.parametrize(
    ("post", "fragment"),
    [
        (image_post(hashtags=["uno"]), "hashtags debe tener"),
        (image_post(hashtags=[*TAGS[:4], "mal-hecho"]), "no es válido"),
        (image_post(caption="Corto."), "caracteres"),
        (image_post(caption=CAPTION + " #productividad"), "no lleva hashtags"),
        (image_post(caption=CAPTION + " https://x.com"), "no lleva enlaces"),
        (image_post(caption=CAPTION + " El 87% lo logra."), "no está en el brief"),
        (image_post(template_id="offer_stack"), "allowed_templates"),
        (image_post(template_id="product_mockup"), "allowed_templates"),  # venta en una de valor
        (image_post(image=ImageCopy(headline="Hola", price_text="USD 9")), "price_text"),
        (image_post(stock_keywords=["one"]), "stock_keywords"),
        (carousel_post(slides=[Slide(title="Solo una", body="")]), "entre 3 y 7"),
        (carousel_post(slides=[Slide(title="Uno *dos*", body="")] * 3), "asteriscos"),
        (carousel_post(slides=[Slide(title="El 73% lo hace", body="")] * 3), "no está en el brief"),
    ],
)
def test_rules_explain_what_to_fix(post, fragment) -> None:
    kind = "carousel" if isinstance(post, CarouselPost) else "image"
    assert any(fragment in e for e in rules.errors_for(kind, post, a_brief()))


def test_step_numbers_are_allowed_in_carousels() -> None:
    assert rules.carousel_errors(carousel_post(), a_brief()) == []


def test_the_same_meta_policy_light_as_ads() -> None:
    post = image_post(caption=CAPTION + "\n\n¿Estás endeudado hasta el cuello? Esto es para ti.")
    verdict = rules.policy(post, a_brief())
    assert verdict.status == "red"
    assert any("Política" in e for e in rules.errors_for("image", post, a_brief()))


def test_captions_per_network() -> None:
    post = {"caption": "Texto", "hashtags": ["uno", "dos"], "purpose": "sale"}
    instagram, facebook = captions(post, "https://pay.hotmart.com/X1")
    assert (
        instagram == "Texto\n\n#uno #dos"
    )  # en Instagram el enlace no es clicable: «link en la bio»
    assert "https://pay.hotmart.com/X1" in facebook and facebook.endswith("#uno #dos")
    _, value = captions({**post, "purpose": "value"}, "https://pay.hotmart.com/X1")
    assert "https://" not in value  # las de valor no venden


# ───────────────────────────── IA ─────────────────────────────


def social_service(responses) -> tuple[SocialService, FakeLLM]:
    llm = FakeLLM(list(responses))
    content = ContentService(
        llm=llm,
        prompts=PromptLibrary(SETTINGS.prompts_dir),
        usage=FakeUsage(),
        config=EngineConfig("m", "m"),
    )
    return SocialService(content), llm


def test_the_ai_gets_feedback_until_the_rules_pass() -> None:
    bad = ImagePosts(posts=[image_post(hashtags=["uno"])])
    good = ImagePosts(posts=[image_post()])
    service, llm = social_service([bad, good])
    posts = asyncio.run(service.images(user_id=USER, brief=a_brief(), wanted=["value"], avoid=[]))
    assert posts[0].hashtags == TAGS
    assert len(llm.calls) == 2
    assert "hashtags" in json.dumps(llm.calls[1], ensure_ascii=False, default=str)


def test_the_plan_asks_for_each_kind_with_the_purposes_and_no_repeated_topics() -> None:
    responses = [
        ImagePosts(posts=[image_post(), image_post("sale", topic="El método completo")]),
        CarouselPosts(posts=[carousel_post()]),
        reel_post(),
    ]
    service, llm = social_service(responses)
    out = asyncio.run(
        service.plan(user_id=USER, brief=a_brief(), counts={"image": 2, "carousel": 1, "reel": 1})
    )
    assert [k for k, _ in out] == ["image", "image", "carousel", "reel"]
    last = json.dumps(llm.calls[-1], ensure_ascii=False, default=str)
    assert "Prioridades de la semana" in last  # temas ya usados → avoid_topics
    assert all(p.purpose in ("value", "sale") for _, p in out)


# ───────────────────────────── API + worker ─────────────────────────────


class FakePublisher:
    def __init__(self, fail: str | None = None) -> None:
        self.fail = fail
        self.calls: list[tuple[str, Media]] = []
        self.progress_seen: list[tuple[str, str]] = []

    async def instagram(self, media: Media) -> Published:
        await self._progress("instagram")
        return self._go("instagram", media)

    async def facebook(self, media: Media) -> Published:
        await self._progress("facebook")
        return self._go("facebook", media)

    async def _progress(self, network: str) -> None:
        # Como el publicador real: avisa cada etapa a quien publica.
        report = getattr(self, "on_progress", None)
        for step, fraction in (("upload", 0.3), ("processing", 0.6), ("publish", 0.9)):
            self.step = step
            if report:
                await report(step, fraction, {"done": 1, "total": 1})
            self.progress_seen.append((network, step))

    def _go(self, network: str, media: Media) -> Published:
        self.calls.append((network, media))
        if self.fail == network:
            from app.social.publish import PublishError

            raise PublishError(f"{network} caído")
        return Published(id=f"{network}-1", permalink=f"https://{network}.test/p/1")


def fake_video(*args, **kwargs) -> VideoResult:
    out = io.BytesIO()
    Image.new("RGB", (108, 192), "navy").save(out, "PNG")
    return VideoResult(mp4=b"mp4", thumbnail=out.getvalue(), duration=17.5, width=1080, height=1920)


class SocialWorld:
    def __init__(self, responses=(), publisher: FakePublisher | None = None, monkeypatch=None):
        service, self.llm = social_service(responses)
        self.products = MemoryProducts()
        self.product = self.products.add(
            user_id=USER,
            niche="productividad",
            problem=make_problem().model_dump(),
            market="es-LATAM",
            main_format="pdf_guide",
            template_id="bold-moderno",
            outline=make_outline().model_dump(mode="json"),
            prompt_version="test",
        )
        self.jobs, self.storage = MemoryJobs(), MemoryStorage()
        self.sets, self.posts = MemorySocialSets(), MemorySocialPosts()
        self.publisher = publisher or FakePublisher()
        self.publisher_markets: list[str] = []
        renderer = AdRenderer(SETTINGS.ad_templates_dir, SETTINGS.templates_dir)
        images = ImageRouter([], MemoryImageCache(), MemoryProviderUsage(), self.storage)
        ads = AdDeps(
            strategy=None,  # type: ignore[arg-type]
            renderer=renderer,
            batches=MemoryAdBatches(),
            creatives=MemoryAdCreatives(),
            proofs=MemoryAdProofs(),
            jobs=self.jobs,
            storage=self.storage,
            templates_dir=SETTINGS.templates_dir,
            products=self.products,
        )

        async def publisher_for(_user, market):
            self.publisher_markets.append(market)
            return self.publisher

        deps = SocialDeps(
            service=service,
            sets=self.sets,
            posts=self.posts,
            jobs=self.jobs,
            storage=self.storage,
            renderer=renderer,
            templates_dir=SETTINGS.templates_dir,
            products=self.products,
            images=images,
            ads=ads,
            publisher=publisher_for,
        )
        self.services = SimpleNamespace(
            settings=SETTINGS,
            products=self.products,
            jobs=self.jobs,
            storage=self.storage,
            social_sets=self.sets,
            social_posts=self.posts,
            meta=None,
            social_deps=lambda: deps,
        )
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: SETTINGS
        app.dependency_overrides[get_services] = lambda: self.services
        self.client = TestClient(app)
        self.client.headers["Authorization"] = f"Bearer {make_token(sub=USER)}"

    def run_worker(self) -> None:
        assert asyncio.run(run_one(self.services)) is True

    def create(self, **counts) -> str:
        body = {"product_id": self.product["id"], "link_url": "https://pay.hotmart.com/X1"}
        response = self.client.post("/social/sets", json={**body, **counts})
        assert response.status_code == 202, response.text
        self.run_worker()
        return response.json()["set_id"]


@pytest.fixture
def world(monkeypatch) -> SocialWorld:
    monkeypatch.setattr(compose, "render_video", fake_video)
    responses = [
        ImagePosts(posts=[image_post(), image_post("sale", topic="El método completo")]),
        CarouselPosts(posts=[carousel_post()]),
        reel_post(),
    ]
    return SocialWorld(responses)


def test_create_writes_and_composes_every_post_for_review(world: SocialWorld) -> None:
    set_id = world.create(image=2, carousel=1, reel=1)
    assert world.sets.rows[set_id]["status"] == "review"
    posts = list(world.posts.rows.values())
    assert [p["kind"] for p in posts] == ["image", "image", "carousel", "reel"]
    assert all(p["status"] == "review" for p in posts), [p.get("error") for p in posts]
    image, sale, carousel, reel = posts
    assert image["media"]["images"][0].endswith("/image.jpg")
    jpeg = world.storage.objects[image["media"]["images"][0]]
    with Image.open(io.BytesIO(jpeg)) as picture:
        assert picture.format == "JPEG" and picture.size == (1080, 1350)  # Instagram: JPEG 4:5
    assert len(carousel["media"]["images"]) == 4
    assert reel["media"]["video"].endswith("reel.mp4") and reel["media"]["thumb"]
    assert sale["purpose"] == "sale" and sale["policy_status"] == "green"
    assert all(p["user_id"] == str(USER) for p in posts)
    # Nada se publicó: falta el OK del usuario.
    assert world.publisher.calls == []


def test_nothing_is_published_without_approval_and_approval_publishes(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    response = world.client.post(f"/social/posts/{post['id']}/approve", json={"facebook": False})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    world.run_worker()
    assert post["status"] == "published"
    assert [n for n, _ in world.publisher.calls] == ["instagram"]  # solo la red elegida
    assert world.publisher_markets == ["es-LATAM"]  # la conexión del idioma del conjunto
    media = world.publisher.calls[0][1]
    assert media.images[0].startswith("https://storage.test/")
    assert post["published"]["instagram"]["permalink"] == "https://instagram.test/p/1"


def test_a_failed_network_leaves_partial_and_retry_only_redoes_it(monkeypatch) -> None:
    monkeypatch.setattr(compose, "render_video", fake_video)
    world = SocialWorld([ImagePosts(posts=[image_post()])], FakePublisher(fail="facebook"))
    world.create(image=1)
    post = next(iter(world.posts.rows.values()))
    world.client.post(f"/social/posts/{post['id']}/approve", json={})
    world.run_worker()
    assert post["status"] == "partial"
    assert post["published"]["instagram"]["id"] == "instagram-1"
    assert "caído" in post["published"]["facebook"]["error"]
    world.publisher.fail = None
    world.client.post(f"/social/posts/{post['id']}/approve", json={})
    world.run_worker()
    assert post["status"] == "published"
    networks = [n for n, _ in world.publisher.calls]
    assert networks.count("instagram") == 1  # lo ya publicado no se publica dos veces


def test_scheduled_posts_are_published_by_the_worker_when_due(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    when = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    response = world.client.post(f"/social/posts/{post['id']}/approve", json={"scheduled_at": when})
    assert response.json()["status"] == "scheduled"
    assert asyncio.run(enqueue_due_social(world.services, datetime.now(UTC).isoformat())) == 0
    later = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    assert asyncio.run(enqueue_due_social(world.services, later)) == 1
    assert asyncio.run(enqueue_due_social(world.services, later)) == 0  # no se encola dos veces
    world.run_worker()
    assert post["status"] == "published"


def test_schedule_validation_and_unschedule(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    url = f"/social/posts/{post['id']}"
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert world.client.post(f"{url}/approve", json={"scheduled_at": past}).status_code == 422
    far = (datetime.now(UTC) + timedelta(days=90)).isoformat()
    assert world.client.post(f"{url}/approve", json={"scheduled_at": far}).status_code == 422
    nowhere = {"instagram": False, "facebook": False}
    assert world.client.post(f"{url}/approve", json=nowhere).status_code == 422
    when = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    world.client.post(f"{url}/approve", json={"scheduled_at": when})
    assert world.client.post(f"{url}/unschedule").json()["status"] == "review"
    assert post["scheduled_at"] is None


def test_editing_goes_through_the_rules_and_recomposes_without_ai(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    calls = len(world.llm.calls)
    url = f"/social/posts/{post['id']}"
    bad = world.client.put(url, json={"hashtags": ["uno"]})
    assert bad.status_code == 422 and "hashtags" in json.dumps(bad.json())
    text_only = world.client.put(url, json={"caption": CAPTION + "\n\nGuárdalo para el domingo."})
    assert text_only.status_code == 200 and text_only.json()["job_id"] is None
    image = {**post["content"]["image"], "headline": "Tu semana *sin caos*"}
    visual = world.client.put(url, json={"content": {"image": image}})
    assert visual.json()["job_id"]
    world.run_worker()
    assert post["status"] == "review" and post["content"]["image"]["headline"].endswith(
        "*sin caos*"
    )
    assert len(world.llm.calls) == calls  # editar no usa IA


def test_editing_an_approved_post_asks_for_approval_again(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    when = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    world.client.post(f"/social/posts/{post['id']}/approve", json={"scheduled_at": when})
    world.client.put(f"/social/posts/{post['id']}", json={"caption": CAPTION + " Gracias."})
    assert post["status"] == "review" and post["scheduled_at"] is None


def test_red_posts_cannot_be_approved_and_discarded_ones_never_publish(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    first, second, *_ = world.posts.rows.values()
    first["policy_status"] = "red"
    assert world.client.post(f"/social/posts/{first['id']}/approve", json={}).status_code == 422
    assert world.client.post(f"/social/posts/{second['id']}/discard").status_code == 200
    assert world.client.post(f"/social/posts/{second['id']}/approve", json={}).status_code == 409


def test_only_the_owner_sees_or_approves_a_post(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    other = {"Authorization": f"Bearer {make_token(sub='00000000-0000-0000-0000-000000000009')}"}
    for method, path in (("get", "urls"), ("post", "approve"), ("post", "discard")):
        url = f"/social/posts/{post['id']}/{path}"
        response = getattr(world.client, method)(
            url, headers=other, **({"json": {}} if method == "post" else {})
        )
        assert response.status_code == 404


def test_create_validates_the_request(world) -> None:
    pid = world.product["id"]
    assert world.client.post("/social/sets", json={"product_id": pid}).status_code == 422
    too_many = {"product_id": pid, "image": 10, "carousel": 10}
    assert world.client.post("/social/sets", json=too_many).status_code == 422
    http = {"product_id": pid, "image": 1, "link_url": "http://inseguro.com"}
    assert world.client.post("/social/sets", json=http).status_code == 422


def test_status_without_meta_says_to_connect(world) -> None:
    body = world.client.get("/social/status").json()
    assert body["configured"] is False and "Ajustes" in body["problem"]


def test_a_failed_plan_marks_the_set_as_error(monkeypatch) -> None:
    world = SocialWorld([])  # la IA no responde
    response = world.client.post(
        "/social/sets", json={"product_id": world.product["id"], "image": 1}
    )
    world.run_worker()
    assert world.sets.rows[response.json()["set_id"]]["status"] == "error"


# ───────────────────────────── Graph API simulada ─────────────────────────────


class Graph:
    """Graph API mínima: guarda cada pedido y responde como Meta."""

    def __init__(self, statuses=("IN_PROGRESS", "FINISHED")) -> None:
        self.requests: list[tuple[str, str, dict]] = []
        self.statuses = list(statuses)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/v25.0/")[-1] if "/v25.0/" in str(request.url) else ""
        data = dict(httpx.QueryParams(request.content.decode())) if request.method == "POST" else {}
        data |= dict(request.url.params)
        self.requests.append((request.method, path or str(request.url), data))
        if request.url.host == "rupload.facebook.com":
            assert request.headers["Authorization"] == "OAuth PAGE-TOKEN"
            assert request.headers["file_url"].startswith("https://")
            return httpx.Response(200, json={"success": True})
        if request.method == "GET" and data.get("fields") == "access_token":
            return httpx.Response(200, json={"access_token": "PAGE-TOKEN"})
        if request.method == "GET" and "status_code" in data.get("fields", ""):
            code = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return httpx.Response(200, json={"status_code": code, "status": code})
        if request.method == "GET":
            field = data.get("fields", "")
            return httpx.Response(200, json={field: f"https://example.test/{path}"})
        if path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "IGMEDIA"})
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": f"C{len(self.requests)}"})
        if path.endswith("/photos"):
            return httpx.Response(
                200, json={"id": f"P{len(self.requests)}", "post_id": "PAGE_POST"}
            )
        if path.endswith("/feed"):
            return httpx.Response(200, json={"id": "PAGE_FEED"})
        if path.endswith("/video_reels") and data.get("upload_phase") == "start":
            return httpx.Response(200, json={"video_id": "VID"})
        if path.endswith("/video_reels"):
            return httpx.Response(200, json={"success": True})
        return httpx.Response(404, json={"error": {"message": "no"}})


def publisher(graph: Graph) -> SocialPublisher:
    http = httpx.AsyncClient(transport=httpx.MockTransport(graph.handler))
    meta = MetaClient(
        access_token="USER-TOKEN", ad_account_id="1", page_id="PAGE", instagram_user_id="IG",
        http=http,
    )  # fmt: skip
    out = SocialPublisher(meta)
    out.poll_seconds = 0
    return out


def media(kind="image") -> Media:
    images = ["https://s.test/1.jpg", "https://s.test/2.jpg"] if kind == "carousel" else []
    if kind == "image":
        images = ["https://s.test/1.jpg"]
    return Media(
        kind=kind,
        images=images,
        video="https://s.test/reel.mp4" if kind == "reel" else None,
        cover="https://s.test/cover.jpg" if kind == "reel" else None,
        caption_instagram="IG text",
        caption_facebook="FB text",
    )


def test_instagram_image_waits_for_the_container_and_publishes() -> None:
    graph = Graph()
    done = asyncio.run(publisher(graph).instagram(media("image")))
    assert done.id == "IGMEDIA" and done.permalink
    posts = [(p, d) for m, p, d in graph.requests if m == "POST"]
    assert posts[0] == ("IG/media", {"image_url": "https://s.test/1.jpg", "caption": "IG text"})
    assert posts[-1] == ("IG/media_publish", {"creation_id": "C2"})
    tokens = [m for m in graph.requests if m[1] == "PAGE"]
    assert tokens  # se publica con el token de la página


def test_instagram_carousel_and_reel() -> None:
    graph = Graph(statuses=("FINISHED",))
    asyncio.run(publisher(graph).instagram(media("carousel")))
    posts = [d for m, p, d in graph.requests if m == "POST" and p == "IG/media"]
    assert [d.get("is_carousel_item") for d in posts[:2]] == ["true", "true"]
    assert posts[2]["media_type"] == "CAROUSEL" and posts[2]["children"].count(",") == 1
    graph = Graph(statuses=("FINISHED",))
    asyncio.run(publisher(graph).instagram(media("reel")))
    reel = next(d for m, p, d in graph.requests if p == "IG/media")
    assert reel["media_type"] == "REELS" and reel["share_to_feed"] == "true"
    assert reel["cover_url"] == "https://s.test/cover.jpg"


def test_instagram_processing_error_is_reported() -> None:
    from app.social.publish import PublishError

    graph = Graph(statuses=("ERROR",))
    with pytest.raises(PublishError):
        asyncio.run(publisher(graph).instagram(media("image")))
    assert not any(p.endswith("media_publish") for _, p, _ in graph.requests)


def test_facebook_photo_carousel_and_reel() -> None:
    graph = Graph()
    assert asyncio.run(publisher(graph).facebook(media("image"))).id == "PAGE_POST"
    graph = Graph()
    assert asyncio.run(publisher(graph).facebook(media("carousel"))).id == "PAGE_FEED"
    photos = [d for m, p, d in graph.requests if p == "PAGE/photos"]
    assert all(d["published"] == "false" for d in photos) and len(photos) == 2
    feed = next(d for m, p, d in graph.requests if p == "PAGE/feed")
    assert json.loads(feed["attached_media"]) == [{"media_fbid": "P2"}, {"media_fbid": "P3"}]
    graph = Graph()
    done = asyncio.run(publisher(graph).facebook(media("reel")))
    assert done.id == "VID"
    finish = [d for m, p, d in graph.requests if p == "PAGE/video_reels"][-1]
    assert finish["upload_phase"] == "finish" and finish["video_state"] == "PUBLISHED"
    assert finish["description"] == "FB text"


def test_the_publisher_has_no_way_to_spend_money() -> None:
    names = {n for n in dir(SocialPublisher) if not n.startswith("_")}
    assert not any(w in n for n in names for w in ("boost", "promote", "ads", "campaign"))


def test_a_post_changed_after_approval_is_not_published(world) -> None:
    world.create(image=2, carousel=1, reel=1)
    post = next(iter(world.posts.rows.values()))
    world.client.post(f"/social/posts/{post['id']}/approve", json={})
    world.client.post(f"/social/posts/{post['id']}/discard")  # se arrepintió antes de que corra
    world.run_worker()
    assert post["status"] == "discarded" and world.publisher.calls == []


def test_a_group_that_never_passes_is_skipped_without_losing_the_rest() -> None:
    bad = ImagePosts(posts=[image_post(hashtags=["uno"])] * 3)
    good = ImagePosts(posts=[image_post(), image_post("sale", topic="Otro tema")])
    service, llm = social_service([bad, bad, bad, good])
    out = asyncio.run(service.plan(user_id=USER, brief=a_brief(), counts={"image": 5}))
    assert len(out) == 2  # el primer grupo (3) no pasó; el segundo (2) sí
    assert len(llm.calls) == 4


def test_if_nothing_passes_the_plan_fails() -> None:
    bad = ImagePosts(posts=[image_post(hashtags=["uno"])])
    service, _ = social_service([bad, bad, bad])
    with pytest.raises(Exception):  # noqa: B017
        asyncio.run(service.plan(user_id=USER, brief=a_brief(), counts={"image": 1}))


def test_the_scheduler_waits_quietly_until_the_migration_exists(caplog) -> None:
    class Missing:
        async def due(self, now_iso):
            request = httpx.Request("GET", "https://db.test/rest/v1/social_posts")
            raise httpx.HTTPStatusError("404", request=request, response=httpx.Response(404))

    services = SimpleNamespace(social_posts=Missing(), jobs=MemoryJobs())
    now = datetime.now(UTC).isoformat()
    assert asyncio.run(enqueue_due_social(services, now)) == 0
    assert asyncio.run(enqueue_due_social(services, now)) == 0


def test_publishing_saves_its_percentage_and_a_detail_per_network(monkeypatch) -> None:
    monkeypatch.setattr(compose, "render_video", fake_video)
    world = SocialWorld([ImagePosts(posts=[image_post()])], FakePublisher(fail="facebook"))
    world.create(image=1)
    post = next(iter(world.posts.rows.values()))
    seen: list[dict] = []
    update = world.jobs.update

    async def spy(job_id, **values):
        if "progress" in values:
            seen.append(dict(values["progress"]))
        await update(job_id, **values)

    world.jobs.update = spy
    world.client.post(f"/social/posts/{post['id']}/approve", json={})
    world.run_worker()
    steps = [p for p in seen if p.get("step")]
    assert steps and all(p["post_id"] == post["id"] for p in steps)
    percents = [p["percent"] for p in steps]
    assert percents == sorted(percents)  # nunca retrocede
    assert {p["network"] for p in steps} == {"instagram", "facebook"}
    assert max(p["percent"] for p in steps if p["network"] == "instagram") <= 50  # 1 de 2 redes
    assert seen[-1]["percent"] == 100
    ok, failed = post["published"]["instagram"], post["published"]["facebook"]
    assert ok["items"] == 1 and ok["kind"] == "image" and ok["permalink"]
    assert failed["step"] == "publish" and "caído" in failed["error"]  # dónde y por qué


def test_the_publisher_reports_each_step_and_where_it_failed() -> None:
    graph = Graph(statuses=("IN_PROGRESS", "FINISHED"))
    pub = publisher(graph)
    steps: list[tuple[str, float, dict]] = []

    async def collect(step, fraction, detail):
        steps.append((step, fraction, detail))

    pub.on_progress = collect
    done = asyncio.run(pub.instagram(media("carousel")))
    assert done.items == 2
    names = [s for s, _, _ in steps]
    assert names[0] == "connect" and names[-1] == "link"
    assert {"upload", "processing", "publish"} <= set(names)
    uploads = [d for s, _, d in steps if s == "upload"]
    assert uploads[-1] == {"done": 2, "total": 2}
    fractions = [f for _, f, _ in steps]
    assert fractions == sorted(fractions) and all(0 <= f <= 1 for f in fractions)

    failing = publisher(Graph(statuses=("ERROR",)))
    from app.social.publish import PublishError

    with pytest.raises(PublishError):
        asyncio.run(failing.instagram(media("reel")))
    assert failing.step == "processing"


def test_a_broken_progress_callback_never_stops_publishing() -> None:
    pub = publisher(Graph())

    async def broken(*_):
        raise RuntimeError("sin base")

    pub.on_progress = broken
    assert asyncio.run(pub.facebook(media("image"))).id == "PAGE_POST"


def test_an_interrupted_publish_marks_the_waiting_network_as_failed() -> None:
    from app.worker import fail_social

    world = SocialWorld([ImagePosts(posts=[image_post()])], FakePublisher())
    world.create(image=1)
    post = next(iter(world.posts.rows.values()))
    post.update(
        status="publishing",
        published={"instagram": {"id": "1"}, "facebook": {"state": "waiting"}},
    )
    job = {
        "kind": "social_publish",
        "payload": {"post_id": post["id"]},
        "progress": {"step": "upload"},
    }
    asyncio.run(fail_social(world.services, job, RuntimeError("worker reiniciado")))
    assert post["status"] == "partial"
    assert post["published"]["instagram"] == {"id": "1"}
    assert post["published"]["facebook"]["step"] == "upload"
    assert post["published"]["facebook"]["error"]

"""Subida a Meta (siempre en pausa) y lectura de métricas: cliente HTTP, jobs y endpoints."""

import asyncio
import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest

from app.ads.meta import client as meta_client
from app.ads.meta.client import AdAccount, MetaClient, MetaError, minor_units
from app.ads.meta.jobs import purchase_value, result_row
from app.config import Settings
from app.worker import enqueue_meta_syncs
from tests.test_api_ads import SETTINGS, AdsWorld, plan_responses
from tests.test_auth import ALLOWED, SECRET
from tests.test_pipeline import USER

TOKEN = "EAAB" + "x" * 40  # falso
TINY_PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
BODY = {
    "link_url": "https://tienda.example.com/producto",
    "objective": "traffic",
    "daily_budget": 5,
    "countries": ["mx", "co"],
    # La mayoría de las pruebas usan la estructura de una campaña (un anuncio por archivo); la
    # CBO 3-1-5 tiene sus propias pruebas al final.
    "budget_mode": "abo",
}


# ───────────────────────────── cliente HTTP ─────────────────────────────


def make_client(handler) -> MetaClient:
    return MetaClient(
        access_token=TOKEN,
        ad_account_id="123",
        page_id="999",
        pixel_id="555",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def run(coro):
    return asyncio.run(coro)


def test_everything_the_client_creates_is_paused_and_the_token_is_only_in_the_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/adimages"):
            return httpx.Response(200, json={"images": {"a.png": {"hash": "H1"}}})
        if request.method == "GET":
            return httpx.Response(
                200, json={"name": "Cuenta", "currency": "USD", "account_status": 1}
            )
        return httpx.Response(200, json={"id": "777"})

    async def flow() -> None:
        c = make_client(handler)
        assert await c.upload_image("a.png", b"png") == "H1"
        campaign = await c.create_campaign("c", "traffic")
        adset = await c.create_adset(
            name="s", campaign_id=campaign, objective="traffic", daily_budget=5, countries=["MX"]
        )
        creative = await c.create_creative(
            name="n",
            image_hash="H1",
            link="https://x.example.com",
            message="m",
            headline="h",
            description="d",
            cta="LEARN_MORE",
        )
        await c.create_ad(name="n", adset_id=adset, creative_id=creative)

    run(flow())
    created = [r for r in seen if r.method == "POST" and not r.url.path.endswith("/adimages")]
    assert len(created) == 4
    statuses = {
        r.url.path.rsplit("/", 1)[-1]: parse_qs(r.content.decode()).get("status") for r in created
    }
    assert statuses["campaigns"] == ["PAUSED"]
    assert statuses["adsets"] == ["PAUSED"]
    assert statuses["ads"] == ["PAUSED"]
    for r in seen:
        assert TOKEN not in str(r.url)
        assert r.headers["authorization"] == f"Bearer {TOKEN}"
    assert not any(b"ACTIVE" in r.content for r in seen)


def test_the_budget_goes_in_the_smallest_currency_unit() -> None:
    assert minor_units(12.5, "USD") == 1250
    assert minor_units(5000, "CLP") == 5000
    assert minor_units(0.01, "MXN") == 1


def test_adset_budget_and_targeting_are_sent_as_meta_expects() -> None:
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"name": "C", "currency": "CLP", "account_status": 1})
        sent.update(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"id": "1"})

    run(
        make_client(handler).create_adset(
            name="s", campaign_id="9", objective="sales", daily_budget=7000, countries=["CL"]
        )
    )
    assert sent["daily_budget"] == ["7000"]
    targeting = json.loads(sent["targeting"][0])
    assert targeting["geo_locations"] == {"countries": ["CL"]}
    assert targeting["targeting_automation"] == {"advantage_audience": 0}
    assert json.loads(sent["promoted_object"][0]) == {
        "pixel_id": "555",
        "custom_event_type": "PURCHASE",
    }


def test_sales_objective_without_a_pixel_is_refused() -> None:
    c = MetaClient(access_token=TOKEN, ad_account_id="1", page_id="2")

    async def go() -> None:
        c._currency = "USD"
        await c.create_adset(
            name="s", campaign_id="9", objective="sales", daily_budget=5, countries=["MX"]
        )

    with pytest.raises(MetaError, match="META_PIXEL_ID"):
        run(go())


def test_meta_errors_become_a_short_message_without_secrets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"error": {"message": "Invalid parameter", "code": 100, "error_subcode": 33}}
        )

    with pytest.raises(MetaError) as info:
        run(make_client(handler).create_campaign("c", "traffic"))
    assert info.value.code == 100 and info.value.subcode == 33
    assert TOKEN not in str(info.value)


def test_rate_limits_are_retried_and_other_errors_are_not(monkeypatch) -> None:
    async def no_sleep(_):  # no esperar de verdad
        return None

    monkeypatch.setattr(meta_client.asyncio, "sleep", no_sleep)
    calls = {"n": 0}

    def limited(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(400, json={"error": {"message": "limit", "code": 17}})
        return httpx.Response(200, json={"id": "5"})

    assert run(make_client(limited).create_campaign("c", "traffic")) == "5"
    assert calls["n"] == 3

    calls["n"] = 0

    def invalid(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"error": {"message": "no", "code": 100}})

    with pytest.raises(MetaError):
        run(make_client(invalid).create_campaign("c", "traffic"))
    assert calls["n"] == 1


def test_insights_follow_the_pagination() -> None:
    pages = {
        None: {"data": [{"ad_id": "1"}], "paging": {"cursors": {"after": "A"}, "next": "x"}},
        "A": {"data": [{"ad_id": "2"}], "paging": {"cursors": {"after": "B"}}},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=pages[request.url.params.get("after")])

    rows = run(make_client(handler).insights(["1", "2"], "2026-01-01", "2026-01-31"))
    assert [r["ad_id"] for r in rows] == ["1", "2"]


def test_ad_reviews_reads_each_ad_by_id_without_the_ids_parameter(monkeypatch) -> None:
    """v26+ rechaza `GET /?ids=...`: cada anuncio se lee por su id, con concurrencia acotada."""
    import app.ads.meta.client as client_module

    monkeypatch.setattr(client_module, "REVIEW_CONCURRENCY", 2)
    seen: list[httpx.Request] = []
    active = peak = 0
    feedback = {"global": {"Afirmaciones engañosas": "Promete un resultado"}}

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        seen.append(request)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        ad_id = request.url.path.rsplit("/", 1)[-1]
        if ad_id == "gone":
            return httpx.Response(
                400, json={"error": {"message": "Object does not exist", "code": 100}}
            )
        body = {"id": ad_id, "effective_status": "PAUSED"}
        if ad_id == "a2":
            body |= {"effective_status": "DISAPPROVED", "ad_review_feedback": feedback}
        return httpx.Response(200, json=body)

    reviews = run(make_client(handler).ad_reviews(["a1", "a2", "a3", "gone", "a1"]))
    assert reviews == {
        "a1": {"status": "PAUSED", "reasons": []},
        "a2": {
            "status": "DISAPPROVED",
            "reasons": [{"policy": "Afirmaciones engañosas", "detail": "Promete un resultado"}],
        },
        "a3": {"status": "PAUSED", "reasons": []},
    }
    assert all(r.method == "GET" and "ids" not in r.url.params for r in seen)
    assert sorted(r.url.path.rsplit("/", 1)[-1] for r in seen) == ["a1", "a2", "a3", "gone"]
    assert all(r.url.params["fields"] == "effective_status,ad_review_feedback" for r in seen)
    assert peak <= 2


def test_ad_reviews_retries_rate_limits_and_raises_other_errors(monkeypatch) -> None:
    import app.ads.meta.client as client_module

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(client_module.asyncio, "sleep", no_sleep)
    calls = {"n": 0}

    def limited(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(400, json={"error": {"message": "limit", "code": 17}})
        return httpx.Response(200, json={"effective_status": "ACTIVE"})

    assert run(make_client(limited).ad_reviews(["a1"])) == {
        "a1": {"status": "ACTIVE", "reasons": []}
    }
    assert calls["n"] == 2

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "bad token", "code": 190}})

    with pytest.raises(MetaError):
        run(make_client(broken).ad_reviews(["a1"]))


def test_unconfigured_client_never_calls_meta() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no debe llamar a Meta")

    c = MetaClient(
        access_token="",
        ad_account_id="",
        page_id="",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    assert not c.configured()
    with pytest.raises(MetaError):
        run(c.create_campaign("c", "traffic"))


# ───────────────────────────── métricas ─────────────────────────────


def test_purchases_prefer_the_omnichannel_action() -> None:
    rows = [
        {"action_type": "purchase", "value": "2"},
        {"action_type": "omni_purchase", "value": "3"},
    ]
    assert purchase_value(rows) == 3
    assert purchase_value([{"action_type": "purchase", "value": "2"}]) == 2
    assert purchase_value(None) == 0
    assert purchase_value([{"action_type": "omni_purchase", "value": "x"}]) == 0


def test_an_insight_row_becomes_an_ads_result() -> None:
    row = result_row(
        {"id": "c1"},
        "u1",
        {
            "date_start": "2026-10-20",
            "spend": "12.345",
            "impressions": "1500",
            "inline_link_clicks": "30",
            "actions": [{"action_type": "omni_purchase", "value": "2"}],
            "action_values": [{"action_type": "omni_purchase", "value": "58.0"}],
        },
    )
    assert row == {
        "user_id": "u1",
        "creative_id": "c1",
        "day": "2026-10-20",
        "spend": 12.35,
        "impressions": 1500,
        "clicks": 30,
        "purchases": 2,
        "revenue": 58.0,
        "source": "meta",
    }


# ───────────────────────────── jobs y endpoints ─────────────────────────────


class FakeMeta:
    """Doble en memoria de MetaClient: registra lo que se crea."""

    def __init__(self, *, configured=True, fail_ads=0) -> None:
        self._configured = configured
        self.fail_ads = fail_ads
        self.created: list[tuple[str, dict]] = []
        self.n = 0
        self.insight_rows: list[dict] = []
        self.ad_status = "PAUSED"
        self.gone: dict[str, str | None] = {}  # campañas borradas (None) o archivadas en Meta
        self.refuse_placements = False
        self.review: dict[str, tuple[str, list]] = {}  # ad_id → (estado, razones)

    async def object_status(self, object_id: str) -> str | None:
        return self.gone.get(object_id, "PAUSED")

    def configured(self) -> bool:
        return self._configured

    def _id(self, kind: str, **info) -> str:
        self.n += 1
        self.created.append((kind, info))
        return f"{kind}-{self.n}"

    async def currency(self) -> str:
        return "USD"

    async def account_info(self) -> AdAccount:
        return AdAccount(id="act_1", name="Mi cuenta", currency="USD", status=1)

    async def upload_image(self, filename, data) -> str:
        assert data[:4] == b"\x89PNG"
        return self._id("hash", filename=filename)

    async def create_campaign(self, name, objective, daily_budget=None) -> str:
        return self._id("campaign", name=name, objective=objective, daily_budget=daily_budget)

    async def create_adset(self, **info) -> str:
        return self._id("adset", **info)

    async def create_creative(self, **info) -> str:
        return self._id("creative", **info)

    async def create_placement_creative(self, **info) -> str:
        if self.refuse_placements:
            raise MetaError("asset_feed_spec no admitido", code=100)
        return self._id("placement_creative", **info)

    async def create_ad(self, **info) -> str:
        if self.fail_ads:
            self.fail_ads -= 1
            raise MetaError("anuncio rechazado", code=100)
        return self._id("ad", **info)

    async def upload_video(self, filename, data) -> str:
        assert data[4:8] == b"ftyp"
        return self._id("video", filename=filename)

    async def wait_video_ready(self, video_id) -> None:
        self._id("waited", video_id=video_id)

    async def create_video_creative(self, **info) -> str:
        return self._id("video_creative", **info)

    async def insights(self, ad_ids, since, until) -> list[dict]:
        return [r for r in self.insight_rows if r["ad_id"] in ad_ids]

    async def ad_statuses(self, ad_ids) -> dict[str, str]:
        return {a: self.ad_status for a in ad_ids}

    async def ad_reviews(self, ad_ids) -> dict[str, dict]:
        return {
            a: {"status": self.review.get(a, (self.ad_status, []))[0],
                "reasons": self.review.get(a, (self.ad_status, []))[1]}
            for a in ad_ids
        }  # fmt: skip

    async def set_daily_budget(self, object_id, amount) -> None:
        self._id("budget", object_id=object_id, amount=amount)

    async def pause(self, object_id) -> None:
        self._id("pause", object_id=object_id)

    async def set_start_time(self, adset_id, start_time) -> None:
        self._id("start", object_id=adset_id, start_time=start_time)

    def kinds(self, kind: str) -> list[dict]:
        return [info for k, info in self.created if k == kind]


def meta_world(meta: FakeMeta | None = None, **kw) -> tuple[AdsWorld, str, FakeMeta]:
    meta = meta or FakeMeta(**kw)
    w = AdsWorld(plan_responses(), meta=meta)
    w.services.settings = Settings(
        _env_file=None,
        supabase_jwt_secret=SECRET,
        allowed_emails=[ALLOWED],
        meta_access_token=TOKEN,
        meta_ad_account_id="1",
        meta_page_id="2",
        meta_pixel_id="3",
    )
    response = w.client.post("/ads/batches", json=w.batch_body())
    w.run_worker()
    batch_id = response.json()["batch_id"]
    # Sin componer de verdad (WeasyPrint/pdfium son lentos y esto no los necesita): cada creativo
    # queda «compuesto» con un PNG mínimo en Storage.
    for c in w.creatives.rows.values():
        path = f"{USER}/ads/{batch_id}/{c['filename']}"
        w.storage.objects[path] = TINY_PNG
        c.update(status="rendered", storage_path=path)
    return w, batch_id, meta


def publish(w: AdsWorld, batch_id: str, **over):
    return w.client.post(f"/ads/batches/{batch_id}/meta", json={**BODY, **over})


def test_publishing_creates_campaign_adset_and_one_paused_ad_per_creative() -> None:
    w, batch_id, meta = meta_world()
    response = publish(w, batch_id)
    assert response.status_code == 202, response.text
    w.run_worker()

    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    creatives = list(w.creatives.rows.values())
    assert state["status"] == "done"
    assert state["uploaded"] == state["total"] == len(creatives) == 4
    assert state["failed"] == 0 and state["active_ads"] == 0
    angles = {c["angle"] for c in creatives}
    # ABO: una campaña sin presupuesto y un conjunto por ángulo con el presupuesto repartido.
    assert len(meta.kinds("campaign")) == 1 and len(meta.kinds("adset")) == len(angles)
    assert meta.kinds("campaign")[0]["daily_budget"] is None
    assert sum(a["daily_budget"] for a in meta.kinds("adset")) == BODY["daily_budget"]
    assert meta.kinds("adset")[0]["countries"] == ["CO", "MX"]
    assert state["budget_mode"] == "abo" and state["adsets"] == len(angles)
    assert len(meta.kinds("ad")) == 4
    for c in creatives:
        assert c["meta"]["ad_id"].startswith("ad-")
    # El anuncio se llama como el archivo: así lo empareja también la importación CSV.
    names = {i["name"] for i in meta.kinds("creative")}
    assert names == {c["filename"].removesuffix(".png") for c in creatives}
    # Y no se llamó a la IA para subir.
    assert len(w.llm.calls) == 2


TINY_MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32


def add_video(w: AdsWorld, batch_id: str, **over) -> dict:
    """Un video ya listo en el lote (sin renderizar de verdad: eso lo prueba test_video)."""
    path = f"{USER}/ads/{batch_id}/videos/x_mecanismo_video_9x16_v1.mp4"
    w.storage.objects[path] = TINY_MP4
    w.storage.objects[path.removesuffix(".mp4") + ".png"] = TINY_PNG
    row = {
        "batch_id": batch_id,
        "user_id": USER,
        "angle": "mecanismo",
        "avatar": "a",
        "ratio": "9x16",
        "filename": "x_mecanismo_video_9x16_v1.mp4",
        "status": "ready",
        "storage_path": path,
        "thumb_path": path.removesuffix(".mp4") + ".png",
        "policy_status": "green",
        "ad_copy": {
            "primary_short": "Corto",
            "primary_long": "Largo",
            "headline": "Titular",
            "description": "Desc",
            "cta": "LEARN_MORE",
        },
        **over,
    }
    return asyncio.run(w.videos.insert(row))


def test_videos_are_published_paused_with_their_thumbnail_and_resume_without_duplicates() -> None:
    w, batch_id, meta = meta_world()
    video = add_video(w, batch_id)
    add_video(w, batch_id, filename="rojo.mp4", policy_status="red")  # nunca se sube
    assert publish(w, batch_id).status_code == 202
    w.run_worker()
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["status"] == "done" and state["total"] == 5 and state["uploaded"] == 5
    ids = w.videos.rows[video["id"]]["meta"]
    assert ids["video_id"].startswith("video-") and ids["ad_id"].startswith("ad-")
    [creative] = meta.kinds("video_creative")
    assert creative["thumbnail_hash"] == ids["thumbnail_hash"]  # miniatura = el gancho completo
    assert creative["name"] == "x_mecanismo_video_9x16_v1" and creative["headline"] == "Titular"
    assert len(meta.kinds("waited")) == 1  # se esperó a que Meta procesara el video
    assert len(meta.kinds("video")) == 1  # el rojo no se subió
    # Repetir completa lo que falte sin volver a subir el video.
    assert publish(w, batch_id).status_code == 202
    w.run_worker()
    assert len(meta.kinds("video")) == 1 and len(meta.kinds("ad")) == 5


def test_a_batch_with_only_videos_can_be_published() -> None:
    w, batch_id, _ = meta_world()
    for c in w.creatives.rows.values():
        c.update(status="planned", storage_path=None)
    assert publish(w, batch_id).status_code == 409  # nada apto todavía
    add_video(w, batch_id)
    assert publish(w, batch_id).status_code == 202


def test_the_video_client_waits_for_processing_and_creates_a_paused_ad() -> None:
    seen: list[httpx.Request] = []
    polls = iter(["processing", "ready"])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/advideos"):
            return httpx.Response(200, json={"id": "V1"})
        if request.method == "GET":
            return httpx.Response(200, json={"status": {"video_status": next(polls)}})
        return httpx.Response(200, json={"id": "777"})

    async def flow() -> None:
        c = make_client(handler)
        c.video_poll_seconds = 0
        assert await c.upload_video("v.mp4", TINY_MP4) == "V1"
        await c.wait_video_ready("V1")
        creative = await c.create_video_creative(
            name="v", video_id="V1", thumbnail_hash="H", link="https://x.example.com",
            message="m", headline="h", description="d", cta="LEARN_MORE",
        )  # fmt: skip
        await c.create_ad(name="v", adset_id="S", creative_id=creative)

    run(flow())
    gets = [r for r in seen if r.method == "GET"]
    assert len(gets) == 2  # «processing» y luego «ready»
    spec = parse_qs(next(r for r in seen if r.url.path.endswith("/adcreatives")).content.decode())
    assert '"video_id": "V1"' in spec["object_story_spec"][0]
    ad = next(r for r in seen if r.url.path.endswith("/ads"))
    assert parse_qs(ad.content.decode())["status"] == ["PAUSED"]
    assert all(TOKEN not in str(r.url) for r in seen)


def test_a_video_meta_could_not_process_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": {"video_status": "error"}})

    c = make_client(handler)
    with pytest.raises(MetaError, match="procesar"):
        run(c.wait_video_ready("V1"))


def test_a_failed_ad_leaves_the_batch_partial_and_retrying_only_completes_the_rest() -> None:
    meta = FakeMeta(fail_ads=1)
    w, batch_id, meta = meta_world(meta)
    publish(w, batch_id)
    w.run_worker()
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["status"] == "partial" and state["uploaded"] == 3 and state["failed"] == 1
    assert "rechazado" in state["error"]

    publish(w, batch_id)
    w.run_worker()
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["status"] == "done" and state["uploaded"] == 4
    angles = {c["angle"] for c in w.creatives.rows.values()}
    assert len(meta.kinds("campaign")) == 1 and len(meta.kinds("adset")) == len(
        angles
    )  # nada se duplica
    assert len(meta.kinds("ad")) == 4 and len(meta.kinds("hash")) == 4


def test_red_policy_creatives_are_never_uploaded() -> None:
    w, batch_id, meta = meta_world()
    first = next(iter(w.creatives.rows.values()))
    first["policy_status"] = "red"
    publish(w, batch_id)
    w.run_worker()
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["skipped"] == 1 and state["uploaded"] == 3
    assert "ad_id" not in (first.get("meta") or {})


def test_publish_validates_the_link_budget_countries_and_objective() -> None:
    w, batch_id, _ = meta_world()
    for over in (
        {"link_url": "http://tienda.example.com/x"},
        {"link_url": "https://user:pw@tienda.example.com/x"},
        {"link_url": "https://localhost/x"},
        {"daily_budget": 0},
        {"daily_budget": 100000},
        {"countries": []},
        {"countries": ["MEX"]},
        {"objective": "reach"},
    ):
        assert publish(w, batch_id, **over).status_code == 422, over


def test_sales_objective_needs_a_pixel() -> None:
    w, batch_id, _ = meta_world()
    w.services.settings = Settings(
        _env_file=None,
        supabase_jwt_secret=SECRET,
        allowed_emails=[ALLOWED],
        meta_access_token=TOKEN,
        meta_ad_account_id="1",
        meta_page_id="2",
    )
    assert publish(w, batch_id, objective="sales").status_code == 422


def test_publishing_requires_meta_composed_images_and_ownership() -> None:
    w, batch_id, _ = meta_world(configured=False)
    assert publish(w, batch_id).status_code == 503

    w2 = AdsWorld(plan_responses(), meta=FakeMeta())
    created = w2.client.post("/ads/batches", json=w2.batch_body())
    w2.run_worker()
    assert publish(w2, created.json()["batch_id"]).status_code == 409  # aún sin imágenes

    w3, batch3, _ = meta_world()
    other = {"Authorization": w3.as_user("00000000-0000-0000-0000-000000000099")["Authorization"]}
    assert (
        w3.client.post(f"/ads/batches/{batch3}/meta", json=BODY, headers=other).status_code == 404
    )
    assert w3.client.get(f"/ads/batches/{batch3}/meta", headers=other).status_code == 404


def test_one_meta_operation_at_a_time_and_no_silent_changes_to_an_existing_campaign() -> None:
    w, batch_id, _ = meta_world()
    assert publish(w, batch_id).status_code == 202
    assert publish(w, batch_id).status_code == 409  # ya hay una en curso
    assert w.client.post(f"/ads/batches/{batch_id}/meta/sync").status_code == 409
    w.run_worker()
    conflict = publish(w, batch_id, daily_budget=50)  # otra configuración
    assert conflict.status_code == 409 and "presupuesto diario" in conflict.text
    assert publish(w, batch_id, countries=["co", "mx"]).status_code == 202  # la misma: completa


def test_sync_needs_a_published_batch() -> None:
    w, batch_id, _ = meta_world()
    assert w.client.post(f"/ads/batches/{batch_id}/meta/sync").status_code == 409


def test_sync_stores_daily_results_and_warns_when_someone_activates_an_ad() -> None:
    w, batch_id, meta = meta_world()
    publish(w, batch_id)
    w.run_worker()
    creative = next(iter(w.creatives.rows.values()))
    meta.insight_rows = [
        {
            "ad_id": creative["meta"]["ad_id"],
            "date_start": "2026-10-20",
            "spend": "10.00",
            "impressions": "2000",
            "inline_link_clicks": "40",
            "actions": [{"action_type": "omni_purchase", "value": "1"}],
            "action_values": [{"action_type": "omni_purchase", "value": "19"}],
        },
        {"ad_id": "ajeno", "date_start": "2026-10-20", "spend": "99"},
    ]
    meta.ad_status = "ACTIVE"
    assert w.client.post(f"/ads/batches/{batch_id}/meta/sync").status_code == 202
    w.run_worker()

    [result] = list(w.results.rows.values())
    assert result["creative_id"] == creative["id"] and result["source"] == "meta"
    assert (result["spend"], result["impressions"], result["clicks"]) == (10.0, 2000, 40)
    assert (result["purchases"], result["revenue"]) == (1, 19.0)
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["active_ads"] == 4 and state["synced_at"]
    assert state["status"] == "done"  # leer métricas no cambia el estado de la subida


def test_a_crashed_publish_does_not_stay_publishing_forever() -> None:
    class Broken(FakeMeta):
        async def upload_image(self, filename, data):
            raise RuntimeError("boom")

    w, batch_id, _ = meta_world(Broken())
    publish(w, batch_id)
    w.run_worker()
    # el worker real marca el job como error; el lote no queda «publicando»
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["status"] != "publishing"


def test_status_endpoint_reports_what_is_missing_without_exposing_secrets() -> None:
    w, _, _ = meta_world()
    w.services.settings = SETTINGS
    body = w.client.get("/ads/meta/status").json()
    assert body["configured"] is False
    assert body["missing"] == ["META_ACCESS_TOKEN", "META_AD_ACCOUNT_ID", "META_PAGE_ID"]

    w.services.settings = Settings(
        _env_file=None,
        supabase_jwt_secret=SECRET,
        allowed_emails=[ALLOWED],
        meta_access_token=TOKEN,
        meta_ad_account_id="1",
        meta_page_id="2",
        meta_pixel_id="3",
    )
    ok = w.client.get("/ads/meta/status")
    assert ok.json()["configured"] is True and ok.json()["account_name"] == "Mi cuenta"
    assert ok.json()["sales_available"] is True
    assert TOKEN not in ok.text


def test_the_worker_queues_a_sync_for_published_batches_only_once() -> None:
    w, batch_id, _ = meta_world()
    services = SimpleNamespace(meta=w.services.meta, ad_batches=w.batches, jobs=w.jobs)
    assert asyncio.run(enqueue_meta_syncs(services)) == 0  # aún sin publicar
    publish(w, batch_id)
    w.run_worker()
    assert asyncio.run(enqueue_meta_syncs(services)) == 1
    assert asyncio.run(enqueue_meta_syncs(services)) == 0  # ya hay uno en cola
    assert USER  # el lote es del usuario de las pruebas


def test_meta_variables_are_documented_and_only_the_backend_knows_them() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    example = (root / ".env.example").read_text(encoding="utf-8")
    for name in ("META_ACCESS_TOKEN", "META_AD_ACCOUNT_ID", "META_PAGE_ID", "META_PIXEL_ID"):
        assert name in example
    for path in (root / "frontend").rglob("*.ts*"):
        if "node_modules" in path.parts or ".next" in path.parts:
            continue
        assert "META_ACCESS_TOKEN" not in path.read_text(encoding="utf-8", errors="ignore"), path


def test_abo_splits_the_budget_evenly_between_one_adset_per_angle() -> None:
    w, batch_id, meta = meta_world()
    assert publish(w, batch_id, budget_mode="abo", daily_budget=10).status_code == 202
    w.run_worker()
    angles = {c["angle"] for c in w.creatives.rows.values()}
    assert meta.kinds("campaign")[0]["daily_budget"] is None  # ABO: nada en la campaña
    shares = [a["daily_budget"] for a in meta.kinds("adset")]
    assert len(shares) == len(angles) and sum(shares) == pytest.approx(10, abs=0.05)
    # Cada anuncio va al conjunto de su ángulo.
    state = w.batches.rows[batch_id]["meta"]
    adset_of_ad = {a["name"]: a["adset_id"] for a in meta.kinds("ad")}
    for c in w.creatives.rows.values():
        assert adset_of_ad[c["filename"].removesuffix(".png")] == state["adset_ids"][c["angle"]]
    # Cambiar de ABO a CBO en una campaña ya creada no se hace a escondidas.
    assert publish(w, batch_id, daily_budget=10, budget_mode="cbo").status_code == 409


def test_an_old_single_adset_campaign_is_completed_as_before() -> None:
    w, batch_id, meta = meta_world()
    w.batches.rows[batch_id]["meta"] = {
        **BODY,
        "countries": ["CO", "MX"],
        "campaign_id": "campaign-old",
        "adset_id": "adset-old",
    }
    assert publish(w, batch_id, budget_mode="abo").status_code == 202
    w.run_worker()
    assert not meta.kinds("campaign") and not meta.kinds("adset")
    assert {a["adset_id"] for a in meta.kinds("ad")} == {"adset-old"}


def test_an_archived_or_deleted_campaign_is_replaced_by_a_new_one() -> None:
    w, batch_id, meta = meta_world()
    publish(w, batch_id)
    w.run_worker()
    old = w.batches.rows[batch_id]["meta"]["campaign_id"]
    meta.gone[old] = "ARCHIVED"  # el usuario la borró en Ads Manager
    # Ni siquiera con otros ajustes da conflicto: la campaña vieja ya no existe.
    assert publish(w, batch_id, daily_budget=9).status_code == 202
    w.run_worker()
    state = w.batches.rows[batch_id]["meta"]
    assert state["campaign_id"] != old and state["status"] == "done"
    assert len(meta.kinds("campaign")) == 2
    # Las imágenes ya subidas a la cuenta se reutilizan; los anuncios se crean de nuevo.
    assert len(meta.kinds("hash")) == 4 and len(meta.kinds("ad")) == 8


def test_a_new_campaign_can_be_asked_for_and_old_ones_without_budget_mode_do_not_conflict() -> None:
    w, batch_id, meta = meta_world()
    old = {k: v for k, v in BODY.items() if k != "budget_mode"}  # anterior a la opción CBO/ABO
    w.batches.rows[batch_id]["meta"] = {
        **old, "countries": ["CO", "MX"], "campaign_id": "campaign-old", "adset_id": "adset-old",
    }  # fmt: skip
    # Sin modo guardado (campaña anterior a CBO/ABO): pedir CBO no es «otro ajuste».
    assert publish(w, batch_id, budget_mode="cbo").status_code == 202
    w.run_worker()
    assert {a["adset_id"] for a in meta.kinds("ad")} == {"adset-old"}
    # Y siempre se puede empezar una campaña nueva a pedido.
    assert (
        publish(w, batch_id, new_campaign=True, daily_budget=20, budget_mode="cbo").status_code
        == 202
    )
    w.run_worker()
    state = w.batches.rows[batch_id]["meta"]
    assert state["campaign_id"] != "campaign-old" and state["budget_mode"] == "cbo"


def test_the_plan_lists_what_will_be_uploaded_and_why_the_rest_is_not() -> None:
    w, batch_id, _ = meta_world()
    rows = list(w.creatives.rows.values())
    by_group: dict[str, list[dict]] = {}
    for c in rows:
        by_group.setdefault(c["group_id"], []).append(c)
    red_group, planned_group = list(by_group.values())
    for c in red_group:
        c["policy_status"] = "red"
    for c in planned_group:
        c["status"] = "planned"
    plan = w.client.get(f"/ads/batches/{batch_id}/meta/plan?mode=abo").json()
    reasons = {i["id"]: (i["action"], i["reason"]) for i in plan["items"]}
    assert reasons[f"g:{red_group[0]['group_id']}"] == ("skipped", "red")
    assert reasons[f"g:{planned_group[0]['group_id']}"] == ("skipped", "not_rendered")
    assert plan["upload"] == 0 and plan["skipped"] == 2

    planned_group[0]["status"] = "rendered"  # solo uno de sus formatos está listo
    plan = w.client.get(f"/ads/batches/{batch_id}/meta/plan?mode=abo").json()
    assert plan["structure"] == "angles" and plan["upload"] == 1
    publish(w, batch_id)
    w.run_worker()
    after = w.client.get(f"/ads/batches/{batch_id}/meta/plan").json()
    assert after["uploaded"] == 1 and after["upload"] == 0 and after["structure"] == "angles"


# ───────────────────────────── CBO 3-1-5 ─────────────────────────────

ANGLES = ("dolor", "mecanismo", "oferta", "objecion", "lista", "transformacion")


def add_group(w: AdsWorld, batch_id: str, n: int, angle: str, ratios=("4x5", "9x16"), score=7):
    """Un borrador de imagen más (con sus formatos) ya compuesto."""
    import uuid

    template = next(iter(w.creatives.rows.values()))
    group = str(uuid.uuid4())
    for ratio in ratios:
        cid = str(uuid.uuid4())
        name = f"p_{angle}_{n}_{ratio}_v1.png"
        path = f"{USER}/ads/{batch_id}/{name}"
        w.storage.objects[path] = TINY_PNG
        w.creatives.rows[cid] = {
            **template, "id": cid, "group_id": group, "ratio": ratio, "angle": angle,
            "filename": name, "storage_path": path, "status": "rendered", "pre_score": score,
            "policy_status": "green", "meta": None, "created_at": f"2026-12-01T00:00:{n:02d}Z",
        }  # fmt: skip
    return group


def split_world(images: int, videos: int) -> tuple[AdsWorld, str, FakeMeta]:
    w, batch_id, meta = meta_world()
    for c in list(w.creatives.rows.values()):  # empezamos de un lote limpio
        c["status"] = "discarded"
    for n in range(images):
        add_group(w, batch_id, n, ANGLES[n % len(ANGLES)])
    for n in range(videos):
        add_video(w, batch_id, angle=ANGLES[n % len(ANGLES)], filename=f"v_{n}_9x16.mp4")
    return w, batch_id, meta


def test_cbo_creates_three_campaigns_with_one_adset_and_five_different_ads_each() -> None:
    w, batch_id, meta = split_world(images=14, videos=4)
    plan = w.client.get(f"/ads/batches/{batch_id}/meta/plan").json()
    assert plan["structure"] == "split" and plan["campaigns"] == 3 and plan["upload"] == 15
    assert sum(1 for i in plan["items"] if i["reason"] == "reserve") == 3  # 18 piezas, 15 entran
    assert publish(w, batch_id, budget_mode="cbo", daily_budget=15).status_code == 202
    w.run_worker()

    state = w.batches.rows[batch_id]["meta"]
    assert state["status"] == "done" and state["structure"] == "3x1x5"
    assert state["uploaded"] == state["total"] == 15
    campaigns = meta.kinds("campaign")
    assert len(campaigns) == 3 and len(meta.kinds("adset")) == 3
    # El presupuesto es el total del día: cada campaña CBO lleva un tercio y los conjuntos nada.
    assert [c["daily_budget"] for c in campaigns] == [5.0, 5.0, 5.0]
    assert all(a["daily_budget"] is None for a in meta.kinds("adset"))
    ads = meta.kinds("ad")
    assert len(ads) == 15
    per_adset: dict[str, list[str]] = {}
    for a in ads:
        per_adset.setdefault(a["adset_id"], []).append(a["name"])
    assert sorted(len(v) for v in per_adset.values()) == [5, 5, 5]
    # Ningún anuncio se repite entre campañas y cada campaña lleva al menos un video.
    assert len({a["name"] for a in ads}) == 15
    for names in per_adset.values():
        assert any(n.startswith("v_") for n in names)
    # Cada mensaje de imagen es UN anuncio con sus dos formatos (feed y stories/reels).
    assert len(meta.kinds("placement_creative")) == 11 and len(meta.kinds("video_creative")) == 4
    # Los ángulos se mezclan dentro de cada campaña.
    angle_of = {c["filename"].removesuffix(".png"): c["angle"] for c in w.creatives.rows.values()}
    angle_of |= {v["filename"].removesuffix(".mp4"): v["angle"] for v in w.videos.rows.values()}
    for names in per_adset.values():
        assert len({angle_of[n] for n in names}) >= 3


def test_cbo_with_fewer_pieces_spreads_them_evenly_and_resumes_without_moving_ads() -> None:
    meta = FakeMeta(fail_ads=1)
    w, batch_id, meta = split_world(images=7, videos=2)
    meta.fail_ads = 1
    publish(w, batch_id, budget_mode="cbo", daily_budget=9)
    w.run_worker()
    state = w.batches.rows[batch_id]["meta"]
    assert state["status"] == "partial" and state["total"] == 9 and state["failed"] == 1
    assert [len(c["keys"]) for c in state["campaigns"]] == [3, 3, 3]
    first_plan = [list(c["keys"]) for c in state["campaigns"]]

    # Aparece una pieza nueva: reintentar completa lo que falta sin mover anuncios de campaña.
    add_group(w, batch_id, 50, "oferta")
    assert publish(w, batch_id, budget_mode="cbo", daily_budget=9).status_code == 202
    w.run_worker()
    state = w.batches.rows[batch_id]["meta"]
    assert state["status"] == "done" and state["uploaded"] == 9
    assert [c["keys"] for c in state["campaigns"]] == first_plan
    assert len(meta.kinds("campaign")) == 3 and len(meta.kinds("ad")) == 9


def test_if_meta_refuses_two_formats_the_ad_goes_out_with_the_feed_image() -> None:
    w, batch_id, meta = split_world(images=3, videos=0)
    meta.refuse_placements = True
    publish(w, batch_id, budget_mode="cbo")
    w.run_worker()
    assert w.batches.rows[batch_id]["meta"]["status"] == "done"
    creatives = meta.kinds("creative")
    assert len(creatives) == 3 and all(c["name"].endswith("_4x5_v1") for c in creatives)


def test_cbo_plan_explains_the_reserve_and_the_old_cbo_campaigns_keep_their_structure() -> None:
    w, batch_id, meta = split_world(images=4, videos=0)
    # Un lote ya subido con el CBO anterior (un conjunto por ángulo) se completa igual que antes.
    w.batches.rows[batch_id]["meta"] = {
        **BODY, "budget_mode": "cbo", "countries": ["CO", "MX"], "campaign_id": "campaign-old",
        "adset_ids": {a: f"adset-{a}" for a in ANGLES},
    }  # fmt: skip
    plan = w.client.get(f"/ads/batches/{batch_id}/meta/plan").json()
    assert plan["structure"] == "angles"
    assert publish(w, batch_id, budget_mode="cbo").status_code == 202
    w.run_worker()
    assert not meta.kinds("campaign")
    assert {a["adset_id"] for a in meta.kinds("ad")} <= {f"adset-{a}" for a in ANGLES}


def test_a_partly_archived_split_requires_confirmation() -> None:
    w, batch_id, meta = split_world(images=6, videos=0)
    publish(w, batch_id, budget_mode="cbo")
    w.run_worker()
    first = w.batches.rows[batch_id]["meta"]["campaigns"]
    meta.gone[first[1]["campaign_id"]] = "ARCHIVED"  # archivó una de las tres
    response = publish(w, batch_id, budget_mode="cbo")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "campaign_confirmation_required"
    assert publish(w, batch_id, budget_mode="cbo", new_campaign=True).status_code == 202
    assert w.batches.rows[batch_id]["meta"]["campaigns"] == first
    w.run_worker()
    assert w.batches.rows[batch_id]["meta"]["history"][0]["state"]["campaigns"] == first
    state = w.batches.rows[batch_id]["meta"]
    assert state["status"] == "done" and len(meta.kinds("campaign")) == 6
    assert {c["campaign_id"] for c in state["campaigns"]}.isdisjoint(
        {c["campaign_id"] for c in first}
    )


def test_unknown_campaign_never_resets_automatically() -> None:
    w, batch_id, meta = meta_world()
    publish(w, batch_id)
    w.run_worker()
    old = w.batches.rows[batch_id]["meta"]["campaign_id"]
    meta.gone[old] = None
    assert publish(w, batch_id).status_code == 409
    assert w.batches.rows[batch_id]["meta"]["campaign_id"] == old


@pytest.mark.parametrize("images", [0, 1])
def test_video_sync_is_idempotent_and_separate_from_images(images) -> None:
    w, batch_id, meta = split_world(images=images, videos=1)
    assert publish(w, batch_id, budget_mode="cbo").status_code == 202
    w.run_worker()
    video = next(iter(w.videos.rows.values()))
    row = {"ad_id": video["meta"]["ad_id"], "date_start": "2026-10-20", "spend": "5.45"}
    meta.insight_rows = [row, row]
    if images:
        image = next(c for c in w.creatives.rows.values() if (c.get("meta") or {}).get("ad_id"))
        meta.insight_rows.append({**row, "ad_id": image["meta"]["ad_id"], "spend": "8"})
    for _ in range(2):
        assert w.client.post(f"/ads/batches/{batch_id}/meta/sync").status_code == 202
        w.run_worker()
        state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
        assert state["video_totals"]["spend"] == 5.45
        assert len(w.results.rows) == images


def test_budget_preserves_total_in_both_modes() -> None:
    from app.ads.meta.jobs import angle_budgets
    from app.ads.meta.structure import split_budget

    for total, currency in [(10, "USD"), (20, "USD"), (1000, "CLP")]:
        shares = split_budget(total, 3, currency)
        assert sum(minor_units(x, currency) for x in shares) == minor_units(total, currency)
        assert list(angle_budgets("abo", total, ["a", "b", "c"], currency).values()) == shares
    with pytest.raises(MetaError):
        split_budget(2, 3, "CLP")


def test_failed_enqueue_keeps_campaign_and_ads(monkeypatch) -> None:
    from copy import deepcopy

    from fastapi import HTTPException

    w, batch_id, _ = meta_world()
    publish(w, batch_id)
    w.run_worker()
    old = deepcopy(w.batches.rows[batch_id]["meta"])
    images = deepcopy(w.creatives.rows)

    async def unavailable(**kwargs):
        raise HTTPException(503, "cola no disponible")

    monkeypatch.setattr(w.jobs, "enqueue", unavailable)
    assert publish(w, batch_id, new_campaign=True).status_code == 503
    assert w.batches.rows[batch_id]["meta"] == old
    assert w.creatives.rows == images


# ───────────────────── rechazos, métricas por video y edición ─────────────────────


def test_meta_review_feedback_becomes_a_flat_list_of_reasons() -> None:
    from app.ads.meta.client import review_reasons

    feedback = {
        "global": {"Contenido para adultos": "La imagen sugiere…"},
        "placement_specific": {"instagram": {"Contenido para adultos": "La imagen sugiere…",
                                             "Afirmaciones de salud": "Promete resultados"}},
    }  # fmt: skip
    assert review_reasons(feedback) == [
        {"policy": "Contenido para adultos", "detail": "La imagen sugiere…"},
        {"policy": "Afirmaciones de salud", "detail": "Promete resultados"},
    ]
    assert review_reasons(None) == [] and review_reasons("x") == []


def test_sync_shows_which_ads_meta_rejected_and_why() -> None:
    w, batch_id, meta = meta_world()
    publish(w, batch_id)
    w.run_worker()
    creative = next(iter(w.creatives.rows.values()))
    reason = {"policy": "Afirmaciones engañosas", "detail": "Promete un resultado garantizado"}
    meta.review = {creative["meta"]["ad_id"]: ("DISAPPROVED", [reason])}
    w.client.post(f"/ads/batches/{batch_id}/meta/sync")
    w.run_worker()
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    [rejection] = state["rejections"]
    assert rejection["id"] == creative["id"] and rejection["kind"] == "image"
    assert rejection["name"] == creative["filename"] and rejection["status"] == "DISAPPROVED"
    assert rejection["reasons"] == [reason]


def test_sync_gives_each_video_its_own_metrics() -> None:
    w, batch_id, meta = split_world(images=0, videos=1)
    publish(w, batch_id, budget_mode="cbo")
    w.run_worker()
    video = next(iter(w.videos.rows.values()))
    ad = video["meta"]["ad_id"]
    meta.insight_rows = [
        {"ad_id": ad, "date_start": "2026-10-20", "spend": "5", "impressions": "900",
         "inline_link_clicks": "12"},
        {"ad_id": ad, "date_start": "2026-10-21", "spend": "3", "impressions": "600",
         "inline_link_clicks": "6"},
    ]  # fmt: skip
    w.client.post(f"/ads/batches/{batch_id}/meta/sync")
    w.run_worker()
    results = w.client.get(f"/ads/batches/{batch_id}/meta").json()["video_results"]
    assert results[video["id"]]["spend"] == 8 and results[video["id"]]["impressions"] == 1500
    assert results[video["id"]]["clicks"] == 18


def test_the_daily_budget_of_a_3_1_5_campaign_is_split_again_between_its_campaigns() -> None:
    w, batch_id, meta = split_world(images=12, videos=0)
    publish(w, batch_id, budget_mode="cbo", daily_budget=30)
    w.run_worker()
    plan = w.batches.rows[batch_id]["meta"]["campaigns"]
    response = w.client.put(f"/ads/batches/{batch_id}/meta/campaign", json={"daily_budget": 45})
    assert response.status_code == 200, response.text
    assert response.json()["daily_budget"] == 45
    changes = {b["object_id"]: b["amount"] for b in meta.kinds("budget")}
    assert set(changes) == {c["campaign_id"] for c in plan}
    assert sum(changes.values()) == 45
    assert not meta.kinds("pause")
    # Publicar de nuevo con el presupuesto nuevo ya no es un «ajuste cambiado».
    again = publish(w, batch_id, budget_mode="cbo", daily_budget=45)
    assert again.status_code == 202, again.text


def test_an_abo_campaign_spreads_the_new_budget_across_its_adsets() -> None:
    w, batch_id, meta = meta_world()
    publish(w, batch_id, budget_mode="abo", daily_budget=20)
    w.run_worker()
    adsets = w.batches.rows[batch_id]["meta"]["adset_ids"]
    assert (
        w.client.put(
            f"/ads/batches/{batch_id}/meta/campaign", json={"daily_budget": 30}
        ).status_code
        == 200
    )
    changes = {b["object_id"]: b["amount"] for b in meta.kinds("budget")}
    assert set(changes) == set(adsets.values()) and sum(changes.values()) == 30


def test_campaigns_can_be_paused_from_the_app_but_never_activated() -> None:
    from app.ads.meta.client import MetaClient

    w, batch_id, meta = split_world(images=12, videos=0)
    publish(w, batch_id, budget_mode="cbo")
    w.run_worker()
    response = w.client.put(f"/ads/batches/{batch_id}/meta/campaign", json={"pause": True})
    assert response.status_code == 200 and response.json()["paused_at"]
    assert len(meta.kinds("pause")) == len(w.batches.rows[batch_id]["meta"]["campaigns"])
    assert not [name for name in dir(MetaClient) if "activ" in name.lower()]


def test_editing_needs_a_published_batch_and_a_real_change() -> None:
    w, batch_id, _ = meta_world()
    url = f"/ads/batches/{batch_id}/meta/campaign"
    assert w.client.put(url, json={"daily_budget": 10}).status_code == 409  # sin campaña
    publish(w, batch_id)
    w.run_worker()
    assert w.client.put(url, json={}).status_code == 422
    assert w.client.put(url, json={"daily_budget": 0}).status_code == 422
    assert w.client.put(url, json={"daily_budget": 5000}).status_code == 422


# ───────────────────── hora de inicio, presupuesto por campaña y botón ─────────────────────


def later(days: int = 2) -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat()


def test_each_3_1_5_campaign_gets_its_own_budget_and_every_adset_the_start_time() -> None:
    w, batch_id, meta = split_world(images=12, videos=0)
    start = later()
    response = publish(
        w, batch_id, budget_mode="cbo", daily_budget=None, campaign_budgets=[10, 15, 20],
        start_time=start,
    )  # fmt: skip
    assert response.status_code == 202, response.text
    w.run_worker()
    assert [c["daily_budget"] for c in meta.kinds("campaign")] == [10, 15, 20]
    adsets = meta.kinds("adset")
    assert len(adsets) == 3 and {a["start_time"] for a in adsets} == {start}
    state = w.client.get(f"/ads/batches/{batch_id}/meta").json()
    assert state["campaign_budgets"] == [10, 15, 20] and state["daily_budget"] == 45
    assert state["start_time"] == start
    # Todo sigue en pausa: la hora solo dice desde cuándo entrega una vez activado.
    assert state["active_ads"] == 0
    # Repetir con los mismos ajustes no es un conflicto.
    again = publish(
        w, batch_id, budget_mode="cbo", daily_budget=None, campaign_budgets=[10, 15, 20],
        start_time=start,
    )  # fmt: skip
    assert again.status_code == 202, again.text


def test_per_campaign_budgets_must_match_the_campaigns_and_the_start_must_be_ahead() -> None:
    w, batch_id, _ = split_world(images=12, videos=0)
    wrong = publish(w, batch_id, budget_mode="cbo", campaign_budgets=[10, 15])
    assert wrong.status_code == 422 and "3 campañas" in wrong.text
    abo = publish(w, batch_id, budget_mode="abo", campaign_budgets=[10, 15, 20])
    assert abo.status_code == 422
    assert publish(w, batch_id, start_time=later(-1)).status_code == 422  # ya pasó
    assert publish(w, batch_id, start_time=later(400)).status_code == 422  # más de un año
    naive = later().replace("+00:00", "")
    assert publish(w, batch_id, start_time=naive).status_code == 422  # sin zona horaria
    assert publish(w, batch_id, budget_mode="cbo", daily_budget=None).status_code == 422


def test_the_button_can_be_fixed_for_the_whole_campaign_or_left_to_each_ad() -> None:
    w, batch_id, meta = meta_world()
    assert publish(w, batch_id, budget_mode="abo", cta="SHOP_NOW").status_code == 202
    w.run_worker()
    assert {c["cta"] for c in meta.kinds("creative")} == {"SHOP_NOW"}
    assert w.client.get(f"/ads/batches/{batch_id}/meta").json()["cta"] == "SHOP_NOW"
    # Cambiarlo después es un ajuste distinto: se ofrece una campaña nueva.
    changed = publish(w, batch_id, budget_mode="abo", cta="LEARN_MORE")
    assert changed.status_code == 409 and "botón del anuncio" in changed.text
    assert publish(w, batch_id, cta="PAY_ME").status_code == 422

    w2, batch2, meta2 = meta_world()
    publish(w2, batch2, budget_mode="abo")
    w2.run_worker()
    ai = {(c["copy"]["ad"]["cta"]) for c in w2.creatives.rows.values()}
    assert {c["cta"] for c in meta2.kinds("creative")} == ai  # «auto»: el de la IA


def test_budgets_per_campaign_and_the_start_time_can_be_edited_later() -> None:
    w, batch_id, meta = split_world(images=12, videos=0)
    publish(w, batch_id, budget_mode="cbo", daily_budget=None, campaign_budgets=[10, 10, 10])
    w.run_worker()
    url = f"/ads/batches/{batch_id}/meta/campaign"
    plan = w.batches.rows[batch_id]["meta"]["campaigns"]
    response = w.client.put(url, json={"campaign_budgets": [5, 20, 25]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["campaign_budgets"] == [5, 20, 25] and body["daily_budget"] == 50
    changes = [(b["object_id"], b["amount"]) for b in meta.kinds("budget")]
    assert changes == [(c["campaign_id"], a) for c, a in zip(plan, [5, 20, 25], strict=True)]
    assert w.client.put(url, json={"campaign_budgets": [5, 20]}).status_code == 422
    start = later(3)
    moved = w.client.put(url, json={"start_time": start})
    assert moved.status_code == 200 and moved.json()["start_time"] == start
    starts = meta.kinds("start")
    assert {s["object_id"] for s in starts} == {c["adset_id"] for c in plan}
    assert w.client.put(url, json={"start_time": later(-1)}).status_code == 422

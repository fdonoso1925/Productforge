"""Ajustes: credenciales de Meta y Hotmart guardadas cifradas, con respaldo en el entorno."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from app.config import Settings
from app.integrations.credentials import (
    CredentialStore,
    CredentialsUnavailable,
    InvalidCredentials,
    meta_pixel,
    resolve_hotmart,
    resolve_meta,
)
from app.storage.crypto import TokenCipher
from tests.test_api_ads import AdsWorld, planned_world
from tests.test_pipeline import USER

TOKEN = "EAAB-fake-token-1234567890"
PT, ES = "pt-BR", "es-LATAM"
HOTMART_SECRET = "hotmart-secret-abcdef-9999"
META = {"access_token": TOKEN, "ad_account_id": "act_123456", "page_id": "99887766"}
HOTMART = {"client_id": "client-id-1", "client_secret": HOTMART_SECRET}


class MemoryRepo:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], bytes] = {}

    async def get(self, user_id, provider):
        return self.rows.get((str(user_id), provider))

    async def save(self, user_id, provider, data_enc) -> None:
        self.rows[(str(user_id), provider)] = data_enc

    async def delete(self, user_id, provider) -> None:
        self.rows.pop((str(user_id), provider), None)


def make_store(settings: Settings | None = None, key: str | None = None):
    repo = MemoryRepo()
    cipher = TokenCipher(key or Fernet.generate_key().decode())
    return CredentialStore(repo, cipher, settings or Settings()), repo


def run(coro):
    return asyncio.run(coro)


def test_credentials_are_stored_encrypted_and_never_in_plain_text() -> None:
    store, repo = make_store()
    run(store.save(USER, "meta", META))
    blob = next(iter(repo.rows.values()))
    assert TOKEN.encode() not in blob and b"99887766" not in blob
    assert run(store.saved(USER, "meta")) == META


def test_status_never_returns_a_secret_only_its_last_four_characters() -> None:
    store, _ = make_store()
    run(store.save(USER, "meta", META))
    status = run(store.status(USER, "meta"))
    assert status["connected"] and status["has_saved"] and status["missing"] == []
    token = next(f for f in status["fields"] if f["key"] == "access_token")
    assert token["hint"] == "••••7890" and TOKEN not in str(status)
    assert token["source"] == "saved" and token["set"]
    page = next(f for f in status["fields"] if f["key"] == "page_id")
    assert page["hint"] == "99887766"  # los datos no secretos sí se muestran


def test_not_connected_until_the_required_fields_are_there() -> None:
    store, _ = make_store()
    run(store.save(USER, "meta", {"access_token": TOKEN}))
    status = run(store.status(USER, "meta"))
    assert not status["connected"]
    assert status["missing"] == ["ad_account_id", "page_id"]


def test_saving_again_keeps_what_was_not_sent() -> None:
    store, _ = make_store()
    run(store.save(USER, "meta", META))
    run(store.save(USER, "meta", {"access_token": "", "pixel_id": "5551234"}))
    saved = run(store.saved(USER, "meta"))
    assert saved["access_token"] == TOKEN and saved["pixel_id"] == "5551234"


def test_bad_values_are_rejected() -> None:
    store, _ = make_store()
    for provider, values in [
        ("meta", {"ad_account_id": "no es un número"}),
        ("meta", {"access_token": "con espacios y símbolos <script>"}),
        ("meta", {"pixel_id": "12"}),
        ("meta", {"desconocido": "x"}),
        ("hotmart", {"client_secret": "corto"}),
    ]:
        try:
            run(store.save(USER, provider, values))
        except InvalidCredentials:
            continue
        raise AssertionError((provider, values))


def test_without_an_encryption_key_nothing_can_be_saved() -> None:
    store = CredentialStore(MemoryRepo(), None, Settings())
    assert not store.can_save
    try:
        run(store.save(USER, "meta", META))
    except InvalidCredentials as exc:
        assert "TOKEN_ENCRYPTION_KEY" in str(exc)
    else:
        raise AssertionError


def test_the_environment_still_works_and_saved_values_win_field_by_field() -> None:
    env = Settings(
        meta_access_token="ENVTOKEN-1234567", meta_ad_account_id="777777", meta_page_id="888888"
    )
    store, _ = make_store(env)
    status = run(store.status(USER, "meta"))
    assert status["connected"] and not status["has_saved"]
    assert {f["source"] for f in status["fields"] if f["set"]} == {"env"}
    run(store.save(USER, "meta", {"page_id": "123456789"}))
    merged = run(store.effective(USER, "meta"))
    assert merged["page_id"] == "123456789" and merged["ad_account_id"] == "777777"


@pytest.mark.parametrize(
    "provider,values,resolve",
    [
        ("meta", META, lambda d, u: resolve_meta(d, u, PT)),
        ("meta_es", META, lambda d, u: resolve_meta(d, u, ES)),
        ("hotmart", HOTMART, resolve_hotmart),
    ],
)
@pytest.mark.parametrize("missing", [True, False])
def test_unreadable_credentials_never_use_env(provider, values, resolve, missing):
    store, repo = make_store()
    run(store.save(USER, provider, values))
    before = dict(repo.rows)
    cipher = None if missing else TokenCipher(Fernet.generate_key().decode())
    other = CredentialStore(repo, cipher, Settings(_env_file=None))
    deps = SimpleNamespace(credentials=other, meta=object(), hotmart=object())
    with pytest.raises(CredentialsUnavailable):
        run(resolve(deps, USER))
    with pytest.raises((CredentialsUnavailable, InvalidCredentials)):
        run(other.save(USER, provider, values))
    assert before == repo.rows
    assert run(store.saved(USER, provider)) == values


def test_corrupted_connection_is_reported_without_disclosing_secrets():
    w = world()
    assert w.client.put("/integrations/meta", json=META).status_code == 200
    w.repo.rows[(str(USER), "meta")] = b"invalid-ciphertext"
    response = w.client.post("/integrations/meta/test")
    assert response.status_code == 503
    assert "Meta (portugués)" in response.text and TOKEN not in response.text
    assert "invalid-ciphertext" not in response.text
    assert w.client.post("/integrations/hotmart/test").status_code == 200


def test_clients_use_saved_credentials_and_fall_back_to_the_environment() -> None:
    store, _ = make_store()
    env_meta = object()
    deps = SimpleNamespace(credentials=store, meta=env_meta, hotmart=None)
    assert run(resolve_meta(deps, USER, PT)) is env_meta  # nada guardado → entorno
    run(store.save(USER, "meta", META))
    saved = run(resolve_meta(deps, USER, PT))
    assert saved is not env_meta and saved.configured()
    assert run(resolve_meta(deps, USER, PT)) is saved  # mismo cliente mientras no cambie
    other_user = uuid4()
    assert run(resolve_meta(deps, other_user, PT)) is env_meta  # cada usuario ve lo suyo
    run(store.save(USER, "hotmart", HOTMART))
    assert run(resolve_hotmart(deps, USER)).configured()
    run(store.delete(USER, "meta"))
    assert run(resolve_meta(deps, USER, PT)) is env_meta


META_ES = {
    "access_token": "EAAB-token-espanol-55",
    "ad_account_id": "act_555555",
    "page_id": "555111",
}


def test_each_language_has_its_own_meta_account_and_never_borrows_the_other() -> None:
    env = Settings(
        meta_access_token="ENVTOKEN-1234567",
        meta_ad_account_id="777777",
        meta_page_id="888888",
        meta_pixel_id="999999",
    )
    store, _ = make_store(env)
    deps = SimpleNamespace(credentials=store, meta=object(), hotmart=None)
    run(store.save(USER, "meta", {**META, "pixel_id": "111111"}))
    # Español sin conectar: ni lo guardado en portugués ni el entorno.
    assert run(resolve_meta(deps, USER, ES)) is None
    assert run(meta_pixel(deps, USER, ES)) == ""
    status = run(store.status(USER, "meta_es"))
    assert not status["connected"] and not any(f["set"] for f in status["fields"])

    run(store.save(USER, "meta_es", META_ES))
    pt, es = run(resolve_meta(deps, USER, PT)), run(resolve_meta(deps, USER, ES))
    assert pt is not es and "123456" in str(vars(pt)) and "act_555555" in str(vars(es))
    assert run(meta_pixel(deps, USER, PT)) == "111111" and run(meta_pixel(deps, USER, ES)) == ""

    run(store.delete(USER, "meta_es"))
    assert run(resolve_meta(deps, USER, ES)) is None
    assert run(resolve_meta(deps, USER, PT)).configured()


# ───────────────────────────── API ─────────────────────────────


def world():
    w = AdsWorld()
    w.store, w.repo = make_store()
    w.services.credentials = w.store
    return w


def test_the_settings_endpoints_save_report_and_disconnect() -> None:
    w = world()
    empty = w.client.get("/integrations").json()
    assert not empty["meta"]["connected"] and not empty["hotmart"]["connected"]
    assert empty["meta"]["can_save"]

    saved = w.client.put("/integrations/meta", json=META).json()
    assert saved["connected"] and saved["has_saved"]
    assert TOKEN not in w.client.get("/integrations").text  # el valor nunca vuelve

    assert w.client.put("/integrations/hotmart", json=HOTMART).json()["connected"]
    assert HOTMART_SECRET not in w.client.get("/integrations").text

    assert w.client.delete("/integrations/meta").status_code == 204
    after = w.client.get("/integrations").json()
    assert not after["meta"]["connected"] and after["hotmart"]["connected"]


def test_the_settings_endpoints_validate_and_require_a_session() -> None:
    w = world()
    bad = w.client.put("/integrations/meta", json={"ad_account_id": "abc"})
    assert bad.status_code == 422
    assert w.client.put("/integrations/meta", json={"otro": "x"}).status_code == 422
    assert w.client.put("/integrations/tiktok", json={}).status_code == 405  # no existe
    assert w.client.delete("/integrations/tiktok").status_code == 422
    w.client.headers.pop("Authorization")
    assert w.client.get("/integrations").status_code in (401, 403)
    assert w.client.put("/integrations/meta", json=META).status_code in (401, 403)
    assert w.client.delete("/integrations/meta").status_code in (401, 403)


def test_saving_without_an_encryption_key_explains_what_is_missing() -> None:
    w = AdsWorld()
    w.services.credentials = CredentialStore(MemoryRepo(), None, Settings())
    resp = w.client.put("/integrations/meta", json=META)
    assert resp.status_code == 503 and "TOKEN_ENCRYPTION_KEY" in resp.text
    assert not w.client.get("/integrations").json()["meta"]["can_save"]


def test_saved_hotmart_credentials_make_the_hotmart_status_connected() -> None:
    w = world()
    w.services.hotmart = None
    w.services.hotmart_repo = SimpleNamespace(get_sync=lambda user_id: _none())
    assert w.client.get("/hotmart/status").json()["configured"] is False
    w.client.put("/integrations/hotmart", json=HOTMART)
    assert w.client.get("/hotmart/status").json()["configured"] is True


async def _none():
    return None


def test_the_connection_test_reports_missing_data_without_calling_anyone() -> None:
    w = world()
    assert w.client.post("/integrations/meta/test").json() == {
        "ok": False,
        "detail": "faltan datos",
    }
    assert w.client.post("/integrations/hotmart/test").json()["ok"] is False


class NoTableDb:
    """Supabase sin la migración: PostgREST responde 404 a la tabla que no existe."""

    def _error(self):
        import httpx

        request = httpx.Request("GET", "https://x.supabase.co/rest/v1/integration_credentials")
        return httpx.HTTPStatusError(
            "404", request=request, response=httpx.Response(404, request=request)
        )

    async def select(self, *a, **k):
        raise self._error()

    async def upsert(self, *a, **k):
        raise self._error()

    async def delete(self, *a, **k):
        raise self._error()


def test_without_the_migration_settings_still_load_and_saving_says_why() -> None:
    from app.integrations.credentials import CredentialRepo, MigrationMissing

    store = CredentialStore(
        CredentialRepo(NoTableDb()), TokenCipher(Fernet.generate_key().decode()), Settings()
    )
    status = run(store.status(USER, "meta"))
    assert status["connected"] is False and status["has_saved"] is False
    assert run(store.meta_client(USER, PT)) is None
    try:
        run(store.save(USER, "meta", META))
    except MigrationMissing:
        pass
    else:
        raise AssertionError
    run(store.delete(USER, "meta"))  # no revienta


def test_a_spanish_batch_needs_the_spanish_connection() -> None:
    w = world()
    assert w.client.put("/integrations/meta", json=META).json()["connected"]
    assert w.client.get("/ads/meta/status?market=es-LATAM").json()["configured"] is False
    social = w.client.get("/social/status?market=es-LATAM").json()
    assert social["configured"] is False and "español" in social["problem"]
    assert w.client.get("/ads/meta/campaigns?market=es-LATAM").status_code == 503
    planned, batch_id = planned_world()  # un lote en español
    planned.services.credentials = w.store
    planned.services.meta = object()  # el del entorno (portugués): tampoco se usa
    body = {"link_url": "https://x.com/p", "daily_budget": 5, "countries": ["MX"]}
    refused = planned.client.post(f"/ads/batches/{batch_id}/meta", json=body)
    assert refused.status_code == 503 and "español" in refused.text

    saved = w.client.put("/integrations/meta_es", json=META_ES).json()
    assert saved["provider"] == "meta_es" and saved["connected"]
    both = w.client.get("/integrations").json()
    assert both["meta"]["connected"] and both["meta_es"]["connected"]
    assert w.client.delete("/integrations/meta_es").status_code == 204
    after = w.client.get("/integrations").json()
    assert after["meta"]["connected"] and not after["meta_es"]["connected"]


def test_the_spanish_connection_can_reuse_the_portuguese_token() -> None:
    w = world()
    assert w.client.post("/integrations/meta_es/reuse-token").status_code == 422  # nada que copiar
    w.client.put("/integrations/meta", json={**META, "pixel_id": "111111"})
    response = w.client.post("/integrations/meta_es/reuse-token")
    assert response.status_code == 200 and TOKEN not in response.text
    body = response.json()
    assert not body["connected"] and body["missing"] == ["ad_account_id", "page_id"]
    assert run(w.store.saved(USER, "meta_es")) == {"access_token": TOKEN}  # solo el token
    ids = {k: v for k, v in META_ES.items() if k != "access_token"}
    assert w.client.put("/integrations/meta_es", json=ids).json()["connected"]
    assert run(w.store.saved(USER, "meta"))["ad_account_id"] == META["ad_account_id"]
    assert w.client.post("/integrations/hotmart/reuse-token").status_code == 422
    w.client.headers.pop("Authorization")
    assert w.client.post("/integrations/meta_es/reuse-token").status_code in (401, 403)

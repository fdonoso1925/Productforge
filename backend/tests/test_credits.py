"""Créditos de la API de Claude: el usuario anota el saldo de la consola y sus recargas."""

from datetime import UTC, datetime, timedelta

from tests.test_api_ads import AdsWorld
from tests.test_pipeline import USER

OTHER = "11111111-2222-3333-4444-555555555555"


class MemoryCredits:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def add(self, user_id, **row) -> dict:
        saved = {"id": len(self.rows) + 1, "user_id": str(user_id), **row}
        self.rows.append(saved)
        return saved

    async def delete(self, credit_id, user_id) -> bool:
        before = len(self.rows)
        self.rows = [
            r for r in self.rows if not (r["id"] == credit_id and r["user_id"] == str(user_id))
        ]
        return len(self.rows) < before


def world() -> AdsWorld:
    w = AdsWorld()
    w.credits = MemoryCredits()
    w.services.credits = w.credits
    return w


def test_saving_the_console_balance_and_a_top_up() -> None:
    w = world()
    r = w.client.post("/ai-credits", json={"kind": "balance", "amount_usd": "23.45"})
    assert r.status_code == 201, r.text
    assert r.json()["amount_usd"] == 23.45 and r.json()["kind"] == "balance"
    at = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    r = w.client.post(
        "/ai-credits", json={"kind": "topup", "amount_usd": 50, "at": at, "note": "  recarga "}
    )
    assert r.status_code == 201, r.text
    row = w.credits.rows[1]
    assert row["user_id"] == str(USER) and row["note"] == "recarga" and row["amount_usd"] == "50"


def test_invalid_entries_are_rejected() -> None:
    w = world()
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    bad = [
        {"kind": "otro", "amount_usd": 5},
        {"kind": "topup", "amount_usd": -1},
        {"kind": "topup", "amount_usd": 5000000},
        {"kind": "topup", "amount_usd": "1.234"},
        {"kind": "topup", "amount_usd": 5, "at": future},
        {"kind": "topup", "amount_usd": 5, "at": "2026-12-01T10:00:00"},  # sin zona horaria
        {"kind": "topup", "amount_usd": 5, "user_id": OTHER},
        {"kind": "topup", "amount_usd": 5, "note": "x" * 201},
    ]
    for body in bad:
        assert w.client.post("/ai-credits", json=body).status_code == 422, body
    assert w.credits.rows == []


def test_only_the_owner_can_delete_an_entry() -> None:
    w = world()
    w.client.post("/ai-credits", json={"kind": "topup", "amount_usd": 10})
    assert w.client.delete("/ai-credits/1", headers=w.as_user(OTHER)).status_code == 404
    assert len(w.credits.rows) == 1
    assert w.client.delete("/ai-credits/1").status_code == 204
    assert w.client.delete("/ai-credits/1").status_code == 404


def test_requires_a_session() -> None:
    w = world()
    w.client.headers.pop("Authorization")
    assert w.client.post("/ai-credits", json={"kind": "topup", "amount_usd": 1}).status_code in (
        401,
        403,
    )

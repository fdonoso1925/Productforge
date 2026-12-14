"""El costo de IA queda marcado con el lote o la página del job que lo generó."""

import asyncio
from uuid import uuid4

from app.content.claude_client import CallUsage
from app.db.supabase import UsageRepo, usage_scope

USAGE = CallUsage("claude-opus-5-5", 1000, 2000, 0, 0)


class Db:
    def __init__(self, reject_scope: bool = False) -> None:
        self.rows: list[dict] = []
        self.reject_scope = reject_scope

    async def insert(self, table: str, row: dict) -> None:
        if self.reject_scope and ("batch_id" in row or "page_id" in row):
            raise RuntimeError("column ai_usage.batch_id does not exist")
        self.rows.append(row)


def record(db: Db, scope: dict | None) -> None:
    async def go() -> None:
        usage_scope.set(scope)
        await UsageRepo(db).record(uuid4(), None, USAGE)  # type: ignore[arg-type]

    asyncio.run(go())


def test_ai_calls_of_a_batch_job_are_tagged_with_the_batch() -> None:
    db = Db()
    batch = str(uuid4())
    record(db, {"batch_id": batch})
    assert db.rows[0]["batch_id"] == batch and db.rows[0]["cost_usd"] > 0


def test_calls_outside_a_batch_or_page_have_no_tag() -> None:
    db = Db()
    record(db, None)
    assert "batch_id" not in db.rows[0] and "page_id" not in db.rows[0]


def test_without_the_migration_the_cost_is_still_recorded() -> None:
    db = Db(reject_scope=True)
    record(db, {"page_id": str(uuid4())})
    assert len(db.rows) == 1 and "page_id" not in db.rows[0]

"""Repositorios de Redes sociales (tablas `social_sets` y `social_posts`). Solo el backend escribe,
con la service role, así que cada consulta que nace de un request filtra por `user_id`."""

from typing import Any
from uuid import UUID

from app.db.supabase import NotFound, Row, SupabaseRest, eq


class SocialSetRepo:
    def __init__(self, db: SupabaseRest) -> None:
        self._db = db

    async def create(self, row: Row) -> Row:
        [created] = await self._db.insert("social_sets", row)
        return created

    async def get(self, set_id: UUID | str, user_id: UUID | None = None) -> Row:
        filters = {"id": eq(set_id)}
        if user_id:
            filters["user_id"] = eq(user_id)
        rows = await self._db.select("social_sets", **filters)
        if not rows:
            raise NotFound(f"conjunto {set_id}")
        return rows[0]

    async def update(self, set_id: UUID | str, **values: Any) -> None:
        await self._db.update("social_sets", values, id=eq(set_id))


class SocialPostRepo:
    def __init__(self, db: SupabaseRest) -> None:
        self._db = db

    async def insert_many(self, rows: list[Row]) -> list[Row]:
        return await self._db.insert("social_posts", rows) if rows else []

    async def get(self, post_id: UUID | str, user_id: UUID | None = None) -> Row:
        filters = {"id": eq(post_id)}
        if user_id:
            filters["user_id"] = eq(user_id)
        rows = await self._db.select("social_posts", **filters)
        if not rows:
            raise NotFound(f"publicación {post_id}")
        return rows[0]

    async def list_for_set(self, set_id: UUID | str) -> list[Row]:
        return await self._db.select("social_posts", set_id=eq(set_id), order="created_at.asc")

    async def update(self, post_id: UUID | str, **values: Any) -> None:
        await self._db.update("social_posts", values, id=eq(post_id))

    async def due(self, now_iso: str, limit: int = 50) -> list[Row]:
        """Publicaciones programadas cuya hora ya llegó (de todos los usuarios; solo el worker)."""
        return await self._db.select(
            "social_posts",
            status=eq("scheduled"),
            scheduled_at=f"lte.{now_iso}",
            order="scheduled_at.asc",
            limit=str(limit),
        )

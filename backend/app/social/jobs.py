"""Jobs de Redes sociales:

- `social_plan` (IA): escribe las publicaciones pedidas y las compone. Quedan «en revisión».
- `social_render` (sin IA): recompone las publicaciones editadas por el usuario.
- `social_publish`: publica UNA publicación aprobada en las redes elegidas. Lo encola la aprobación
  («publicar ahora») o el worker cuando llega la hora programada. Reanudable: una red ya publicada
  no se vuelve a publicar.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from pydantic import BaseModel

from app.ads.meta.client import MetaError
from app.ads.render import AdRenderer
from app.social import rules
from app.social.compose import compose_post, product_cover
from app.social.publish import Media, PublishError, SocialPublisher, captions
from app.social.schemas import NETWORKS, SCHEMAS, CarouselPost, ImagePost, ReelPost
from app.social.strategy import SocialService
from app.templates_engine.model import load_template

logger = logging.getLogger("productforge.social")

MEDIA_URL_SECONDS = 3600  # Meta descarga los archivos durante el procesamiento


@dataclass
class SocialDeps:
    service: SocialService
    sets: Any
    posts: Any
    jobs: Any
    storage: Any
    renderer: AdRenderer
    templates_dir: Path
    products: Any
    images: Any = None
    ads: Any = None  # AdDeps: la portada real del producto (la misma de los anuncios)
    # El publicador del usuario para ese idioma (página e Instagram de Ajustes) o None si la
    # conexión de Meta de ese idioma no está lista.
    publisher: Callable[[UUID, str], Awaitable[SocialPublisher | None]] | None = None
    video_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def content_of(kind: str, post: BaseModel) -> dict:
    """Lo que se guarda en `content` (lo propio de cada tipo; el texto va en sus columnas)."""
    shared = {"topic", "purpose", "caption", "hashtags"}
    return post.model_dump(mode="json", exclude=shared)


def model_of(row: dict) -> ImagePost | CarouselPost | ReelPost:
    """La publicación guardada como el modelo que la IA devolvió (con el texto editado)."""
    data = {
        **(row.get("content") or {}),
        "topic": row.get("topic") or "-",
        "purpose": row["purpose"],
        "caption": row.get("caption") or "",
        "hashtags": row.get("hashtags") or [],
    }
    return SCHEMAS[row["kind"]].model_validate(data)  # type: ignore[return-value]


def post_row(social_set: dict, kind: str, post: Any) -> dict:
    verdict = rules.policy(post, brief_of(social_set))
    return {
        "set_id": social_set["id"],
        "user_id": social_set["user_id"],
        "product_id": social_set["product_id"],
        "kind": kind,
        "purpose": post.purpose,
        "topic": post.topic,
        "content": content_of(kind, post),
        "caption": post.caption.strip(),
        "hashtags": [rules.hashtag(t) for t in post.hashtags],
        "policy_status": verdict.status,
        "policy_notes": verdict.model_dump(mode="json", exclude={"status"}),
        "status": "planned",
    }


def brief_of(social_set: dict):
    from app.ads.schemas import AdBrief

    return AdBrief.model_validate(social_set["brief"])


async def render_posts(deps: SocialDeps, social_set: dict, rows: list[dict], job_id: str) -> None:
    """Compone cada publicación; una que falla queda en «error» y no frena a las demás."""
    template = await asyncio.to_thread(load_template, deps.templates_dir, social_set["template_id"])
    cover = await product_cover(deps, social_set, template)
    brief = brief_of(social_set)
    for done, row in enumerate(rows):
        await deps.jobs.update(
            job_id, progress={"stage": "render", "done": done, "total": len(rows)}
        )
        await deps.posts.update(row["id"], status="rendering", error=None)
        try:
            media = await compose_post(
                deps, social_set, row["kind"], model_of(row), row["id"], template=template,
                brief=brief, cover=cover,
            )  # fmt: skip
        except Exception as exc:
            logger.exception("no se pudo componer la publicación %s", row["id"])
            # Si ya tenía archivos, los conserva (vuelve a revisión con el error a la vista).
            status = "review" if (row.get("media") or {}) else "error"
            await deps.posts.update(row["id"], status=status, error=type(exc).__name__)
            continue
        await deps.posts.update(row["id"], status="review", media=media, error=None)
    await deps.jobs.update(
        job_id, progress={"stage": "done", "done": len(rows), "total": len(rows)}
    )


async def run_social_plan(job: dict, deps: SocialDeps) -> None:
    user_id = UUID(job["user_id"])
    social_set = await deps.sets.get(job["social_set_id"], user_id)
    brief = brief_of(social_set)
    await deps.jobs.update(job["id"], progress={"stage": "write"})
    posts = await deps.service.plan(user_id=user_id, brief=brief, counts=social_set["counts"])
    rows = await deps.posts.insert_many([post_row(social_set, kind, p) for kind, p in posts])
    await render_posts(deps, social_set, rows, job["id"])
    await deps.sets.update(social_set["id"], status="review", error=None)


async def run_social_render(job: dict, deps: SocialDeps) -> None:
    user_id = UUID(job["user_id"])
    social_set = await deps.sets.get(job["social_set_id"], user_id)
    ids = set((job.get("payload") or {}).get("post_ids") or [])
    rows = [r for r in await deps.posts.list_for_set(social_set["id"]) if r["id"] in ids]
    await render_posts(deps, social_set, rows, job["id"])


async def media_for(deps: SocialDeps, post: dict, link_url: str | None) -> Media:
    media = post.get("media") or {}

    async def signed(path: str | None) -> str | None:
        return await deps.storage.signed_url(path, MEDIA_URL_SECONDS) if path else None

    instagram, facebook = captions(post, link_url)
    return Media(
        kind=post["kind"],
        images=[u for u in [await signed(p) for p in media.get("images") or []] if u],
        video=await signed(media.get("video")),
        cover=await signed(media.get("thumb")),
        caption_instagram=instagram,
        caption_facebook=facebook,
    )


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def run_social_publish(job: dict, deps: SocialDeps) -> None:
    """Publica en cada red elegida que aún no tenga la publicación. Lo ya publicado se guarda al
    momento (si el job se corta y se retoma, no se publica dos veces)."""
    user_id = UUID(job["user_id"])
    post = await deps.posts.get((job.get("payload") or {})["post_id"], user_id)
    if post["status"] not in ("approved", "publishing"):
        # Se descartó, se reprogramó o se editó (vuelve a revisión) después de encolar: no se
        # publica. «publishing» = el mismo job retomado tras una caída.
        return
    social_set = await deps.sets.get(post["set_id"], user_id)
    published = dict(post.get("published") or {})
    wanted = [n for n in NETWORKS if (post.get("targets") or {}).get(n)]
    pending = [n for n in wanted if not (published.get(n) or {}).get("id")]
    await deps.posts.update(post["id"], status="publishing", error=None)
    publisher = await deps.publisher(user_id, social_set["market"]) if deps.publisher else None
    if publisher is None:
        await deps.posts.update(
            post["id"], status="error", error="Falta conectar Meta de este idioma en Ajustes."
        )
        return
    for network in pending:
        # Lo que se ve mientras tanto: la red con su porcentaje (los reintentos parten de 0).
        published[network] = {"state": "waiting"}
    await deps.posts.update(post["id"], published=published)
    media = await media_for(deps, post, social_set.get("link_url"))
    total = len(pending)
    for index, network in enumerate(pending):
        # Cada etapa se guarda en `jobs.progress` (y renueva el candado del job: un reel puede
        # tardar minutos en procesarse). `percent` es del total; `network_percent`, de esta red.
        async def report(step: str, fraction: float, detail: dict, *, _i=index, _n=network):
            await deps.jobs.update(
                job["id"],
                progress={
                    "stage": "publish",
                    "post_id": post["id"],
                    "network": _n,
                    "networks": pending,
                    "step": step,
                    "network_percent": round(fraction * 100),
                    "percent": round((_i + fraction) / total * 100),
                    **detail,
                },
            )

        publisher.on_progress = report
        publisher.step = ""
        await report("connect", 0.0, {})
        try:
            done = await getattr(publisher, network)(media)
        except (MetaError, PublishError, KeyError, ValueError, httpx.HTTPError) as exc:
            logger.warning("publicación %s: %s falló: %s", post["id"], network, exc)
            published[network] = {
                "error": str(exc)[:300],
                "step": publisher.step or "connect",
                "at": now_iso(),
            }
        else:
            published[network] = {
                "id": done.id,
                "permalink": done.permalink,
                "items": done.items,
                "kind": post["kind"],
                "at": now_iso(),
            }
        await deps.posts.update(post["id"], published=published)
    await deps.jobs.update(
        job["id"], progress={"stage": "publish", "post_id": post["id"], "percent": 100}
    )
    ok = [n for n in wanted if (published.get(n) or {}).get("id")]
    if len(ok) == len(wanted):
        status, error = "published", None
    elif ok:
        status, error = "partial", "Una de las redes falló: puedes reintentar."
    else:
        status, error = "error", "No se pudo publicar: revisa el motivo y reintenta."
    await deps.posts.update(post["id"], status=status, error=error)

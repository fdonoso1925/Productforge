"""Worker de jobs: toma jobs de la tabla `jobs` (claim_job, FOR UPDATE SKIP LOCKED) y los
ejecuta. Sobrevive reinicios: un job a medias se retoma tras `stale_after`.

    uv run python -m app.worker          # proceso aparte (producción)
    WORKER_INLINE=true                   # o dentro del proceso de la API (desarrollo)
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

import httpx

from app.ads.jobs import AdDeps, run_ad_drive, run_ad_iterate, run_ad_plan, run_ad_render
from app.ads.meta.jobs import run_ad_meta_publish, run_ad_meta_sync
from app.config import get_settings
from app.db.supabase import usage_scope
from app.deps import Services, build_services
from app.integrations.credentials import CredentialsUnavailable, resolve_meta
from app.pages.jobs import PageDeps, run_page_generate
from app.pipeline.drive_sync import run_upload
from app.pipeline.generate import PipelineDeps, run_generate
from app.pipeline.remodel import run_duplicate, run_regenerate_item, run_remodel
from app.security import configure_logging, ensure_production_ready
from app.social.jobs import SocialDeps, run_social_plan, run_social_publish, run_social_render
from app.video.jobs import run_ad_video

logger = logging.getLogger("productforge.worker")

HANDLERS: dict[str, Callable[[dict, PipelineDeps], Awaitable[None]]] = {
    "generate": run_generate,
    "remodel": run_remodel,
    "regenerate_item": run_regenerate_item,
    "duplicate_market": run_duplicate,
    "upload": run_upload,
}
# Los jobs de anuncios cuelgan de un lote y reciben sus propios servicios.
AD_HANDLERS: dict[str, Callable[[dict, AdDeps], Awaitable[None]]] = {
    "ad_plan": run_ad_plan,
    "ad_render": run_ad_render,
    "ad_drive": run_ad_drive,
    "ad_iterate": run_ad_iterate,
    "ad_meta_publish": run_ad_meta_publish,
    "ad_meta_sync": run_ad_meta_sync,
    "ad_video": run_ad_video,
}
# Los jobs de páginas de ventas cuelgan de una página.
PAGE_HANDLERS: dict[str, Callable[[dict, PageDeps], Awaitable[None]]] = {
    "page_generate": run_page_generate,
}
# Los de redes sociales cuelgan de un conjunto de publicaciones.
SOCIAL_HANDLERS: dict[str, Callable[[dict, SocialDeps], Awaitable[None]]] = {
    "social_plan": run_social_plan,
    "social_render": run_social_render,
    "social_publish": run_social_publish,
}
POLL_SECONDS = 2.0
# Las publicaciones programadas se revisan cada minuto.
SOCIAL_DUE_SECONDS = 60.0
_social_table_warned = False
# Las métricas de los lotes subidos a Meta se vuelven a leer cada 6 horas.
META_SYNC_SECONDS = 6 * 3600.0
# Cada tanto se reencolan las subidas a Google Drive que quedaron pendientes o fallidas.
UPLOAD_RETRY_SECONDS = 600.0


async def release_product(services: Services, job: dict) -> None:
    """Un job que cae a medias (p. ej. sin créditos de IA al armar la ficha) no puede dejar el
    producto en «generando» para siempre: pasa a «error» y queda abierto a regenerar piezas."""
    if job["kind"] == "upload" or not job.get("product_id"):
        return
    try:
        product = await services.products.get(UUID(job["product_id"]), UUID(job["user_id"]))
        if product["status"] == "generating":
            await services.products.update(product["id"], status="error")
    except Exception:
        logger.exception("no se pudo liberar el producto del job %s", job["id"])


async def fail_batch(services: Services, job: dict) -> None:
    """Un lote cuyo job cayó no puede quedar en «planificando» o «componiendo» para siempre."""
    try:
        batch = await services.ad_batches.get(job["batch_id"])
        if job["kind"] in ("ad_drive", "ad_video"):
            return  # la copia a Drive y los videos no cambian el estado del lote
        if job["kind"] in ("ad_meta_publish", "ad_meta_sync"):
            # Meta tampoco: su estado vive en `meta`; una subida cortada no queda «publicando».
            meta = batch.get("meta") or {}
            if meta.get("status") == "publishing":
                await services.ad_batches.update(batch["id"], meta={**meta, "status": "error"})
            return
        if job["kind"] == "ad_iterate":
            await services.ad_batches.update(batch["id"], status="review")
            return  # iterar no tumba un lote que ya tenía creativos
        if batch["status"] in ("planning", "rendering"):
            # Con creativos ya planificados vuelve a revisión; sin ellos, a error.
            has_copy = bool(await services.ad_creatives.list_for_batch(batch["id"]))
            await services.ad_batches.update(batch["id"], status="review" if has_copy else "error")
    except Exception:
        logger.exception("no se pudo liberar el lote del job %s", job["id"])


async def fail_page(services: Services, job: dict, exc: Exception) -> None:
    """Una página que no se pudo escribir pasa a «error» (con el motivo) en vez de quedar en
    «planificando» para siempre; si ya tenía texto, lo conserva y vuelve a «lista»."""
    try:
        page = await services.sales_pages.get(job["page_id"])
        if page.get("content"):
            await services.sales_pages.update(page["id"], status="ready")
        else:
            await services.sales_pages.update(
                page["id"], status="error", error=str(exc)[:300] or type(exc).__name__
            )
    except Exception:
        logger.exception("no se pudo liberar la página del job %s", job["id"])


async def fail_social(services: Services, job: dict, exc: Exception) -> None:
    """Un conjunto que no se pudo escribir pasa a «error»; una publicación que se cayó al
    publicar o al componer no queda «publicando» / «componiendo» para siempre."""
    try:
        payload = job.get("payload") or {}
        if job["kind"] == "social_plan":
            posts = await services.social_posts.list_for_set(job["social_set_id"])  # type: ignore[union-attr]
            await services.social_sets.update(  # type: ignore[union-attr]
                job["social_set_id"],
                status="review" if posts else "error",
                error=None if posts else (str(exc)[:300] or type(exc).__name__),
            )
            for post in posts:
                if post["status"] in ("planned", "rendering"):
                    await services.social_posts.update(post["id"], status="error")  # type: ignore[union-attr]
        elif job["kind"] == "social_publish" and payload.get("post_id"):
            post = await services.social_posts.get(payload["post_id"])  # type: ignore[union-attr]
            if post["status"] == "publishing":
                published = dict(post.get("published") or {})
                done = [n for n, v in published.items() if (v or {}).get("id")]
                # Las redes que esperaban su turno (o a medias) quedan como fallidas, con motivo,
                # para que el resumen diga qué faltó y «Reintentar» las vuelva a intentar.
                for network, value in published.items():
                    if not (value or {}).get("id") and not (value or {}).get("error"):
                        published[network] = {
                            "error": "Se interrumpió antes de terminar.",
                            "step": (job.get("progress") or {}).get("step") or "connect",
                        }
                await services.social_posts.update(  # type: ignore[union-attr]
                    post["id"],
                    published=published,
                    status="partial" if done else "error",
                    error="La publicación se interrumpió: puedes reintentar.",
                )
        elif job["kind"] == "social_render":
            for post_id in payload.get("post_ids") or []:
                post = await services.social_posts.get(post_id)  # type: ignore[union-attr]
                if post["status"] == "rendering":
                    media = post.get("media") or {}
                    status = "review" if (media.get("images") or media.get("video")) else "error"
                    await services.social_posts.update(post["id"], status=status)  # type: ignore[union-attr]
    except Exception:
        logger.exception("no se pudo liberar el conjunto del job %s", job["id"])


async def enqueue_due_social(services: Services, now_iso: str) -> int:
    """Encola la publicación de lo programado cuya hora ya llegó. Pasa a «aprobada» antes de
    encolar, así la siguiente vuelta no la encola dos veces."""
    global _social_table_warned
    if services.social_posts is None:
        return 0
    try:
        due = await services.social_posts.due(now_iso)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
        # La tabla aún no existe (falta aplicar la migración): un solo aviso, no uno por minuto.
        if not _social_table_warned:
            logger.warning("redes sociales: falta aplicar la migración 20261215000000_social.sql")
            _social_table_warned = True
        return 0
    count = 0
    for post in due:
        await services.social_posts.update(post["id"], status="approved")
        await services.jobs.enqueue(
            user_id=UUID(post["user_id"]),
            social_set_id=UUID(post["set_id"]),
            kind="social_publish",
            payload={"post_id": post["id"]},
        )
        count += 1
    return count


async def run_one(services: Services) -> bool:
    """Ejecuta un job si hay alguno en cola. Devuelve True si procesó uno."""
    job = await services.jobs.claim()
    if job is None:
        return False
    # El costo de IA de este job queda marcado con su lote o su página.
    usage_scope.set({k: str(job[k]) for k in ("batch_id", "page_id") if job.get(k)})
    handler = HANDLERS.get(job["kind"])
    ad_handler = AD_HANDLERS.get(job["kind"])
    page_handler = PAGE_HANDLERS.get(job["kind"])
    social_handler = SOCIAL_HANDLERS.get(job["kind"])
    try:
        if social_handler is not None:
            await social_handler(job, services.social_deps())
        elif page_handler is not None:
            await page_handler(job, services.page_deps())
        elif ad_handler is not None:
            await ad_handler(job, services.ads())
        elif handler is None:
            raise ValueError(f"tipo de job desconocido: {job['kind']}")
        else:
            await handler(job, services.pipeline())
    except Exception as exc:
        logger.exception("job %s falló", job["id"])
        # Mensaje genérico: nada de prompts, tokens ni datos del usuario en el error.
        await services.jobs.update(job["id"], status="error", error=type(exc).__name__)
        await release_product(services, job)
        if job.get("batch_id"):
            await fail_batch(services, job)
        if job.get("page_id"):
            await fail_page(services, job, exc)
        if job.get("social_set_id"):
            await fail_social(services, job, exc)
    else:
        await services.jobs.update(job["id"], status="done")
    return True


async def enqueue_meta_syncs(services: Services) -> int:
    """Encola la lectura de métricas de cada lote ya publicado en Meta (sin duplicar jobs)."""
    count = 0
    for batch in await services.ad_batches.list_published():
        try:
            meta = await resolve_meta(services, UUID(batch["user_id"]), batch["market"])
        except CredentialsUnavailable as exc:
            logger.warning("%s", exc)
            continue
        if meta is None or not meta.configured():
            continue
        if await services.jobs.active_for_batch(UUID(batch["id"])):
            continue
        await services.jobs.enqueue(
            user_id=UUID(batch["user_id"]),
            batch_id=UUID(batch["id"]),
            kind="ad_meta_sync",
            payload={},
        )
        count += 1
    return count


async def worker_loop(services: Services, stop: asyncio.Event) -> None:
    logger.info("worker iniciado")
    next_retry = time.monotonic() + UPLOAD_RETRY_SECONDS
    next_meta = time.monotonic() + 60.0
    next_social = time.monotonic()
    while not stop.is_set():
        if time.monotonic() >= next_social:
            next_social = time.monotonic() + SOCIAL_DUE_SECONDS
            try:
                await enqueue_due_social(services, datetime.now(UTC).isoformat())
            except Exception:
                logger.exception("no se pudieron encolar las publicaciones programadas")
        if time.monotonic() >= next_meta:
            next_meta = time.monotonic() + META_SYNC_SECONDS
            try:
                await enqueue_meta_syncs(services)
            except Exception:
                logger.exception("no se pudo encolar la lectura de métricas de Meta")
        try:
            busy = await run_one(services)
        except Exception:
            logger.exception("error tomando jobs; reintento")
            busy = False
        if time.monotonic() >= next_retry:
            next_retry = time.monotonic() + UPLOAD_RETRY_SECONDS
            try:
                await services.upload_queue.enqueue_unsynced()
            except Exception:
                logger.exception("no se pudo reencolar las subidas pendientes")
        if not busy:
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            except TimeoutError:
                pass


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    configure_logging()
    settings = get_settings()
    ensure_production_ready(settings)
    asyncio.run(worker_loop(build_services(settings), asyncio.Event()))


if __name__ == "__main__":
    main()

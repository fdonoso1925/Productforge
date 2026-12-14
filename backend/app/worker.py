"""Worker de jobs: toma jobs de la tabla `jobs` (claim_job, FOR UPDATE SKIP LOCKED) y los
ejecuta. Sobrevive reinicios: un job a medias se retoma tras `stale_after`.

    uv run python -m app.worker          # proceso aparte (producción)
    WORKER_INLINE=true                   # o dentro del proceso de la API (desarrollo)
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from uuid import UUID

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
POLL_SECONDS = 2.0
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
    try:
        if page_handler is not None:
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
    else:
        await services.jobs.update(job["id"], status="done")
    return True


async def enqueue_meta_syncs(services: Services) -> int:
    """Encola la lectura de métricas de cada lote ya publicado en Meta (sin duplicar jobs)."""
    count = 0
    for batch in await services.ad_batches.list_published():
        try:
            meta = await resolve_meta(services, UUID(batch["user_id"]))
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
    while not stop.is_set():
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

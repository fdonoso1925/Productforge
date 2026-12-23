"""Job `ad_video`: guion (IA, una vez) → render (sin IA) → Storage.

El guion se escribe solo si el video aún no lo tiene; volver a componer (otra plantilla, otro
formato, un arreglo del motor) reutiliza el guion guardado y no llama a la IA. El texto del
anuncio para Ads Manager se toma de un creativo ya revisado del mismo ángulo cuando existe.
"""

import asyncio
import io
import logging
from uuid import UUID

from PIL import Image

from app.ads import rules as ad_rules
from app.ads.jobs import (
    AdDeps,
    background_photo,
    batch_avatars,
    batch_brief,
    batch_cover,
    draft_of,
    proofs_from_rows,
)
from app.ads.marks import strip_marks
from app.ads.naming import video_path
from app.ads.schemas import AdBrief, AdCopy, Avatar
from app.brand import load_brand
from app.templates_engine.model import load_template
from app.video import lemo
from app.video import rules as video_rules
from app.video.render import VideoRenderError, render_video
from app.video.schemas import VideoScript

logger = logging.getLogger("productforge.video")

MP4, PNG = "video/mp4", "image/png"
# Un video a la vez: el render es CPU pura y no debe frenar al resto de jobs.
_render_lock = asyncio.Lock()


def ad_copy_for(video: dict, creatives: list[dict], script: VideoScript, brief: AdBrief) -> dict:
    """Texto del anuncio en Ads Manager: el de un creativo del mismo ángulo y avatar (ya pasó por
    las reglas y el semáforo); si no hay, uno sobrio armado con el propio guion."""
    for c in creatives:
        if c["angle"] == video["angle"] and c["avatar"] == video["avatar"] and c.get("copy"):
            if c.get("status") != "discarded" and c.get("policy_status") != "red":
                return c["copy"]["ad"]
    hook = " ".join(line.strip() for line in script.hook_lines if line.strip())
    primary = f"{hook} {script.solution_caption}".strip()
    return AdCopy(
        primary_short=primary[: ad_rules.PRIMARY_SHORT_MAX],
        primary_long=primary,
        headline=brief.product_name[: ad_rules.HEADLINE_MAX],
        description=script.benefits_title[: ad_rules.DESCRIPTION_MAX],
        cta="LEARN_MORE",
    ).model_dump(mode="json")


RATIO_PREFERENCE = {"9x16": ("9x16", "4x5", "1x1"), "4x5": ("4x5", "1x1", "9x16")}


def photo_source(video: dict, creatives: list[dict]) -> str | None:
    """La foto de fondo del video: la de un anuncio del lote (ya curada para el nicho), del
    mismo ángulo si se puede, después del mismo avatar y en el formato más parecido."""
    creatives = [c for c in creatives if c.get("image_provider") != "own_ad"]  # anuncios hechos
    usable = [
        c
        for c in creatives
        if c.get("base_image_path")
        and c.get("status") != "discarded"
        and c.get("image_provider") != "own"
    ]
    usable += [  # la imagen que subió el usuario también es del tema, pero va al final
        c
        for c in creatives
        if c.get("base_image_path")
        and c.get("status") != "discarded"
        and c.get("image_provider") == "own"
    ]
    if not usable:
        return None
    order = RATIO_PREFERENCE.get(video["ratio"], ())

    def rank(c: dict) -> tuple[int, int, int, int]:
        ratio = order.index(c["ratio"]) if c["ratio"] in order else len(order)
        return (
            0 if c["angle"] == video["angle"] else 1,
            1 if c.get("image_provider") == "own" else 0,
            0 if c["avatar"] == video["avatar"] else 1,
            ratio,
        )

    return min(usable, key=rank)["base_image_path"]


async def video_photo(
    deps: AdDeps, batch: dict, video: dict, creatives: list[dict]
) -> Image.Image | None:
    """Todo video lleva una foto del tema de fondo: la de un anuncio del lote o, si ningún
    anuncio tiene foto todavía, una nueva del tema (mismo buscador y curador de los anuncios,
    con la escena de un anuncio del mismo ángulo). Sin ninguna, fondo de color."""
    path = photo_source(video, creatives)
    if path is not None:
        try:
            data = await deps.storage.download(path)
            image = Image.open(io.BytesIO(data))
            image.load()
            return image
        except Exception:
            logger.warning("video %s: no se pudo usar la foto del anuncio", video["id"])
    if deps.images is None:
        return None
    drafts = sorted(
        (c for c in creatives if c.get("status") != "discarded"),
        key=lambda c: 0 if c["angle"] == video["angle"] else 1,
    )
    brief = batch_brief(batch)
    for creative in drafts[:2]:
        target = {**creative, "ratio": video["ratio"]}
        try:
            routed = await background_photo(
                deps, batch, target, draft_of(creative), brief.product_name
            )
        except Exception:
            logger.warning("video %s: no se pudo buscar una foto del tema", video["id"])
            continue
        if routed is not None:
            image = Image.open(io.BytesIO(routed.jpeg))
            image.load()
            return image
    return None


def avatar_named(batch: dict, name: str) -> Avatar:
    for avatar in batch_avatars(batch):
        if avatar.name == name:
            return avatar
    raise ValueError(f"avatar desconocido: {name}")


async def run_ad_video(job: dict, deps: AdDeps) -> None:
    payload = job.get("payload") or {}
    user_id = UUID(job["user_id"])
    video = await deps.videos.get(payload["video_id"], user_id)
    batch = await deps.batches.get(video["batch_id"], user_id)
    brief = batch_brief(batch)
    await deps.videos.update(video["id"], status="rendering", error=None)
    try:
        script = VideoScript.model_validate(video["script"]) if video.get("script") else None
        creatives = await deps.creatives.list_for_batch(batch["id"])
        if script is None:
            product_id = UUID(batch["product_id"]) if batch.get("product_id") else None
            proofs = proofs_from_rows(await deps.proofs.list(user_id, product_id))
            hook_from = ""
            if payload.get("creative_id"):
                source = next((c for c in creatives if c["id"] == payload["creative_id"]), None)
                if source:
                    hook_from = strip_marks(source["copy"]["image"]["headline"])
            await deps.jobs.update(job["id"], progress={"stage": "script"})
            script = await deps.strategy.video_script(
                user_id=user_id,
                brief=brief,
                avatar=avatar_named(batch, video["avatar"]),
                angle_id=video["angle"],
                proofs=proofs,
                hook_from=hook_from,
            )
            verdict = video_rules.script_policy(script, brief, proofs)
            await deps.videos.update(
                video["id"],
                script=script.model_dump(mode="json"),
                ad_copy=ad_copy_for(video, creatives, script, brief),
                policy_status=verdict.status,
                policy_notes=verdict.model_dump(mode="json", exclude={"status"}),
            )
        await deps.jobs.update(job["id"], progress={"stage": "render"})
        template = await asyncio.to_thread(load_template, deps.templates_dir, batch["template_id"])
        cover = await batch_cover(deps, batch, template)
        async with _render_lock:
            if video.get("engine") == "lemo":
                setup, problems = lemo.resolve_setup(deps.settings)
                if setup is None:
                    raise VideoRenderError("Lemo no está disponible: " + "; ".join(problems))
                result = await asyncio.to_thread(
                    lemo.render_lemo,
                    script,
                    setup=setup,
                    style=video.get("style") or "kinetic",
                    product_name=brief.product_name,
                    template=template,
                    templates_dir=deps.templates_dir,
                    ratio=video["ratio"],
                    cover_png=cover.png,
                    spine=cover.spine,
                )
            else:
                result = await asyncio.to_thread(
                    render_video,
                    script,
                    product_name=brief.product_name,
                    template=template,
                    templates_dir=deps.templates_dir,
                    ratio=video["ratio"],
                    cover_png=cover.png,
                    seed=str(video["id"]),
                    spine=cover.spine,
                    pages=cover.pages,
                    sheets=cover.sheets,
                    photo=await video_photo(deps, batch, video, creatives),
                    brand=await load_brand(deps.storage, user_id),
                )
        path = video_path(batch["user_id"], batch["id"], video["filename"])
        thumb = path.removesuffix(".mp4") + ".png"
        await deps.storage.upload(path, result.mp4, MP4)
        await deps.storage.upload(thumb, result.thumbnail, PNG)
        await deps.videos.update(
            video["id"],
            status="ready",
            storage_path=path,
            thumb_path=thumb,
            duration=result.duration,
            error=None,
        )
        await deps.jobs.update(job["id"], progress={"stage": "done"})
    except Exception as exc:
        logger.exception("no se pudo crear el video %s", video["id"])
        # Si ya había un video listo, se conserva: solo se marca el error.
        status = "ready" if video.get("storage_path") else "error"
        await deps.videos.update(video["id"], status=status, error=type(exc).__name__)
        raise

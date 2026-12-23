"""Jobs de Meta: subir un lote como anuncios EN PAUSA y traer sus métricas.

`ad_meta_publish` es reanudable: lo ya creado (campaña, conjuntos, imagen, creativo, anuncio) queda
guardado en `ad_batches.meta` / `ad_creatives.meta` / `ad_videos.meta`, así que repetirlo tras un
fallo completa lo que falta sin duplicar nada. Un conjunto de anuncios por ángulo de venta (los
videos van al conjunto de su ángulo: miniatura → video → espera a que Meta lo procese → creativo de
video → anuncio en pausa), con el presupuesto según `budget_mode`:
- `cbo` (por defecto, lo mejor para ventas y rentabilidad): estructura 3-1-5 (`structure.py`): 3
  campañas CBO × 1 conjunto × 5 anuncios distintos (imágenes con sus formatos juntos y videos,
  ángulos mezclados); el presupuesto diario es el total y se divide entre las campañas.
- `abo`: una campaña con un conjunto por ángulo y el presupuesto repartido en partes iguales entre
  los conjuntos (prueba pareja); un anuncio por archivo.
Las campañas creadas antes se completan como se crearon: un solo conjunto (`adset_id`) o CBO con un
conjunto por ángulo (`adset_ids` sin `structure`).

Las imágenes se sincronizan en ad_results. Los videos se guardan por anuncio y día en
el lote, separados porque ad_results exige una referencia a una imagen.
"""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from app.ads.meta import structure
from app.ads.meta.client import MetaClient, MetaError
from app.integrations.credentials import resolve_meta

logger = logging.getLogger("productforge.meta")

PUBLISH_CONCURRENCY = 2
PURCHASE_TYPES = ("omni_purchase", "purchase")
SYNC_DAYS_BACK = 30
# Un lote publicado se vuelve a leer cada tanto desde el worker.
PUBLISHED_STATUSES = {"done", "partial"}
# Meta no los entrega (rechazados) o los entrega con restricciones.
REJECTED = {"DISAPPROVED", "WITH_ISSUES"}


def purchase_value(rows: list[dict] | None) -> float:
    """Valor de la acción de compra (prefiere la omnicanal, que no duplica la de web)."""
    by_type = {r.get("action_type"): r.get("value") for r in rows or []}
    for kind in PURCHASE_TYPES:
        if kind in by_type:
            try:
                return float(by_type[kind])
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def result_row(creative: dict, user_id: str, raw: dict) -> dict:
    """Una fila de `ad_results` a partir de una fila diaria de insights."""
    return {
        "user_id": user_id,
        "creative_id": creative["id"],
        "day": raw["date_start"],
        "spend": round(float(raw.get("spend") or 0), 2),
        "impressions": int(float(raw.get("impressions") or 0)),
        "clicks": int(float(raw.get("inline_link_clicks") or 0)),
        "purchases": int(purchase_value(raw.get("actions"))),
        "revenue": round(purchase_value(raw.get("action_values")), 2),
        "source": "meta",
    }


def _button(ad: dict, cta: str | None) -> str:
    """El botón del anuncio: el que eligió el usuario para la campaña o, con «auto», el que la IA
    puso en cada anuncio."""
    return cta if cta and cta != "auto" else ad.get("cta") or "LEARN_MORE"


def ad_text(creative: dict, cta: str | None = None) -> dict[str, str]:
    ad = (creative.get("copy") or {}).get("ad") or {}
    return {
        "message": ad.get("primary_long") or ad.get("primary_short") or "",
        "headline": ad.get("headline", ""),
        "description": ad.get("description", ""),
        "cta": _button(ad, cta),
    }


def video_text(video: dict, cta: str | None = None) -> dict[str, str]:
    ad = video.get("ad_copy") or {}
    return {
        "message": ad.get("primary_long") or ad.get("primary_short") or "",
        "headline": ad.get("headline", ""),
        "description": ad.get("description", ""),
        "cta": _button(ad, cta),
    }


def adset_ids(state: dict) -> list[str]:
    """Todos los conjuntos del lote, en cualquiera de sus estructuras."""
    ids = [c["adset_id"] for c in state.get("campaigns") or [] if c.get("adset_id")]
    ids += [v for _, v in sorted((state.get("adset_ids") or {}).items())]
    if state.get("adset_id"):
        ids.append(state["adset_id"])
    return ids


def campaign_budgets(state: dict, count: int) -> list[float]:
    """Presupuesto diario de cada campaña 3-1-5: el que el usuario dio para cada una o, si no
    (lotes anteriores), el total repartido en partes iguales."""
    given = [float(b) for b in state.get("campaign_budgets") or []]
    if len(given) == count:
        return given
    return structure.split_budget(float(state["daily_budget"]), count, state["currency"])


def publishable_video(video: dict) -> bool:
    """Igual que los creativos: listo, con archivo, con miniatura y nunca en rojo."""
    return (
        video.get("status") == "ready"
        and bool(video.get("storage_path"))
        and bool(video.get("thumb_path"))
        and video.get("policy_status") != "red"
    )


def angle_budgets(
    mode: str, daily_budget: float, angles: list[str], currency: str
) -> dict[str, float | None]:
    """Presupuesto diario de cada conjunto: nada en CBO (lo lleva la campaña) y partes iguales
    del total en ABO."""
    if mode == "cbo" or not angles:
        return {a: None for a in angles}
    shares = structure.split_budget(daily_budget, len(angles), currency)
    return dict(zip(angles, shares, strict=True))


def publishable(creative: dict) -> bool:
    """Rojo del semáforo de políticas = no se sube; sin imagen compuesta tampoco."""
    return (
        creative.get("status") == "rendered"
        and bool(creative.get("storage_path"))
        and creative.get("policy_status") != "red"
    )


async def run_ad_meta_publish(job: dict, deps: Any) -> None:
    user_id = UUID(job["user_id"])
    batch = await deps.batches.get(job["batch_id"], user_id)
    # La cuenta, la página y el píxel del idioma del lote.
    meta: MetaClient | None = await resolve_meta(deps, user_id, batch["market"])
    if meta is None or not meta.configured():
        raise MetaError("Meta no está configurado")
    payload = dict(job["payload"])
    replace = payload.pop("replace_campaign_id", None)
    previous = batch.get("meta") or {}
    every = await deps.creatives.list_for_batch(batch["id"])
    video_repo = getattr(deps, "videos", None)
    all_videos = await video_repo.list_for_batch(batch["id"]) if video_repo else []
    if replace and previous.get("replacement_job") != str(job["id"]):
        if previous.get("campaign_id") != replace:
            raise MetaError("La campaña cambió. Revisa el lote antes de continuar.")
        # Persistir los identificadores antes de limpiar las piezas. Un reintento
        # puede continuar incluso si se interrumpe la limpieza.
        history = list(previous.get("history", []))
        history.append(
            {
                "state": {k: v for k, v in previous.items() if k != "history"},
                "images": {r["id"]: r.get("meta") for r in every},
                "videos": {r["id"]: r.get("meta") for r in all_videos},
            }
        )
        previous = {"replacement_job": str(job["id"]), "history": history, "resetting": True}
        await deps.batches.update(batch["id"], meta=previous)
    if previous.get("resetting"):
        for repo, rows, keys in (
            (deps.creatives, every, ("image_hash",)),
            (video_repo, all_videos, ("thumbnail_hash", "video_id")),
        ):
            for row in rows:
                if row.get("meta"):
                    keep = {k: v for k, v in row["meta"].items() if k in keys}
                    await repo.update(row["id"], meta=keep)
                    row["meta"] = keep
        previous = {k: v for k, v in previous.items() if k != "resetting"}
    state: dict = {**previous, **payload}
    creatives = [c for c in every if publishable(c)]
    videos = [v for v in all_videos if publishable_video(v)]
    legacy = bool(state.get("adset_id")) and not state.get("adset_ids")
    # Campañas anteriores a la opción: un solo conjunto con su presupuesto (ABO).
    mode = "abo" if legacy else state.get("budget_mode") or "cbo"
    state["budget_mode"] = mode
    if uses_split(state):
        await publish_split(job, deps, meta, batch, state, every, creatives, all_videos, videos)
        return
    skipped = len(every) - len(creatives) + len(all_videos) - len(videos)
    total = len(creatives) + len(videos)
    state.update(status="publishing", total=total, skipped=skipped, uploaded=0, failed=0)
    state.pop("error", None)
    await deps.batches.update(batch["id"], meta=state)

    brief_name = (batch.get("brief") or {}).get("product_name", "")
    today = datetime.now(UTC).date().isoformat()
    budget = float(state["daily_budget"])
    angles = sorted({x.get("angle") or "general" for x in [*creatives, *videos]})
    try:
        # La moneda de la cuenta queda guardada para cruzar el gasto con las ventas de Hotmart.
        state["currency"] = await meta.currency()
        shares = angle_budgets(mode, budget, angles, state["currency"]) if not legacy else {}
        if not state.get("campaign_id"):
            state["campaign_id"] = await meta.create_campaign(
                f"ProductForge · {brief_name} · {today} · {mode.upper()}",
                state["objective"],
                daily_budget=budget if mode == "cbo" else None,
            )
            await deps.batches.update(batch["id"], meta=state)
        if not legacy:
            adsets: dict[str, str] = dict(state.get("adset_ids") or {})
            for angle, share in shares.items():
                if angle in adsets:
                    continue
                adsets[angle] = await meta.create_adset(
                    name=f"{brief_name} · {angle}",
                    campaign_id=state["campaign_id"],
                    objective=state["objective"],
                    daily_budget=share,
                    countries=list(state["countries"]),
                    start_time=state.get("start_time"),
                )
                state["adset_ids"] = adsets
                await deps.batches.update(batch["id"], meta=state)
    except MetaError as exc:
        await deps.batches.update(batch["id"], meta={**state, "status": "error", "error": str(exc)})
        raise

    semaphore = asyncio.Semaphore(PUBLISH_CONCURRENCY)
    errors: list[str] = []

    def adset_for(item: dict) -> str:
        if legacy:
            return state["adset_id"]
        return state["adset_ids"][item.get("angle") or "general"]

    async def one(c: dict) -> None:
        ids: dict = dict(c.get("meta") or {})
        if ids.get("ad_id"):
            state["uploaded"] += 1
            return
        async with semaphore:
            try:
                if not ids.get("image_hash"):
                    data = await deps.storage.download(c["storage_path"])
                    ids["image_hash"] = await meta.upload_image(c["filename"], data)
                    await deps.creatives.update(c["id"], meta=ids)
                text = ad_text(c, state.get("cta"))
                name = c["filename"].removesuffix(".png")  # mismo nombre que usa la importación CSV
                if not ids.get("creative_id"):
                    ids["creative_id"] = await meta.create_creative(
                        name=name,
                        image_hash=ids["image_hash"],
                        link=state["link_url"],
                        **text,
                    )
                    await deps.creatives.update(c["id"], meta=ids)
                ids["ad_id"] = await meta.create_ad(
                    name=name, adset_id=adset_for(c), creative_id=ids["creative_id"]
                )
                await deps.creatives.update(c["id"], meta=ids)
                state["uploaded"] += 1
            except MetaError as exc:
                logger.warning("falló un anuncio en Meta (código %s)", exc.code)
                errors.append(str(exc))
                state["failed"] += 1

    async def one_video(v: dict) -> None:
        ids: dict = dict(v.get("meta") or {})
        if ids.get("ad_id"):
            state["uploaded"] += 1
            return
        async with semaphore:
            try:
                ids = await upload_video_ad(
                    deps, meta, v, ids, adset_for(v), state["link_url"], state.get("cta")
                )
                state["uploaded"] += 1
            except MetaError as exc:
                logger.warning("falló un video en Meta (código %s)", exc.code)
                errors.append(str(exc))
                state["failed"] += 1
                await deps.videos.update(v["id"], meta={**ids, "error": str(exc)[:300]})

    await asyncio.gather(*(one(c) for c in creatives), *(one_video(v) for v in videos))
    status = "done" if not state["failed"] else ("partial" if state["uploaded"] else "error")
    final = {**state, "status": status, "published_at": datetime.now(UTC).isoformat()}
    if errors:
        final["error"] = errors[0]
    await deps.batches.update(batch["id"], meta=final)
    if state["failed"]:
        raise MetaError(f"{state['failed']} anuncio(s) sin subir: {errors[0]}")


def uses_split(state: dict) -> bool:
    """¿Este lote va (o ya fue) con la estructura 3-1-5? Lo ya creado conserva su estructura."""
    if state.get("structure") == structure.STRUCTURE:
        return True
    already = state.get("campaign_id") or state.get("adset_id") or state.get("adset_ids")
    return state.get("budget_mode") == "cbo" and not already


async def apply_budget(meta: MetaClient, state: dict, total: float, currency: str) -> None:
    """Cambia el presupuesto diario TOTAL de una campaña ya creada, respetando su estructura:
    3-1-5 lo reparte entre sus campañas, ABO entre sus conjuntos y CBO de una campaña lo pone en
    la campaña. Valida el reparto antes de tocar nada en Meta."""
    if state.get("structure") == structure.STRUCTURE:
        plan = [c for c in state.get("campaigns") or [] if c.get("campaign_id")]
        if not plan:
            raise MetaError("la campaña aún no terminó de crearse")
        shares = structure.split_budget(total, len(plan), currency)
        for campaign, share in zip(plan, shares, strict=True):
            await meta.set_daily_budget(campaign["campaign_id"], share)
    elif state.get("adset_ids") and state.get("budget_mode") == "abo":
        adsets = dict(state["adset_ids"])
        shares = angle_budgets("abo", total, sorted(adsets), currency)
        for angle, adset_id in sorted(adsets.items()):
            await meta.set_daily_budget(adset_id, float(shares[angle] or 0))
    elif state.get("adset_id") and not state.get("adset_ids"):
        await meta.set_daily_budget(state["adset_id"], total)  # un solo conjunto (anterior)
    elif state.get("campaign_id"):
        await meta.set_daily_budget(state["campaign_id"], total)  # CBO de una campaña
    else:
        raise MetaError("este lote aún no tiene campaña en Meta")


async def apply_campaign_budgets(meta: MetaClient, state: dict, budgets: list[float]) -> None:
    """Presupuesto diario de cada campaña de la estructura 3-1-5, en el orden del plan."""
    plan = [c for c in state.get("campaigns") or [] if c.get("campaign_id")]
    if state.get("structure") != structure.STRUCTURE or not plan:
        raise MetaError("solo las campañas 3-1-5 llevan un presupuesto por campaña")
    if len(budgets) != len(plan):
        raise MetaError(f"indica un presupuesto para cada una de las {len(plan)} campañas")
    for campaign, amount in zip(plan, budgets, strict=True):
        await meta.set_daily_budget(campaign["campaign_id"], amount)


async def apply_start_time(meta: MetaClient, state: dict, start_time: str) -> None:
    """Nueva hora de inicio en todos los conjuntos del lote (siguen en pausa)."""
    ids = adset_ids(state)
    if not ids:
        raise MetaError("este lote aún no tiene conjuntos en Meta")
    for adset_id in ids:
        await meta.set_start_time(adset_id, start_time)


def campaign_ids(state: dict) -> list[str]:
    """Todas las campañas del lote (3-1-5 guarda varias; las anteriores, una)."""
    ids = [c["campaign_id"] for c in state.get("campaigns") or [] if c.get("campaign_id")]
    if not ids and state.get("campaign_id"):
        ids = [state["campaign_id"]]
    return ids


async def publish_split(
    job: dict,
    deps: Any,
    meta: MetaClient,
    batch: dict,
    state: dict,
    every: list[dict],
    creatives: list[dict],
    all_videos: list[dict],
    videos: list[dict],
) -> None:
    """CBO 3-1-5: hasta 3 campañas, cada una con 1 conjunto y hasta 5 anuncios distintos."""
    pieces = {
        p.key: p for p in [*structure.image_pieces(creatives), *structure.video_pieces(videos)]
    }
    plan: list[dict] = list(state.get("campaigns") or [])
    if not plan:
        plan = [{"keys": keys} for keys in structure.assign(list(pieces.values()))]
    if not plan:
        raise MetaError("no hay imágenes ni videos listos para subir")
    planned = [k for c in plan for k in c["keys"] if k in pieces]
    # Lo que no se sube: lo que no está listo o en rojo, y las piezas que quedan de reserva.
    all_pieces = len(structure.image_pieces(every)) + len(all_videos)
    state.update(
        structure=structure.STRUCTURE,
        campaigns=plan,
        status="publishing",
        total=len(planned),
        skipped=max(all_pieces - len(planned), 0),
        uploaded=0,
        failed=0,
    )
    state.pop("error", None)
    await deps.batches.update(batch["id"], meta=state)

    brief_name = (batch.get("brief") or {}).get("product_name", "")
    today = datetime.now(UTC).date().isoformat()
    try:
        state["currency"] = await meta.currency()
        budgets = campaign_budgets(state, len(plan))
        for i, campaign in enumerate(plan, start=1):
            if not campaign.get("campaign_id"):
                campaign["campaign_id"] = await meta.create_campaign(
                    f"ProductForge · {brief_name} · {today} · CBO {i}/{len(plan)}",
                    state["objective"],
                    daily_budget=budgets[i - 1],
                )
                state["campaign_id"] = state.get("campaign_id") or campaign["campaign_id"]
                await deps.batches.update(batch["id"], meta=state)
            if not campaign.get("adset_id"):
                campaign["adset_id"] = await meta.create_adset(
                    name=f"{brief_name} · campaña {i}",
                    campaign_id=campaign["campaign_id"],
                    objective=state["objective"],
                    daily_budget=None,
                    countries=list(state["countries"]),
                    start_time=state.get("start_time"),
                )
                await deps.batches.update(batch["id"], meta=state)
    except MetaError as exc:
        await deps.batches.update(batch["id"], meta={**state, "status": "error", "error": str(exc)})
        raise

    semaphore = asyncio.Semaphore(PUBLISH_CONCURRENCY)
    errors: list[str] = []

    async def image(piece: structure.Piece, adset_id: str) -> None:
        primary = piece.primary
        ids: dict = dict(primary.get("meta") or {})
        if piece.uploaded:
            state["uploaded"] += 1
            return
        async with semaphore:
            try:
                hashes: dict[str, str] = {}
                for row in piece.rows:
                    row_ids: dict = dict(row.get("meta") or {})
                    if not row_ids.get("image_hash"):
                        data = await deps.storage.download(row["storage_path"])
                        row_ids["image_hash"] = await meta.upload_image(row["filename"], data)
                        await deps.creatives.update(row["id"], meta=row_ids)
                        row["meta"] = row_ids
                    hashes[row["id"]] = row_ids["image_hash"]
                ids = dict(primary.get("meta") or {})
                text = ad_text(primary, state.get("cta"))
                name = primary["filename"].removesuffix(".png")  # así lo empareja el CSV
                feed, vertical = piece.feed, piece.vertical
                if not ids.get("creative_id"):
                    if feed and vertical:
                        try:
                            ids["creative_id"] = await meta.create_placement_creative(
                                name=name,
                                feed_hash=hashes[feed["id"]],
                                vertical_hash=hashes[vertical["id"]],
                                link=state["link_url"],
                                **text,
                            )
                            ids["placements"] = [feed.get("ratio"), vertical.get("ratio")]
                        except MetaError as exc:
                            # Si Meta no acepta los dos formatos juntos, el anuncio sale igual
                            # con la imagen del feed (Meta la adapta a las demás ubicaciones).
                            logger.warning("Meta rechazó formatos por ubicación (%s)", exc.code)
                    if not ids.get("creative_id"):
                        ids["creative_id"] = await meta.create_creative(
                            name=name,
                            image_hash=hashes[primary["id"]],
                            link=state["link_url"],
                            **text,
                        )
                    await deps.creatives.update(primary["id"], meta=ids)
                ids["ad_id"] = await meta.create_ad(
                    name=name, adset_id=adset_id, creative_id=ids["creative_id"]
                )
                await deps.creatives.update(primary["id"], meta=ids)
                for row in piece.rows:  # los otros formatos apuntan al anuncio de su mensaje
                    if row["id"] != primary["id"]:
                        others = {**(row.get("meta") or {}), "ad_of": primary["id"]}
                        await deps.creatives.update(row["id"], meta=others)
                state["uploaded"] += 1
            except MetaError as exc:
                logger.warning("falló un anuncio en Meta (código %s)", exc.code)
                errors.append(str(exc))
                state["failed"] += 1

    async def video(piece: structure.Piece, adset_id: str) -> None:
        await publish_video(piece.rows[0], adset_id)

    async def publish_video(v: dict, adset_id: str) -> None:
        ids: dict = dict(v.get("meta") or {})
        if ids.get("ad_id"):
            state["uploaded"] += 1
            return
        async with semaphore:
            try:
                ids = await upload_video_ad(
                    deps, meta, v, ids, adset_id, state["link_url"], state.get("cta")
                )
                state["uploaded"] += 1
            except MetaError as exc:
                logger.warning("falló un video en Meta (código %s)", exc.code)
                errors.append(str(exc))
                state["failed"] += 1
                await deps.videos.update(v["id"], meta={**ids, "error": str(exc)[:300]})

    tasks = []
    for campaign in plan:
        for key in campaign["keys"]:
            piece = pieces.get(key)
            if piece is None:  # ya no está lista (p. ej. la marcaron en rojo): no se sube
                continue
            run = image if piece.kind == "image" else video
            tasks.append(run(piece, campaign["adset_id"]))
    await asyncio.gather(*tasks)
    status = "done" if not state["failed"] else ("partial" if state["uploaded"] else "error")
    final = {**state, "status": status, "published_at": datetime.now(UTC).isoformat()}
    if errors:
        final["error"] = errors[0]
    await deps.batches.update(batch["id"], meta=final)
    if state["failed"]:
        raise MetaError(f"{state['failed']} anuncio(s) sin subir: {errors[0]}")


async def upload_video_ad(
    deps: Any,
    meta: MetaClient,
    v: dict,
    ids: dict,
    adset_id: str,
    link: str,
    cta: str | None = None,
) -> dict:
    """Miniatura → video → espera a que Meta lo procese → creativo de video → anuncio en pausa.
    Guarda cada paso en `ad_videos.meta` para reanudar sin repetir."""
    name = v["filename"].removesuffix(".mp4")
    if not ids.get("thumbnail_hash"):
        thumb = await deps.storage.download(v["thumb_path"])
        ids["thumbnail_hash"] = await meta.upload_image(f"{name}.png", thumb)
        await deps.videos.update(v["id"], meta=ids)
    if not ids.get("video_id"):
        data = await deps.storage.download(v["storage_path"])
        ids["video_id"] = await meta.upload_video(v["filename"], data)
        await deps.videos.update(v["id"], meta=ids)
    if not ids.get("creative_id"):
        await meta.wait_video_ready(ids["video_id"])
        ids["creative_id"] = await meta.create_video_creative(
            name=name,
            video_id=ids["video_id"],
            thumbnail_hash=ids["thumbnail_hash"],
            link=link,
            **video_text(v, cta),
        )
        await deps.videos.update(v["id"], meta=ids)
    ids["ad_id"] = await meta.create_ad(
        name=name, adset_id=adset_id, creative_id=ids["creative_id"]
    )
    ids.pop("error", None)
    await deps.videos.update(v["id"], meta=ids)
    return ids


async def run_ad_meta_sync(job: dict, deps: Any) -> None:
    user_id = UUID(job["user_id"])
    batch = await deps.batches.get(job["batch_id"], user_id)
    meta: MetaClient | None = await resolve_meta(deps, user_id, batch["market"])
    if meta is None or not meta.configured():
        raise MetaError("Meta no está configurado")
    creatives = [
        c
        for c in await deps.creatives.list_for_batch(batch["id"])
        if (c.get("meta") or {}).get("ad_id")
    ]
    by_ad = {c["meta"]["ad_id"]: c for c in creatives}
    repo = getattr(deps, "videos", None)
    videos = await repo.list_for_batch(batch["id"]) if repo else []
    video_ads = {v["meta"]["ad_id"]: v for v in videos if (v.get("meta") or {}).get("ad_id")}
    ids = list(dict.fromkeys([*by_ad, *video_ads]))
    if not ids:
        return
    until = date.today()
    since = until - timedelta(days=SYNC_DAYS_BACK - 1)
    rows = await meta.insights(ids, since.isoformat(), until.isoformat())
    results = [
        result_row(by_ad[r["ad_id"]], job["user_id"], r)
        for r in rows
        if r.get("ad_id") in by_ad and r.get("date_start")
    ]
    if results:
        await deps.results.upsert_many(results)
    # Reemplazar la ventana completa hace idempotente la sincronización.
    daily: dict[str, dict] = {key: {} for key in video_ads}
    for raw in rows:
        key = raw.get("ad_id")
        if key in daily and key not in by_ad and raw.get("date_start"):
            metrics = result_row(video_ads[key], job["user_id"], raw)
            daily[key][metrics["day"]] = {
                field: metrics[field]
                for field in ("impressions", "clicks", "spend", "purchases", "revenue")
            }
    reviews = await meta.ad_reviews(ids)
    statuses = {ad: r["status"] for ad, r in reviews.items()}
    rejections = []
    for ad, review in reviews.items():
        if review["status"] not in REJECTED and not review["reasons"]:
            continue
        row, kind = (by_ad[ad], "image") if ad in by_ad else (video_ads.get(ad), "video")
        if row is None:
            continue
        rejections.append(
            {
                "kind": kind,
                "id": row["id"],
                "name": row.get("filename") or "",
                "status": review["status"],
                "reasons": review["reasons"],
            }
        )
    video_results = {
        video_ads[ad]["id"]: {
            field: round(sum(day[field] for day in days.values()), 2)
            for field in ("impressions", "clicks", "spend", "purchases", "revenue")
        }
        for ad, days in daily.items()
        if days
    }
    state = {
        **(batch.get("meta") or {}),
        "statuses": statuses,
        "rejections": rejections,
        "video_daily": daily,
        "video_results": video_results,
        "synced_at": datetime.now(UTC).isoformat(),
    }
    await deps.batches.update(batch["id"], meta=state)

"""Creativos, fase 8: subir un lote a Meta (siempre EN PAUSA) y traer sus métricas."""

from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.ads.meta import structure
from app.ads.meta.client import MetaError
from app.ads.meta.jobs import campaign_ids, publishable, publishable_video, uses_split
from app.api.ads import JobOut, owned_batch
from app.auth import CurrentUser, get_current_user
from app.deps import ServicesDep
from app.integrations.credentials import meta_pixel, resolve_meta
from app.security import work_rate_limit

router = APIRouter(prefix="/ads")
User = Annotated[CurrentUser, Depends(get_current_user)]

DEFAULT_COUNTRIES = {"es": ["MX", "CO", "AR", "CL", "PE"], "pt": ["BR"]}
MAX_DAILY_BUDGET = 1000  # en la moneda de la cuenta; es un tope de cordura, no de costo


class MetaStatusOut(BaseModel):
    configured: bool
    missing: list[str] = []
    account_name: str | None = None
    currency: str | None = None
    account_active: bool | None = None
    sales_available: bool = False
    default_countries: dict[str, list[str]] = DEFAULT_COUNTRIES
    error: str | None = None


@router.get("/meta/status")
async def meta_status(user: User, services: ServicesDep) -> MetaStatusOut:
    meta = await resolve_meta(services, user.id)
    pixel = await meta_pixel(services, user.id)
    store = getattr(services, "credentials", None)
    if store is not None:
        values = await store.effective(user.id, "meta")
        missing = [
            f"META_{k.upper()}"
            for k in ("access_token", "ad_account_id", "page_id")
            if not values[k]
        ]
    else:
        s = services.settings
        required = {
            "META_ACCESS_TOKEN": s.meta_access_token,
            "META_AD_ACCOUNT_ID": s.meta_ad_account_id,
            "META_PAGE_ID": s.meta_page_id,
        }
        missing = [name for name, value in required.items() if not value.strip()]
    if missing or meta is None or not meta.configured():
        return MetaStatusOut(configured=False, missing=missing)
    try:
        account = await meta.account_info()
    except MetaError as exc:
        return MetaStatusOut(configured=True, error=str(exc), sales_available=bool(pixel))
    return MetaStatusOut(
        configured=True,
        account_name=account.name,
        currency=account.currency,
        account_active=account.status == 1,
        sales_available=bool(pixel),
    )


class MetaPublishIn(BaseModel):
    link_url: str = Field(min_length=10, max_length=500)
    objective: Literal["traffic", "sales"] = "traffic"
    daily_budget: float = Field(gt=0, le=MAX_DAILY_BUDGET)
    countries: list[str] = Field(min_length=1, max_length=25)
    # CBO por defecto: 3 campañas × 1 conjunto × 5 anuncios distintos; el presupuesto es el
    # total del día y se divide entre las campañas. ABO: una campaña, un conjunto por ángulo.
    budget_mode: Literal["cbo", "abo"] = "cbo"
    # Crear una campaña nueva aunque el lote ya tenga una (la anterior queda en Meta como está).
    new_campaign: bool = False

    @field_validator("link_url")
    @classmethod
    def https_link(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme != "https" or not parts.hostname or "." not in parts.hostname:
            raise ValueError("el enlace debe ser una URL https:// completa")
        if parts.username or parts.password:
            raise ValueError("el enlace no puede llevar usuario ni clave")
        return value.strip()

    @field_validator("countries")
    @classmethod
    def iso_countries(cls, value: list[str]) -> list[str]:
        codes = [c.strip().upper() for c in value]
        if any(len(c) != 2 or not c.isalpha() for c in codes):
            raise ValueError("los países van como códigos de 2 letras (MX, BR…)")
        return sorted(set(codes))


class MetaBatchOut(BaseModel):
    status: str = "none"  # none | publishing | done | partial | error
    total: int = 0
    uploaded: int = 0
    failed: int = 0
    skipped: int = 0
    objective: str | None = None
    daily_budget: float | None = None
    budget_mode: str | None = None
    # Ajustes de la campaña ya creada: el formulario los precarga para completar la subida.
    link_url: str | None = None
    countries: list[str] = []
    adsets: int = 0
    # «3x1x5» = estructura CBO de 3 campañas; nulo = una campaña (ABO o lotes anteriores).
    structure: str | None = None
    campaigns: int = 0
    campaign_id: str | None = None
    synced_at: str | None = None
    active_ads: int = 0  # anuncios que alguien ya activó en Ads Manager
    error: str | None = None


def batch_meta_out(state: dict, *, publishing: bool) -> MetaBatchOut:
    statuses = state.get("statuses") or {}
    return MetaBatchOut(
        status="publishing" if publishing else state.get("status", "none"),
        total=state.get("total", 0),
        uploaded=state.get("uploaded", 0),
        failed=state.get("failed", 0),
        skipped=state.get("skipped", 0),
        objective=state.get("objective"),
        daily_budget=state.get("daily_budget"),
        budget_mode=state.get("budget_mode") or ("abo" if state.get("adset_id") else None),
        link_url=state.get("link_url"),
        countries=list(state.get("countries") or []),
        adsets=len(state.get("campaigns") or [])
        or len(state.get("adset_ids") or {})
        or (1 if state.get("adset_id") else 0),
        structure=state.get("structure"),
        campaigns=len(campaign_ids(state)),
        campaign_id=state.get("campaign_id"),
        synced_at=state.get("synced_at"),
        active_ads=sum(1 for v in statuses.values() if v == "ACTIVE"),
        error=state.get("error"),
    )


@router.get("/batches/{batch_id}/meta")
async def batch_meta(batch_id: UUID, user: User, services: ServicesDep) -> MetaBatchOut:
    batch = await owned_batch(services, batch_id, user)
    running = bool(
        await services.jobs.active_for_batch(batch_id, kind="ad_meta_publish")
        or await services.jobs.active_for_batch(batch_id, kind="ad_meta_sync")
    )
    return batch_meta_out(batch.get("meta") or {}, publishing=running)


async def require_meta(services, user_id: UUID) -> None:
    meta = await resolve_meta(services, user_id)
    if meta is None or not meta.configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Meta no está configurado")


GONE_STATUSES = {"DELETED", "ARCHIVED"}
SETTING_LABELS = {
    "objective": "objetivo",
    "link_url": "enlace de destino",
    "daily_budget": "presupuesto diario",
    "countries": "países",
    "budget_mode": "reparto del presupuesto (CBO/ABO)",
}


async def campaign_alive(meta, campaign_id: str | list[str]) -> bool:
    """¿Las campañas del lote siguen en Meta (ninguna borrada ni archivada)? Si falta una, la
    estructura ya no está completa y se empieza otra. Si Meta no responde, se asume que sí:
    mejor pedir confirmación que crear campañas duplicadas."""
    for cid in [campaign_id] if isinstance(campaign_id, str) else campaign_id:
        try:
            status_ = await meta.object_status(cid) if meta else "UNKNOWN"
        except MetaError:
            continue
        if status_ is None or status_ in GONE_STATUSES:
            return False
    return True


def changed_settings(previous: dict, body: "MetaPublishIn") -> list[str]:
    """Qué ajustes difieren de la campaña ya creada (nombres legibles)."""
    changed = []
    if previous.get("objective") != body.objective:
        changed.append("objective")
    if previous.get("link_url") != body.link_url:
        changed.append("link_url")
    if previous.get("daily_budget") != body.daily_budget:
        changed.append("daily_budget")
    if sorted(previous.get("countries", [])) != body.countries:
        changed.append("countries")
    # Las campañas anteriores a la opción CBO/ABO no la guardaron: no cuenta como diferencia.
    if previous.get("budget_mode") and previous["budget_mode"] != body.budget_mode:
        changed.append("budget_mode")
    return [SETTING_LABELS[k] for k in changed]


async def reset_meta(services, batch: dict, creatives: list[dict], videos: list[dict]) -> None:
    """Olvida la campaña anterior para crear otra: se conservan las imágenes y videos ya subidos
    a la cuenta (hash / id, se reutilizan) pero no los creativos ni los anuncios."""
    await services.ad_batches.update(batch["id"], meta={})
    for c in creatives:
        ids = c.get("meta") or {}
        if ids:
            keep = {k: v for k, v in ids.items() if k == "image_hash"}
            await services.ad_creatives.update(c["id"], meta=keep)
    video_repo = getattr(services, "ad_videos", None)
    for v in videos:
        ids = v.get("meta") or {}
        if ids and video_repo:
            keep = {k: v_ for k, v_ in ids.items() if k in ("thumbnail_hash", "video_id")}
            await video_repo.update(v["id"], meta=keep)


class PlanItem(BaseModel):
    """Una pieza: un mensaje de imagen (todos sus formatos) o un video."""

    id: str  # «g:<grupo>» o «v:<video>»
    kind: Literal["image", "video"]
    name: str
    angle: str
    ratios: list[str]
    thumb_id: str | None = None  # creativo cuya imagen sirve de miniatura
    # upload = se sube ahora · uploaded = ya está en Meta · skipped = no se sube (ver reason)
    action: Literal["upload", "uploaded", "skipped"]
    reason: str | None = None  # red | not_rendered | not_ready | reserve
    campaign: int | None = None  # 1..3 en la estructura 3-1-5
    ads: int = 1  # anuncios que genera (en ABO, uno por formato)


class MetaPlanOut(BaseModel):
    structure: Literal["split", "angles"]
    campaigns: int
    target: int = structure.TARGET
    items: list[PlanItem]
    upload: int
    uploaded: int
    skipped: int
    angles: list[str]


def plan_items(
    creatives: list[dict], videos: list[dict], *, split: bool, stored: list[dict] | None = None
) -> list[PlanItem]:
    """Qué se sube a Meta y qué no, con el motivo: las mismas reglas y el mismo reparto que usa
    el job (`structure.assign`, o el reparto ya guardado si el lote se empezó a subir)."""
    live = [c for c in creatives if c.get("status") != "discarded"]
    ready = {p.key: p for p in structure.image_pieces([c for c in live if publishable(c)])}
    ready |= {p.key: p for p in structure.video_pieces([v for v in videos if publishable_video(v)])}
    where: dict[str, int] = {}
    if split:
        plan = stored or [{"keys": k} for k in structure.assign(list(ready.values()))]
        where = {key: i for i, c in enumerate(plan, start=1) for key in c["keys"]}
    items: list[PlanItem] = []
    for piece in [*structure.image_pieces(live), *structure.video_pieces(videos)]:
        usable = ready.get(piece.key)
        shown = usable or piece
        reason = None
        if usable is None:
            red = any(r.get("policy_status") == "red" for r in piece.rows)
            reason = "red" if red else ("not_ready" if piece.kind == "video" else "not_rendered")
        elif split and piece.key not in where:
            reason = "reserve"
        uploaded = piece.uploaded
        primary = shown.primary
        items.append(
            PlanItem(
                id=piece.key, kind=piece.kind, name=primary["filename"], angle=piece.angle,
                ratios=shown.ratios, thumb_id=primary["id"] if piece.kind == "image" else None,
                action="uploaded" if uploaded else "skipped" if reason else "upload",
                reason=None if uploaded else reason, campaign=where.get(piece.key),
                ads=1 if split or piece.kind == "video" else len(shown.rows),
            )
        )  # fmt: skip
    return items


@router.get("/batches/{batch_id}/meta/plan")
async def batch_meta_plan(
    batch_id: UUID, user: User, services: ServicesDep, mode: Literal["cbo", "abo"] = "cbo"
) -> MetaPlanOut:
    """Las imágenes y los videos del lote que se subirán a Meta (y en qué campaña), los ya subidos
    y los que no. Un lote ya subido muestra su estructura; si no, la del `mode` elegido."""
    batch = await owned_batch(services, batch_id, user)
    creatives = await services.ad_creatives.list_for_batch(batch["id"])
    video_repo = getattr(services, "ad_videos", None)
    videos = await video_repo.list_for_batch(batch["id"]) if video_repo else []
    state = batch.get("meta") or {}
    started = state.get("campaign_id") or state.get("structure")
    split = uses_split(state if started else {**state, "budget_mode": mode})
    items = plan_items(creatives, videos, split=split, stored=state.get("campaigns"))
    return MetaPlanOut(
        structure="split" if split else "angles",
        campaigns=len({i.campaign for i in items if i.campaign}) if split else 1,
        items=items,
        upload=sum(i.ads for i in items if i.action == "upload"),
        uploaded=sum(i.ads for i in items if i.action == "uploaded"),
        skipped=sum(1 for i in items if i.action == "skipped"),
        angles=sorted({i.angle for i in items if i.action != "skipped" and i.angle}),
    )


@router.post(
    "/batches/{batch_id}/meta",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(work_rate_limit)],
)
async def batch_to_meta(
    batch_id: UUID, body: MetaPublishIn, user: User, services: ServicesDep
) -> JobOut:
    """Crea campaña, conjunto y anuncios del lote en Meta, todo en PAUSA. No activa nada."""
    batch = await owned_batch(services, batch_id, user)
    await require_meta(services, user.id)
    if body.objective == "sales" and not (await meta_pixel(services, user.id)).strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, {"errors": ["falta META_PIXEL_ID"]}
        )
    creatives = await services.ad_creatives.list_for_batch(batch["id"])
    video_repo = getattr(services, "ad_videos", None)
    videos = await video_repo.list_for_batch(batch["id"]) if video_repo else []
    if not any(publishable(c) for c in creatives) and not any(publishable_video(v) for v in videos):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "no hay imágenes ni videos listos y aptas para subir"
        )
    for kind in ("ad_meta_publish", "ad_meta_sync"):
        if await services.jobs.active_for_batch(batch_id, kind=kind):
            raise HTTPException(status.HTTP_409_CONFLICT, "ya hay una operación con Meta en curso")
    previous = batch.get("meta") or {}
    if previous.get("campaign_id"):
        # Una campaña borrada o archivada en Ads Manager ya no sirve: se empieza otra. Lo mismo
        # si el usuario pide una nueva. Si sigue viva, se completa lo que falte con los mismos
        # ajustes; cambiarlos exige una campaña nueva (lo creado en Meta no se edita desde aquí).
        meta = await resolve_meta(services, user.id)
        alive = await campaign_alive(meta, campaign_ids(previous))
        if body.new_campaign or not alive:
            await reset_meta(services, batch, creatives, videos)
        elif changed := changed_settings(previous, body):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "message": "la campaña de este lote ya existe en Meta con otros ajustes",
                    "errors": changed,
                    "code": "campaign_settings_changed",
                },
            )
    job = await services.jobs.enqueue(
        user_id=user.id,
        batch_id=batch_id,
        kind="ad_meta_publish",
        payload=body.model_dump(exclude={"new_campaign"}),
    )
    return JobOut(job_id=UUID(job["id"]))


@router.post(
    "/batches/{batch_id}/meta/sync",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(work_rate_limit)],
)
async def batch_meta_sync(batch_id: UUID, user: User, services: ServicesDep) -> JobOut:
    """Trae de Meta el gasto, impresiones, clics y compras de los últimos 30 días."""
    batch = await owned_batch(services, batch_id, user)
    await require_meta(services, user.id)
    if not (batch.get("meta") or {}).get("campaign_id"):
        raise HTTPException(status.HTTP_409_CONFLICT, "este lote aún no se subió a Meta")
    for kind in ("ad_meta_publish", "ad_meta_sync"):
        if await services.jobs.active_for_batch(batch_id, kind=kind):
            raise HTTPException(status.HTTP_409_CONFLICT, "ya hay una operación con Meta en curso")
    job = await services.jobs.enqueue(
        user_id=user.id, batch_id=batch_id, kind="ad_meta_sync", payload={}
    )
    return JobOut(job_id=UUID(job["id"]))

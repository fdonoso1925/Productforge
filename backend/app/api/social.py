"""Redes sociales: crear publicaciones desde un producto, revisarlas, editarlas y aprobarlas.

Nada se publica sin aprobación: `approve` es lo único que encola `social_publish` (ahora) o deja la
publicación programada (el worker la encola cuando llega la hora)."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.ads.meta.client import MetaError
from app.api.ads import brief_from_product
from app.api.products import owned_product
from app.auth import CurrentUser, get_current_user
from app.content.schemas.common import Market
from app.db.supabase import NotFound
from app.deps import ServicesDep
from app.integrations.credentials import PROVIDER_NAMES, meta_provider, resolve_meta
from app.security import ai_rate_limit, work_rate_limit
from app.social import rules
from app.social.jobs import content_of, model_of
from app.social.publish import PublishError, SocialPublisher
from app.social.schemas import SCHEMAS

router = APIRouter(prefix="/social")
User = Annotated[CurrentUser, Depends(get_current_user)]

MAX_PER_KIND = 10
MAX_TOTAL = 15
MAX_SCHEDULE_DAYS = 60
PREVIEW_SECONDS = 3600
EDITABLE = {"review", "approved", "scheduled", "error", "partial"}
APPROVABLE = {"review", "approved", "scheduled", "error", "partial"}


async def publisher_for(services, user_id: UUID, market: str) -> SocialPublisher | None:
    """El publicador con la conexión de Meta de ese idioma (Ajustes) o None si falta."""
    meta = await resolve_meta(services, user_id, market)
    if meta is None or not meta.configured():
        return None
    return SocialPublisher(meta)


def unprocessable(errors: list[str]) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"errors": errors})


async def owned_post(services, post_id: UUID, user: CurrentUser) -> dict:
    try:
        return await services.social_posts.get(post_id, user.id)
    except NotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "publicación no encontrada") from None


# ───────────────────────────── estado de Meta ─────────────────────────────


class SocialStatus(BaseModel):
    configured: bool
    page: str | None = None
    instagram: str | None = None
    quota: dict | None = None
    problem: str | None = None


@router.get("/status")
async def social_status(
    user: User, services: ServicesDep, market: Market = "pt-BR"
) -> SocialStatus:
    """Prueba de solo lectura: ¿se puede publicar? (página, Instagram vinculado y cupo)."""
    publisher = await publisher_for(services, user.id, market)
    if publisher is None:
        name = PROVIDER_NAMES[meta_provider(market)]
        return SocialStatus(configured=False, problem=f"Conecta {name} en Ajustes.")
    try:
        info = await publisher.check()
    except (MetaError, PublishError) as exc:
        return SocialStatus(configured=False, problem=str(exc)[:300])
    return SocialStatus(configured=True, **info)


# ───────────────────────────── crear ─────────────────────────────


class SetIn(BaseModel):
    product_id: UUID
    image: int = Field(default=0, ge=0, le=MAX_PER_KIND)
    carousel: int = Field(default=0, ge=0, le=MAX_PER_KIND)
    reel: int = Field(default=0, ge=0, le=MAX_PER_KIND)
    link_url: str | None = Field(default=None, max_length=500)

    @field_validator("link_url")
    @classmethod
    def https(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if not value:
            return None
        parts = urlsplit(value)
        if parts.scheme != "https" or "." not in (parts.hostname or ""):
            raise ValueError("el enlace debe empezar con https:// y tener un dominio")
        return value

    @model_validator(mode="after")
    def some(self) -> "SetIn":
        total = self.image + self.carousel + self.reel
        if not 1 <= total <= MAX_TOTAL:
            raise ValueError(f"pide entre 1 y {MAX_TOTAL} publicaciones")
        return self


class SetCreated(BaseModel):
    set_id: UUID
    job_id: UUID


@router.post("/sets", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(ai_rate_limit)])
async def create_set(body: SetIn, user: User, services: ServicesDep) -> SetCreated:
    product = await owned_product(services, body.product_id, user)
    if not product.get("outline"):
        raise HTTPException(status.HTTP_409_CONFLICT, "el producto aún no tiene contenido")
    brief = brief_from_product(product)  # sin precio ni urgencia: lo orgánico no los usa
    social_set = await services.social_sets.create(
        {
            "user_id": str(user.id),
            "product_id": str(product["id"]),
            "market": product["market"],
            "template_id": product["template_id"],
            "title": brief.product_name[:300],
            "link_url": body.link_url,
            "brief": brief.model_dump(mode="json"),
            "counts": {"image": body.image, "carousel": body.carousel, "reel": body.reel},
            "status": "planning",
        }
    )
    job = await services.jobs.enqueue(
        user_id=user.id,
        social_set_id=UUID(social_set["id"]),
        kind="social_plan",
        payload={},
    )
    return SetCreated(set_id=UUID(social_set["id"]), job_id=UUID(job["id"]))


# ───────────────────────────── revisar ─────────────────────────────


class MediaUrls(BaseModel):
    images: list[str] = []
    video: str | None = None
    thumb: str | None = None


@router.get("/posts/{post_id}/urls")
async def post_urls(post_id: UUID, user: User, services: ServicesDep) -> MediaUrls:
    post = await owned_post(services, post_id, user)
    media = post.get("media") or {}

    async def sign(path: str | None) -> str | None:
        return await services.storage.signed_url(path, PREVIEW_SECONDS) if path else None

    return MediaUrls(
        images=[u for u in [await sign(p) for p in media.get("images") or []] if u],
        video=await sign(media.get("video")),
        thumb=await sign(media.get("thumb")),
    )


class PostEditIn(BaseModel):
    caption: str | None = Field(default=None, max_length=2200)
    hashtags: list[str] | None = Field(default=None, max_length=30)
    content: dict | None = None  # textos de la imagen, láminas o guion (mismo formato guardado)


class JobOut(BaseModel):
    job_id: UUID | None = None


@router.put("/posts/{post_id}", dependencies=[Depends(work_rate_limit)])
async def edit_post(post_id: UUID, body: PostEditIn, user: User, services: ServicesDep) -> JobOut:
    """Editar el texto (y, si cambia lo que se ve, recomponer SIN IA). Pasa por las mismas reglas
    y el mismo semáforo que lo que escribe la IA."""
    post = await owned_post(services, post_id, user)
    if post["status"] not in EDITABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "esta publicación ya no se puede editar")
    social_set = await services.social_sets.get(post["set_id"], user.id)
    merged = dict(post)
    if body.caption is not None:
        merged["caption"] = body.caption.strip()
    if body.hashtags is not None:
        merged["hashtags"] = [rules.hashtag(t) for t in body.hashtags if rules.hashtag(t)]
    if body.content is not None:
        merged["content"] = {**(post.get("content") or {}), **body.content}
    try:
        model = model_of(merged)
    except ValidationError as exc:
        raise unprocessable([e["msg"] for e in exc.errors()][:10]) from None
    from app.ads.schemas import AdBrief

    brief = AdBrief.model_validate(social_set["brief"])
    errors = rules.CHECKS[post["kind"]](model, brief)  # type: ignore[operator]
    if errors:
        raise unprocessable(errors)
    verdict = rules.policy(model, brief)
    visual = body.content is not None and merged["content"] != (post.get("content") or {})
    values = {
        "caption": model.caption.strip(),
        "hashtags": [rules.hashtag(t) for t in model.hashtags],
        "content": content_of(post["kind"], model),
        "policy_status": verdict.status,
        "policy_notes": verdict.model_dump(mode="json", exclude={"status"}),
    }
    if post["status"] in ("approved", "scheduled"):
        values["status"] = "review"  # lo editado vuelve a pedir aprobación
        values["scheduled_at"] = None
    await services.social_posts.update(post["id"], **values)
    if not visual:
        return JobOut()
    job = await services.jobs.enqueue(
        user_id=user.id,
        social_set_id=UUID(post["set_id"]),
        kind="social_render",
        payload={"post_ids": [post["id"]]},
    )
    return JobOut(job_id=UUID(job["id"]))


@router.post("/posts/{post_id}/render", dependencies=[Depends(work_rate_limit)])
async def rerender_post(post_id: UUID, user: User, services: ServicesDep) -> JobOut:
    """Volver a componer (otra foto, o tras un error) sin IA."""
    post = await owned_post(services, post_id, user)
    if post["status"] not in EDITABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "esta publicación ya no se puede recomponer")
    job = await services.jobs.enqueue(
        user_id=user.id,
        social_set_id=UUID(post["set_id"]),
        kind="social_render",
        payload={"post_ids": [post["id"]]},
    )
    return JobOut(job_id=UUID(job["id"]))


# ───────────────────────────── aprobar y publicar ─────────────────────────────


class ApproveIn(BaseModel):
    instagram: bool = True
    facebook: bool = True
    scheduled_at: datetime | None = None  # nulo = publicar ahora

    @field_validator("scheduled_at")
    @classmethod
    def future(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("la hora debe llevar zona horaria")
        now = datetime.now(UTC)
        if value <= now + timedelta(minutes=1):
            raise ValueError("la hora programada ya pasó o es inmediata: usa «publicar ahora»")
        if value - now > timedelta(days=MAX_SCHEDULE_DAYS):
            raise ValueError(f"se puede programar hasta {MAX_SCHEDULE_DAYS} días adelante")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def somewhere(self) -> "ApproveIn":
        if not (self.instagram or self.facebook):
            raise ValueError("elige Instagram, Facebook o las dos")
        return self


class PostState(BaseModel):
    status: str
    scheduled_at: str | None = None
    job_id: UUID | None = None


@router.post("/posts/{post_id}/approve", dependencies=[Depends(work_rate_limit)])
async def approve_post(
    post_id: UUID, body: ApproveIn, user: User, services: ServicesDep
) -> PostState:
    """El OK del usuario: publicar ahora o a la hora elegida, en las redes elegidas."""
    post = await owned_post(services, post_id, user)
    if post["status"] not in APPROVABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "esta publicación no se puede aprobar ahora")
    media = post.get("media") or {}
    if not (media.get("images") or media.get("video")):
        raise HTTPException(status.HTTP_409_CONFLICT, "la publicación aún no está compuesta")
    if post.get("policy_status") == "red":
        raise unprocessable(["tiene observaciones graves de políticas de Meta: edítala antes"])
    targets = {"instagram": body.instagram, "facebook": body.facebook}
    if body.scheduled_at is not None:
        when = body.scheduled_at.isoformat()
        await services.social_posts.update(
            post["id"], targets=targets, scheduled_at=when, status="scheduled", error=None
        )
        return PostState(status="scheduled", scheduled_at=when)
    await services.social_posts.update(
        post["id"], targets=targets, scheduled_at=None, status="approved", error=None
    )
    job = await services.jobs.enqueue(
        user_id=user.id,
        social_set_id=UUID(post["set_id"]),
        kind="social_publish",
        payload={"post_id": post["id"]},
    )
    return PostState(status="approved", job_id=UUID(job["id"]))


@router.post("/posts/{post_id}/unschedule", dependencies=[Depends(work_rate_limit)])
async def unschedule_post(post_id: UUID, user: User, services: ServicesDep) -> PostState:
    post = await owned_post(services, post_id, user)
    if post["status"] != "scheduled":
        raise HTTPException(status.HTTP_409_CONFLICT, "la publicación no está programada")
    await services.social_posts.update(post["id"], status="review", scheduled_at=None)
    return PostState(status="review")


@router.post("/posts/{post_id}/discard", dependencies=[Depends(work_rate_limit)])
async def discard_post(post_id: UUID, user: User, services: ServicesDep) -> PostState:
    post = await owned_post(services, post_id, user)
    if post["status"] in ("publishing", "published", "partial"):
        raise HTTPException(status.HTTP_409_CONFLICT, "ya se publicó (o se está publicando)")
    await services.social_posts.update(post["id"], status="discarded", scheduled_at=None)
    return PostState(status="discarded")


SCHEMA_KINDS = tuple(SCHEMAS)

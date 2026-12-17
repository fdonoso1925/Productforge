"""Marca del usuario para la marca de agua: logo + nombre, guardados en Storage (sin tablas)."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.cover import read_limited
from app.auth import CurrentUser, get_current_user
from app.brand import (
    MAX_BYTES,
    NAME_MAX,
    InvalidLogo,
    alt_logo_path,
    clean_name,
    clean_style,
    logo_path,
    process_logo,
)
from app.brand import settings_path as brand_settings_path
from app.deps import ServicesDep
from app.security import work_rate_limit

router = APIRouter(prefix="/brand")
User = Annotated[CurrentUser, Depends(get_current_user)]
URL_SECONDS = 3600


class BrandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=NAME_MAX)
    watermark: bool = True
    style: Literal["color", "mono"] = "color"


class BrandOut(BaseModel):
    name: str
    watermark: bool
    style: Literal["color", "mono"]
    logo_url: str | None
    alt_logo_url: str | None


async def _settings(services, user_id) -> dict:
    try:
        return json.loads(await services.storage.download(brand_settings_path(user_id)))
    except Exception:
        return {}


async def _out(services, user_id) -> BrandOut:
    data = await _settings(services, user_id)
    found = await services.storage.existing_signed_urls(
        [logo_path(user_id), alt_logo_path(user_id)], URL_SECONDS
    )
    return BrandOut(
        name=clean_name(str(data.get("name") or "")),
        watermark=bool(data.get("watermark", True)),
        style=clean_style(data.get("style")),
        logo_url=found.get(logo_path(user_id)),
        alt_logo_url=found.get(alt_logo_path(user_id)),
    )


@router.get("")
async def get_brand(user: User, services: ServicesDep) -> BrandOut:
    return await _out(services, user.id)


@router.put("", dependencies=[Depends(work_rate_limit)])
async def save_brand(body: BrandIn, user: User, services: ServicesDep) -> BrandOut:
    data = {"name": clean_name(body.name), "watermark": body.watermark, "style": body.style}
    await services.storage.upload(
        brand_settings_path(user.id), json.dumps(data).encode(), "application/json"
    )
    return await _out(services, user.id)


@router.post("/logo", dependencies=[Depends(work_rate_limit)])
async def upload_logo(request: Request, user: User, services: ServicesDep) -> BrandOut:
    """Sube el logo (el body ES el archivo): se valida, se le quita el fondo blanco y se guarda
    como PNG transparente."""
    raw = await read_limited(request, MAX_BYTES)
    try:
        png = process_logo(raw)
    except InvalidLogo as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await services.storage.upload(logo_path(user.id), png, "image/png")
    return await _out(services, user.id)


@router.delete("/logo", dependencies=[Depends(work_rate_limit)])
async def delete_logo(user: User, services: ServicesDep) -> BrandOut:
    await services.storage.delete([logo_path(user.id)])
    return await _out(services, user.id)


@router.post("/logo/alt", dependencies=[Depends(work_rate_limit)])
async def upload_alt_logo(request: Request, user: User, services: ServicesDep) -> BrandOut:
    """Segunda imagen: la versión del logo para la marca de agua sin colores (mismas defensas)."""
    raw = await read_limited(request, MAX_BYTES)
    try:
        png = process_logo(raw)
    except InvalidLogo as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await services.storage.upload(alt_logo_path(user.id), png, "image/png")
    return await _out(services, user.id)


@router.delete("/logo/alt", dependencies=[Depends(work_rate_limit)])
async def delete_alt_logo(user: User, services: ServicesDep) -> BrandOut:
    await services.storage.delete([alt_logo_path(user.id)])
    return await _out(services, user.id)

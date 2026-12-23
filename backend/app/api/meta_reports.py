"""Campañas de Meta con sus métricas, leídas en vivo de la cuenta del usuario (solo lectura).

A diferencia de `/ads/dashboard` (solo lo que se subió desde la app), aquí aparecen TODAS las
campañas de la cuenta publicitaria, también las creadas a mano en Ads Manager. Nada se modifica:
solo `GET` a la Graph API. Una caché corta por usuario y período evita gastar el límite de
velocidad de Meta al ir y volver entre pantallas.
"""

import logging
import time
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.ads.meta import reports
from app.ads.meta.client import MetaError
from app.ads.meta.jobs import campaign_ids
from app.auth import CurrentUser, get_current_user
from app.content.schemas.common import Market
from app.deps import ServicesDep
from app.integrations.credentials import resolve_meta
from app.security import work_rate_limit

router = APIRouter(prefix="/ads/meta")
logger = logging.getLogger("productforge.meta")
User = Annotated[CurrentUser, Depends(get_current_user)]

CACHE_SECONDS = 300.0
_cache: dict[tuple[str, str], tuple[float, dict]] = {}


def _cached(user_id: str, key: str) -> dict | None:
    hit = _cache.get((user_id, key))
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    return None


def _remember(user_id: str, key: str, value: dict) -> dict:
    _cache[(user_id, key)] = (time.monotonic(), value)
    return value


async def _client(services, user: CurrentUser, market: str):
    meta = await resolve_meta(services, user.id, market)
    if meta is None or not meta.configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Meta no está conectado")
    return meta


def _period(preset: str | None, since: date | None, until: date | None) -> dict:
    try:
        return reports.period_params(preset, since, until, datetime.now(UTC).date())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _meta_failure(exc: MetaError) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, f"Meta respondió: {exc}")


async def _sites(meta, campaign_id: str | None = None):
    """A qué sitio web apunta cada anuncio. Accesorio: si Meta no lo entrega (permisos, límite
    de velocidad), el informe sale igual, sin los sitios."""
    try:
        return reports.destinations(await meta.ad_destinations(campaign_id))
    except Exception:  # noqa: BLE001 — accesorio: nunca tumba el informe
        logger.warning("no se pudieron leer los sitios web de los anuncios")
        return {}, {}


@router.get("/campaigns", dependencies=[Depends(work_rate_limit)])
async def list_campaigns(
    user: User,
    services: ServicesDep,
    preset: str | None = None,
    since: date | None = None,
    until: date | None = None,
    refresh: bool = False,
    market: Market = "pt-BR",
) -> dict[str, Any]:
    """Todas las campañas de la cuenta de ese idioma con sus métricas del período y los totales."""
    period = _period(preset, since, until)
    key = f"list:{market}:{period}"
    if not refresh and (hit := _cached(str(user.id), key)):
        return hit
    meta = await _client(services, user, market)
    try:
        account = await meta.account_info()
        campaigns = await meta.campaigns()
        rows = await meta.report(level="campaign", period=period)
    except MetaError as exc:
        raise _meta_failure(exc) from exc
    by_campaign, _ = await _sites(meta)
    batches = await services.ad_batches.list_for_user(user.id, limit=500)
    from_app = {cid for b in batches for cid in campaign_ids(b.get("meta") or {})}
    report = reports.campaign_report(campaigns, rows, account.currency, from_app, by_campaign)
    return _remember(
        str(user.id),
        key,
        {
            "account": {"id": account.id, "name": account.name, "currency": account.currency},
            "period": period,
            "fetched_at": datetime.now(UTC).isoformat(),
            **report,
        },
    )


@router.get("/campaigns/{campaign_id}", dependencies=[Depends(work_rate_limit)])
async def campaign_detail(
    user: User,
    services: ServicesDep,
    campaign_id: Annotated[str, Path(pattern=r"^\d{1,30}$")],
    preset: str | None = None,
    since: date | None = None,
    until: date | None = None,
    refresh: bool = False,
    market: Market = "pt-BR",
) -> dict[str, Any]:
    """Una campaña: su serie diaria y sus anuncios con métricas. El filtro va dentro de la
    cuenta del usuario, así que una campaña ajena simplemente no devuelve nada."""
    period = _period(preset, since, until)
    key = f"detail:{market}:{campaign_id}:{period}"
    if not refresh and (hit := _cached(str(user.id), key)):
        return hit
    meta = await _client(services, user, market)
    try:
        daily = await meta.report(
            level="campaign", period=period, daily=True, campaign_id=campaign_id
        )
        ads = await meta.report(level="ad", period=period, campaign_id=campaign_id)
    except MetaError as exc:
        raise _meta_failure(exc) from exc
    _, by_ad = await _sites(meta, campaign_id)
    return _remember(
        str(user.id),
        key,
        {
            "id": campaign_id,
            "period": period,
            "daily": reports.daily_series(daily),
            "ads": reports.ad_rows(ads, by_ad),
        },
    )

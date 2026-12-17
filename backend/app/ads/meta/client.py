"""Cliente mínimo de la Meta Marketing API (Graph API), hablado directo con `httpx`.

Reglas que este módulo hace cumplir por construcción:
- **Todo nace en PAUSA.** Campaña, conjunto y anuncio se crean con `status=PAUSED` fijo; no existe
  un parámetro para cambiarlo y nada de la app pide activar. Activar (y por tanto gastar) lo hace
  el usuario en Ads Manager. Vale igual para los anuncios de imagen y los de video.
- El token viaja en la cabecera `Authorization`, nunca en la URL ni en los logs.
- Los errores de Meta se resumen en `MetaError` (código y mensaje de Meta, sin el token).
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("productforge.meta")

GRAPH = "https://graph.facebook.com"
TIMEOUT = httpx.Timeout(60.0, connect=10.0)
MAX_ATTEMPTS = 4
# Códigos de límite de velocidad de la Graph API (app, usuario, cuenta publicitaria).
RATE_LIMIT_CODES = {4, 17, 32, 613, 80000, 80003, 80004}
# Monedas sin decimales: el presupuesto se envía en la unidad, no en centavos.
ZERO_DECIMAL = {"CLP", "ISK", "JPY", "KRW", "PYG", "UGX", "VND", "XAF", "XOF"}

OBJECTIVES = {"traffic": "OUTCOME_TRAFFIC", "sales": "OUTCOME_SALES"}
# Un video recién subido tarda en procesarse: se consulta cada 5 s, hasta unos 4 minutos.
VIDEO_POLL_SECONDS = 5.0
VIDEO_POLLS = 48
# Lecturas simultáneas de anuncios al revisar su estado (una petición por anuncio).
REVIEW_CONCURRENCY = 5
# Lo que se lee para los reportes: totales (las métricas derivadas se calculan en la app).
REPORT_FIELDS = (
    "campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name,spend,impressions,reach,"
    "inline_link_clicks,actions,action_values,date_start,date_stop"
)


class MetaError(Exception):
    def __init__(self, message: str, *, code: int | None = None, subcode: int | None = None):
        super().__init__(message)
        self.code = code
        self.subcode = subcode


class MetaNotConfigured(MetaError):
    pass


@dataclass
class AdAccount:
    id: str
    name: str
    currency: str
    status: int  # 1 = activa


def minor_units(amount: float, currency: str) -> int:
    """Presupuesto en la unidad mínima de la moneda (centavos, salvo las monedas sin decimales)."""
    return round(amount) if currency.upper() in ZERO_DECIMAL else round(amount * 100)


def act_id(raw: str) -> str:
    raw = raw.strip()
    return raw if raw.startswith("act_") else f"act_{raw}"


class MetaClient:
    def __init__(
        self,
        *,
        access_token: str,
        ad_account_id: str,
        page_id: str,
        instagram_user_id: str = "",
        pixel_id: str = "",
        version: str = "v25.0",
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = access_token
        self.account = act_id(ad_account_id) if ad_account_id.strip() else ""
        self.page_id = page_id.strip()
        self.instagram_user_id = instagram_user_id.strip()
        self.pixel_id = pixel_id.strip()
        self._base = f"{GRAPH}/{version}"
        self._http = http
        self._currency: str | None = None
        self.video_poll_seconds = VIDEO_POLL_SECONDS

    def configured(self) -> bool:
        return bool(self._token and self.account and self.page_id)

    # ───────────────────────── HTTP ─────────────────────────

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> dict:
        if not self.configured():
            raise MetaNotConfigured("Meta no está configurado")
        # Los valores que no son texto (listas, objetos) viajan como JSON, como pide la Graph API.
        body = {
            k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            for k, v in (params or {}).items()
            if v is not None
        }
        headers = {"Authorization": f"Bearer {self._token}"}
        owns = self._http is None
        client = self._http or httpx.AsyncClient(timeout=TIMEOUT, trust_env=False)
        try:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    if method == "GET":
                        response = await client.get(
                            f"{self._base}/{path}", params=body, headers=headers
                        )
                    else:
                        response = await client.post(
                            f"{self._base}/{path}", data=body, files=files, headers=headers
                        )
                except httpx.TransportError as exc:
                    if attempt == MAX_ATTEMPTS:
                        raise MetaError(f"sin conexión con Meta ({type(exc).__name__})") from exc
                    await asyncio.sleep(2**attempt)
                    continue
                if response.status_code < 400:
                    return response.json()
                error = _error_of(response)
                retryable = response.status_code >= 500 or error.code in RATE_LIMIT_CODES
                if retryable and attempt < MAX_ATTEMPTS:
                    await asyncio.sleep(2**attempt)
                    continue
                raise error
        finally:
            if owns:
                await client.aclose()
        raise MetaError("Meta no respondió")  # pragma: no cover

    async def object_status(self, object_id: str) -> str | None:
        """`effective_status` de una campaña (o conjunto/anuncio); None si ya no existe en Meta."""
        try:
            result = await self._request("GET", object_id, params={"fields": "id,effective_status"})
        except MetaError as exc:
            if exc.code in (100, 803):  # objeto inexistente o sin acceso
                return None
            raise
        return str(result.get("effective_status") or "") or None

    async def _paginate(self, path: str, params: dict[str, Any]) -> list[dict]:
        out: list[dict] = []
        page = await self._request("GET", path, params=params)
        while True:
            out.extend(page.get("data", []))
            after = (page.get("paging") or {}).get("cursors", {}).get("after")
            if not after or not (page.get("paging") or {}).get("next"):
                return out
            page = await self._request("GET", path, params={**params, "after": after})

    # ───────────────────────── cuenta ─────────────────────────

    async def account_info(self) -> AdAccount:
        data = await self._request(
            "GET", self.account, params={"fields": "name,currency,account_status"}
        )
        self._currency = data.get("currency", "USD")
        return AdAccount(
            id=self.account,
            name=data.get("name", ""),
            currency=self._currency or "USD",
            status=int(data.get("account_status", 0)),
        )

    async def currency(self) -> str:
        if self._currency is None:
            await self.account_info()
        return self._currency or "USD"

    # ───────────────────────── creación (siempre en pausa) ─────────────────────────

    async def upload_image(self, filename: str, data: bytes) -> str:
        """Sube un PNG a la biblioteca de imágenes de la cuenta y devuelve su `hash`."""
        result = await self._request(
            "POST", f"{self.account}/adimages", files={"filename": (filename, data, "image/png")}
        )
        images = result.get("images") or {}
        try:
            return next(iter(images.values()))["hash"]
        except (StopIteration, KeyError, TypeError) as exc:
            raise MetaError("Meta no devolvió el hash de la imagen") from exc

    async def create_campaign(
        self, name: str, objective: str, *, daily_budget: float | None = None
    ) -> str:
        """Campaña en PAUSA. Con `daily_budget` es CBO (Advantage+ campaign budget: el presupuesto
        vive en la campaña y Meta lo reparte hacia los conjuntos que mejor rinden); sin él es ABO
        (cada conjunto lleva su propio presupuesto)."""
        params: dict[str, Any] = {
            "name": name,
            "objective": OBJECTIVES[objective],
            "status": "PAUSED",
            "special_ad_categories": [],
        }
        if daily_budget is not None:
            currency = await self.currency()
            params["daily_budget"] = str(minor_units(daily_budget, currency))
            params["bid_strategy"] = "LOWEST_COST_WITHOUT_CAP"
        else:
            # ABO: el presupuesto va en cada conjunto, sin compartirlo entre ellos.
            params["is_adset_budget_sharing_enabled"] = False
        result = await self._request("POST", f"{self.account}/campaigns", params=params)
        return str(result["id"])

    async def create_adset(
        self,
        *,
        name: str,
        campaign_id: str,
        objective: str,
        daily_budget: float | None,
        countries: list[str],
        age_min: int = 18,
        age_max: int = 65,
        start_time: str | None = None,
    ) -> str:
        """Conjunto en PAUSA. `start_time` (ISO 8601) programa desde cuándo entrega: sigue en
        pausa hasta que el usuario lo active en Ads Manager, y entonces empieza a esa hora."""
        params: dict[str, Any] = {
            "name": name,
            "campaign_id": campaign_id,
            "status": "PAUSED",
            "billing_event": "IMPRESSIONS",
            "targeting": {
                "geo_locations": {"countries": countries},
                "age_min": age_min,
                "age_max": age_max,
                "targeting_automation": {"advantage_audience": 0},
            },
        }
        if start_time:
            params["start_time"] = start_time
        if daily_budget is not None:  # ABO; en CBO el presupuesto y la puja van en la campaña
            currency = await self.currency()
            params["daily_budget"] = str(minor_units(daily_budget, currency))
            params["bid_strategy"] = "LOWEST_COST_WITHOUT_CAP"
        if objective == "sales":
            if not self.pixel_id:
                raise MetaError("el objetivo «ventas» necesita META_PIXEL_ID")
            params["optimization_goal"] = "OFFSITE_CONVERSIONS"
            params["promoted_object"] = {"pixel_id": self.pixel_id, "custom_event_type": "PURCHASE"}
        else:
            params["optimization_goal"] = "LINK_CLICKS"
        result = await self._request("POST", f"{self.account}/adsets", params=params)
        return str(result["id"])

    async def create_creative(
        self,
        *,
        name: str,
        image_hash: str,
        link: str,
        message: str,
        headline: str,
        description: str,
        cta: str,
    ) -> str:
        spec: dict[str, Any] = {
            "page_id": self.page_id,
            "link_data": {
                "image_hash": image_hash,
                "link": link,
                "message": message,
                "name": headline,
                "description": description,
                "call_to_action": {"type": cta, "value": {"link": link}},
            },
        }
        if self.instagram_user_id:
            spec["instagram_user_id"] = self.instagram_user_id
        result = await self._request(
            "POST", f"{self.account}/adcreatives", params={"name": name, "object_story_spec": spec}
        )
        return str(result["id"])

    async def create_placement_creative(
        self,
        *,
        name: str,
        feed_hash: str,
        vertical_hash: str,
        link: str,
        message: str,
        headline: str,
        description: str,
        cta: str,
    ) -> str:
        """Un solo creativo con dos formatos (personalización de recursos por ubicación): la imagen
        vertical 9:16 en stories y reels, y la del feed (4:5 o 1:1) en todas las demás ubicaciones.
        Así un mensaje es UN anuncio que se ve bien en todas partes."""
        feed, vertical = "pf_feed", "pf_vertical"
        spec: dict[str, Any] = {
            "images": [
                {"hash": feed_hash, "adlabels": [{"name": feed}]},
                {"hash": vertical_hash, "adlabels": [{"name": vertical}]},
            ],
            "bodies": [{"text": message}],
            "titles": [{"text": headline}],
            "descriptions": [{"text": description}],
            "link_urls": [{"website_url": link}],
            "call_to_action_types": [cta],
            "ad_formats": ["SINGLE_IMAGE"],
            "optimization_type": "PLACEMENT",
            "asset_customization_rules": [
                {
                    "customization_spec": {
                        "publisher_platforms": ["facebook", "instagram", "messenger"],
                        "facebook_positions": ["story", "facebook_reels"],
                        "instagram_positions": ["story", "reels"],
                        "messenger_positions": ["story"],
                    },
                    "image_label": {"name": vertical},
                    "priority": 1,
                },
                {
                    "customization_spec": {
                        "publisher_platforms": [
                            "facebook",
                            "instagram",
                            "audience_network",
                            "messenger",
                        ],
                    },
                    "image_label": {"name": feed},
                    "priority": 2,
                },
            ],
        }
        story: dict[str, Any] = {"page_id": self.page_id}
        if self.instagram_user_id:
            story["instagram_user_id"] = self.instagram_user_id
        result = await self._request(
            "POST",
            f"{self.account}/adcreatives",
            params={"name": name, "object_story_spec": story, "asset_feed_spec": spec},
        )
        return str(result["id"])

    async def upload_video(self, filename: str, data: bytes) -> str:
        """Sube un MP4 a la biblioteca de videos de la cuenta y devuelve su id."""
        result = await self._request(
            "POST",
            f"{self.account}/advideos",
            params={"name": filename},
            files={"source": (filename, data, "video/mp4")},
        )
        if not result.get("id"):
            raise MetaError("Meta no devolvió el id del video")
        return str(result["id"])

    async def wait_video_ready(self, video_id: str) -> None:
        """Meta procesa el video antes de poder usarlo en un anuncio: se consulta hasta que esté
        listo (o falle), con un tope de unos minutos."""
        for _ in range(VIDEO_POLLS):
            data = await self._request("GET", video_id, params={"fields": "status"})
            state = ((data.get("status") or {}).get("video_status") or "").lower()
            if state == "ready":
                return
            if state == "error":
                raise MetaError("Meta no pudo procesar el video")
            await asyncio.sleep(self.video_poll_seconds)
        raise MetaError("Meta tardó demasiado en procesar el video")

    async def create_video_creative(
        self,
        *,
        name: str,
        video_id: str,
        thumbnail_hash: str,
        link: str,
        message: str,
        headline: str,
        description: str,
        cta: str,
    ) -> str:
        """Creativo de video: el video, su miniatura (el gancho ya completo) y el texto."""
        spec: dict[str, Any] = {
            "page_id": self.page_id,
            "video_data": {
                "video_id": video_id,
                "image_hash": thumbnail_hash,
                "message": message,
                "title": headline,
                "link_description": description,
                "call_to_action": {"type": cta, "value": {"link": link}},
            },
        }
        if self.instagram_user_id:
            spec["instagram_user_id"] = self.instagram_user_id
        result = await self._request(
            "POST", f"{self.account}/adcreatives", params={"name": name, "object_story_spec": spec}
        )
        return str(result["id"])

    async def create_ad(self, *, name: str, adset_id: str, creative_id: str) -> str:
        result = await self._request(
            "POST",
            f"{self.account}/ads",
            params={
                "name": name,
                "adset_id": adset_id,
                "creative": {"creative_id": creative_id},
                "status": "PAUSED",
            },
        )
        return str(result["id"])

    # ───────────────────────── lectura ─────────────────────────

    async def ad_statuses(self, ad_ids: list[str]) -> dict[str, str]:
        """`effective_status` de cada anuncio (para avisar si Meta los rechazó o ya se activó)."""
        return {k: v["status"] for k, v in (await self.ad_reviews(ad_ids)).items()}

    async def ad_reviews(self, ad_ids: list[str]) -> dict[str, dict]:
        """Estado y revisión de políticas de cada anuncio: `{"status", "reasons"}`, con las
        razones que da Meta cuando rechaza o limita un anuncio (`ad_review_feedback`).

        Una lectura por anuncio (`GET /{ad_id}`), como mucho `REVIEW_CONCURRENCY` a la vez: desde
        la v26 la Graph API ya no acepta `GET /?ids=...`. Cada lectura pasa por `_request`, con sus
        reintentos y backoff ante límites de velocidad. Un anuncio que ya no existe (o sin acceso)
        se omite, como hacía la lectura múltiple."""
        semaphore = asyncio.Semaphore(REVIEW_CONCURRENCY)

        async def read(ad_id: str) -> tuple[str, dict | None]:
            async with semaphore:
                try:
                    value = await self._request(
                        "GET", ad_id, params={"fields": "effective_status,ad_review_feedback"}
                    )
                except MetaError as exc:
                    if exc.code in (100, 803):  # anuncio inexistente o sin acceso
                        logger.warning("anuncio %s no encontrado en Meta", ad_id)
                        return ad_id, None
                    raise
            return ad_id, value or {}

        out: dict[str, dict] = {}
        for ad_id, value in await asyncio.gather(*(read(a) for a in dict.fromkeys(ad_ids))):
            if value is None:
                continue
            out[ad_id] = {
                "status": value.get("effective_status", ""),
                "reasons": review_reasons(value.get("ad_review_feedback")),
            }
        return out

    # ───────────────────────── edición (nunca activa) ─────────────────────────

    async def set_daily_budget(self, object_id: str, amount: float) -> None:
        """Nuevo presupuesto diario de una campaña (CBO) o de un conjunto (ABO)."""
        currency = await self.currency()
        await self._request(
            "POST", object_id, params={"daily_budget": str(minor_units(amount, currency))}
        )

    async def set_start_time(self, adset_id: str, start_time: str) -> None:
        """Nueva hora de inicio de un conjunto (no lo activa: solo cambia desde cuándo entrega)."""
        await self._request("POST", adset_id, params={"start_time": start_time})

    async def pause(self, object_id: str) -> None:
        """Pone en pausa una campaña. No hay contraparte para activar: eso se hace en Ads
        Manager, donde el usuario decide gastar."""
        await self._request("POST", object_id, params={"status": "PAUSED"})

    async def insights(self, ad_ids: list[str], since: str, until: str) -> list[dict]:
        """Filas diarias por anuncio entre dos fechas ISO (inclusive)."""
        if not ad_ids:
            return []
        return await self._paginate(
            f"{self.account}/insights",
            {
                "level": "ad",
                "fields": "ad_id,spend,impressions,inline_link_clicks,actions,action_values",
                "time_increment": "1",
                "time_range": {"since": since, "until": until},
                "filtering": [{"field": "ad.id", "operator": "IN", "value": ad_ids}],
                "limit": "500",
            },
        )

    # ───────────────────────── reportes (solo lectura) ─────────────────────────

    async def campaigns(self) -> list[dict]:
        """Todas las campañas de la cuenta (también las creadas a mano en Ads Manager)."""
        return await self._paginate(
            f"{self.account}/campaigns",
            {
                "fields": "id,name,status,effective_status,objective,daily_budget,"
                "lifetime_budget,created_time,start_time,stop_time",
                "limit": "200",
            },
        )

    async def ad_destinations(self, campaign_id: str | None = None) -> list[dict]:
        """Cada anuncio de la cuenta (o de una campaña) con su campaña y su creativo, para saber a
        qué sitio web apunta. Solo lectura."""
        params: dict[str, Any] = {
            "fields": "id,campaign_id,creative{object_story_spec,asset_feed_spec,link_url,"
            "object_url}",
            "limit": "200",
        }
        if campaign_id:
            params["filtering"] = [
                {"field": "campaign.id", "operator": "EQUAL", "value": campaign_id}
            ]
        return await self._paginate(f"{self.account}/ads", params)

    async def report(
        self,
        *,
        level: str,
        period: dict[str, Any],
        daily: bool = False,
        campaign_id: str | None = None,
    ) -> list[dict]:
        """Métricas de la cuenta por campaña, conjunto o anuncio. `period` es
        `{"date_preset": …}` o `{"time_range": {"since", "until"}}`; `daily` las parte por día;
        `campaign_id` se filtra DENTRO de la cuenta (no se puede leer una campaña ajena)."""
        params: dict[str, Any] = {
            "level": level,
            "fields": REPORT_FIELDS,
            "limit": "500",
            **period,
        }
        if daily:
            params["time_increment"] = "1"
        if campaign_id:
            params["filtering"] = [
                {"field": "campaign.id", "operator": "EQUAL", "value": campaign_id}
            ]
        return await self._paginate(f"{self.account}/insights", params)


MAX_REASONS = 5


def review_reasons(feedback: Any) -> list[dict[str, str]]:
    """Las razones de `ad_review_feedback` (`{"global": {política: detalle},
    "placement_specific": {ubicación: {política: detalle}}}`) como lista plana y sin repetir."""
    if not isinstance(feedback, dict):
        return []
    found: list[dict[str, str]] = []
    groups = [feedback.get("global")]
    specific = feedback.get("placement_specific")
    if isinstance(specific, dict):
        groups += list(specific.values())
    for group in groups:
        if not isinstance(group, dict):
            continue
        for policy, detail in group.items():
            item = {"policy": str(policy)[:120], "detail": str(detail or "")[:500]}
            if item not in found:
                found.append(item)
    return found[:MAX_REASONS]


def _error_of(response: httpx.Response) -> MetaError:
    try:
        err = response.json().get("error") or {}
    except ValueError:
        err = {}
    # `error_user_msg` es el texto pensado para el usuario; si falta, el mensaje técnico de Meta.
    message = err.get("error_user_msg") or err.get("message") or f"HTTP {response.status_code}"
    return MetaError(str(message)[:400], code=err.get("code"), subcode=err.get("error_subcode"))

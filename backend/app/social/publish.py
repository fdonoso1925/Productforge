"""Publicación orgánica en Instagram y en la página de Facebook (Graph API).

- Instagram: contenedor (`/{ig}/media`) → espera a que Meta lo procese (`status_code`) →
  `/{ig}/media_publish`. Imagen: `image_url` (JPEG público). Carrusel: un contenedor por lámina
  (`is_carousel_item`) y uno padre `CAROUSEL`. Reel: `media_type=REELS` + `video_url`.
- Facebook: foto con `/{page}/photos`; carrusel = fotos sin publicar + `/{page}/feed` con
  `attached_media`; reel con `/{page}/video_reels` (start → subida por `file_url` → finish).

Meta descarga los archivos desde URLs públicas: se le pasan URLs firmadas de Storage (1 hora). Todo
va con el token de la PÁGINA (se obtiene del token guardado en Ajustes). A diferencia de los
anuncios, esto SÍ publica: solo lo llama el job `social_publish`, que nace de una aprobación del
usuario."""

import asyncio
import logging
from dataclasses import dataclass

import httpx

from app.ads.meta.client import MetaClient, MetaError

logger = logging.getLogger("productforge.social")

POLL_SECONDS = 5.0
IMAGE_WAIT = 120.0  # una imagen suele estar lista en segundos
VIDEO_WAIT = 600.0  # un reel puede tardar varios minutos en procesarse
RUPLOAD = "https://rupload.facebook.com/video-upload"


class PublishError(RuntimeError):
    pass


@dataclass
class Published:
    id: str
    permalink: str | None = None


@dataclass
class Media:
    """Lo que se publica: URLs públicas (firmadas) y el texto final de cada red."""

    kind: str  # image | carousel | reel
    images: list[str]
    video: str | None
    cover: str | None
    caption_instagram: str
    caption_facebook: str


class SocialPublisher:
    def __init__(self, meta: MetaClient, *, http: httpx.AsyncClient | None = None) -> None:
        self.meta = meta
        self._http = http
        self.poll_seconds = POLL_SECONDS
        self._page: MetaClient | None = None
        self._page_token = ""

    # ───────────────────────── token de la página ─────────────────────────

    async def page(self) -> MetaClient:
        """Cliente con el token de la página (publicar exige un token de página)."""
        if self._page is None:
            info = await self.meta._request(
                "GET", self.meta.page_id, params={"fields": "access_token"}
            )
            token = str(info.get("access_token") or "")
            if not token:
                raise PublishError(
                    "Meta no entregó el token de la página: revisa que el token de Ajustes tenga "
                    "pages_manage_posts y acceso a la página."
                )
            self._page_token = token
            self._page = MetaClient(
                access_token=token,
                ad_account_id=self.meta.account or "0",
                page_id=self.meta.page_id,
                instagram_user_id=self.meta.instagram_user_id,
                version=self.meta._base.rsplit("/", 1)[-1],
                http=self._http or self.meta._http,
            )
        return self._page

    async def check(self) -> dict:
        """Prueba de solo lectura: página, Instagram vinculado y cupo de publicación."""
        page = await self.page()
        info = await page._request(
            "GET", self.meta.page_id, params={"fields": "name,instagram_business_account"}
        )
        out: dict = {"page": info.get("name"), "instagram": None, "quota": None}
        ig = self.meta.instagram_user_id or (info.get("instagram_business_account") or {}).get("id")
        if ig:
            user = await page._request("GET", ig, params={"fields": "username"})
            out["instagram"] = user.get("username")
            limit = await page._request(
                "GET", f"{ig}/content_publishing_limit", params={"fields": "quota_usage,config"}
            )
            data = (limit.get("data") or [{}])[0]
            out["quota"] = {
                "used": data.get("quota_usage", 0),
                "total": (data.get("config") or {}).get("quota_total"),
            }
        return out

    # ───────────────────────── Instagram ─────────────────────────

    def _ig(self) -> str:
        if not self.meta.instagram_user_id:
            raise PublishError("Falta el ID de la cuenta de Instagram en Ajustes → Meta.")
        return self.meta.instagram_user_id

    async def _wait(self, page: MetaClient, container: str, limit: float) -> None:
        waited = 0.0
        while True:
            info = await page._request("GET", container, params={"fields": "status_code,status"})
            code = info.get("status_code")
            if code in ("FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                raise PublishError(f"Instagram no pudo procesar el archivo: {info.get('status')}")
            if waited >= limit:
                raise PublishError("Instagram tardó demasiado en procesar el archivo.")
            await asyncio.sleep(self.poll_seconds)
            waited += self.poll_seconds

    async def instagram(self, media: Media) -> Published:
        page, ig = await self.page(), self._ig()
        caption = media.caption_instagram
        if media.kind == "image":
            made = await page._request(
                "POST", f"{ig}/media", params={"image_url": media.images[0], "caption": caption}
            )
            container, wait = made["id"], IMAGE_WAIT
        elif media.kind == "carousel":
            children = []
            for url in media.images[:20]:
                child = await page._request(
                    "POST", f"{ig}/media", params={"image_url": url, "is_carousel_item": "true"}
                )
                children.append(child["id"])
            for child in children:
                await self._wait(page, child, IMAGE_WAIT)
            made = await page._request(
                "POST",
                f"{ig}/media",
                params={
                    "media_type": "CAROUSEL",
                    "children": ",".join(children),
                    "caption": caption,
                },
            )
            container, wait = made["id"], IMAGE_WAIT
        else:
            params = {
                "media_type": "REELS",
                "video_url": media.video,
                "caption": caption,
                "share_to_feed": "true",
            }
            if media.cover:
                params["cover_url"] = media.cover
            made = await page._request("POST", f"{ig}/media", params=params)
            container, wait = made["id"], VIDEO_WAIT
        await self._wait(page, container, wait)
        result = await page._request(
            "POST", f"{ig}/media_publish", params={"creation_id": container}
        )
        media_id = str(result["id"])
        return Published(id=media_id, permalink=await self._link(page, media_id, "permalink"))

    # ───────────────────────── Facebook ─────────────────────────

    async def facebook(self, media: Media) -> Published:
        page = await self.page()
        page_id = self.meta.page_id
        caption = media.caption_facebook
        if media.kind == "image":
            made = await page._request(
                "POST", f"{page_id}/photos", params={"url": media.images[0], "message": caption}
            )
            post_id = str(made.get("post_id") or made["id"])
        elif media.kind == "carousel":
            photos = []
            for url in media.images:
                photo = await page._request(
                    "POST", f"{page_id}/photos", params={"url": url, "published": "false"}
                )
                photos.append({"media_fbid": photo["id"]})
            made = await page._request(
                "POST", f"{page_id}/feed", params={"message": caption, "attached_media": photos}
            )
            post_id = str(made["id"])
        else:
            return await self._facebook_reel(page, media)
        return Published(id=post_id, permalink=await self._link(page, post_id, "permalink_url"))

    async def _facebook_reel(self, page: MetaClient, media: Media) -> Published:
        page_id = self.meta.page_id
        start = await page._request(
            "POST", f"{page_id}/video_reels", params={"upload_phase": "start"}
        )
        video_id = str(start["video_id"])
        url = start.get("upload_url") or f"{RUPLOAD}/{video_id}"
        shared = self._http or self.meta._http
        owns = shared is None
        client = shared or httpx.AsyncClient(timeout=120, trust_env=False)
        try:
            response = await client.post(
                url,
                headers={
                    "Authorization": f"OAuth {self._page_token}",
                    "file_url": media.video or "",
                },
            )
        finally:
            if owns:
                await client.aclose()
        if response.status_code >= 400 or not (response.json() or {}).get("success", True):
            raise PublishError(f"Facebook no aceptó el video (HTTP {response.status_code}).")
        await page._request(
            "POST",
            f"{page_id}/video_reels",
            params={
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": "PUBLISHED",
                "description": media.caption_facebook,
            },
        )
        link = await self._link(page, video_id, "permalink_url")
        if link and link.startswith("/"):
            link = f"https://www.facebook.com{link}"
        return Published(id=video_id, permalink=link)

    @staticmethod
    async def _link(page: MetaClient, object_id: str, field: str) -> str | None:
        """El enlace de lo publicado (accesorio: si Meta no lo da, queda sin enlace)."""
        try:
            info = await page._request("GET", object_id, params={"fields": field})
        except MetaError:
            return None
        return info.get(field)


def captions(post: dict, link_url: str | None) -> tuple[str, str]:
    """El texto final de cada red: el de la IA (o el editado) + hashtags. En Facebook las de venta
    llevan el enlace de compra (allí es clicable); en Instagram no (dice «link en la bio»)."""
    text = (post.get("caption") or "").strip()
    tags = " ".join(f"#{t}" for t in post.get("hashtags") or [] if t)
    instagram = f"{text}\n\n{tags}".strip()
    facebook = text
    if link_url and post.get("purpose") == "sale":
        facebook = f"{facebook}\n\n{link_url}"
    facebook = f"{facebook}\n\n{tags}".strip()
    return instagram, facebook

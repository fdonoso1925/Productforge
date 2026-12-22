"""Composición de las publicaciones (sin IA): imagen 4:5 con las plantillas de los anuncios,
carrusel de láminas 4:5 con la misma estética y reel 9:16 con el motor de motion graphics. Todo
con la paleta y las tipografías de la plantilla del producto, la foto curada del nicho
y la portada REAL.

Instagram solo acepta JPEG en las imágenes: se guarda todo en JPEG (sRGB, sin metadatos)."""

import asyncio
import io
import logging
from typing import Any
from uuid import UUID

from PIL import Image

from app.ads import rules as ad_rules
from app.ads.images.base import ImageRequest
from app.ads.jobs import BatchCover, batch_cover, compose_png
from app.ads.schemas import AdBrief, ImageCopy
from app.brand import load_brand, watermark_bytes
from app.social.rules import as_draft
from app.social.schemas import CarouselPost, ImagePost, ReelPost
from app.templates_engine.model import Template
from app.video.render import render_video

logger = logging.getLogger("productforge.social")

JPEG = "image/jpeg"
MP4 = "video/mp4"
FEED_RATIO = "4x5"
REEL_RATIO = "9x16"
# Láminas del carrusel: la portada con foto; el desarrollo y el cierre con texto grande.
COVER_TEMPLATE = "photo_headline"
SLIDE_TEMPLATE = "headline_bold"


def to_jpeg(png: bytes, quality: int = 92) -> bytes:
    with Image.open(io.BytesIO(png)) as image:
        rgb = image.convert("RGB")
        out = io.BytesIO()
        rgb.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        return out.getvalue()


def post_dir(user_id: str, set_id: str, post_id: str) -> str:
    return f"{user_id}/social/{set_id}/{post_id}"


def photo_request(post: Any, brief: AdBrief, aspect: str) -> ImageRequest:
    return ImageRequest(
        prompt=post.scene,
        keywords=tuple(post.stock_keywords),
        aspect=aspect,  # type: ignore[arg-type]
        sensitive=ad_rules.is_sensitive(brief.niche),
        curate=True,
        context=(
            f"background photo of an organic Instagram post for «{brief.product_name}» "
            f"(niche: {brief.niche})"
        ),
    )


async def photo(images, user_id: UUID, post: Any, brief: AdBrief, aspect: str) -> bytes | None:
    """La foto de fondo (accesoria: sin proveedor, cuota o resultados, sale con el color de
    marca)."""
    if images is None or not (post.scene.strip() or post.stock_keywords):
        return None
    try:
        routed = await images.get(user_id=user_id, request=photo_request(post, brief, aspect))
    except Exception:
        logger.warning("publicación: no se pudo buscar la foto de fondo")
        return None
    return routed.jpeg if routed else None


def _creative(template_id: str, copy: ImageCopy, *, sale: bool) -> dict:
    """Lo que `compose_png` de los anuncios espera de un creativo."""
    draft = as_draft(
        ImagePost(
            topic="-",
            purpose="sale" if sale else "value",
            caption="-",
            hashtags=[],
            template_id=template_id,
            image=copy,
            scene="-",
            stock_keywords=[],
        )  # fmt: skip
    )
    return {
        "template_id": template_id,
        "copy": draft.model_dump(mode="json"),
        "ratio": FEED_RATIO,
        "angle": "",  # mockup: el libro
    }


def compose_feed(
    renderer,
    template_id: str,
    copy: ImageCopy,
    *,
    template: Template,
    brief: AdBrief,
    cover: BatchCover | None,
    bg: bytes | None,
    sale: bool,
) -> bytes:
    definition = renderer.templates[template_id]
    if definition.uses_image and bg is None:
        template_id = SLIDE_TEMPLATE  # la plantilla de foto sin foto: la de texto
    png = compose_png(
        renderer,
        _creative(template_id, copy, sale=sale),
        template=template,
        brief=brief,
        market=brief.market,
        # El producto se muestra solo en las de venta: las de valor son contenido, no anuncio.
        mockup=cover.png if (cover and sale) else None,
        bg_jpeg=bg,
        spine=cover.spine if cover else None,
        pages=cover.pages if (cover and sale) else None,
    )
    return to_jpeg(png)


def slide_copies(post: CarouselPost) -> list[tuple[str, ImageCopy]]:
    """Cada lámina como texto de una plantilla: la portada con el gancho y las demás numeradas."""
    total = len(post.slides)
    out: list[tuple[str, ImageCopy]] = []
    for i, slide in enumerate(post.slides):
        kicker = "" if i == 0 else f"{i + 1}/{total}"
        out.append(
            (
                COVER_TEMPLATE if i == 0 else SLIDE_TEMPLATE,
                ImageCopy(headline=slide.title, subheadline=slide.body, kicker=kicker),
            )
        )
    return out


async def compose_post(
    deps, social_set: dict, kind: str, post: Any, post_id: str, *, template: Template,
    brief: AdBrief, cover: BatchCover | None,
) -> dict:  # fmt: skip
    """Compone la publicación, la sube a Storage y devuelve `media` (rutas)."""
    user_id = UUID(social_set["user_id"])
    folder = post_dir(social_set["user_id"], social_set["id"], post_id)
    sale = post.purpose == "sale"
    brand = await load_brand(deps.storage, user_id)
    spec = deps.renderer.ratios[FEED_RATIO]
    safe = (spec.safe_sides, spec.safe_top, spec.safe_sides, spec.safe_bottom)

    def mark(jpeg: bytes) -> bytes:
        """La marca guardada en Ajustes, chica y en la esquina más tranquila."""
        return watermark_bytes(jpeg, brand, "JPEG", safe=safe)

    if kind == "image":
        bg = await photo(deps.images, user_id, post, brief, "4:5")
        jpeg = await asyncio.to_thread(
            compose_feed, deps.renderer, post.template_id, post.image, template=template,
            brief=brief, cover=cover, bg=bg, sale=sale,
        )  # fmt: skip
        path = f"{folder}/image.jpg"
        await deps.storage.upload(path, await asyncio.to_thread(mark, jpeg), JPEG)
        return {"images": [path]}
    if kind == "carousel":
        bg = await photo(deps.images, user_id, post, brief, "4:5")
        paths: list[str] = []
        slides = slide_copies(post)
        for i, (template_id, copy) in enumerate(slides):
            last = i == len(slides) - 1
            jpeg = await asyncio.to_thread(
                compose_feed, deps.renderer, template_id, copy, template=template, brief=brief,
                cover=cover, bg=bg, sale=sale and last,
            )  # fmt: skip
            path = f"{folder}/slide-{i + 1}.jpg"
            await deps.storage.upload(path, await asyncio.to_thread(mark, jpeg), JPEG)
            paths.append(path)
        return {"images": paths}
    assert isinstance(post, ReelPost)
    bg = await photo(deps.images, user_id, post, brief, "9:16")
    picture = Image.open(io.BytesIO(bg)).convert("RGB") if bg else None
    async with deps.video_lock:
        result = await asyncio.to_thread(
            render_video,
            post.script,
            product_name=brief.product_name,
            template=template,
            templates_dir=deps.templates_dir,
            ratio=REEL_RATIO,
            cover_png=cover.png if cover else None,
            seed=post_id,
            spine=cover.spine if cover else None,
            pages=cover.pages if cover else None,
            sheets=cover.sheets if cover else None,
            photo=picture,
            brand=brand,
        )
    video, thumb = f"{folder}/reel.mp4", f"{folder}/cover.jpg"
    await deps.storage.upload(video, result.mp4, MP4)
    await deps.storage.upload(thumb, to_jpeg(result.thumbnail), JPEG)
    return {"video": video, "thumb": thumb, "duration": result.duration}


async def product_cover(deps, social_set: dict, template: Template) -> BatchCover | None:
    """La portada real del producto (la misma que usan los anuncios); si falla, ninguna."""
    try:
        return await batch_cover(
            deps.ads,
            {"product_id": social_set["product_id"], "user_id": social_set["user_id"],
             "template_id": social_set["template_id"], "brief": {}},
            template,
        )  # fmt: skip
    except Exception:
        logger.warning("publicaciones: no se pudo armar la portada del producto")
        return None

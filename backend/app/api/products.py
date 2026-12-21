import asyncio
import json
import logging
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from PIL import Image
from pydantic import BaseModel, Field

from app.auth import CurrentUser, get_current_user
from app.brand import load_brand
from app.content import rules
from app.content.schemas import Format, Market, PackageOutline, PackageRequest
from app.db.supabase import NotFound
from app.deps import ServicesDep
from app.generators import bump_preview
from app.generators.checkout_banner import SIZES as BANNER_SIZES
from app.generators.checkout_banner import bonus_text, render_checkout_banner
from app.generators.cover import (
    CoverSpec,
    image_exists,
    stored_spec,
)
from app.generators.hotmart_image import BUMP_SIZE, render_hotmart_image, render_scene
from app.generators.hotmart_image import SIZE as HOTMART_SIZE
from app.generators.hotmart_text import bump_description
from app.generators.mockups import MOCKUP_KINDS, render_mockup
from app.pipeline.generate import package_request
from app.pipeline.package import review_path
from app.pipeline.product_cover import book_spine, product_cover_png
from app.pipeline.remodel import apply_formats, plan_remodel
from app.pipeline.scene_photos import scene_photo
from app.security import ai_rate_limit, work_rate_limit
from app.templates_engine.model import list_templates, load_template
from app.video.style import fonts_from, palette_from

logger = logging.getLogger("productforge.products")
router = APIRouter(prefix="/products")
User = Annotated[CurrentUser, Depends(get_current_user)]

SIGNED_URL_SECONDS = 600


class JobResponse(BaseModel):
    job_id: UUID


class DownloadResponse(BaseModel):
    url: str


class RemodelRequest(BaseModel):
    """Solo lo que viene en el body cambia: `tone: null` borra el tono, omitirlo lo conserva."""

    template_id: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9-]+$")
    tone: str | None = Field(default=None, max_length=200)
    audience_override: str | None = Field(default=None, max_length=300)
    formats: dict[UUID, Format] = Field(default_factory=dict, max_length=20)
    # Otra portada (estilo de arte o imagen propia): solo cambia la maquetación, no usa IA.
    cover: CoverSpec | None = None


class RemodelResponse(BaseModel):
    product_id: UUID
    job_id: UUID
    plan: dict[str, int]  # piezas que usan IA ("generate") y piezas que no ("rerender")


class DuplicateRequest(BaseModel):
    market: Market


async def owned_product(services, product_id: UUID, user: CurrentUser) -> dict:
    try:
        return await services.products.get(product_id, user.id)
    except NotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "producto no encontrado") from None


@router.put("/{product_id}/outline")
async def save_outline(
    product_id: UUID, outline: PackageOutline, user: User, services: ServicesDep
) -> PackageOutline:
    """Guarda el outline editado por el usuario, aplicando las mismas reglas que a la IA."""
    product = await owned_product(services, product_id, user)
    errors = rules.check_package_rules(outline, package_request(product))
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"errors": errors})
    await services.products.update(
        product_id, outline=outline.model_dump(mode="json"), title=outline.product_name
    )
    return outline


@router.post(
    "/{product_id}/generate",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
async def generate(product_id: UUID, user: User, services: ServicesDep) -> JobResponse:
    product = await owned_product(services, product_id, user)
    if not product.get("outline"):
        raise HTTPException(status.HTTP_409_CONFLICT, "el producto no tiene outline")
    if await services.jobs.active_for_product(product_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "hay un trabajo en curso (generación o subida a Google Drive)"
        )
    job = await services.jobs.enqueue(
        product_id=product_id, user_id=user.id, kind="generate", payload={}
    )
    await services.products.update(product_id, status="generating")
    return JobResponse(job_id=job["id"])


def require_settled(product: dict) -> None:
    """Remodelar, regenerar y duplicar parten de un paquete ya generado."""
    if product["status"] not in ("ready", "error") or not product.get("outline"):
        raise HTTPException(status.HTTP_409_CONFLICT, "primero hay que generar el paquete")


async def require_idle(services, product_id: UUID) -> None:
    if await services.jobs.active_for_product(product_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "hay un trabajo en curso (generación o subida a Google Drive)"
        )


async def validate_cover(services, user: CurrentUser, cover: CoverSpec) -> None:
    if cover.image_id is not None and not await image_exists(
        services.storage, user.id, cover.image_id
    ):
        raise unprocessable("la imagen de portada no existe")


def unprocessable(*errors: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"errors": list(errors)})


@router.post(
    "/{product_id}/items/{item_id}/regenerate",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
async def regenerate_item(
    product_id: UUID, item_id: UUID, user: User, services: ServicesDep
) -> JobResponse:
    """Regenera una sola pieza con IA, sin rehacer el resto del paquete."""
    product = await owned_product(services, product_id, user)
    require_settled(product)
    await require_idle(services, product_id)
    items = await services.items.list_for_product(product_id)
    if not any(i["id"] == str(item_id) for i in items):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pieza no encontrada")
    job = await services.jobs.enqueue(
        product_id=product_id,
        user_id=user.id,
        kind="regenerate_item",
        payload={"item_id": str(item_id)},
    )
    return JobResponse(job_id=job["id"])


@router.post(
    "/{product_id}/remodel",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
async def remodel(
    product_id: UUID, body: RemodelRequest, user: User, services: ServicesDep
) -> RemodelResponse:
    """Crea una versión nueva (hija del producto) con otra plantilla, formato, tono o público.

    Solo usa IA para lo que cambia de verdad; el resto reutiliza el contenido guardado.
    """
    parent = await owned_product(services, product_id, user)
    require_settled(parent)
    await require_idle(services, product_id)
    rows = await services.items.list_for_product(product_id)
    current_format = {r["id"]: r["format"] for r in rows}

    requested = {str(k): v for k, v in body.formats.items()}
    if unknown := sorted(set(requested) - set(current_format)):
        raise unprocessable(f"pieza desconocida: {unknown}")
    new_formats = {k: v for k, v in requested.items() if v.value != current_format[k]}

    fields = body.model_fields_set
    template_id = body.template_id if body.template_id else parent["template_id"]
    if template_id not in {t.id for t in list_templates(services.settings.templates_dir)}:
        raise unprocessable("plantilla desconocida")
    tone = (body.tone if "tone" in fields else parent.get("tone")) or None
    audience = (
        body.audience_override if "audience_override" in fields else parent.get("audience_override")
    ) or None
    content_changed = tone != (parent.get("tone") or None) or audience != (
        parent.get("audience_override") or None
    )
    current_cover = stored_spec(parent)
    cover = body.cover or current_cover
    cover_changed = cover != current_cover
    if cover_changed:
        await validate_cover(services, user, cover)
    if not (
        new_formats or content_changed or template_id != parent["template_id"] or cover_changed
    ):
        raise unprocessable("no hay cambios que aplicar")

    outline = apply_formats(PackageOutline.model_validate(parent["outline"]), rows, new_formats)
    request = PackageRequest.model_validate(
        # Al remodelar, el usuario puede cambiar formatos a propósito: los extra no lo atan.
        {
            **package_request(parent).model_dump(),
            "main_format": outline.main.format,
            "extra_formats": [],
        }
    )
    if errors := rules.check_package_rules(outline, request):
        raise unprocessable(*errors)

    parent_modes = plan_remodel(rows, new_formats, content_changed)
    uses_ai = "generate" in parent_modes.values()
    child = await services.products.create_child(
        parent,
        template_id=template_id,
        tone=tone,
        audience_override=audience,
        cover=cover.model_dump(mode="json"),
        main_format=outline.main.format.value,
        outline=outline.model_dump(mode="json"),
        prompt_version=services.prompts.version if uses_ai else parent["prompt_version"],
    )
    groups = {"main": [outline.main], "order_bump": outline.order_bumps, "bonus": outline.bonuses}
    new_rows = []
    for row in rows:
        item = groups[row["role"]][row["order"]]
        reuse = parent_modes[row["id"]] == "rerender"
        new_rows.append(
            {
                "product_id": child["id"],
                "user_id": str(user.id),
                "role": row["role"],
                "order": row["order"],
                "format": item.format.value,
                "title": row["title"],
                "outline": item.model_dump(mode="json"),
                "content": row.get("content") if reuse else None,
                "content_hash": row.get("content_hash") if reuse else None,
            }
        )
    created = await services.items.insert_many(new_rows)
    new_id = {(r["role"], r["order"]): r["id"] for r in created}
    modes = {new_id[(r["role"], r["order"])]: parent_modes[r["id"]] for r in rows}
    job = await services.jobs.enqueue(
        product_id=UUID(child["id"]),
        user_id=user.id,
        kind="remodel",
        payload={"modes": modes, "commercial": "copy"},
    )
    values = list(modes.values())
    plan = {"generate": values.count("generate"), "rerender": values.count("rerender")}
    return RemodelResponse(product_id=child["id"], job_id=job["id"], plan=plan)


@router.post(
    "/{product_id}/duplicate",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
async def duplicate_to_market(
    product_id: UUID, body: DuplicateRequest, user: User, services: ServicesDep
) -> RemodelResponse:
    """Versión adaptada (no traducida) al otro mercado, vinculada al original."""
    parent = await owned_product(services, product_id, user)
    require_settled(parent)
    await require_idle(services, product_id)
    if body.market == parent["market"]:
        raise unprocessable("elige el otro mercado")
    child = await services.products.create_child(
        parent, market=body.market, commercial=None, prompt_version=services.prompts.version
    )
    job = await services.jobs.enqueue(
        product_id=UUID(child["id"]), user_id=user.id, kind="duplicate_market", payload={}
    )
    plan = {"generate": 1, "rerender": 0}
    return RemodelResponse(product_id=child["id"], job_id=job["id"], plan=plan)


class MockupsResponse(BaseModel):
    # «book», «tablet»… → PNG transparente · «book-scene»… → JPEG del mockup en una escena real
    urls: dict[str, str]


def mockup_paths(user_id: UUID | str, product_id: UUID | str) -> dict[str, str]:
    base = f"{user_id}/{product_id}/mockups"
    paths = {f"{base}/{kind}.png": kind for kind in MOCKUP_KINDS}
    paths |= {f"{base}/{kind}-scene.jpg": f"{kind}-scene" for kind in MOCKUP_KINDS}
    return paths


async def main_cover_png(services, product: dict, user_id: UUID) -> bytes:
    """La portada del producto principal tal como sale en el paquete (arte o imagen propia)."""
    return await product_cover_png(
        product,
        user_id,
        templates_dir=services.settings.templates_dir,
        storage=services.storage,
        images=getattr(services, "ad_images", None),
    )


@router.get("/{product_id}/reviews")
async def piece_reviews(product_id: UUID, user: User, services: ServicesDep) -> dict[str, dict]:
    """Lo que dijo el editor jefe (IA que mira el PDF) de cada pieza: nota, problemas y si se
    reescribió. Las piezas sin revisión no aparecen."""
    await owned_product(services, product_id, user)
    base = f"{user.id}/{product_id}"
    out: dict[str, dict] = {}
    for item in await services.items.list_for_product(product_id):
        try:
            raw = await services.storage.download(review_path(base, item["id"]))
            out[str(item["id"])] = json.loads(raw)
        except Exception:  # noqa: S112 — sin revisión (pieza vieja, EPUB, planilla…)
            continue
    return out


@router.get("/{product_id}/mockups")
async def saved_mockups(product_id: UUID, user: User, services: ServicesDep) -> MockupsResponse:
    """Los mockups ya creados (vacío si nunca se crearon), para verlos sin redibujarlos."""
    await owned_product(services, product_id, user)
    paths = mockup_paths(user.id, product_id)
    found = await services.storage.existing_signed_urls(list(paths), SIGNED_URL_SECONDS)
    return MockupsResponse(urls={paths[p]: url for p, url in found.items()})


@router.post("/{product_id}/mockups", dependencies=[Depends(work_rate_limit)])
async def make_mockups(product_id: UUID, user: User, services: ServicesDep) -> MockupsResponse:
    """Mockups de la portada (libro, tablet, celular y pack) como PNG transparentes y, si hay foto
    del tema, también puestos en una escena real (JPEG con la marca de agua). Sin IA: se dibujan
    con la portada real del producto; la foto viene de Pixabay (gratis)."""
    product = await owned_product(services, product_id, user)
    if not product.get("outline"):
        raise unprocessable("el producto aún no tiene portada")
    cover = await main_cover_png(services, product, user.id)
    spine = await asyncio.to_thread(book_spine, services.settings.templates_dir, product)
    photo = await scene_photo(services, product, user.id, key="mockups")
    brand = await load_brand(services.storage, user.id) if photo else None
    template = await asyncio.to_thread(
        load_template, services.settings.templates_dir, product["template_id"]
    )
    base = f"{user.id}/{product_id}/mockups"
    urls: dict[str, str] = {}
    for kind in MOCKUP_KINDS:
        png = await asyncio.to_thread(render_mockup, kind, cover, spine)
        path = f"{base}/{kind}.png"
        await services.storage.upload(path, png, "image/png")
        urls[kind] = await services.storage.signed_url(path, SIGNED_URL_SECONDS)
        if photo is None:
            continue
        jpg = await asyncio.to_thread(
            render_scene, png, photo, palette_from(template).bg, brand=brand
        )
        scene_path = f"{base}/{kind}-scene.jpg"
        await services.storage.upload(scene_path, jpg, "image/jpeg")
        urls[f"{kind}-scene"] = await services.storage.signed_url(scene_path, SIGNED_URL_SECONDS)
    return MockupsResponse(urls=urls)


class HotmartImageResponse(BaseModel):
    # «title» = con el nombre del producto arriba · «clean» = solo el pack del producto
    urls: dict[str, str]


@router.get("/{product_id}/hotmart-image")
async def saved_hotmart_image(
    product_id: UUID, user: User, services: ServicesDep
) -> HotmartImageResponse:
    """Las imágenes para Hotmart ya creadas (vacío si nunca se crearon)."""
    await owned_product(services, product_id, user)
    paths = {f"{user.id}/{product_id}/hotmart/imagen-{v}.jpg": v for v in ("title", "clean")}
    found = await services.storage.existing_signed_urls(list(paths), SIGNED_URL_SECONDS)
    return HotmartImageResponse(urls={paths[p]: url for p, url in found.items()})


VARIANTS = ("title", "clean")
# Lo que se ve en la imagen de Hotmart según el formato: una planilla o un mapa no son un libro.
SCREEN_FORMATS = frozenset({"sheet", "mind_map", "concept_map", "editable_template"})


def hotmart_path(user_id: UUID | str, product_id: UUID | str, prefix: str, variant: str) -> str:
    return f"{user_id}/{product_id}/hotmart/{prefix}-{variant}.jpg"


async def bump_product_image(services, product: dict, order: int):
    """El order bump tal como es (sus páginas reales, su planilla o su mapa), dibujado con sus
    archivos del paquete. None si todavía no tiene archivos que se puedan mostrar."""
    items = await services.items.list_for_product(UUID(str(product["id"])))
    item = next(
        (i for i in items if i.get("role") == "order_bump" and i.get("order") == order), None
    )
    if not item:
        return None
    files = [
        f
        for f in await services.files.list_for_product(UUID(str(product["id"])))
        if str(f.get("product_item_id")) == str(item["id"])
    ]
    by_type = {f["file_type"]: f for f in files}
    template = await asyncio.to_thread(
        load_template, services.settings.templates_dir, product["template_id"]
    )
    try:
        if "pdf" in by_type:
            pdf = await services.storage.download(by_type["pdf"]["storage_path"])
            pages = await asyncio.to_thread(bump_preview.pdf_pages, pdf, item.get("format") or "")
            return await asyncio.to_thread(bump_preview.page_fan, pages) if pages else None
        if "xlsx" in by_type:
            xlsx = await services.storage.download(by_type["xlsx"]["storage_path"])
            tabs, rows = await asyncio.to_thread(bump_preview.sheet_table, xlsx)
            if rows:
                fonts = fonts_from(template, services.settings.templates_dir)
                return await asyncio.to_thread(
                    bump_preview.sheet_window, tabs, rows, template, fonts
                )
        if "png" in by_type:
            png = await services.storage.download(by_type["png"]["storage_path"])
            page = Image.open(BytesIO(png)).convert("RGB")
            return await asyncio.to_thread(bump_preview.page_fan, [page])
    except Exception:
        logger.warning("imagen de Hotmart: no se pudo leer el archivo del order bump %s", order)
    return None


async def render_hotmart_pair(
    services, product: dict, user_id: UUID, *, role: str, order: int, title: str, prefix: str
) -> dict[str, str]:
    """Dibuja y guarda las dos versiones (con nombre y sin él) de la imagen para Hotmart de una
    pieza, con SU portada real. Devuelve las URLs firmadas."""
    outline = product.get("outline") or {}
    piece = (
        outline.get("main")
        if role == "main"
        else (outline.get("order_bumps") or [{}] * (order + 1))[order]
    ) or {}
    template = await asyncio.to_thread(
        load_template, services.settings.templates_dir, product["template_id"]
    )
    fonts = fonts_from(template, services.settings.templates_dir)
    background = None
    shown = None
    if role == "order_bump":
        # Un order bump es OTRO producto: se muestra como es y sobre otro color que el principal.
        background = bump_preview.bump_background(template, order)
        shown = await bump_product_image(services, product, order)
    if shown is not None:
        mockup = await with_product(services, product, user_id, order, piece, shown)
    else:
        mockup = await cover_mockup(services, product, user_id, role, order, piece)
    photo = await scene_photo(
        services, product, user_id, key="main" if role == "main" else prefix, role=role, order=order
    )
    brand = await load_brand(services.storage, user_id)
    urls: dict[str, str] = {}
    for variant in VARIANTS:
        jpg = await asyncio.to_thread(
            render_hotmart_image,
            mockup,
            template,
            fonts,
            title,
            with_title=variant == "title",
            background=background,
            size=BUMP_SIZE if role == "order_bump" else HOTMART_SIZE,
            photo=photo,
            brand=brand,
        )
        path = hotmart_path(user_id, product["id"], prefix, variant)
        await services.storage.upload(path, jpg, "image/jpeg")
        urls[variant] = await services.storage.signed_url(path, SIGNED_URL_SECONDS)
    return urls


# Alto del libro del bump respecto de sus páginas, y de la tablet respecto de la ventana de la
# planilla (que es baja y ancha: la tablet la sobrepasa para que se lea como el producto).
BUMP_PRODUCT_SHARE = {"book": 0.8, "tablet": 1.35}


async def with_product(
    services, product: dict, user_id: UUID, order: int, piece: dict, shown: Image.Image
) -> bytes | Image.Image:
    """El order bump como producto: su libro con lomo (o su tablet, si es una planilla o un mapa)
    con SU portada, delante de sus páginas reales o de su planilla. Si la portada no se puede
    dibujar, quedan solo las páginas."""
    try:
        cover = await product_cover_png(
            product,
            user_id,
            templates_dir=services.settings.templates_dir,
            storage=services.storage,
            images=getattr(services, "ad_images", None),
            role="order_bump",
            order=order,
        )
        spine = await asyncio.to_thread(
            book_spine, services.settings.templates_dir, product, piece.get("title")
        )
        kind = "tablet" if piece.get("format") in SCREEN_FORMATS else "book"
        front = await asyncio.to_thread(render_mockup, kind, cover, spine)
        return await asyncio.to_thread(
            bump_preview.inside_mockup, shown, front, BUMP_PRODUCT_SHARE[kind]
        )
    except Exception:
        logger.warning("imagen de Hotmart: no se pudo dibujar el producto del order bump %s", order)
        return shown


async def cover_mockup(services, product: dict, user_id: UUID, role: str, order: int, piece: dict):
    """El mockup con la portada de la pieza (el principal siempre; un order bump sin archivos)."""
    cover = await product_cover_png(
        product,
        user_id,
        templates_dir=services.settings.templates_dir,
        storage=services.storage,
        images=getattr(services, "ad_images", None),
        role=role,
        order=order,
    )
    spine = await asyncio.to_thread(
        book_spine,
        services.settings.templates_dir,
        product,
        None if role == "main" else piece.get("title"),
    )
    kind = "tablet" if role != "main" and piece.get("format") in SCREEN_FORMATS else "bundle"
    return await asyncio.to_thread(render_mockup, kind, cover, spine)


@router.post("/{product_id}/hotmart-image", dependencies=[Depends(work_rate_limit)])
async def make_hotmart_image(
    product_id: UUID, user: User, services: ServicesDep
) -> HotmartImageResponse:
    """Imagen del producto para Hotmart (1200×1200 JPEG, cuadrada): el pack con la portada real y
    los colores de la plantilla, con el nombre o sin él. Sin IA y sin textos inventados."""
    product = await owned_product(services, product_id, user)
    outline = product.get("outline") or {}
    if not outline:
        raise unprocessable("el producto aún no tiene portada")
    title = outline.get("product_name") or product.get("title") or ""
    urls = await render_hotmart_pair(
        services, product, user.id, role="main", order=0, title=title, prefix="imagen"
    )
    return HotmartImageResponse(urls=urls)


class CheckoutBannerResponse(BaseModel):
    # «desktop» (1920×640) y «mobile» (1080×540): el banner del encabezado del checkout
    urls: dict[str, str]


def banner_path(user_id: UUID | str, product_id: UUID | str, variant: str) -> str:
    return f"{user_id}/{product_id}/hotmart/banner-{variant}.jpg"


@router.get("/{product_id}/checkout-banner")
async def saved_checkout_banner(
    product_id: UUID, user: User, services: ServicesDep
) -> CheckoutBannerResponse:
    """Los banners del checkout ya creados (vacío si nunca se crearon)."""
    await owned_product(services, product_id, user)
    paths = {banner_path(user.id, product_id, v): v for v in BANNER_SIZES}
    found = await services.storage.existing_signed_urls(list(paths), SIGNED_URL_SECONDS)
    return CheckoutBannerResponse(urls={paths[p]: url for p, url in found.items()})


@router.post("/{product_id}/checkout-banner", dependencies=[Depends(work_rate_limit)])
async def make_checkout_banner(
    product_id: UUID, user: User, services: ServicesDep
) -> CheckoutBannerResponse:
    """Banner para el encabezado del checkout de Hotmart, en escritorio y celular: la foto del
    tema, el nombre y la promesa del producto, cuántos bonus trae y el pack con la portada real.
    Sin IA (la foto es la misma de la imagen de Hotmart) y sin precios ni textos inventados."""
    product = await owned_product(services, product_id, user)
    outline = product.get("outline") or {}
    if not outline:
        raise unprocessable("el producto aún no tiene portada")
    main = outline.get("main") or {}
    title = outline.get("product_name") or product.get("title") or ""
    template = await asyncio.to_thread(
        load_template, services.settings.templates_dir, product["template_id"]
    )
    fonts = fonts_from(template, services.settings.templates_dir)
    mockup = await cover_mockup(services, product, user.id, "main", 0, main)
    photo = await scene_photo(services, product, user.id, key="main", role="main", order=0)
    brand = await load_brand(services.storage, user.id)
    bonus = bonus_text(product.get("market") or "", len(outline.get("bonuses") or []))
    urls: dict[str, str] = {}
    for variant in BANNER_SIZES:
        jpg = await asyncio.to_thread(
            render_checkout_banner,
            mockup,
            template,
            fonts,
            title,
            main.get("promise") or "",
            variant=variant,
            bonus=bonus,
            photo=photo,
            brand=brand,
        )
        path = banner_path(user.id, product_id, variant)
        await services.storage.upload(path, jpg, "image/jpeg")
        urls[variant] = await services.storage.signed_url(path, SIGNED_URL_SECONDS)
    return CheckoutBannerResponse(urls=urls)


class BumpHotmart(BaseModel):
    order: int
    title: str
    format: str
    price: float | None  # el sugerido en la ficha comercial (si la hay)
    currency: str | None  # la de la ficha comercial («BRL», «USD»…)
    checkout_text: str
    description: str  # para el campo «Descripción» de Hotmart (≥ 200 caracteres)
    image_urls: dict[str, str]  # las imágenes ya creadas (vacío si nunca se crearon)


class BumpsHotmartResponse(BaseModel):
    bumps: list[BumpHotmart]


def bump_offers(product: dict) -> list[dict]:
    """La oferta de la ficha comercial de cada order bump (mismo título, o el mismo orden)."""
    bumps = (product.get("outline") or {}).get("order_bumps") or []
    offers = (product.get("commercial") or {}).get("order_bumps") or []
    by_title = {" ".join((o.get("title") or "").split()).lower(): o for o in offers}
    result = []
    for i, bump in enumerate(bumps):
        key = " ".join((bump.get("title") or "").split()).lower()
        result.append(by_title.get(key) or (offers[i] if i < len(offers) else {}))
    return result


@router.get("/{product_id}/order-bumps/hotmart")
async def bumps_for_hotmart(
    product_id: UUID, user: User, services: ServicesDep
) -> BumpsHotmartResponse:
    """Lo que hace falta para registrar cada order bump como producto en Hotmart: nombre,
    descripción (≥ 200 caracteres, armada sin IA con el contenido del paquete) e imágenes."""
    product = await owned_product(services, product_id, user)
    outline = product.get("outline") or {}
    bumps = outline.get("order_bumps") or []
    main_title = (outline.get("main") or {}).get("title") or ""
    paths: dict[str, tuple[int, str]] = {
        hotmart_path(user.id, product_id, f"bump-{i}", v): (i, v)
        for i in range(len(bumps))
        for v in VARIANTS
    }
    found = await services.storage.existing_signed_urls(list(paths), SIGNED_URL_SECONDS)
    images: dict[int, dict[str, str]] = {}
    for path, url in found.items():
        i, variant = paths[path]
        images.setdefault(i, {})[variant] = url
    result = []
    for i, (bump, offer) in enumerate(zip(bumps, bump_offers(product), strict=True)):
        checkout = offer.get("checkout_text") or ""
        result.append(
            BumpHotmart(
                order=i,
                title=bump.get("title") or "",
                format=bump.get("format") or "",
                price=offer.get("price"),
                currency=(product.get("commercial") or {}).get("currency"),
                checkout_text=checkout,
                description=bump_description(product["market"], bump, checkout, main_title),
                image_urls=images.get(i, {}),
            )
        )
    return BumpsHotmartResponse(bumps=result)


@router.post(
    "/{product_id}/order-bumps/{order}/hotmart-image", dependencies=[Depends(work_rate_limit)]
)
async def make_bump_hotmart_image(
    product_id: UUID, order: int, user: User, services: ServicesDep
) -> HotmartImageResponse:
    """Imagen para Hotmart de un order bump, con su propia portada (sin IA)."""
    product = await owned_product(services, product_id, user)
    bumps = (product.get("outline") or {}).get("order_bumps") or []
    if not 0 <= order < len(bumps):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "order bump no encontrado")
    urls = await render_hotmart_pair(
        services,
        product,
        user.id,
        role="order_bump",
        order=order,
        title=bumps[order].get("title") or "",
        prefix=f"bump-{order}",
    )
    return HotmartImageResponse(urls=urls)


class CardImageIn(BaseModel):
    variant: Literal["title", "clean"]


class CardImageOut(BaseModel):
    url: str | None


class CardImagesOut(BaseModel):
    urls: dict[str, str]  # id del producto → URL firmada de su imagen de tarjeta


CARD_URL_SECONDS = 3600


def card_path(user_id: UUID | str, product_id: UUID | str) -> str:
    """La imagen de la tarjeta del producto (una por producto, bajo la carpeta del usuario)."""
    return f"{user_id}/{product_id}/card.jpg"


@router.get("/card-images")
async def card_images(
    user: User, services: ServicesDep, ids: Annotated[str, Query(max_length=4000)] = ""
) -> CardImagesOut:
    """URLs de las imágenes de tarjeta de varios productos (Inicio, Historial). Las rutas se arman
    con la carpeta del usuario: el producto de otro nunca se resuelve. Sin imagen = no viene."""
    try:
        ids = list(dict.fromkeys(str(UUID(i)) for i in ids.split(",") if i.strip()))
    except ValueError:
        raise unprocessable("ids inválidos") from None
    by_path = {card_path(user.id, pid): pid for pid in ids}
    found = await services.storage.existing_signed_urls(list(by_path), CARD_URL_SECONDS)
    return CardImagesOut(urls={by_path[path]: url for path, url in found.items()})


@router.put("/{product_id}/card-image", dependencies=[Depends(work_rate_limit)])
async def set_card_image(
    product_id: UUID, body: CardImageIn, user: User, services: ServicesDep
) -> CardImageOut:
    """Usa una de las imágenes para Hotmart como imagen de la tarjeta del producto (se copia, así
    volver a crear las de Hotmart no cambia la tarjeta)."""
    await owned_product(services, product_id, user)
    source = f"{user.id}/{product_id}/hotmart/imagen-{body.variant}.jpg"
    try:
        data = await services.storage.download(source)
    except (FileNotFoundError, KeyError):
        raise unprocessable("primero crea la imagen para Hotmart") from None
    except httpx.HTTPError as exc:
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
            raise unprocessable("primero crea la imagen para Hotmart") from None
        raise HTTPException(503, "No se pudo descargar la imagen. Vuelve a intentarlo.") from exc
    path = card_path(user.id, product_id)
    await services.storage.upload(path, data, "image/jpeg")
    return CardImageOut(url=await services.storage.signed_url(path, CARD_URL_SECONDS))


@router.delete("/{product_id}/card-image", dependencies=[Depends(work_rate_limit)])
async def clear_card_image(product_id: UUID, user: User, services: ServicesDep) -> CardImageOut:
    """Vuelve a la tarjeta dibujada de siempre."""
    await owned_product(services, product_id, user)
    await services.storage.delete([card_path(user.id, product_id)])
    return CardImageOut(url=None)


files_router = APIRouter(prefix="/files")


@files_router.get("/{file_id}/download")
async def download(file_id: UUID, user: User, services: ServicesDep) -> DownloadResponse:
    try:
        row = await services.files.get(file_id, user.id)
    except NotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "archivo no encontrado") from None
    url = await services.storage.signed_url(row["storage_path"], SIGNED_URL_SECONDS)
    return DownloadResponse(url=url)

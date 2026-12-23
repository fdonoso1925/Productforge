"""Jobs del módulo Creativos: planificar un lote (IA) y componer sus imágenes (sin IA).

`ad_plan` escribe el copy, el semáforo de políticas y el pre-score de cada creativo; no
renderiza nada, para que el usuario revise y edite el texto antes de gastar tiempo. `ad_render`
compone los PNG con WeasyPrint y los guarda en Storage. Volver a componer un texto editado no
llama a la IA.
"""

import asyncio
import io
import logging
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID, uuid4

from PIL import Image

from app.ads import rules
from app.ads.images.base import ImageRequest
from app.ads.images.router import ImageRouter, RoutedImage, fit_image
from app.ads.naming import creative_filename, storage_path
from app.ads.render import AdRenderer, product_mockup
from app.ads.repo import AdBatchRepo, AdCreativeRepo, AdProofRepo
from app.ads.schemas import AdBrief, AdProof, Avatar, CreativeDraft, ImageCopy
from app.ads.strategy import AdStrategyService, PlanStats
from app.ads.strategy import visual_review as strategy_visual_review
from app.brand import load_brand, watermark_bytes
from app.db.supabase import JobRepo
from app.generators import bump_preview
from app.generators.mockups import Spine, cached_mockup
from app.generators.render import pdf_page_to_png
from app.pipeline.product_cover import book_spine, product_cover_png
from app.storage.base import StorageProvider
from app.templates_engine.model import Template, load_template

logger = logging.getLogger("productforge.ads")

PNG = "image/png"
MP4 = "video/mp4"
RENDER_CONCURRENCY = 2
FALLBACK_TEMPLATE = "headline_bold"  # sin imagen disponible, el anuncio sale solo con texto


@dataclass
class AdDeps:
    strategy: AdStrategyService
    renderer: AdRenderer
    batches: AdBatchRepo
    creatives: AdCreativeRepo
    proofs: AdProofRepo
    jobs: JobRepo
    storage: StorageProvider
    templates_dir: Any  # Path
    prompt_version: str = ""
    images: ImageRouter | None = None
    sync_target: Any = None  # destino externo (Google Drive); None = sin copia
    results: Any = None  # AdResultRepo: resultados de Ads Manager (aprendizaje)
    meta: Any = None  # MetaClient del entorno; None = sin Meta
    credentials: Any = None  # CredentialStore: lo guardado en Ajustes manda sobre `meta`
    videos: Any = None  # AdVideoRepo: videos de motion graphics del lote
    products: Any = None  # ProductRepo: la portada real del producto del lote
    settings: Any = None  # Settings: el motor de Lemo (opcional) lee de aquí su instalación
    items: Any = None  # ItemRepo y FileRepo: las páginas reales del producto («lo que recibes»)
    files: Any = None
    # Revisión visual con IA de cada anuncio compuesto (cuesta IA: apagada en tests).
    review_visuals: bool = False


def failure_status(creative: dict) -> str:
    """Si recomponer falla, un creativo que ya tenía imagen la conserva: no pasa a «error»."""
    return (
        "rendered"
        if creative.get("status") == "rendered" and creative.get("storage_path")
        else "error"
    )


def available_templates(deps: "AdDeps", brief: AdBrief, proofs: list[AdProof]) -> list[str]:
    """Plantillas que este lote puede usar hoy: las que necesitan foto, solo con un proveedor de
    imagen activo; la de oferta, solo con precio real; la de testimonio, solo con pruebas."""
    has_images = bool(deps.images and deps.images.active())
    out = []
    for template_id, template in deps.renderer.templates.items():
        if template.uses_image and not has_images:
            continue
        if template_id == "offer_stack" and not brief.price_text.strip():
            continue
        # Un testimonio solo cita testimonios: una cifra del paquete no es la voz de nadie.
        if template_id == "testimonial" and not any(p.kind == "testimonial" for p in proofs):
            continue
        out.append(template_id)
    return out


def proofs_from_rows(rows: list[dict]) -> list[AdProof]:
    return [
        AdProof(id=str(r["id"]), kind=r["kind"], text=r["text"], author=r.get("author"))
        for r in rows
    ]


def batch_brief(batch: dict) -> AdBrief:
    return AdBrief.model_validate(batch["brief"])


def batch_avatars(batch: dict) -> list[Avatar]:
    return [Avatar.model_validate(a) for a in batch["avatars"]]


def next_filename(taken: set[str], **parts) -> tuple[str, int]:
    """Primer nombre libre `…_v<n>.png`: el número de versión distingue variaciones del mismo
    ángulo, plantilla y formato. Reserva el nombre en `taken`."""
    version = 1
    while (name := creative_filename(**parts, version=version)) in taken:
        version += 1
    taken.add(name)
    return name, version


def creative_rows(
    batch: dict,
    planned: list,
    renderer_ratios: list[str],
    taken: set[str] | None = None,
    parent_id: str | None = None,
) -> list[dict]:
    """Una fila por borrador y formato; los formatos de un mismo borrador comparten `group_id`.

    `taken` son los nombres que el lote ya usa (al iterar); `parent_id`, el creativo mejorado."""
    brief = batch_brief(batch)
    taken = set(taken or ())
    rows = []
    for item in planned:
        group = str(uuid4())
        for ratio in renderer_ratios:
            filename, version = next_filename(
                taken,
                product_name=brief.product_name,
                market=batch["market"],
                angle=item.angle_id,
                template_id=item.draft.template_id,
                ratio=ratio,
            )
            rows.append(
                {
                    "batch_id": batch["id"],
                    "user_id": batch["user_id"],
                    "group_id": group,
                    "angle": item.angle_id,
                    "avatar": item.avatar,
                    "template_id": item.draft.template_id,
                    "ratio": ratio,
                    "copy": item.draft.model_dump(mode="json"),
                    "policy_status": item.policy.status,
                    "policy_notes": item.policy.model_dump(mode="json", exclude={"status"}),
                    "pre_score": item.score.score,
                    "score_notes": item.score.model_dump(mode="json", exclude={"score"}),
                    "version": version,
                    "filename": filename,
                    **({"parent_creative_id": parent_id} if parent_id else {}),
                }
            )
    return rows


async def run_ad_plan(job: dict, deps: AdDeps) -> None:
    batch = await deps.batches.get(job["batch_id"], UUID(job["user_id"]))
    brief = batch_brief(batch)
    product_id = UUID(batch["product_id"]) if batch.get("product_id") else None
    proofs = proofs_from_rows(await deps.proofs.list(UUID(batch["user_id"]), product_id))
    picks = [(p["angle_id"], p["avatar"], int(p["count"])) for p in batch["picks"]]

    async def progress(done: int, total: int) -> None:
        await deps.jobs.update(job["id"], progress={"stage": "copy", "done": done, "total": total})

    await deps.batches.update(batch["id"], status="planning")
    stats = PlanStats()
    planned = await deps.strategy.plan(
        user_id=UUID(batch["user_id"]),
        brief=brief,
        avatars=batch_avatars(batch),
        picks=picks,
        proofs=proofs,
        templates=available_templates(deps, brief, proofs),
        on_progress=progress,
        stats=stats,
    )
    await deps.creatives.delete_for_batch(batch["id"])
    await deps.creatives.insert_many(creative_rows(batch, planned, list(batch["ratios"])))
    await deps.batches.update(batch["id"], status="review")
    await deps.jobs.update(
        job["id"],
        progress={
            "stage": "done",
            "creatives": len(planned),
            "angles_failed": len(picks) - len({(p.angle_id, p.avatar) for p in planned}),
            "policy_fixed": stats.fixed,
            "policy_dropped": stats.dropped,
        },
    )


# ───────────────────────── composición ─────────────────────────


def draft_of(creative: dict) -> CreativeDraft:
    return CreativeDraft.model_validate(creative["copy"])


def make_mockup(template: Template, batch: dict, brief: AdBrief) -> bytes:
    """Portada simple con la plantilla: solo para lotes sin producto (brief manual)."""
    return product_mockup(template, batch["market"], brief.product_name, brief.promise[:120])


@dataclass(frozen=True)
class BatchCover:
    png: bytes
    spine: Spine | None = None  # lomo del libro (tapa «Libro editorial»)
    pages: Any = None  # PIL RGBA: páginas reales del producto principal en abanico (o None)
    extras: Any = None  # PIL RGBA: portadas reales de los bonus y order bumps en abanico (o None)
    sheets: Any = None  # list[PIL RGBA]: esas mismas páginas sueltas, para el video (o None)


# Las páginas de un PDF no cambian mientras no se regenere la pieza: se dibujan una vez por
# archivo (ruta + tamaño) y no en cada anuncio.
_PAGES_CACHE: dict[tuple[str, int], Any] = {}


async def product_pages(deps: AdDeps, product: dict) -> Any:
    """El abanico con las 3 páginas más vistosas del PDF del producto principal. None si el
    producto no tiene PDF (EPUB, planilla…) o si algo falla: el anuncio sale con la portada."""
    fan, _ = await product_page_images(deps, product)
    return fan


async def product_page_images(deps: AdDeps, product: dict) -> tuple[Any, Any]:
    """(abanico, hojas sueltas) de las páginas más vistosas del principal; (None, None) si no
    hay PDF o algo falla."""
    if getattr(deps, "items", None) is None or getattr(deps, "files", None) is None:
        return None, None
    try:
        items = await deps.items.list_for_product(UUID(str(product["id"])))
        main = next((i for i in items if i.get("role") == "main"), None)
        if not main:
            return None, None
        files = await deps.files.list_for_product(UUID(str(product["id"])))
        pdf = next(
            (
                f
                for f in files
                if str(f.get("product_item_id")) == str(main["id"]) and f.get("file_type") == "pdf"
            ),
            None,
        )
        if not pdf:
            return None, None
        key = (pdf["storage_path"], int(pdf.get("size") or 0))
        if key not in _PAGES_CACHE:
            data = await deps.storage.download(pdf["storage_path"])
            pages = await asyncio.to_thread(bump_preview.pdf_pages, data, main.get("format") or "")
            _PAGES_CACHE.clear()  # uno a la vez: es grande y cada lote usa uno solo
            _PAGES_CACHE[key] = (
                (
                    await asyncio.to_thread(bump_preview.page_fan, pages),
                    await asyncio.to_thread(bump_preview.page_sheets, pages),
                )
                if pages
                else (None, None)
            )
        return _PAGES_CACHE[key]
    except Exception:
        logger.warning("no se pudieron leer las páginas del producto; se usa la portada")
        return None, None


_EXTRAS_CACHE: dict[tuple, Any] = {}
EXTRA_ORDER = {"bonus": 0, "order_bump": 1}  # los regalos primero: son los que vende la oferta


async def product_extras(deps: AdDeps, product: dict) -> Any:
    """La primera página (la portada) de hasta 3 bonus y order bumps con PDF, en abanico: el
    «todo lo que recibes» de los anuncios de oferta. None si no hay o si algo falla."""
    if getattr(deps, "items", None) is None or getattr(deps, "files", None) is None:
        return None
    try:
        product_id = UUID(str(product["id"]))
        items = await deps.items.list_for_product(product_id)
        extras = sorted(
            (i for i in items if i.get("role") in EXTRA_ORDER),
            key=lambda i: (EXTRA_ORDER[i["role"]], i.get("order") or 0),
        )
        files = await deps.files.list_for_product(product_id)
        pdfs = []
        for item in extras:
            pdf = next(
                (
                    f
                    for f in files
                    if str(f.get("product_item_id")) == str(item["id"])
                    and f.get("file_type") == "pdf"
                ),
                None,
            )
            if pdf:
                pdfs.append(pdf)
        pdfs = pdfs[:3]
        if not pdfs:
            return None
        key = tuple((f["storage_path"], int(f.get("size") or 0)) for f in pdfs)
        if key not in _EXTRAS_CACHE:
            covers = []
            for f in pdfs:
                data = await deps.storage.download(f["storage_path"])
                png = await asyncio.to_thread(pdf_page_to_png, data, 0, width=bump_preview.PAGE_W)
                covers.append(Image.open(io.BytesIO(png)).convert("RGB"))
            _EXTRAS_CACHE.clear()
            _EXTRAS_CACHE[key] = await asyncio.to_thread(bump_preview.page_fan, covers)
        return _EXTRAS_CACHE[key]
    except Exception:
        logger.warning("no se pudieron leer los bonus del producto; la oferta usa el pack")
        return None


async def batch_cover(deps: AdDeps, batch: dict, template: Template) -> BatchCover:
    """La portada que muestran los anuncios y los videos del lote: la REAL del producto, con el
    diseño que eligió el usuario (tapa editorial, foto del tema, imagen propia o arte) y el lomo
    si la tapa es editorial. Un lote sin producto, o si algo falla, usa la portada simple."""
    product_id = batch.get("product_id")
    if product_id and deps.products is not None:
        try:
            user_id = UUID(batch["user_id"])
            product = await deps.products.get(UUID(product_id), user_id)
            if product.get("outline"):
                png = await product_cover_png(
                    product,
                    user_id,
                    templates_dir=deps.templates_dir,
                    storage=deps.storage,
                    images=deps.images,
                )
                spine = await asyncio.to_thread(book_spine, deps.templates_dir, product)
                pages, sheets = await product_page_images(deps, product)
                extras = await product_extras(deps, product)
                return BatchCover(png=png, spine=spine, pages=pages, extras=extras, sheets=sheets)
        except Exception:
            logger.warning("no se pudo armar la portada del producto; se usa la simple")
    png = await asyncio.to_thread(make_mockup, template, batch, batch_brief(batch))
    return BatchCover(png=png)


# Qué mockup de la portada acompaña a cada ángulo: el pack (libro + tablet + celular) para
# vender una oferta, la tablet para el dolor y el libro para todo lo demás.
MOCKUP_BY_ANGLE = {
    "oferta": "bundle",
    "urgencia": "bundle",
    "dolor": "tablet",
    "error": "tablet",
    "curiosidad": "tablet",
}


def mockup_kind(creative: dict) -> str:
    return MOCKUP_BY_ANGLE.get(creative.get("angle", ""), "book")


def compose_png(
    renderer: AdRenderer,
    creative: dict,
    *,
    template: Template,
    brief: AdBrief,
    market: str,
    mockup: bytes | None,
    bg_jpeg: bytes | None = None,
    hires: bool = False,
    spine: Spine | None = None,
    pages: Any = None,
    extras: Any = None,
) -> bytes:
    """PNG del creativo. Es CPU (WeasyPrint + pdfium): se llama desde un hilo.

    `mockup` es la portada plana del producto; aquí se convierte en el mockup realista que toca
    al ángulo del creativo (libro, tablet o pack)."""
    cover_png = mockup
    draft = draft_of(creative)
    image: ImageCopy = draft.image
    # El precio normal tachado lo pone el código, con las palabras del usuario (nunca la IA).
    base = brief.base_price_text.strip() if image.price_text.strip() else ""
    image = image.model_copy(update={"base_price_text": base})
    definition = renderer.templates[creative["template_id"]]
    wants_mockup = definition.uses_mockup or definition.shows_product
    if mockup and wants_mockup:
        kind = mockup_kind(creative)
        mockup = cached_mockup(kind, mockup, spine)
        if kind == "bundle" and extras is not None:
            # La oferta muestra el paquete completo: el libro delante de sus bonus y order bumps.
            mockup = bump_preview.inside_mockup(
                extras, cached_mockup("book", cover_png, spine), book_share=0.95
            )
        elif pages is not None and definition.uses_mockup and kind != "bundle":
            # «Lo que recibes»: el libro delante de sus páginas reales.
            mockup = bump_preview.inside_mockup(pages, cached_mockup("book", cover_png, spine))
    return renderer.render(
        template_id=creative["template_id"],
        copy=image,
        ratio=creative["ratio"],
        product_template=template,
        market=market,
        product_name=brief.product_name,
        mockup_png=mockup if wants_mockup else None,
        bg_jpeg=bg_jpeg,
        hires=hires,
    )


def creative_path(renderer: AdRenderer, creative: dict, user_id: str, batch_id: str) -> str:
    return storage_path(
        user_id, batch_id, renderer.ratios[creative["ratio"]].folder, creative["filename"]
    )


def image_request(
    creative: dict, draft: CreativeDraft, niche: str, product_name: str = ""
) -> ImageRequest:
    """La foto de fondo del anuncio. `curate`: un modelo pequeño lee la escena y las etiquetas de
    las candidatas y elige la que de verdad la muestra (o ninguna), como en las fotos del ebook;
    sin él, una búsqueda por palabras sueltas trae fotos populares que no tienen que ver."""
    return ImageRequest(
        prompt=draft.scene,
        keywords=tuple(draft.stock_keywords),
        aspect=creative["ratio"].replace("x", ":"),
        sensitive=rules.is_sensitive(niche),
        curate=True,
        context=f"background photo of a Meta ad for «{product_name}» (niche: {niche})",
    )


def topic_request(
    creative: dict,
    draft: CreativeDraft,
    niche: str,
    product_name: str = "",
    exclude: tuple[str, ...] = (),
) -> ImageRequest:
    """Segundo intento cuando ninguna foto muestra la escena EXACTA («sala vacía al atardecer
    con…»): basta una foto claramente del tema del anuncio (mismas palabras clave, curador
    igual de estricto con lo ajeno: nada de comida, ciudades ni temas de otro nicho)."""
    base = image_request(creative, draft, niche, product_name)
    scene = draft.scene.strip()
    return replace(
        base,
        prompt=(
            f"Any photo clearly about the topic of this ad ({niche}): a real person, place or "
            f"objects of that topic. It does NOT need to match this exact scene: {scene}"
        ),
        exclude=exclude,
    )


def photo_id(routed: RoutedImage | None) -> str:
    return str((routed.credit or {}).get("id") or "") if routed else ""


async def batch_photo(deps: AdDeps, batch: dict, creative: dict) -> RoutedImage | None:
    """Una foto ya elegida para OTRO anuncio del mismo lote (todas son del tema del producto):
    primero la del mismo borrador en otro formato, después la del mismo ángulo y si no cualquiera.
    Se recorta al formato de este anuncio; no cuesta nada."""
    others = [
        c
        for c in await deps.creatives.list_for_batch(batch["id"])
        if c["id"] != creative["id"]
        and c.get("base_image_path")
        and c.get("image_provider")
        and c.get("image_provider") not in (OWN, OWN_AD)
        and c.get("status") != "discarded"
    ]

    def rank(c: dict) -> tuple[int, int]:
        same_group = bool(creative.get("group_id")) and c.get("group_id") == creative["group_id"]
        return (0 if same_group else 1, 0 if c.get("angle") == creative.get("angle") else 1)

    for other in sorted(others, key=rank):
        try:
            data = await deps.storage.download(other["base_image_path"])
            jpeg = await asyncio.to_thread(fit_image, data, creative["ratio"].replace("x", ":"))
        except Exception:
            logger.warning("creativo %s: no se pudo reusar otra foto del lote", creative["id"])
            continue
        return RoutedImage(
            jpeg,
            other["image_provider"],
            other.get("image_credit") or {},
            other["base_image_path"],
            from_cache=True,
        )
    return None


async def background_photo(
    deps: AdDeps,
    batch: dict,
    creative: dict,
    draft: CreativeDraft,
    product_name: str,
    *,
    batch_only: bool = False,
) -> RoutedImage | None:
    """La foto de fondo del anuncio, sin rendirse al primer «no»: la escena exacta → una foto
    del tema → una foto ya elegida en el lote. Solo sin proveedor activo (o sin cuota y sin
    fotos en el lote) el anuncio queda sin foto."""
    if deps.images is None:
        return None
    user_id = UUID(batch["user_id"])
    niche = batch["niche"]
    if not batch_only and (draft.scene.strip() or draft.stock_keywords):
        routed = await deps.images.get(
            user_id=user_id, request=image_request(creative, draft, niche, product_name)
        )
        if routed is not None:
            return routed
        if draft.stock_keywords:
            routed = await deps.images.get(
                user_id=user_id, request=topic_request(creative, draft, niche, product_name)
            )
            if routed is not None:
                return routed
    return await batch_photo(deps, batch, creative)


async def switch_to_fallback(deps: AdDeps, batch: dict, creative: dict) -> None:
    """Sin foto disponible el creativo pasa a la plantilla de solo texto (y cambia de nombre)."""
    await switch_template(deps, batch, creative, FALLBACK_TEMPLATE)


async def switch_template(deps: AdDeps, batch: dict, creative: dict, template_id: str) -> None:
    """El creativo pasa a otra plantilla con el mismo texto (y cambia de nombre de archivo)."""
    brief = batch_brief(batch)
    taken = {c["filename"] for c in await deps.creatives.list_for_batch(batch["id"])}
    filename, version = next_filename(
        taken,
        product_name=brief.product_name,
        market=batch["market"],
        angle=creative["angle"],
        template_id=template_id,
        ratio=creative["ratio"],
    )
    draft = draft_of(creative).model_copy(update={"template_id": template_id})
    values = {
        "template_id": template_id,
        "filename": filename,
        "version": version,
        "copy": draft.model_dump(mode="json"),
    }
    await deps.creatives.update(creative["id"], **values)
    creative.update(values)


async def render_creative(
    deps: AdDeps,
    batch: dict,
    creative: dict,
    *,
    template: Template,
    mockup: BatchCover | None,
    batch_only: bool = False,
) -> str:
    """Compone, sube y marca el creativo como renderizado. Devuelve la ruta en Storage.

    Todos los anuncios llevan foto de fondo del tema (`background_photo`: escena exacta → foto
    del tema → foto ya elegida en el lote). Solo si no hay ninguna (sin proveedor ni cuota), un
    anuncio que NO la exige sale con su color de marca, y uno que sí (`photo_headline`) pasa a
    la plantilla de solo texto: el lote nunca se cae."""
    if creative.get("image_provider") == OWN_AD and creative.get("base_image_path"):
        return await place_own_ad(deps, batch, creative)
    brief = batch_brief(batch)
    user_id = UUID(batch["user_id"])
    routed: RoutedImage | None = None
    definition = deps.renderer.templates[creative["template_id"]]
    draft = draft_of(creative)
    if creative.get("image_provider") == OWN and creative.get("base_image_path"):
        routed = await own_image(deps, creative)  # la imagen que subió el usuario manda
    elif deps.images and definition.supports_image:
        routed = await background_photo(
            deps, batch, creative, draft, brief.product_name, batch_only=batch_only
        )
    if routed is None and definition.uses_image:
        await switch_to_fallback(deps, batch, creative)

    def draw(photo: RoutedImage | None, target: dict | None = None) -> bytes:
        return compose_png(
            deps.renderer,
            target or creative,
            template=template,
            brief=brief,
            market=batch["market"],
            mockup=mockup.png if mockup else None,
            bg_jpeg=photo.jpeg if photo else None,
            spine=mockup.spine if mockup else None,
            pages=mockup.pages if mockup else None,
            extras=mockup.extras if mockup else None,
        )

    brand = await load_brand(deps.storage, user_id)
    spec = deps.renderer.ratios[creative["ratio"]]

    def compose(photo: RoutedImage | None, target: dict | None = None) -> bytes:
        # Con marca guardada en Ajustes, su logo y nombre van en la esquina más tranquila DENTRO
        # de la zona segura de Meta (nunca bajo los botones de Stories/Reels).
        png = draw(photo, target)
        safe = (spec.safe_sides, spec.safe_top, spec.safe_sides, spec.safe_bottom)
        return watermark_bytes(png, brand, "PNG", safe=safe)

    png = await asyncio.to_thread(compose, routed)
    verdict = await review_visual(deps, batch, creative, png) if deps.review_visuals else None
    own = routed is not None and routed.provider == OWN  # la foto del usuario no se quita
    if verdict and verdict.photo_hurts and routed and not own and deps.images:
        # La foto no convence: se prueba OTRA foto del tema (nunca el color plano: todo anuncio
        # lleva foto de fondo) y se queda la versión que el revisor ve mejor.
        current = photo_id(routed)
        other = await deps.images.get(
            user_id=user_id,
            request=topic_request(
                creative, draft, batch["niche"], brief.product_name,
                exclude=(current,) if current else (),
            ),
        )  # fmt: skip
        if other is not None and photo_id(other) != current:
            retry = await asyncio.to_thread(compose, other)
            second = await review_visual(deps, batch, creative, retry)
            if second is not None and second.score > verdict.score:
                png, verdict, routed = retry, second, other
    if verdict is not None and verdict.score < VISUAL_MIN:
        # Se ve flojo: se prueba UNA plantilla distinta con el mismo texto y la misma foto, y se
        # queda la que el revisor ve mejor (nunca cambia el texto).
        alt = alternative_template(deps, batch, creative, has_photo=routed is not None)
        if alt is not None:
            trial = {**creative, "template_id": alt}
            trial["copy"] = (
                draft_of(creative).model_copy(update={"template_id": alt}).model_dump(mode="json")
            )
            try:
                other = await asyncio.to_thread(compose, routed, trial)
            except Exception:
                logger.warning("creativo %s: falló la plantilla %s", creative["id"], alt)
            else:
                second = await review_visual(deps, batch, trial, other)
                if second is not None and second.score > verdict.score:
                    await switch_template(deps, batch, creative, alt)
                    png, verdict = other, second
    if verdict is not None:
        notes = dict(creative.get("score_notes") or {})
        notes["visual"] = verdict.model_dump(mode="json", exclude={"photo_hurts"})
        await deps.creatives.update(creative["id"], score_notes=notes)
    path = creative_path(deps.renderer, creative, batch["user_id"], batch["id"])
    await deps.storage.upload(path, png, PNG)
    await deps.creatives.update(
        creative["id"],
        status="rendered",
        storage_path=path,
        image_provider=routed.provider if routed else None,
        image_credit=routed.credit if routed else None,
        base_image_path=routed.storage_path if routed else None,
        image_cost_usd=0 if routed is None or routed.from_cache else routed.cost_usd,
    )
    return path


OWN = "own"  # `image_provider` de una imagen subida por el usuario (va de fondo)
OWN_AD = "own_ad"  # el anuncio ES la imagen subida, tal cual (sin plantilla ni texto) + la marca


async def place_own_ad(deps: AdDeps, batch: dict, creative: dict) -> str:
    """Anuncio nuevo hecho con una imagen del usuario: el archivo del anuncio es esa imagen tal
    cual (mismo encuadre y tamaño; solo se pasa a PNG, sin metadatos) con la marca del usuario
    encima, como todos los anuncios: en la esquina más tranquila dentro de la zona segura de
    Meta. Sin plantilla, texto ni revisión visual; recomponer el lote nunca la cambia."""
    data = await deps.storage.download(creative["base_image_path"])
    brand = await load_brand(deps.storage, UUID(batch["user_id"]))
    spec = deps.renderer.ratios[creative["ratio"]]
    safe = (spec.safe_sides, spec.safe_top, spec.safe_sides, spec.safe_bottom)

    def to_png() -> bytes:
        with Image.open(io.BytesIO(data)) as im:
            out = io.BytesIO()
            im.convert("RGB").save(out, "PNG", optimize=True)
        return watermark_bytes(out.getvalue(), brand, "PNG", safe=safe)

    png = await asyncio.to_thread(to_png)
    path = creative_path(deps.renderer, creative, batch["user_id"], batch["id"])
    await deps.storage.upload(path, png, PNG)
    await deps.creatives.update(
        creative["id"], status="rendered", storage_path=path, image_cost_usd=0
    )
    return path


VISUAL_MIN = 6  # con menos, la revisión visual prueba otra plantilla
# Plantillas a probar cuando un anuncio se ve flojo, de la más robusta a la más específica.
ALTERNATIVES = ("headline_bold", "photo_headline", "question", "checklist", "how")


def alternative_template(
    deps: AdDeps, batch: dict, creative: dict, *, has_photo: bool
) -> str | None:
    """La primera plantilla distinta donde el MISMO texto cumple todas las reglas (bullets,
    largos…) y que se puede dibujar (las de foto, solo si hay foto)."""
    draft = draft_of(creative)
    brief = batch_brief(batch)
    for alt in ALTERNATIVES:
        definition = deps.renderer.templates.get(alt)
        if alt == creative["template_id"] or definition is None:
            continue
        if definition.uses_image and not has_photo:
            continue
        candidate = draft.model_copy(update={"template_id": alt})
        if not rules.check_draft(candidate, allowed_templates=[alt], brief=brief, proofs=[]):
            return alt
    return None


async def own_image(deps: AdDeps, creative: dict) -> RoutedImage | None:
    """La imagen propia recortada al formato del anuncio; si ya no está, sale sin ella."""
    path = creative["base_image_path"]
    try:
        data = await deps.storage.download(path)
        jpeg = await asyncio.to_thread(fit_image, data, creative["ratio"].replace("x", ":"))
    except Exception:
        logger.warning("creativo %s: no se pudo usar la imagen propia", creative["id"])
        return None
    return RoutedImage(jpeg=jpeg, provider=OWN, credit={}, storage_path=path)


async def review_visual(deps: AdDeps, batch: dict, creative: dict, png: bytes):
    """Revisión visual del anuncio (accesoria): si falla, el anuncio sale igual."""
    try:
        return await strategy_visual_review(
            deps.strategy,
            user_id=UUID(batch["user_id"]),
            brief=batch_brief(batch),
            png=png,
            ratio=creative["ratio"],
            template=creative["template_id"],
            copy=draft_of(creative).image.model_dump(mode="json", exclude_defaults=True),
        )
    except Exception:
        logger.warning("no se pudo revisar a ojo el creativo %s", creative["id"])
        return None


def needs_mockup(deps: AdDeps, creatives: list[dict]) -> bool:
    return any(
        deps.renderer.templates[c["template_id"]].uses_mockup
        or deps.renderer.templates[c["template_id"]].shows_product
        for c in creatives
    )


async def run_ad_render(job: dict, deps: AdDeps) -> None:
    batch = await deps.batches.get(job["batch_id"], UUID(job["user_id"]))
    payload = job.get("payload", {})
    wanted = set(payload.get("creative_ids") or [])
    states = ("planned", "error", "rendered") if payload.get("force") else ("planned", "error")
    everything = await deps.creatives.list_for_batch(batch["id"])
    todo = [c for c in everything if c["status"] in states and (not wanted or c["id"] in wanted)]
    template = await asyncio.to_thread(load_template, deps.templates_dir, batch["template_id"])
    mockup = await batch_cover(deps, batch, template) if needs_mockup(deps, todo) else None
    await deps.batches.update(batch["id"], status="rendering")
    semaphore = asyncio.Semaphore(RENDER_CONCURRENCY)
    done = failed = 0

    async def one(creative: dict) -> None:
        nonlocal done, failed
        async with semaphore:
            try:
                await render_creative(deps, batch, creative, template=template, mockup=mockup)
            except Exception:
                logger.exception("no se pudo componer el creativo %s", creative["id"])
                await deps.creatives.update(creative["id"], status=failure_status(creative))
                failed += 1
            else:
                done += 1
            await deps.jobs.update(
                job["id"],
                progress={
                    "stage": "render",
                    "done": done + failed,
                    "total": len(todo),
                    "failed": failed,
                },
            )

    await asyncio.gather(*(one(c) for c in todo))
    await photo_second_pass(deps, batch, [c["id"] for c in todo], template, mockup)
    rendered_any = done or any(c["status"] == "rendered" for c in everything)
    await deps.batches.update(batch["id"], status="ready" if rendered_any else "error")
    if todo and not done:
        raise RuntimeError("no se pudo componer ningún creativo")


async def photo_second_pass(
    deps: AdDeps,
    batch: dict,
    ids: list[str],
    template: Template,
    mockup: BatchCover | None,
) -> None:
    """Los anuncios se componen en paralelo: uno que no encontró foto nueva pudo correr antes
    de que sus hermanos tuvieran la suya. Al final se recomponen con una foto ya elegida en el
    lote (sin buscar de nuevo). Accesorio: si falla, queda como estaba."""
    if deps.images is None:
        return
    rows = {c["id"]: c for c in await deps.creatives.list_for_batch(batch["id"])}
    if not any(c.get("base_image_path") for c in rows.values()):
        return
    for creative_id in ids:
        creative = rows.get(creative_id)
        if (
            creative is None
            or creative["status"] != "rendered"
            or creative.get("image_provider")
            or not deps.renderer.templates[creative["template_id"]].supports_image
        ):
            continue
        try:
            await render_creative(
                deps, batch, creative, template=template, mockup=mockup, batch_only=True
            )
        except Exception:
            logger.warning("creativo %s: no se pudo poner una foto del lote", creative_id)


def recheck(
    creative: dict, draft: CreativeDraft, brief: AdBrief, proofs: list[AdProof], needs_proof: bool
) -> tuple[list[str], Any]:
    """Reglas de largo/contenido y semáforo (sin IA) para un copy editado a mano."""
    errors = rules.check_draft(
        draft,
        allowed_templates=[creative["template_id"]],
        brief=brief,
        proofs=proofs,
        needs_proof=needs_proof,
    )
    return errors, rules.policy_verdict(draft, brief, proofs)


# ───────────────────────── copia a Google Drive ─────────────────────────

DRIVE_CONCURRENCY = 3


async def run_ad_drive(job: dict, deps: AdDeps) -> None:
    """Copia a Drive las imágenes compuestas del lote, su CSV y los videos listos (en `videos/`
    dentro de la carpeta del lote). Storage sigue siendo la fuente."""
    from app.ads.export import build_csv, drive_folder
    from app.storage.google_drive import NotConnected

    target = deps.sync_target
    if target is None:
        raise RuntimeError("no hay destino de sincronización configurado")
    user_id = UUID(job["user_id"])
    batch = await deps.batches.get(job["batch_id"], user_id)
    brief = batch_brief(batch)
    folder = drive_folder(batch, brief.product_name)
    creatives = [
        c
        for c in await deps.creatives.list_for_batch(batch["id"])
        if c["status"] == "rendered" and c.get("storage_path")
    ]
    videos = [
        v
        for v in (await deps.videos.list_for_batch(batch["id"]) if deps.videos else [])
        if v.get("status") == "ready" and v.get("storage_path")
    ]
    total = len(creatives) + len(videos) + 1
    state = {"status": "uploading", "total": total, "uploaded": 0, "failed": 0}
    await deps.batches.update(batch["id"], drive={**state, "folder": folder})
    semaphore = asyncio.Semaphore(DRIVE_CONCURRENCY)

    async def one(c: dict) -> None:
        async with semaphore:
            try:
                data = await deps.storage.download(c["storage_path"])
                relative = f"{deps.renderer.ratios[c['ratio']].folder}/{c['filename']}"
                remote = await target.upload(user_id, f"{folder}/{relative}", data, PNG)
            except NotConnected:
                raise
            except Exception as exc:
                logger.warning("falló la subida de un creativo: %s", type(exc).__name__)
                state["failed"] += 1
                return
            await deps.creatives.update(c["id"], remote_id=remote.id, remote_url=remote.url)
            state["uploaded"] += 1

    async def video(v: dict) -> None:
        async with semaphore:
            try:
                data = await deps.storage.download(v["storage_path"])
                await target.upload(user_id, f"{folder}/videos/{v['filename']}", data, MP4)
            except NotConnected:
                raise
            except Exception as exc:
                logger.warning("falló la subida de un video: %s", type(exc).__name__)
                state["failed"] += 1
                return
            state["uploaded"] += 1

    try:
        await asyncio.gather(*(one(c) for c in creatives), *(video(v) for v in videos))
        try:
            csv = build_csv(batch["market"], creatives)
            await target.upload(user_id, f"{folder}/copys.csv", csv, "text/csv")
            state["uploaded"] += 1
        except NotConnected:
            raise
        except Exception as exc:
            logger.warning("falló la subida del CSV: %s", type(exc).__name__)
            state["failed"] += 1
    except Exception:
        await deps.batches.update(batch["id"], drive={**state, "status": "error", "folder": folder})
        raise
    status = "error" if state["failed"] else "done"
    await deps.batches.update(batch["id"], drive={**state, "status": status, "folder": folder})
    if state["failed"]:
        raise RuntimeError(f"{state['failed']} archivo(s) sin subir")


# ───────────────────────── iterar un creativo ─────────────────────────


def metrics_hint(results: list[dict]) -> dict | None:
    """Métricas del creativo que se itera, para que la IA sepa qué conservar y qué cambiar."""
    from app.ads.learning import Metrics

    if not results:
        return None
    total = Metrics()
    for r in results:
        total.add(r)
    keys = ("spend", "impressions", "clicks", "purchases", "ctr", "cpc", "cpa", "roas")
    return {k: v for k, v in total.as_dict().items() if k in keys and v is not None}


async def run_ad_iterate(job: dict, deps: AdDeps) -> None:
    """Hooks nuevos para un creativo ya probado: mismo ángulo y avatar, textos distintos.

    Los borradores nuevos entran al mismo lote (apuntando al original con `parent_creative_id`),
    con su semáforo y pre-score, y quedan listos para revisar y componer."""
    from app.ads.strategy import PlannedCreative

    user_id = UUID(job["user_id"])
    batch = await deps.batches.get(job["batch_id"], user_id)
    source = await deps.creatives.get(job["payload"]["creative_id"], user_id)
    count = int(job["payload"].get("count", 2))
    brief = batch_brief(batch)
    product_id = UUID(batch["product_id"]) if batch.get("product_id") else None
    proofs = proofs_from_rows(await deps.proofs.list(user_id, product_id))
    avatar = next(a for a in batch_avatars(batch) if a.name == source["avatar"])

    everything = await deps.creatives.list_for_batch(batch["id"])
    group = [c for c in everything if c["group_id"] == source["group_id"]]
    order = list(deps.renderer.ratios)
    ratios = sorted({c["ratio"] for c in group}, key=order.index)
    results: list[dict] = []
    if deps.results is not None:
        for c in group:
            results += await deps.results.list_for_creative(c["id"], user_id)
    draft = draft_of(source)
    hint = metrics_hint(results)
    iterate_from = {
        "angle": source["angle"],
        "image": draft.image.model_dump(mode="json"),
        "ad": draft.ad.model_dump(mode="json"),
        **({"metrics": hint} if hint else {}),
    }

    await deps.jobs.update(job["id"], progress={"stage": "copy", "done": 0, "total": 1})
    reviewed = await deps.strategy.reviewed(
        user_id=user_id,
        brief=brief,
        avatar=avatar,
        angle_id=source["angle"],
        count=count,
        proofs=proofs,
        templates=available_templates(deps, brief, proofs),
        stats=PlanStats(),
        iterate_from=iterate_from,
    )
    planned = [
        PlannedCreative(angle_id=source["angle"], avatar=avatar.name, draft=d, policy=p, score=s)
        for d, p, s in reviewed
    ]
    rows = creative_rows(
        batch, planned, ratios, taken={c["filename"] for c in everything}, parent_id=source["id"]
    )
    await deps.creatives.insert_many(rows)
    await deps.batches.update(batch["id"], status="review")
    await deps.jobs.update(job["id"], progress={"stage": "done", "creatives": len(planned)})

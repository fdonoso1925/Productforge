"""La portada real del producto principal (tal como sale en el paquete) y el lomo de su libro.

Una sola fuente para todo lo que muestra el producto fuera del PDF: los mockups del paquete, las
imágenes de los anuncios y los videos (motion graphics y Lemo). Así todos llevan el mismo diseño
que eligió el usuario: tapa «Libro editorial» o la de la plantilla, foto del tema, imagen propia
o arte, y el lomo con el título cuando la tapa es editorial.
"""

import asyncio
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.content.schemas import ItemOutline
from app.generators.base import RenderContext
from app.generators.cover import (
    art_for_piece,
    editorial_colors,
    editorial_variant,
    image_path,
    is_editorial,
    legible,
    stored_spec,
    veil_for,
)
from app.generators.cover_image import data_uri
from app.generators.epub import cover_png
from app.generators.mockups import Spine
from app.pipeline.package import cover_photo_uri
from app.templates_engine.model import load_template
from app.video.style import fonts_from

logger = logging.getLogger("productforge.cover")


def book_spine(templates_dir: Path, product: dict, title: str | None = None) -> Spine:
    """El lomo del libro de los mockups, con el título (el más corto entre el nombre del paquete
    y el de la pieza principal, para que quepa). Con la portada editorial usa sus colores; con
    las demás plantillas, el color de marca con tinta y filetes legibles."""
    template = load_template(templates_dir, product["template_id"])
    outline = product.get("outline") or {}
    names = [
        n for n in ((outline.get("main") or {}).get("title"), outline.get("product_name")) if n
    ]
    if title:  # el lomo de otra pieza (un order bump) lleva su propio título
        names = [title]
    p = template.palette
    if is_editorial(template, stored_spec(product)):
        colors = editorial_colors(p, editorial_variant(template))
        paper, ink, gold = colors["spine"], colors["ink"], colors["gold"]
    else:
        paper = p.primary
        ink, gold = legible(p.on_primary, paper, 4.5), legible(p.accent, paper, 3)
    return Spine(
        title=min(names, key=len) if names else (product.get("title") or ""),
        paper=paper,
        ink=ink,
        gold=gold,
        font=str(fonts_from(template, templates_dir).heading),
    )


async def product_cover_png(
    product: dict,
    user_id: UUID,
    *,
    templates_dir: Path,
    storage: Any,
    images: Any = None,
    width: int = 900,
    role: str = "main",
    order: int = 0,
) -> bytes:
    """PNG de la portada de una pieza (por defecto la principal) con su diseño (arte, imagen
    propia, foto del tema, tapa editorial), igual que en el paquete. `images` = ImageRouter para
    la foto del tema (None = sin foto)."""
    template = await asyncio.to_thread(load_template, templates_dir, product["template_id"])
    spec = stored_spec(product)
    outline = product.get("outline") or {}
    group = {"main": [outline.get("main") or {}], "order_bump": outline.get("order_bumps") or []}
    group["bonus"] = outline.get("bonuses") or []
    pieces = group.get(role) or [{}]
    main = pieces[order] if 0 <= order < len(pieces) else {}
    title = main.get("title") or product.get("title") or outline.get("product_name") or "Producto"
    promise = main.get("promise") or ""
    fields: dict = {}
    if spec.image_id is not None:
        try:
            raw = await storage.download(image_path(user_id, spec.image_id))
            fields = {
                "cover_image": data_uri(raw),
                "cover_veil": await asyncio.to_thread(veil_for, raw, template),
            }
        except Exception:
            logger.warning("portada: no se pudo cargar la imagen propia; se usa el arte")
    if not fields:
        _, art = art_for_piece(spec, product, template, role, order)
        fields = {"cover_art": art}
    if main.get("cover_photo"):
        # La misma foto del tema que lleva la portada del paquete (si el outline la pidió).
        try:
            item = ItemOutline.model_validate(main)
        except ValidationError:
            item = None
        photo = (
            await cover_photo_uri(images, user_id, item, product.get("niche") or "") if item else ""
        )
        if photo:
            fields["cover_photo"] = photo
    if spec.design == "editorial":
        fields["cover_design"] = "editorial"
    ctx = RenderContext(
        market=product["market"],
        role=role,
        slug="mockup",
        product_name=outline.get("product_name") or title,
        promise=promise,
        **fields,
    )
    cover = {"title": title, "subtitle": promise[:140]}
    return await asyncio.to_thread(cover_png, template, ctx, cover, width)

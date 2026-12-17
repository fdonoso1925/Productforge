"""Fotos de ambiente para las imágenes de venta (Hotmart, order bumps, mockups en escena).

La escena sale del outline: la foto de portada que pidió la pieza (`cover_photo`) o, si no tiene
(la mayoría de los order bumps), la del producto principal. Se busca con el mismo `ImageRouter`
de los anuncios (Pixabay gratis, caché, tope diario y el curador que descarta fotos ajenas al
tema) en formato 1:1.

Cada imagen muestra una foto DISTINTA: se excluyen la de la portada (ya se ve dentro del producto)
y las que ya usan las demás imágenes del mismo producto, anotadas en
`<user>/<product>/hotmart/photos.json` ({clave: id de la foto}). Sin proveedor, sin cuota o sin
resultados: None, y la imagen sale con el fondo de color de siempre.
"""

import asyncio
import json
import logging
from typing import Any
from uuid import UUID

from app.ads import rules as ad_rules
from app.ads.images.base import ImageRequest

logger = logging.getLogger("productforge.scene_photos")

ASPECT = "1:1"
# Elegir una foto lee y escribe `photos.json`: si se crean varias imágenes a la vez, cada una
# vería la lista sin las demás y repetirían foto. Un candado por producto las pone en fila.
_LOCKS: dict[str, asyncio.Lock] = {}


def _lock(user_id: UUID | str, product_id: UUID | str) -> asyncio.Lock:
    return _LOCKS.setdefault(f"{user_id}/{product_id}", asyncio.Lock())


def photos_path(user_id: UUID | str, product_id: UUID | str) -> str:
    return f"{user_id}/{product_id}/hotmart/photos.json"


def piece_spec(product: dict, role: str, order: int) -> tuple[dict | None, str]:
    """(escena, título) de la pieza; sin escena propia, la del principal."""
    outline = product.get("outline") or {}
    main = outline.get("main") or {}
    piece = main
    if role == "order_bump":
        bumps = outline.get("order_bumps") or []
        piece = bumps[order] if 0 <= order < len(bumps) else {}
    spec = piece.get("cover_photo") or main.get("cover_photo")
    if not spec or not spec.get("scene") or not [k for k in spec.get("keywords") or [] if k]:
        return None, piece.get("title") or ""
    return spec, piece.get("title") or ""


def _request(spec: dict, niche: str, *, aspect: str, curate: bool, context: str, exclude=()):
    return ImageRequest(
        prompt=spec["scene"],
        keywords=tuple(k for k in spec.get("keywords") or [] if k.strip())[:3],
        aspect=aspect,
        sensitive=ad_rules.is_sensitive(niche),
        curate=curate,
        context=context,
        exclude=tuple(sorted(exclude)),
    )


async def _cover_ids(router: Any, user_id: UUID, product: dict) -> set[str]:
    """Las fotos que ya se ven en las portadas (la del principal y las de cada pieza)."""
    outline = product.get("outline") or {}
    pieces = [outline.get("main") or {}, *(outline.get("order_bumps") or [])]
    ids: set[str] = set()
    for piece in pieces:
        spec = piece.get("cover_photo")
        if not spec or not spec.get("scene"):
            continue
        for curate in (True, False):  # la portada se pudo buscar con o sin curador
            request = _request(
                spec,
                product.get("niche") or "",
                aspect="16:9",
                curate=curate,
                context=f"cover of «{piece.get('title')}»: {piece.get('promise')}",
            )
            credit = await router.peek(user_id=user_id, request=request)
            if credit and credit.get("id") is not None:
                ids.add(str(credit["id"]))
    return ids


async def scene_photo(
    services: Any, product: dict, user_id: UUID, *, key: str, role: str = "main", order: int = 0
) -> bytes | None:
    """La foto de ambiente para la imagen `key` («main», «bump-0»…, «mockups»)."""
    router = getattr(services, "ad_images", None)
    storage = services.storage
    if router is None or not router.active():
        return None
    spec, title = piece_spec(product, role, order)
    if spec is None:
        return None
    async with _lock(user_id, product["id"]):
        return await _choose(router, storage, product, user_id, key, spec, title)


async def _choose(router, storage, product, user_id, key, spec, title) -> bytes | None:
    path = photos_path(user_id, product["id"])
    try:
        used: dict[str, str] = json.loads(await storage.download(path))
    except Exception:
        used = {}
    exclude = {v for k, v in used.items() if k != key} | await _cover_ids(router, user_id, product)
    request = _request(
        spec,
        product.get("niche") or "",
        aspect=ASPECT,
        curate=True,
        context=f"background photo behind the product «{title}» on its sales image",
        exclude=exclude,
    )
    try:
        image = await router.get(user_id=user_id, request=request)
    except Exception:
        logger.warning("no se pudo traer la foto de ambiente %s", key)
        return None
    if image is None:
        return None
    photo_id = (image.credit or {}).get("id")
    if photo_id is not None and used.get(key) != str(photo_id):
        used[key] = str(photo_id)
        try:
            await storage.upload(path, json.dumps(used).encode(), "application/json")
        except Exception:
            logger.warning("no se pudo anotar la foto usada en %s", key)
    return image.jpeg

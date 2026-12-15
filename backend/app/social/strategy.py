"""La IA escribe las publicaciones: imágenes y carruseles en una llamada por tipo, y un reel por
llamada (su guion es un schema grande). Reutiliza `ContentService._call` (salida validada, reintento
con los errores como feedback, costo en `ai_usage`) con el system prompt propio del módulo."""

import logging
from uuid import UUID

from pydantic import BaseModel

from app.ads import rules as ad_rules
from app.ads.schemas import AdBrief
from app.ads.strategy import brief_data
from app.content.engines import ContentService
from app.social import rules
from app.social.schemas import CarouselPost, CarouselPosts, ImagePost, ImagePosts, ReelPost

logger = logging.getLogger("productforge.social")

# Una de cada tres publicaciones presenta el producto; el resto aporta valor del nicho.
SALE_EVERY = 3


def purposes(total: int) -> list[str]:
    """El propósito de cada publicación, en orden: la mayoría de valor y una de cada tres de venta
    (al menos una si hay dos o más). Determinista: el mismo pedido da el mismo reparto."""
    sales = max(1, total // SALE_EVERY) if total >= 2 else 0
    out = ["value"] * total
    if sales:
        step = total / sales
        for i in range(sales):
            out[min(total - 1, round(step * (i + 1)) - 1)] = "sale"
    return out


def split_purposes(counts: dict[str, int]) -> dict[str, list[str]]:
    """Reparte los propósitos entre los tipos sin que todas las de venta caigan en uno: se
    intercalan imagen, carrusel y reel y se asigna en ese orden."""
    order: list[str] = []
    left = {k: counts.get(k, 0) for k in ("image", "carousel", "reel")}
    while any(left.values()):
        for kind in ("image", "carousel", "reel"):
            if left[kind]:
                order.append(kind)
                left[kind] -= 1
    out: dict[str, list[str]] = {k: [] for k in ("image", "carousel", "reel")}
    for kind, purpose in zip(order, purposes(len(order)), strict=True):
        out[kind].append(purpose)
    return out


class SocialService:
    def __init__(self, content: ContentService) -> None:
        self.content = content

    async def _call(self, *, user_id: UUID, brief: AdBrief, task: str, data: dict, schema, check,
                    max_tokens: int):  # fmt: skip
        return await self.content._call(
            user_id=user_id,
            product_id=None,
            market=brief.market,
            task=task,
            data=data,
            schema=schema,
            model=self.content.config.model_content,
            max_tokens=max_tokens,
            check=check,
            system=self.content.prompts.social_system(brief.market),
        )

    def _data(self, brief: AdBrief, wanted: list[str], avoid: list[str]) -> dict:
        return {
            "brief": brief_data(brief),
            "purposes": wanted,
            "avoid_topics": avoid,
        }

    @staticmethod
    def _purpose_errors(posts: list, wanted: list[str]) -> list[str]:
        if len(posts) != len(wanted):
            return [f"Se pidieron exactamente {len(wanted)} publicaciones (hay {len(posts)})."]
        return [
            f"posts[{i}].purpose debe ser «{w}» (purposes[{i}])."
            for i, (p, w) in enumerate(zip(posts, wanted, strict=True))
            if p.purpose != w
        ]

    async def images(
        self, *, user_id: UUID, brief: AdBrief, wanted: list[str], avoid: list[str]
    ) -> list[ImagePost]:
        if not wanted:
            return []

        def check(result: ImagePosts) -> list[str]:
            errors = self._purpose_errors(result.posts, wanted)
            for i, post in enumerate(result.posts):
                errors += [f"posts[{i}]: {e}" for e in rules.errors_for("image", post, brief)]
            return errors

        data = self._data(brief, wanted, avoid) | {
            "allowed_templates": {
                "value": list(rules.VALUE_TEMPLATES),
                "sale": list(rules.SALE_TEMPLATES),
            }
        }
        result = await self._call(
            user_id=user_id,
            brief=brief,
            task=self.content.prompts.render(
                brief.market,
                "social/image",
                count=len(wanted),
                headline_words=ad_rules.IMAGE_HEADLINE_WORDS,
                sub_words=ad_rules.IMAGE_SUB_WORDS,
            ),
            data=data,
            schema=ImagePosts,
            check=check,
            max_tokens=4_000 + 1_500 * len(wanted),
        )
        return result.posts

    async def carousels(
        self, *, user_id: UUID, brief: AdBrief, wanted: list[str], avoid: list[str]
    ) -> list[CarouselPost]:
        if not wanted:
            return []

        def check(result: CarouselPosts) -> list[str]:
            errors = self._purpose_errors(result.posts, wanted)
            for i, post in enumerate(result.posts):
                errors += [f"posts[{i}]: {e}" for e in rules.errors_for("carousel", post, brief)]
            return errors

        result = await self._call(
            user_id=user_id,
            brief=brief,
            task=self.content.prompts.render(brief.market, "social/carousel", count=len(wanted)),
            data=self._data(brief, wanted, avoid),
            schema=CarouselPosts,
            check=check,
            max_tokens=4_000 + 2_000 * len(wanted),
        )
        return result.posts

    async def reel(
        self, *, user_id: UUID, brief: AdBrief, purpose: str, avoid: list[str]
    ) -> ReelPost:
        def check(post: ReelPost) -> list[str]:
            errors = rules.errors_for("reel", post, brief)
            if post.purpose != purpose:
                errors.append(f"purpose debe ser «{purpose}».")
            return errors

        data: dict = {"brief": brief_data(brief), "purpose": purpose, "avoid_topics": avoid}
        return await self._call(
            user_id=user_id,
            brief=brief,
            task=self.content.prompts.render(brief.market, "social/reel", purpose=purpose),
            data=data,
            schema=ReelPost,
            check=check,
            max_tokens=5_000,
        )

    async def plan(
        self, *, user_id: UUID, brief: AdBrief, counts: dict[str, int]
    ) -> list[tuple[str, BaseModel]]:
        """Todas las publicaciones pedidas, en orden (imágenes, carruseles, reels), sin repetir
        temas: cada llamada recibe los temas ya usados.

        Se piden de a `CHUNK` (menos texto por llamada: es más fácil que todas pasen las reglas) y
        un grupo que no logra pasarlas tras sus reintentos se salta sin tumbar a los demás: el
        conjunto sale con menos publicaciones. Solo si no queda ninguna, falla."""
        wanted = split_purposes(counts)
        out: list[tuple[str, BaseModel]] = []
        avoid: list[str] = []
        failure: Exception | None = None

        async def run(kind: str, call) -> None:
            nonlocal failure
            try:
                made = await call()
            except Exception as exc:  # reglas imposibles, salida inválida, IA caída…
                logger.warning("publicaciones: falló un grupo de %s: %s", kind, type(exc).__name__)
                failure = exc
                return
            for post in made if isinstance(made, list) else [made]:
                out.append((kind, post))
                avoid.append(post.topic)

        for group in chunks(wanted["image"]):
            await run("image", lambda g=group: self.images(
                user_id=user_id, brief=brief, wanted=g, avoid=list(avoid)))  # fmt: skip
        for group in chunks(wanted["carousel"]):
            await run("carousel", lambda g=group: self.carousels(
                user_id=user_id, brief=brief, wanted=g, avoid=list(avoid)))  # fmt: skip
        for purpose in wanted["reel"]:
            await run("reel", lambda p=purpose: self.reel(
                user_id=user_id, brief=brief, purpose=p, avoid=list(avoid)))  # fmt: skip
        if not out and failure is not None:
            raise failure
        return out


def chunks(items: list[str], size: int = 3) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]

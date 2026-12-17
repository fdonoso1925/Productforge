"""Motor de la página de ventas: analiza una página modelo y escribe la nuestra.

Reutiliza `ContentService._call` (salida validada con Pydantic, reintento con los errores como
feedback, costo en `ai_usage`) con el system prompt propio de `prompts/<mercado>/pages/`. El texto
de la página ajena y los datos del usuario viajan como dato delimitado, nunca como instrucción.
"""

import logging
from dataclasses import dataclass
from uuid import UUID

from app.ads import rules as ad_rules
from app.content.engines import ContentService
from app.content.schemas import Market
from app.pages import rules, similarity
from app.pages.schemas import (
    PageBrief,
    PageContent,
    PageDraft,
    PageMedia,
    PageProof,
    PageReference,
    PageTeardownAnalysis,
    SimilarityReport,
    draft_to_content,
    to_reference,
)

MAX_TOKENS = 16_000
MEDIA_MAX_TOKENS = 4_000
# En el último intento el parecido deja de ser motivo de rechazo: el informe llega al usuario.
SIMILARITY_ATTEMPTS = 2

logger = logging.getLogger("productforge.pages")


def brief_data(brief: PageBrief) -> dict:
    data = brief.model_dump(exclude={"market"})
    return {k: v for k, v in data.items() if v not in ("", [], None)}


def revalidate(
    content: PageContent,
    brief: PageBrief,
    proofs: list[PageProof],
    known: list[int] | None,
    brands: list[str],
) -> tuple[list[str], SimilarityReport]:
    """Reglas de honestidad y parecido con la página modelo, sin IA (generación y edición)."""
    blank = content.offer.model_copy(
        update={"price_text": "", "base_price": "", "guarantee": "", "urgency": ""}
    )
    errors = rules.check_content(content.model_copy(update={"offer": blank}), brief, proofs)
    errors += rules.media_errors(content)
    report = similarity.check(
        content, known or [], brands, own_text=f"{brief.product_name} {brief.niche}"
    )
    return errors, report


def similarity_errors(report: SimilarityReport) -> list[str]:
    if report.level != "block":
        return []
    where = ", ".join(f.path for f in report.fields[:5]) or "varias secciones"
    out = [
        f"El texto se parece demasiado a la página modelo ({where}). Reescríbelo desde cero con "
        "otras palabras y otra estructura de frases; no sigas sus frases."
    ]
    if report.brands:
        out.append(f"No uses estos nombres de la página modelo: {', '.join(report.brands)}.")
    return out


@dataclass
class PageService:
    content: ContentService

    async def teardown(
        self, *, user_id: UUID, market: Market, page: dict, source_url: str | None
    ) -> tuple[PageReference, bool]:
        analysis = await self.content._call(
            user_id=user_id,
            product_id=None,
            market=market,
            task=self.content.prompts.render(market, "pages/teardown"),
            data={"page": page},
            schema=PageTeardownAnalysis,
            model=self.content.config.model_outline,
            max_tokens=6_000,
            check=lambda _: [],
            system=self.content.prompts.pages_system(market),
        )
        return to_reference(analysis, source_url), analysis.is_sales_page

    def angles(self, brief: PageBrief, proofs: list[PageProof]) -> dict[str, dict]:
        library = self.content.prompts.angle_library(brief.market)
        available = ad_rules.available_angles(
            library,
            has_proofs=bool(proofs),
            has_price=bool(brief.price_text.strip()),
            real_urgency=bool(brief.real_urgency.strip()),
        )
        keep = ("name", "description", "when")
        return {i: {k: v for k, v in a.items() if k in keep} for i, a in available.items()}

    async def write(
        self,
        *,
        user_id: UUID,
        brief: PageBrief,
        proofs: list[PageProof],
        reference: PageReference | None = None,
        known: list[int] | None = None,
    ) -> tuple[PageContent, SimilarityReport]:
        brands = reference.brand_terms if reference else []
        attempts = 0

        def check(draft: PageDraft) -> list[str]:
            nonlocal attempts
            attempts += 1
            errors, report = revalidate(draft_to_content(draft), brief, proofs, known, brands)
            if attempts <= SIMILARITY_ATTEMPTS:
                errors += similarity_errors(report)
            return errors

        data: dict = {
            "brief": brief_data(brief),
            "angles": self.angles(brief, proofs),
            "proofs": [p.model_dump(exclude_none=True) for p in proofs],
        }
        if reference is not None:
            data["reference_teardown"] = reference.model_dump(exclude={"source_url"})
        system = self.content.prompts.pages_system(brief.market)
        written = await self.content._call(
            user_id=user_id,
            product_id=None,
            market=brief.market,
            task=self.content.prompts.render(brief.market, "pages/page"),
            data=data,
            schema=PageDraft,
            model=self.content.config.model_content,
            max_tokens=MAX_TOKENS,
            check=check,
            system=system,
        )
        media = await self.media(user_id=user_id, brief=brief, draft=written, system=system)
        final = rules.finalize(draft_to_content(written, media), brief, proofs)
        _, report = revalidate(final, brief, proofs, known, brands)
        return final, report

    async def media(
        self, *, user_id: UUID, brief: PageBrief, draft: PageDraft, system: str
    ) -> PageMedia | None:
        """Fotos e infografía de la página ya escrita (segunda llamada, corta). Son un extra: si
        la IA no las logra, la página sale igual, con la infografía de sus etapas."""

        def check(media: PageMedia) -> list[str]:
            return rules.media_errors(draft_to_content(draft, media), required=True)

        page = {
            "headline": draft.hero.headline,
            "problem": draft.problem.model_dump(),
            "solution": draft.solution.model_dump(),
            "journey": [step.model_dump() for step in draft.journey],
        }
        data = {
            "brief": {
                k: v
                for k, v in brief_data(brief).items()
                if k in ("niche", "product_name", "audience", "promise", "problem")
            },
            "page": page,
        }
        try:
            return await self.content._call(
                user_id=user_id,
                product_id=None,
                market=brief.market,
                task=self.content.prompts.render(brief.market, "pages/media"),
                data=data,
                schema=PageMedia,
                model=self.content.config.model_content,
                max_tokens=MEDIA_MAX_TOKENS,
                check=check,
                system=system,
            )
        except Exception:
            logger.warning("página: no se pudieron describir las fotos ni la infografía")
            return None

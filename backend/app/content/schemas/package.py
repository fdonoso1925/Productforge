"""Schemas del paquete: problema, outline y ficha comercial.

Las restricciones de negocio que cruzan piezas (formatos distintos, cantidades) se
verifican en `app.content.rules`, no aquí: así el schema que ve la IA queda simple y
el error se le devuelve como feedback concreto.
"""

from pydantic import BaseModel, Field, field_validator

from app.content.schemas.common import BONUS_FORMATS, Format, Market, Role
from app.content.schemas.formats import PhotoSpec
from app.content.schemas.reference import SalesReference

MAX_ORDER_BUMPS_FOR_EXTRAS = 3


class Problem(BaseModel):
    title: str = Field(description="Problema puntual y específico, no un tema amplio")
    audience: str = Field(description="Público exacto")
    pain: str = Field(description="Dolor principal")
    promised_result: str = Field(description="Resultado prometido, concreto y medible")
    timeframe: str = Field(description="Plazo para lograr el resultado")
    why_pay: str = Field(description="Por qué alguien pagaría por esto")
    urgency: int = Field(ge=1, le=5, description="Nivel de urgencia de 1 a 5")
    # La IA recomienda el formato del producto principal según el nicho y el comprador; el
    # asistente lo deja preseleccionado y el usuario decide. Opcional: los problemas guardados
    # antes de esta función (o escritos a mano) no lo traen.
    recommended_format: Format | None = Field(
        default=None, description="Formato recomendado para el producto principal"
    )
    format_reason: str = Field(
        default="", max_length=300, description="Por qué ese formato, en una frase"
    )


class ProblemProposals(BaseModel):
    problems: list[Problem]


class PackageRequest(BaseModel):
    """Lo que el usuario eligió en el wizard. Campos libres con límite de longitud."""

    niche: str = Field(min_length=2, max_length=120)
    problem: Problem
    market: Market = "pt-BR"
    main_format: Format
    tone: str | None = Field(default=None, max_length=200)
    audience_override: str | None = Field(default=None, max_length=300)
    # Resumen de una página de ventas que sirve de inspiración (nunca de texto a copiar).
    reference: SalesReference | None = None
    # Otros formatos que el usuario quiere SÍ o SÍ en el paquete (como order bump o bonus).
    extra_formats: list[Format] = Field(default_factory=list, max_length=5)

    @field_validator("extra_formats")
    @classmethod
    def _extras_fit(cls, value: list[Format], info) -> list[Format]:
        if len(set(value)) != len(value):
            raise ValueError("los formatos extra no se pueden repetir")
        main = info.data.get("main_format")
        if main is not None and main in value:
            raise ValueError("el formato principal no puede ir también como extra")
        # Los formatos pesados solo caben como order bump (3 como máximo).
        if sum(1 for f in value if f not in BONUS_FORMATS) > MAX_ORDER_BUMPS_FOR_EXTRAS:
            raise ValueError(
                "como máximo 3 formatos extra que no sean livianos (solo caben como order bump)"
            )
        return value


class ItemOutline(BaseModel):
    role: Role
    format: Format
    title: str
    promise: str = Field(
        description="Qué problema concreto resuelve y en cuánto tiempo, en una frase"
    )
    objection_addressed: str | None = Field(
        default=None, description="Solo bonus: la objeción que elimina"
    )
    table_of_contents: list[str] = Field(description="Índice: secciones o bloques en orden")
    estimated_pages: int = Field(ge=1, le=60)
    related_items: list[str] = Field(
        default_factory=list, description="Títulos de otras piezas del paquete que esta cita"
    )
    cover_photo: PhotoSpec | None = Field(
        default=None,
        description="Foto del tema para la tapa del libro de la portada, solo si el nicho se "
        "presta a una imagen concreta (cocina, mascotas, bebés, ejercicio, plantas…); si no, null",
    )


class PackageOutline(BaseModel):
    product_name: str
    main: ItemOutline
    order_bumps: list[ItemOutline]
    bonuses: list[ItemOutline]

    def items(self) -> list[ItemOutline]:
        return [self.main, *self.order_bumps, *self.bonuses]


class PriceRange(BaseModel):
    min: float
    max: float


class BumpOffer(BaseModel):
    title: str
    price: float
    checkout_text: str = Field(description="Texto del order bump en el checkout")


class BonusValue(BaseModel):
    title: str
    perceived_value: float


class CommercialSheet(BaseModel):
    product_name: str
    alternative_names: list[str] = Field(description="Exactamente 3 alternativas")
    headline: str
    subheadline: str
    currency: str
    main_price: PriceRange
    order_bumps: list[BumpOffer]
    bonuses: list[BonusValue]
    short_description: str = Field(description="Descripción corta para Hotmart / Kiwify")
    benefit_bullets: list[str]
    ad_hooks: list[str] = Field(description="Exactamente 3 hooks para anuncios")


class AdaptedPackage(BaseModel):
    """Paquete adaptado (no traducido) a otro mercado: nicho, problema y outline."""

    niche: str = Field(description="Nombre del nicho en el idioma del mercado destino")
    problem: Problem
    outline: PackageOutline

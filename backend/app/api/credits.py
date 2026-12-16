"""Créditos de la API de Claude: el usuario anota el saldo que ve en la consola y sus recargas.

La API de Anthropic no tiene un endpoint de saldo, así que lo que queda se calcula restando el
costo registrado en `ai_usage` desde el último saldo anotado (el frontend lo lee con RLS).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth import CurrentUser, get_current_user
from app.deps import ServicesDep
from app.security import work_rate_limit

router = APIRouter(prefix="/ai-credits")
User = Annotated[CurrentUser, Depends(get_current_user)]


class CreditIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["balance", "topup"]
    amount_usd: Decimal = Field(ge=0, le=1_000_000, max_digits=12, decimal_places=2)
    at: datetime | None = None  # nulo = ahora
    note: str | None = Field(default=None, max_length=200)

    @field_validator("at")
    @classmethod
    def _valid_at(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("la fecha debe llevar zona horaria")
        now = datetime.now(UTC)
        if value > now + timedelta(minutes=5):
            raise ValueError("la fecha no puede ser futura")
        if value < now - timedelta(days=730):
            raise ValueError("la fecha es demasiado antigua")
        return value

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class CreditOut(BaseModel):
    id: int
    kind: str
    amount_usd: float
    at: str
    note: str | None = None


MISSING = "Falta aplicar la migración de créditos (tabla ai_credits) en Supabase."


def repo(services):
    if services.credits is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "créditos no disponibles")
    return services.credits


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(work_rate_limit)])
async def add_credit(body: CreditIn, user: User, services: ServicesDep) -> CreditOut:
    """Anota el saldo actual de la consola (`balance`) o una recarga (`topup`)."""
    at = (body.at or datetime.now(UTC)).astimezone(UTC).isoformat()
    try:
        row = await repo(services).add(
            user.id, kind=body.kind, amount_usd=str(body.amount_usd), at=at, note=body.note
        )
    except httpx.HTTPStatusError as e:
        if e.response.status_code == status.HTTP_404_NOT_FOUND:  # tabla sin crear
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, MISSING) from None
        raise
    return CreditOut(
        id=row["id"],
        kind=row["kind"],
        amount_usd=float(row["amount_usd"]),
        at=row["at"],
        note=row.get("note"),
    )


@router.delete("/{credit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credit(credit_id: int, user: User, services: ServicesDep) -> None:
    if not await repo(services).delete(credit_id, user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "registro no encontrado")

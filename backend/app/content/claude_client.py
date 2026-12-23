"""Única puerta a la API de Claude. Solo se usa desde el backend.

Todas las llamadas piden salida estructurada validada con Pydantic. Se usa streaming
siempre: el producto principal puede superar las 30k palabras de salida y una
llamada sin streaming se arriesga al timeout HTTP.
"""

import asyncio
import base64
import logging
import time
from dataclasses import dataclass
from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger("productforge.llm")

# USD por millón de tokens: (input, output, lectura de caché). Escritura de caché = 1.25x input.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-6": (4.0, 20.0, 0.20),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10),
    # Modelos anteriores: respaldo automático (fallback) si el actual rechaza una petición.
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-opus-5": (5.0, 25.0, 0.50),
    "claude-sonnet-5": (2.0, 10.0, 0.20),
    "claude-opus-4-8": (5.0, 25.0, 0.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
# Reintenta en el servidor con el modelo recomendado si un clasificador rechaza la petición.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


# Una respuesta larga (el principal: 6 minutos o más de streaming) puede cortarse por la red a
# mitad de camino. El SDK reintenta al abrir la conexión, pero no un corte en pleno stream:
# se repite la llamada completa unas pocas veces antes de dar el error.
STREAM_RETRIES = 2
STREAM_RETRY_WAIT = 5.0  # segundos, multiplicado por el número de intento
_NETWORK = {"TransportError", "NetworkError", "ReadError", "RemoteProtocolError", "ReadTimeout"}
_HTTP_LIBS = {"httpx", "httpx2", "httpcore", "httpcore2"}


def transient(exc: BaseException) -> bool:
    """¿Es un corte de red o un error del servidor que vale la pena reintentar?"""
    if isinstance(exc, anthropic.APIConnectionError):
        return True
    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code >= 500
    return any(
        cls.__name__ in _NETWORK and cls.__module__.split(".")[0] in _HTTP_LIBS
        for cls in type(exc).__mro__
    )


class LLMError(Exception):
    """Error de generación que no se arregla reintentando la misma petición."""


class LLMRefusal(LLMError):
    pass


class LLMTruncated(LLMError):
    pass


class LLMInvalidOutput(LLMError):
    pass


@dataclass(frozen=True)
class CallUsage:
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int

    @property
    def cost_usd(self) -> float:
        price_in, price_out, price_cache = PRICES.get(self.model, PRICES["claude-opus-5-6"])
        return (
            self.input_tokens * price_in
            + self.cache_write_tokens * price_in * 1.25
            + self.cache_read_tokens * price_cache
            + self.output_tokens * price_out
        ) / 1_000_000


def _image_block(data: bytes) -> dict:
    media = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": media, "data": base64.b64encode(data).decode()},
    }


class StructuredLLM(Protocol):
    async def structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        model: str,
        max_tokens: int,
        effort: str,
        images: list[bytes] | None = None,
    ) -> tuple[T, CallUsage]: ...


class ClaudeClient:
    def __init__(self, api_key: str = "", max_retries: int = 3) -> None:
        # Sin api_key explícita, el SDK resuelve ANTHROPIC_API_KEY u otra credencial del entorno.
        kwargs: dict = {"max_retries": max_retries}
        if api_key:
            kwargs["api_key"] = api_key
        self._client = anthropic.AsyncAnthropic(**kwargs)

    async def structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        model: str,
        max_tokens: int,
        effort: str,
        images: list[bytes] | None = None,
    ) -> tuple[T, CallUsage]:
        """`images`: PNG o JPEG que la IA debe MIRAR (p. ej. el anuncio terminado)."""
        started = time.monotonic()
        content: str | list[dict] = user
        if images:
            content = [*[_image_block(i) for i in images], {"type": "text", "text": user}]
        attempt = 0
        while True:
            try:
                async with self._client.beta.messages.stream(
                    model=model,
                    max_tokens=max_tokens,
                    # El system prompt de cada mercado es fijo: se cachea entre llamadas.
                    system=[
                        {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                    ],
                    messages=[{"role": "user", "content": content}],
                    output_format=schema,
                    output_config={"effort": effort},
                    betas=[FALLBACK_BETA],
                    fallbacks="default",
                ) as stream:
                    message = await stream.get_final_message()
                break
            except ValidationError as exc:
                raise LLMInvalidOutput(_short_errors(exc)) from exc
            except Exception as exc:
                if attempt >= STREAM_RETRIES or not transient(exc):
                    raise
                attempt += 1
                logger.warning(
                    "corte de red con %s tras %.0fs (%s); reintento %d de %d",
                    model,
                    time.monotonic() - started,
                    type(exc).__name__,
                    attempt,
                    STREAM_RETRIES,
                )
                await asyncio.sleep(STREAM_RETRY_WAIT * attempt)

        usage = CallUsage(
            model=message.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            cache_read_tokens=message.usage.cache_read_input_tokens or 0,
            cache_write_tokens=message.usage.cache_creation_input_tokens or 0,
        )
        # Solo números: sirve para comprobar que el caché lee (cache_read > 0) y ver dónde se va
        # el tiempo. Nada de prompts ni contenido en los logs.
        logger.info(
            "llamada %s: %.1fs, entrada=%d, caché leído=%d, caché escrito=%d, salida=%d, stop=%s",
            usage.model,
            time.monotonic() - started,
            usage.input_tokens,
            usage.cache_read_tokens,
            usage.cache_write_tokens,
            usage.output_tokens,
            message.stop_reason,
        )
        if message.stop_reason == "refusal":
            category = getattr(message.stop_details, "category", None)
            raise LLMRefusal(f"la IA rechazó la petición (categoría: {category})")
        if message.stop_reason == "max_tokens":
            raise LLMTruncated(f"la respuesta superó max_tokens={max_tokens}")
        if message.stop_reason == "schema_enforcement_failed":
            # Modelos 5.6: la salida nunca calzó con el schema. Se descarta y se vuelve a pedir.
            raise LLMInvalidOutput("la IA no logró ajustarse al schema")
        if message.parsed_output is None:
            raise LLMInvalidOutput("la respuesta no trajo salida estructurada")
        return message.parsed_output, usage


def _short_errors(exc: ValidationError, limit: int = 10) -> str:
    parts = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:limit]]
    return "; ".join(parts)

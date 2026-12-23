import asyncio
from types import SimpleNamespace

import pytest

from app.ads.images.curator import MODEL
from app.config import Settings
from app.content.claude_client import (
    PRICES,
    CallUsage,
    ClaudeClient,
    LLMInvalidOutput,
    LLMRefusal,
    LLMTruncated,
)
from app.content.schemas import ProblemProposals
from tests.fakes import make_problem


def test_cost_uses_model_prices() -> None:
    usage = CallUsage("claude-opus-5-6", 1_000_000, 1_000_000, 1_000_000, 1_000_000)
    # 4 input + 5 escritura (1.25x) + 0.20 lectura + 20 output
    assert usage.cost_usd == pytest.approx(29.20)


def test_every_configured_model_has_its_own_price() -> None:
    # Un modelo sin precio se cobraría como Opus y el costo mostrado sería falso.
    for name in ("claude_model_outline", "claude_model_content", "claude_model_secondary"):
        assert Settings.model_fields[name].default in PRICES
    assert MODEL in PRICES


class FakeStream:
    def __init__(self, message):
        self.message = message
        self.kwargs = None

    def __call__(self, **kwargs):
        self.kwargs = kwargs
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get_final_message(self):
        return self.message


def fake_message(stop_reason: str, parsed=None):
    usage = SimpleNamespace(
        input_tokens=10,
        output_tokens=20,
        cache_read_input_tokens=None,
        cache_creation_input_tokens=5,
    )
    return SimpleNamespace(
        model="claude-opus-5-6",
        usage=usage,
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category="cyber"),
        parsed_output=parsed,
    )


def call(message):
    client = ClaudeClient(api_key="test-key")
    stream = FakeStream(message)
    client._client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    result = asyncio.run(
        client.structured(
            system="s",
            user="u",
            schema=ProblemProposals,
            model="claude-opus-5-6",
            max_tokens=100,
            effort="high",
        )
    )
    return result, stream.kwargs


def test_success_returns_parsed_and_usage_and_sends_expected_params() -> None:
    parsed = ProblemProposals(problems=[make_problem()])
    (result, usage), kwargs = call(fake_message("end_turn", parsed))
    assert result is parsed
    assert usage.cache_read_tokens == 0 and usage.cache_write_tokens == 5
    assert kwargs["output_format"] is ProblemProposals
    assert kwargs["output_config"] == {"effort": "high"}
    assert kwargs["fallbacks"] == "default"
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_refusal_raises() -> None:
    with pytest.raises(LLMRefusal, match="cyber"):
        call(fake_message("refusal"))


def test_truncation_raises() -> None:
    with pytest.raises(LLMTruncated):
        call(fake_message("max_tokens"))


def test_schema_enforcement_failure_is_an_invalid_output() -> None:
    # Aunque traiga algo que parezca válido: esa respuesta se descarta y el motor reintenta.
    with pytest.raises(LLMInvalidOutput, match="schema"):
        call(fake_message("schema_enforcement_failed", ProblemProposals(problems=[])))


class FlakyStream(FakeStream):
    """Se corta `fails` veces en pleno stream (como un corte de red) y después responde."""

    def __init__(self, message, error: Exception, fails: int):
        super().__init__(message)
        self.error, self.fails, self.calls = error, fails, 0

    async def get_final_message(self):
        self.calls += 1
        if self.calls <= self.fails:
            raise self.error
        return self.message


def flaky_call(error: Exception, fails: int, monkeypatch):
    import app.content.claude_client as cc

    monkeypatch.setattr(cc, "STREAM_RETRY_WAIT", 0)
    client = ClaudeClient(api_key="test-key")
    stream = FlakyStream(
        fake_message("end_turn", parsed=ProblemProposals(problems=[])), error, fails
    )
    client._client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    run = client.structured(
        system="s",
        user="u",
        schema=ProblemProposals,
        model="claude-opus-5-6",
        max_tokens=1,
        effort="low",
    )
    return asyncio.run(run), stream


def test_a_network_cut_mid_stream_is_retried(monkeypatch) -> None:
    import httpx

    (result, _), stream = flaky_call(httpx.ReadError("reset"), fails=2, monkeypatch=monkeypatch)
    assert isinstance(result, ProblemProposals) and stream.calls == 3


def test_it_gives_up_after_the_retries(monkeypatch) -> None:
    import httpx

    with pytest.raises(httpx.ReadError):
        flaky_call(httpx.ReadError("reset"), fails=3, monkeypatch=monkeypatch)


def test_other_errors_are_not_retried(monkeypatch) -> None:
    with pytest.raises(KeyError):
        flaky_call(KeyError("bug"), fails=1, monkeypatch=monkeypatch)


def test_transient_errors() -> None:
    import httpx

    from app.content.claude_client import transient

    assert transient(httpx.ReadError("x")) and transient(httpx.RemoteProtocolError("x"))
    assert not transient(ValueError("x")) and not transient(KeyError("x"))

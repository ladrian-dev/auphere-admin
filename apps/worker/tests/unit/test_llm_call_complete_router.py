"""Un ``llm.call_complete`` por llamada lógica, por los caminos del worker
(spec 096, T040, la parte que necesita los ayudantes del worker).

- El ``LLMRouter`` real con ``InMemoryProvider``: ``_call_with_resilience`` y
  ``_routed`` dan **un** evento cada uno, con todos los intentos sumados; cada
  intento fallido sigue dejando su ``llm.attempt_failed``; y ya no sale
  ``llm.all_attempts_exhausted``.
- ``LiteLLMProvider.astream_with_tools`` con el transporte simulado: un evento
  al acabar el flujo, con los tokens del proveedor, también si el flujo falla
  a mitad. ``_record_call`` mide, pero no escribe su propio cierre.

Lo de ``llm_call`` a pelo está en ``apps/api/tests/unit/test_llm_call_complete.py``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

import nexus_worker.runtime.llm as llm_module
from nexus_worker.runtime.llm import LiteLLMProvider, ProviderChainExhausted
from nexus_worker.runtime.model_resolver import chain_for
from tests.unit._router_world import TENANT, profile
from tests.unit.test_pipeline_router import _provider
from tests.unit.test_response_model_is_served import MESSAGES
from tests.unit.test_response_model_is_served import _router as _plain_router
from tests.unit.test_router_policy import _ctx, _world
from tests.unit.test_router_policy import _router as _routed_router

USAGE = {
    "prompt_tokens": 90,
    "completion_tokens": 12,
    "cache_read_input_tokens": 80,
    "cache_creation_input_tokens": 0,
}


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_module, "_RETRY_BACKOFF_S", 0.0)


def _closings(logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in logs if e["event"] == "llm.call_complete"]


async def test_the_resilient_chain_writes_one_closing_with_every_attempt() -> None:
    router = _plain_router(_provider(down=frozenset({"m/first"})))
    with capture_logs() as logs:
        await router.respond_with_tools(tenant_id=TENANT, role="info", messages=MESSAGES, tools=[])

    [closing] = _closings(logs)
    failed = [e for e in logs if e["event"] == "llm.attempt_failed"]
    assert len(failed) == llm_module._MAX_ATTEMPTS_PER_MODEL
    assert closing["outcome"] == "fell_back"
    assert closing["attempts"] == len(failed) + 1
    assert closing["model"] == "m/second"
    assert closing["tenant_id"] == str(TENANT)


async def test_a_resilient_chain_that_runs_out_is_exhausted_and_says_it_once() -> None:
    router = _plain_router(_provider(down=frozenset({"m/first", "m/second"})))
    with capture_logs() as logs, pytest.raises(Exception):  # noqa: B017
        await router.respond_with_tools(tenant_id=TENANT, role="info", messages=MESSAGES, tools=[])

    [closing] = _closings(logs)
    assert closing["outcome"] == "exhausted"
    assert closing["attempts"] == 2 * llm_module._MAX_ATTEMPTS_PER_MODEL
    assert closing["log_level"] == "error"
    assert not [e for e in logs if e["event"] == "llm.all_attempts_exhausted"]


async def test_the_routed_chain_writes_one_closing_too() -> None:
    decision = chain_for("tool_turn", profile(), _ctx(_world()))
    down = decision.models[0]
    router, _ = _routed_router(fail=lambda c: c.model == down)
    with capture_logs() as logs:
        result = await router.complete_routed(
            decision=decision, tenant_id=TENANT, messages=[{"role": "user", "content": "hola"}]
        )

    [closing] = _closings(logs)
    assert closing["outcome"] == "fell_back"
    assert closing["model"] == result.served
    assert closing["task"] == "tool_turn"
    attempts = [e for e in logs if e["event"] == "llm.attempt_failed"]
    assert closing["attempts"] == len(attempts) + 1


async def test_a_routed_chain_with_no_answer_is_exhausted() -> None:
    decision = chain_for("tool_turn", profile(), _ctx(_world()))
    router, _ = _routed_router(fail=lambda c: True)
    with capture_logs() as logs, pytest.raises(ProviderChainExhausted):
        await router.complete_routed(decision=decision, tenant_id=TENANT, messages=[])

    [closing] = _closings(logs)
    assert closing["outcome"] == "exhausted"


def _chunk(content: str | None = None, usage: dict[str, int] | None = None) -> Any:
    delta = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=delta)] if content is not None else [],
        usage=SimpleNamespace(**usage) if usage else None,
    )


def _stream(monkeypatch: pytest.MonkeyPatch, *, breaks: bool) -> None:
    async def chunks() -> AsyncIterator[Any]:
        yield _chunk("Abrimos ")
        if breaks:
            raise ConnectionResetError("el proveedor cortó")
        yield _chunk("de 10 a 14.")
        yield _chunk(usage=USAGE)

    async def fake(_litellm: Any, _kwargs: dict[str, Any]) -> Any:
        return chunks()

    monkeypatch.setattr(llm_module, "_proxied_acompletion", fake)


async def _drain(provider: LiteLLMProvider) -> list[tuple[str, str]]:
    return [
        piece
        async for piece in provider.astream_with_tools(
            tenant_id=uuid.uuid4(),
            role="companion",
            model="anthropic/claude-haiku-5-5",
            messages=[{"role": "user", "content": "hola"}],
            tools=[{"type": "function", "function": {"name": "noop", "parameters": {}}}],
        )
    ]


async def test_a_stream_writes_one_closing_with_the_provider_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stream(monkeypatch, breaks=False)
    with capture_logs() as logs:
        pieces = await _drain(LiteLLMProvider(context_management=None))

    assert ("text", "Abrimos ") in pieces
    [closing] = _closings(logs)
    assert closing["outcome"] == "ok"
    assert closing["has_tools"] is True
    assert closing["provider"] == "anthropic"
    assert {k: closing[k] for k in USAGE} == USAGE


async def test_a_stream_that_breaks_half_way_writes_its_closing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stream(monkeypatch, breaks=True)
    with capture_logs() as logs, pytest.raises(ConnectionResetError):
        await _drain(LiteLLMProvider(context_management=None))

    [closing] = _closings(logs)
    assert closing["outcome"] == "failed"
    assert closing["attempts"] == 1

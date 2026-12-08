"""Un ``llm.call_complete`` por llamada lógica al modelo (spec 096, T040).

Requisito 7.6, escenario 5.4; contrato ``events.md`` §5. Aquí, ``llm_call`` a
pelo, leído por la cadena real. El router (sus dos caminos) y el flujo de
``LiteLLMProvider`` se prueban en el worker
(``apps/worker/tests/unit/test_llm_call_complete_router.py``), que es donde están
sus ayudantes de prueba.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from nexus_api.core.llm_call import llm_call
from nexus_api.core.log_pipeline import capture_rendered

TENANT = uuid.uuid4()
FIRST = "anthropic/claude-haiku-5-5"
SECOND = "openai/gpt-5.6-sol"
USAGE = {
    "prompt_tokens": 120,
    "completion_tokens": 30,
    "cache_read_input_tokens": 100,
    "cache_creation_input_tokens": 0,
}
TOKENS = tuple(USAGE)
SECRET = "el prompt dice Ana García 600123456"


class ProviderDown(Exception):
    status_code = 503


def _closings(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == "llm.call_complete"]


def test_a_call_that_answers_at_once_is_ok_with_its_tokens() -> None:
    with (
        capture_rendered() as out,
        llm_call(tenant_id=TENANT, role="respond", model=FIRST, has_tools=True) as call,
    ):
        call.attempt(FIRST)
        call.answered(model=FIRST, usage=USAGE)

    [line] = _closings(out.lines)
    assert line["tenant_id"] == str(TENANT)
    assert line["role"] == "respond"
    assert line["provider"] == "anthropic"
    assert line["model"] == FIRST
    assert line["outcome"] == "ok"
    assert line["attempts"] == 1
    assert isinstance(line["elapsed_ms"], int)
    assert line["has_tools"] is True
    assert {k: line[k] for k in TOKENS} == USAGE
    assert "error" not in line
    assert line["level"] == "info"


def test_a_call_that_answers_from_the_next_model_fell_back_and_counts_every_attempt() -> None:
    with (
        capture_rendered() as out,
        llm_call(
            tenant_id=TENANT, role="respond", model=FIRST, task="tool_turn", chain=True
        ) as call,
    ):
        call.attempt(FIRST)
        call.attempt(FIRST)
        call.attempt(SECOND)
        call.answered(model=SECOND, usage=USAGE)

    [line] = _closings(out.lines)
    assert line["outcome"] == "fell_back"
    assert line["attempts"] == 3, "suma los intentos de todos los modelos"
    assert line["model"] == SECOND
    assert line["provider"] == "openai"
    assert line["task"] == "tool_turn"


def test_a_retry_on_the_same_model_that_answers_is_still_ok() -> None:
    with (
        capture_rendered() as out,
        llm_call(tenant_id=TENANT, role="classify", model=FIRST, chain=True) as call,
    ):
        call.attempt(FIRST)
        call.attempt(FIRST)
        call.answered(model=FIRST)

    [line] = _closings(out.lines)
    assert (line["outcome"], line["attempts"]) == ("ok", 2)
    assert {k: line[k] for k in TOKENS} == dict.fromkeys(TOKENS, 0), "sin recuento, 0"


def test_a_chain_that_runs_out_is_exhausted_with_the_kind_and_code_and_no_message() -> None:
    with (
        capture_rendered() as out,
        pytest.raises(ProviderDown),
        llm_call(tenant_id=TENANT, role="respond", model=FIRST, chain=True) as call,
    ):
        call.attempt(FIRST)
        call.attempt(SECOND)
        raise ProviderDown(SECRET)

    [line] = _closings(out.lines)
    assert line["outcome"] == "exhausted"
    assert line["attempts"] == 2
    assert line["model"] == SECOND
    assert line["error"]["kind"].endswith("ProviderDown")
    assert line["error"]["code"] == "503"
    assert line["error"]["message"] == ""
    assert line["level"] == "error"
    assert {k: line[k] for k in TOKENS} == dict.fromkeys(TOKENS, 0)
    assert "Ana" not in str(out.lines) and "600123456" not in str(out.lines)


def test_a_single_call_that_fails_is_failed() -> None:
    with (
        capture_rendered() as out,
        pytest.raises(RuntimeError),
        llm_call(tenant_id=TENANT, role="vision", model=FIRST) as call,
    ):
        call.attempt(FIRST)
        raise RuntimeError(SECRET)

    [line] = _closings(out.lines)
    assert line["outcome"] == "failed"
    assert line["error"]["kind"] == "RuntimeError"
    assert "code" not in line["error"]
    assert line["error"]["message"] == ""
    assert SECRET not in str(out.lines)


def test_a_call_with_no_tenant_still_says_so() -> None:
    with capture_rendered() as out, llm_call(tenant_id=None, role="smoke", model=FIRST) as call:
        call.attempt(FIRST)
        call.answered(model=FIRST)

    [line] = _closings(out.lines)
    assert line["tenant_id"] is None


def test_a_model_without_provider_prefix_is_unknown() -> None:
    with (
        capture_rendered() as out,
        llm_call(tenant_id=TENANT, role="respond", model="legacy") as call,
    ):
        call.attempt("legacy")
        call.answered(model="legacy")

    [line] = _closings(out.lines)
    assert line["provider"] == "unknown"


def test_what_the_provider_reports_reaches_the_closing() -> None:
    """``_record_call`` del worker apunta en la llamada viva el proveedor real
    del despliegue y los tokens del intento, sin escribir su propio evento."""
    from nexus_api.core.llm_call import current_llm_call

    assert current_llm_call() is None
    with (
        capture_rendered() as out,
        llm_call(tenant_id=TENANT, role="respond", model="g1/sol", chain=True) as call,
    ):
        call.attempt("g1/sol")
        live = current_llm_call()
        assert live is call
        live.served(provider="openai", usage=USAGE, has_tools=True, task="tool_turn")
        call.answered(model="g1/sol")
    assert current_llm_call() is None

    [line] = _closings(out.lines)
    assert line["provider"] == "openai"
    assert line["has_tools"] is True
    assert line["task"] == "tool_turn"
    assert {k: line[k] for k in TOKENS} == USAGE

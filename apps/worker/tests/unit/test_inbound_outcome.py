"""Spec 096 (requisito 7.1, T037): un ``inbound.outcome`` por mensaje entrante.

Aquí, el destino que se decide en el turno, sin base: las puertas de verdad
(``gate_for`` con sus hechos, la bolsa, el proxy del modelo y el presupuesto),
con lo que cada una escribe en la base sustituido. Lo que se decide al guardar
(duplicado, sin turno, negocio desconocido) y la espera de verdad van contra la
base, en ``apps/api/tests/integration/test_096_inbound_outcome.py``.

Y el final de un turno que sí entró: ``pipeline.run.done`` lleva ``outcome``.
"""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from nexus_api.core.llm_proxy import LLMProxyUnavailable
from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.db.models import ChannelStatus, TenantStatus

from nexus_worker.runtime import dispatcher, turns
from nexus_worker.runtime.dispatcher import Gate, TurnFacts

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

TENANT = uuid.uuid4()
CHANNEL = uuid.uuid4()
CONVERSATION = uuid.uuid4()
AGENT = uuid.uuid4()

#: Los doce motivos de ``gated`` del contrato (``events.md`` §1).
CONTRACT_REASONS = {
    "not_admin",
    "tenant_inactive",
    "channel_paused",
    "channel_problem",
    "send_only_channel",
    "agent_unpublished",
    "no_agent",
    "agent_paused",
    "human_takeover",
    "wallet_empty",
    "llm_proxy_unavailable",
    "budget_hard_limit",
}

OPEN = TurnFacts(
    tenant_status=TenantStatus.ACTIVE,
    channel_status=ChannelStatus.ACTIVE,
    send_only_channel=False,
    has_active_agent=True,
    ever_had_agent=True,
    agent_active=True,
    out_of_audience=False,
)

#: Cada puerta de la base, con los hechos que la cierran.
BASE_GATES: dict[str, TurnFacts] = {
    "not_admin": replace(OPEN, out_of_audience=True),
    "tenant_inactive": replace(OPEN, tenant_status=TenantStatus.PAUSED),
    "channel_paused": replace(OPEN, channel_status=ChannelStatus.PAUSED),
    "channel_problem": replace(OPEN, channel_status=ChannelStatus.DISCONNECTED),
    "send_only_channel": replace(OPEN, send_only_channel=True),
    "agent_unpublished": replace(OPEN, has_active_agent=False),
    "no_agent": replace(OPEN, has_active_agent=False, ever_had_agent=False),
    "agent_paused": replace(OPEN, agent_pause_reason="manual"),
    "human_takeover": replace(OPEN, agent_active=False),
}

#: Lo que la conversación espera tras cada puerta (lo decide la base: aquí, el
#: ``_apply_gate`` de mentira). ``None``: no espera a nadie.
WAITING: dict[str | None, str | None] = {
    "out_of_audience": None,
    "human_takeover": None,
    None: None,
}


def _turn(facts: TurnFacts = OPEN, *, messages: int = 2, attempt: int = 1) -> dispatcher._Turn:
    ids = tuple(uuid.uuid4() for _ in range(messages))
    ref = turns.TurnRef(
        tenant_id=TENANT,
        conversation_id=CONVERSATION,
        turn_id=uuid.uuid4(),
        attempt=attempt,
        message_ids=ids,
    )
    return dispatcher._Turn(
        ref=ref,
        facts=facts,
        channel_id=CHANNEL,
        channel_provider="meta_instagram",
        channel_config={},
        customer_id=uuid.uuid4(),
        user_id="+34600111222",
        agent_id=AGENT,
        agent_config_id=uuid.uuid4(),
        messages=[{"id": i} for i in ids],
    )


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Las puertas de verdad; lo que escriben en la base, de mentira."""
    seen = SimpleNamespace(applied=[], opened=0, invoked=0, cutoff=0)

    async def apply_gate(
        turn: Any, gate: Gate, *, mark_waiting: bool = True, fresh: bool = True
    ) -> str | None:
        seen.applied.append(gate)
        return WAITING.get(gate.reason, gate.reason) if mark_waiting else None

    async def open_turn(turn: Any) -> None:
        seen.opened += 1

    async def invoke(turn: Any, **_: Any) -> Any:
        seen.invoked += 1
        return dispatcher._Outcome({}, "done")

    async def cutoff(**_: Any) -> bool:
        seen.cutoff += 1
        return True

    monkeypatch.setattr(dispatcher, "_apply_gate", apply_gate)
    monkeypatch.setattr(dispatcher, "_open_turn", open_turn)
    monkeypatch.setattr(dispatcher, "_invoke", invoke)
    monkeypatch.setattr(dispatcher, "apply_hard_cutoff", cutoff)
    monkeypatch.setattr(
        dispatcher,
        "evaluate_budget",
        AsyncMock(return_value=SimpleNamespace(is_hard=False, level="ok")),
    )
    monkeypatch.setattr("nexus_api.core.redis_client.get_redis", lambda: None)
    monkeypatch.setattr(
        "nexus_api.metering.wallet.allow_channel_turn", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        "nexus_api.core.llm_proxy.partner_id_for_tenant_standalone",
        AsyncMock(return_value=None),
    )
    return seen


def _outcomes(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == "inbound.outcome"]


async def _run(turn: dispatcher._Turn) -> list[dict[str, Any]]:
    with capture_rendered() as out:
        await dispatcher._run_loaded(turn.ref, turn, pipeline=None, provider="meta")
    return out.lines


# ── gated: los doce motivos, de las puertas de verdad ────────────────────────


@pytest.mark.parametrize("reason", sorted(BASE_GATES))
async def test_a_base_gate_writes_gated_with_its_reason_per_message(
    world: SimpleNamespace, reason: str
) -> None:
    turn = _turn(BASE_GATES[reason])

    lines = await _run(turn)

    events = _outcomes(lines)
    assert [e["message_id"] for e in events] == [str(m["id"]) for m in turn.messages]
    for e in events:
        assert e["outcome"] == "gated"
        assert e["reason"] == reason
        assert e["level"] == "info"
        assert e["tenant_id"] == str(TENANT)
        assert e["channel_id"] == str(CHANNEL)
        assert e["conversation_id"] == str(CONVERSATION)
        assert e["turn_id"] == str(turn.ref.turn_id)
        assert e["agent_id"] == str(AGENT)
        assert e["provider"] == "meta_instagram", "el canal del turno, no el argumento"
    assert world.opened == 0 and world.invoked == 0


async def test_an_empty_bag_writes_gated_wallet_empty(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "nexus_api.metering.wallet.allow_channel_turn", AsyncMock(return_value=False)
    )
    turn = _turn()

    events = _outcomes(await _run(turn))

    assert {e["reason"] for e in events} == {"wallet_empty"}
    assert {e["waiting_reason"] for e in events} == {"no_balance"}
    assert len(events) == 2


async def test_a_missing_model_proxy_writes_gated_and_keeps_its_error_line(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(_partner: Any) -> None:
        raise LLMProxyUnavailable("no virtual key for this partner")

    monkeypatch.setattr(
        "nexus_api.core.llm_proxy.partner_id_for_tenant_standalone",
        AsyncMock(return_value=uuid.uuid4()),
    )
    monkeypatch.setattr("nexus_api.core.llm_proxy.resolve_litellm_proxy_optional", unavailable)
    turn = _turn()

    lines = await _run(turn)

    assert {e["reason"] for e in _outcomes(lines)} == {"llm_proxy_unavailable"}
    # Un error de configuración del despliegue: se sigue viendo en error, con su tipo.
    [error] = [line for line in lines if line.get("level") == "error"]
    assert error["event"] == "llm_proxy.unavailable"
    assert error["error"]["kind"] == "nexus_api.core.llm_proxy.LLMProxyUnavailable"
    assert not [line for line in lines if str(line.get("event", "")).startswith("pipeline.skipped")]


async def test_a_hard_budget_writes_gated_budget_hard_limit_and_waits(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        dispatcher,
        "evaluate_budget",
        AsyncMock(return_value=SimpleNamespace(is_hard=True, level="hard")),
    )
    turn = _turn()

    events = _outcomes(await _run(turn))

    assert world.cutoff == 1
    assert {e["reason"] for e in events} == {"budget_hard_limit"}
    assert {e["waiting_reason"] for e in events} == {"turn_limit"}, "lo marca el propio corte"


async def test_the_twelve_reasons_are_the_contract(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Las razones salen de las puertas de verdad, no de una lista escrita aquí."""
    reasons = {g.skipped for facts in BASE_GATES.values() if (g := dispatcher.gate_for(facts))}

    monkeypatch.setattr(
        "nexus_api.metering.wallet.allow_channel_turn", AsyncMock(return_value=False)
    )
    gate, _ = await dispatcher.money_and_model_gate(TENANT)
    assert gate is not None
    reasons.add(gate.skipped)

    monkeypatch.setattr(
        "nexus_api.metering.wallet.allow_channel_turn", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        "nexus_api.core.llm_proxy.partner_id_for_tenant_standalone",
        AsyncMock(return_value=uuid.uuid4()),
    )

    def unavailable(_partner: Any) -> None:
        raise LLMProxyUnavailable("no virtual key")

    monkeypatch.setattr("nexus_api.core.llm_proxy.resolve_litellm_proxy_optional", unavailable)
    gate, _ = await dispatcher.money_and_model_gate(TENANT)
    assert gate is not None
    reasons.add(gate.skipped)

    monkeypatch.setattr(
        dispatcher,
        "evaluate_budget",
        AsyncMock(return_value=SimpleNamespace(is_hard=True, level="hard")),
    )
    monkeypatch.setattr(
        "nexus_api.core.llm_proxy.partner_id_for_tenant_standalone",
        AsyncMock(return_value=None),
    )
    reasons |= {e["reason"] for e in _outcomes(await _run(_turn()))}

    assert reasons == CONTRACT_REASONS


async def test_the_waiting_reason_is_what_the_conversation_waits_for(
    world: SimpleNamespace,
) -> None:
    """Quien dice si la conversación espera es ``_apply_gate`` (la base); fuera de
    la audiencia y con una persona al mando, no espera a nadie."""
    paused = _outcomes(await _run(_turn(BASE_GATES["tenant_inactive"])))
    silenced = _outcomes(await _run(_turn(BASE_GATES["not_admin"])))
    taken = _outcomes(await _run(_turn(BASE_GATES["human_takeover"])))

    assert {e["waiting_reason"] for e in paused} == {"paused_client"}
    assert {e["waiting_reason"] for e in silenced} == {None}
    assert {e["waiting_reason"] for e in taken} == {None}


# ── turn ─────────────────────────────────────────────────────────────────────


async def test_an_open_gate_writes_turn_per_message(world: SimpleNamespace) -> None:
    turn = _turn(messages=3)

    events = _outcomes(await _run(turn))

    assert world.opened == 1 and world.invoked == 1
    assert [e["message_id"] for e in events] == [str(m["id"]) for m in turn.messages]
    for e in events:
        assert e["outcome"] == "turn"
        assert e["turn_id"] == str(turn.ref.turn_id)
        assert e["reason"] is None and e["waiting_reason"] is None
        assert e["provider"] == "meta_instagram"


async def test_a_retried_turn_decides_again_with_the_same_turn_id(
    world: SimpleNamespace,
) -> None:
    """Un turno que se reintenta vuelve a decidir el destino de sus mensajes y lo
    vuelve a escribir, con el mismo ``turn_id``: se cuenta por ``message_id``."""
    turn = _turn(messages=1, attempt=2)

    [event] = _outcomes(await _run(turn))

    assert event["outcome"] == "turn"
    assert event["turn_id"] == str(turn.ref.turn_id)


# ── tenant_unknown en el turno ───────────────────────────────────────────────


async def test_a_turn_for_a_gone_tenant_writes_tenant_unknown_per_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dispatcher, "_load_turn", AsyncMock(return_value=None))
    ref = turns.TurnRef(
        tenant_id=TENANT,
        conversation_id=CONVERSATION,
        turn_id=uuid.uuid4(),
        message_ids=(uuid.uuid4(), uuid.uuid4()),
    )

    with capture_rendered() as out:
        await dispatcher._run_claimed(ref, pipeline=None, provider="meta")

    events = _outcomes(out.lines)
    assert [e["message_id"] for e in events] == [str(i) for i in ref.message_ids]
    for e in events:
        assert e["outcome"] == "tenant_unknown"
        assert e["level"] == "warning"
        assert e["tenant_id"] == str(TENANT)
        assert e["conversation_id"] == str(CONVERSATION)
    assert not [
        line for line in out.lines if str(line.get("event", "")).startswith("pipeline.skipped")
    ]


# ── pipeline.run.done: cómo acabó un turno que entró ─────────────────────────


@pytest.mark.parametrize(
    ("final", "outcome", "reason"),
    [
        ({"response": "hola"}, "replied", None),
        ({"turn_failure": {"kind": "llm_failed"}}, "llm_failed", "provider_failure"),
        ({"turn_failure": {"kind": "handoff", "reason": "no_model"}}, "handoff", "no_model"),
        (
            {"turn_failure": {"kind": "handoff", "reason": "inventado"}},
            "handoff",
            "provider_failure",
        ),
        ({"turn_failure": {"kind": "otra_cosa"}}, "replied", None),
    ],
)
async def test_the_run_outcome_follows_the_turn_failure(
    final: dict[str, Any], outcome: str, reason: str | None
) -> None:
    assert dispatcher._run_outcome(final) == (outcome, reason)


async def test_pipeline_run_done_carries_the_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    final = {"intent": "info", "turn_failure": {"kind": "handoff", "reason": "turn_limit"}}
    monkeypatch.setattr(dispatcher, "usage_turn", lambda **_: contextlib.nullcontext())
    monkeypatch.setattr(dispatcher, "trace_turn", lambda **_: contextlib.nullcontext())
    monkeypatch.setattr(dispatcher, "update_trace", lambda **_: None)
    pipeline = SimpleNamespace(ainvoke=AsyncMock(return_value=final))
    turn = _turn(messages=1)

    with capture_rendered() as out:
        await dispatcher._run_graph(
            turn,
            pipeline=pipeline,
            provider="meta",
            budget=SimpleNamespace(level="ok"),
            user_message="hola",
            usage_key=str(turn.ref.turn_id),
        )

    [done] = [line for line in out.lines if line.get("event") == "pipeline.run.done"]
    assert done["outcome"] == "handoff"
    assert done["reason"] == "turn_limit"


# ── tool.call_complete de la herramienta de memoria (T039) ───────────────────


class _Memory:
    def __init__(self, fail: BaseException | None = None) -> None:
        self.fail = fail

    async def call(self, arguments: dict[str, Any]) -> str:
        if self.fail is not None:
            raise self.fail
        return "File created successfully"


async def test_the_memory_tool_writes_its_closing_with_the_tenant() -> None:
    from nexus_api.core.tenant_context import tenant_context

    from nexus_worker.runtime import pipeline
    from nexus_worker.runtime.llm import ToolCall

    call = ToolCall(id="t1", name="memory", arguments={"command": "view", "path": "/memories"})
    with capture_rendered() as out, tenant_context(TENANT):
        await pipeline._dispatch_memory_tool(_Memory(), call, "info")  # type: ignore[arg-type]

    [closing] = [line for line in out.lines if line.get("event") == "tool.call_complete"]
    assert (closing["tool"], closing["outcome"], closing["level"]) == ("memory", "ok", "info")
    assert closing["tenant_id"] == str(TENANT)
    assert isinstance(closing["duration_ms"], int)
    assert "arguments" not in closing and "/memories" not in out.text


async def test_a_failing_memory_tool_closes_with_error_and_no_message() -> None:
    """Lo que falla aquí puede llevar la memoria del cliente en el mensaje."""
    from nexus_api.core.tenant_context import tenant_context

    from nexus_worker.runtime import pipeline
    from nexus_worker.runtime.llm import ToolCall

    secret = "la clienta prefiere a Marta los martes"
    call = ToolCall(id="t2", name="memory", arguments={"command": "view", "path": "/x"})
    with capture_rendered() as out, tenant_context(TENANT):
        envelope, _ = await pipeline._dispatch_memory_tool(
            _Memory(RuntimeError(secret)),  # type: ignore[arg-type]
            call,
            "info",
        )

    assert envelope["status"] == "error"
    [closing] = [line for line in out.lines if line.get("event") == "tool.call_complete"]
    assert (closing["outcome"], closing["level"]) == ("error", "warning")
    assert closing["tenant_id"] == str(TENANT)
    assert closing["error"]["kind"] == "RuntimeError"
    assert closing["error"]["message"] == ""
    assert secret not in out.text
    assert not [line for line in out.lines if line.get("event") == "tool.error"]

"""Spec 102 (requisitos 5.1 y 5.4, D6, T028): el turno sabe cuál fue su primer
mensaje y cuándo se tomó, y un turno retomado tras un descarte lleva otro id.

Aquí, sin base: lo que el turno lleva y cómo lo pasa al grafo, y cómo se cierra
un turno que se descartó o que una persona tomó a mitad. Que la toma use un id
nuevo cuando el del primer mensaje ya tuvo turno se prueba contra la base, en
``apps/api/tests/integration/test_102_discard.py``.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.db.models import ChannelStatus, TenantStatus

from nexus_worker.runtime import dispatcher, turns
from nexus_worker.runtime.dispatcher import TurnFacts

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

TENANT = uuid.uuid4()
CHANNEL = uuid.uuid4()
CONVERSATION = uuid.uuid4()
AGENT = uuid.uuid4()

OPEN = TurnFacts(
    tenant_status=TenantStatus.ACTIVE,
    channel_status=ChannelStatus.ACTIVE,
    send_only_channel=False,
    has_active_agent=True,
    ever_had_agent=True,
    agent_active=True,
    out_of_audience=False,
)


def _turn(*, turn_id: uuid.UUID | None = None, messages: int = 2) -> dispatcher._Turn:
    ids = tuple(uuid.uuid4() for _ in range(messages))
    ref = turns.TurnRef(
        tenant_id=TENANT,
        conversation_id=CONVERSATION,
        turn_id=turn_id or ids[0],
        message_ids=ids,
    )
    return dispatcher._Turn(
        ref=ref,
        facts=OPEN,
        channel_id=CHANNEL,
        channel_provider="meta",
        channel_config={},
        customer_id=uuid.uuid4(),
        user_id="+34600111222",
        agent_id=AGENT,
        agent_config_id=uuid.uuid4(),
        messages=[{"id": i} for i in ids],
    )


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    seen = SimpleNamespace(usage=[])

    def usage(**kw: Any) -> Any:
        seen.usage.append(kw)
        return contextlib.nullcontext()

    monkeypatch.setattr(dispatcher, "usage_turn", usage)
    monkeypatch.setattr(dispatcher, "trace_turn", lambda **_: contextlib.nullcontext())
    monkeypatch.setattr(dispatcher, "update_trace", lambda **_: None)
    return seen


async def _run(turn: dispatcher._Turn, final: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    pipeline = SimpleNamespace(ainvoke=AsyncMock(return_value=final))
    with capture_rendered() as out:
        await dispatcher._run_graph(
            turn,
            pipeline=pipeline,
            provider="meta",
            budget=SimpleNamespace(level="ok"),
            user_message="hola",
            usage_key=str(turn.ref.turn_id),
        )
    state = pipeline.ainvoke.await_args.args[0]
    return state, out


def test_the_ref_knows_its_first_message_and_when_it_was_claimed() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    before = datetime.now(UTC)
    ref = turns.TurnRef(TENANT, CONVERSATION, uuid.uuid4(), message_ids=(first, second))

    assert ref.first_message_id == first
    assert ref.claimed_at.tzinfo is not None
    assert before - timedelta(seconds=1) <= ref.claimed_at <= datetime.now(UTC)


def test_on_the_normal_path_the_turn_is_its_first_message() -> None:
    first = uuid.uuid4()
    ref = turns.TurnRef(TENANT, CONVERSATION, first, message_ids=(first,))

    assert ref.turn_id == ref.first_message_id == first


async def test_the_graph_reads_the_first_message_even_with_a_new_turn_id(graph) -> None:
    """Un turno retomado tras un descarte: otro ``turn_id``, el mismo primer
    mensaje. El grafo recibe el mensaje; el cobro, el turno."""
    turn = _turn(turn_id=uuid.uuid4())
    assert turn.ref.turn_id != turn.ref.first_message_id

    state, _ = await _run(turn, {"intent": "info", "response": "ok"})

    assert state["inbound_message_id"] == str(turn.ref.first_message_id)
    assert graph.usage[0]["turn_id"] == str(turn.ref.turn_id)


@pytest.mark.parametrize(
    ("hold", "outcome", "reason"),
    [
        (
            {"outcome": "discarded", "reason": "new_message", "streak": 1},
            "discarded",
            "new_message",
        ),
        ({"outcome": "discarded", "reason": "edit", "streak": 2}, "discarded", "edit"),
        (
            {"outcome": "gated_mid_turn", "reason": "human_takeover"},
            "gated_mid_turn",
            "human_takeover",
        ),
        ({"outcome": "gated_mid_turn", "reason": "paused"}, "gated_mid_turn", "paused"),
    ],
)
def test_the_run_outcome_follows_the_hold(hold: dict[str, Any], outcome: str, reason: str) -> None:
    assert dispatcher._run_outcome({"turn_hold": hold}) == (outcome, reason)


async def test_a_discard_goes_out_in_pipeline_run_done_with_its_streak(graph) -> None:
    turn = _turn()
    hold = {"outcome": "discarded", "reason": "new_message", "streak": 1}

    _, out = await _run(turn, {"intent": "info", "response": "ok", "turn_hold": hold})

    [done] = [line for line in out.lines if line.get("event") == "pipeline.run.done"]
    assert done["outcome"] == "discarded"
    assert done["reason"] == "new_message"
    assert done["streak"] == 1


@pytest.mark.parametrize(
    ("hold", "state", "reason"),
    [
        ({"outcome": "discarded", "reason": "delete", "streak": 1}, "discarded", "delete"),
        ({"outcome": "gated_mid_turn", "reason": "human_takeover"}, "gated", "human_takeover"),
    ],
)
async def test_a_held_turn_closes_without_a_gate(
    monkeypatch: pytest.MonkeyPatch, hold: dict[str, Any], state: str, reason: str
) -> None:
    """Ni el descarte ni la toma a mitad pasan la conversación a una persona ni
    la ponen a esperar: no hay puerta que aplicar."""
    applied: list[Any] = []

    async def apply_gate(turn: Any, gate: Any, **_: Any) -> None:
        applied.append(gate)

    monkeypatch.setattr(dispatcher, "_apply_gate", apply_gate)
    turn = _turn()

    outcome = await dispatcher._close_turn(turn, {"intent": "info", "turn_hold": hold})

    assert applied == []
    assert outcome.state == state
    assert outcome.reason == reason
    assert outcome.payload["turn"] == hold["outcome"]

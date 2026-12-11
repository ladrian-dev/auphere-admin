"""Spec 102 (requisito 5.4, T032): un borrador descartado se cobra, y el turno
que lo retoma también.

El consumo de cada pasada se mide con la clave del turno (``usage_turn``) y se
debita con ``channel:{turn}``. El turno retomado lleva un id nuevo, así que sus
llamadas no se deduplican contra las del descartado: las dos se cobran.
"""

from __future__ import annotations

import contextlib
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from nexus_api.db.models import ChannelStatus, TenantStatus

from nexus_worker.metering.consumer import _turn_quota
from nexus_worker.runtime import dispatcher, turns
from nexus_worker.runtime.dispatcher import TurnFacts

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

MODEL = "anthropic/claude-haiku-5-5"
WEIGHTS = {
    MODEL: {
        "input": Decimal("0.22"),
        "cache_read": Decimal("0.022"),
        "output": Decimal("1.1"),
        "cache_write": Decimal("0.275"),
    }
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


def _turn(first: uuid.UUID, turn_id: uuid.UUID) -> dispatcher._Turn:
    ref = turns.TurnRef(uuid.uuid4(), uuid.uuid4(), turn_id, message_ids=(first,))
    return dispatcher._Turn(
        ref=ref,
        facts=OPEN,
        channel_id=uuid.uuid4(),
        channel_provider="meta",
        channel_config={},
        customer_id=uuid.uuid4(),
        user_id="+34600111222",
        agent_id=uuid.uuid4(),
        agent_config_id=uuid.uuid4(),
        messages=[{"id": first}],
    )


def _rows(turn: str) -> list[dict[str, Any]]:
    return [
        {
            "meter": "llm.input_tokens",
            "quantity": 1000,
            "model": MODEL,
            "idempotency_key": f"{turn}:1:llm.input_tokens",
        },
        {
            "meter": "llm.output_tokens",
            "quantity": 100,
            "model": MODEL,
            "idempotency_key": f"{turn}:1:llm.output_tokens",
        },
    ]


async def test_the_discarded_and_the_retaken_turn_are_both_charged(monkeypatch) -> None:
    usage: list[dict[str, Any]] = []

    def measure(**kw: Any) -> Any:
        usage.append(kw)
        return contextlib.nullcontext()

    monkeypatch.setattr(dispatcher, "usage_turn", measure)
    monkeypatch.setattr(dispatcher, "trace_turn", lambda **_: contextlib.nullcontext())
    monkeypatch.setattr(dispatcher, "update_trace", lambda **_: None)
    first = uuid.uuid4()
    discarded = _turn(first, first)
    retaken = _turn(first, uuid.uuid4())

    for turn in (discarded, retaken):
        await dispatcher._run_graph(
            turn,
            pipeline=SimpleNamespace(ainvoke=AsyncMock(return_value={"response": "ok"})),
            provider="meta",
            budget=SimpleNamespace(level="ok"),
            user_message="hola",
            usage_key=str(turn.ref.turn_id),
        )

    keys = [u["turn_id"] for u in usage]
    assert keys == [str(first), str(retaken.ref.turn_id)]
    assert keys[0] != keys[1], "the retaken turn is never deduplicated against the discarded one"

    quota = _turn_quota(_rows(keys[0]) + _rows(keys[1]), WEIGHTS)
    assert set(quota) == set(keys), "two turns, two channel:{turn} debits"
    assert all(q > 0 for q in quota.values())

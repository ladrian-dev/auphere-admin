"""Spec 096 (requisito 7.1, T037): ``inbound.outcome`` contra la base.

La mitad del destino que se decide al guardar (``accept_inbound``: duplicado,
sin turno, negocio desconocido) y la espera de verdad: el ``waiting_reason``
es lo que espera la conversación al acabar la puerta, también cuando la espera
ya venía de antes. Las puertas una a una, sin base, en
``apps/worker/tests/unit/test_inbound_outcome.py``.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from nexus_worker.runtime.dispatcher import InboundEvent, accept_inbound, process_inbound

from nexus_api.core.log_pipeline import capture_rendered

from ._turn_world import RecordingPipeline, inbound_rows, make_world, wallet_closed

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

CONTACT = "+34600111222"
TEAM = "+34600999888"


def _outcomes(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == "inbound.outcome"]


async def test_a_message_that_reaches_the_agent_says_turn(db_session) -> None:
    world = await make_world(db_session)

    with capture_rendered() as out:
        await process_inbound(world.event(), pipeline=RecordingPipeline())

    [row] = await inbound_rows(world)
    [event] = _outcomes(out.lines)
    assert event["outcome"] == "turn"
    assert event["message_id"] == str(row.id)
    assert event["conversation_id"] == str(row.conversation_id)
    assert event["tenant_id"] == str(world.tenant_id)
    assert event["channel_id"] == str(world.channel_id)
    assert event["agent_id"] == str(world.agent_id)
    assert event["provider"] == "meta"
    assert event["turn_id"]
    assert not [line for line in out.lines if line.get("event") == "inbound.persisted"]


async def test_every_message_without_balance_says_what_the_conversation_waits_for(
    db_session, monkeypatch
) -> None:
    """La segunda no abre espera (ya esperaba): la marca no sale, pero la
    conversación sigue esperando, y el evento lo dice."""
    world = await make_world(db_session)
    wallet_closed(monkeypatch)

    with capture_rendered() as out:
        await process_inbound(world.event("hola"), pipeline=RecordingPipeline())
        await process_inbound(world.event("¿hay alguien?"), pipeline=RecordingPipeline())

    events = _outcomes(out.lines)
    assert [(e["outcome"], e["reason"], e["waiting_reason"]) for e in events] == [
        ("gated", "wallet_empty", "no_balance"),
        ("gated", "wallet_empty", "no_balance"),
    ]
    assert len({e["message_id"] for e in events}) == 2


async def test_out_of_the_audience_is_gated_without_a_wait(db_session) -> None:
    world = await make_world(
        db_session, policies={"admin_access": {"admin_only": True, "admin_phones": [TEAM]}}
    )

    with capture_rendered() as out:
        await process_inbound(world.event(user=CONTACT), pipeline=RecordingPipeline())

    [event] = _outcomes(out.lines)
    assert (event["outcome"], event["reason"], event["waiting_reason"]) == (
        "gated",
        "not_admin",
        None,
    )


async def test_a_redelivered_message_says_duplicate(db_session) -> None:
    world = await make_world(db_session)
    first = await accept_inbound(world.event(wamid="wamid.DUP1"))

    with capture_rendered() as out:
        again = await accept_inbound(world.event(wamid="wamid.DUP1"))

    assert again.duplicate
    [event] = _outcomes(out.lines)
    assert event["outcome"] == "duplicate"
    assert event["message_id"] == str(first.message_id)
    assert event["conversation_id"] == str(first.conversation_id)
    assert event["reason"] is None


async def test_a_redelivered_reaction_is_a_duplicate_not_a_no_turn(db_session) -> None:
    world = await make_world(db_session)
    reaction = {"reaction_emoji": "👍", "reaction_target_wamid": "wamid.ORIG"}

    with capture_rendered() as out:
        await accept_inbound(world.event("", wamid="wamid.REAC1", **reaction))
        await accept_inbound(world.event("", wamid="wamid.REAC1", **reaction))

    assert [(e["outcome"], e["reason"]) for e in _outcomes(out.lines)] == [
        ("no_turn", "reaction"),
        ("duplicate", None),
    ]


async def test_a_stop_word_is_kept_without_a_turn(db_session) -> None:
    world = await make_world(db_session)

    with capture_rendered() as out:
        accepted = await accept_inbound(
            world.event("BAJA", wamid="wamid.BAJA096", customer_phone=CONTACT, opted_out=True)
        )

    [event] = _outcomes(out.lines)
    assert (event["outcome"], event["reason"]) == ("no_turn", "opted_out")
    assert event["message_id"] == str(accepted.message_id)
    assert event["turn_id"] is None


async def test_a_message_for_an_unknown_tenant_says_tenant_unknown(db_session) -> None:
    world = await make_world(db_session)
    stranger = uuid.uuid4()

    with capture_rendered() as out:
        accepted = await accept_inbound(
            InboundEvent(
                tenant_id=stranger,
                channel_id=world.channel_id,
                user_id=CONTACT,
                content="hola",
                provider_message_id="wamid.NADIE",
            )
        )

    assert accepted.skipped == "tenant_unknown"
    [event] = _outcomes(out.lines)
    assert event["outcome"] == "tenant_unknown"
    assert event["level"] == "warning"
    assert event["tenant_id"] == str(stranger)
    assert event["message_id"] is None, "no se guardó nada"
    assert not [
        line for line in out.lines if str(line.get("event", "")).startswith("pipeline.skipped")
    ]

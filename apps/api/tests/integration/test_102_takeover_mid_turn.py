"""Spec 102 (requisito 6.1, D8, T029): una persona o una pausa llegan durante
el turno.

Por el despachador de verdad (``process_inbound``), con el ``checkpoint`` de
verdad y un modelo de mentira, contra la base:

1. una persona toma el control mientras el agente piensa: la respuesta no se
   guarda, los mensajes del turno quedan con ``no_reply_reason='human_takeover'``
   y ``pipeline.run.done`` sale con ``outcome=gated_mid_turn``;
2. la pausa del agente, del canal o del cliente dan lo mismo, con ``paused``;
3. el escalado del propio turno no cuenta: su respuesta se guarda;
4. la comprobación es una lectura pura: no reanuda una toma vencida.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.runtime.dispatcher import process_inbound

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    Channel,
    ChannelStatus,
    Conversation,
    Tenant,
    TenantStatus,
    TurnEffect,
)
from nexus_api.services import conversation_control, inbox_lifecycle

from ._checkpoint_world import CheckpointPipeline
from ._turn_world import World, conversation_of, inbound_rows, make_world, outbound_rows

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def _in_tenant(world: World, *statements: Any) -> None:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        for statement in statements:
            await s.execute(statement)
        await s.commit()


async def _pause_conversation(world: World, *, operator: str = "luis@cultor") -> None:
    conv = await conversation_of(world)
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        row = await s.get(Conversation, conv.id)
        assert row is not None
        conversation_control.pause(row, reason=None, notes=None, operator_label=operator)
        await s.commit()


async def _turn_record(world: World, turn_id: str) -> dict[str, Any]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        result = (
            await s.execute(
                sa.select(TurnEffect.result).where(TurnEffect.idempotency_key == f"{turn_id}:turn")
            )
        ).scalar_one()
        return dict(result or {})


def _done(lines: list[dict[str, Any]]) -> dict[str, Any]:
    [done] = [line for line in lines if line.get("event") == "pipeline.run.done"]
    return done


async def _run(world: World, pipeline: CheckpointPipeline) -> tuple[dict[str, Any], list[Any]]:
    with capture_rendered() as out:
        result = await process_inbound(world.event("¿tenéis hueco el martes?"), pipeline=pipeline)
    return result, out.lines


async def test_a_person_taking_control_mid_turn_keeps_the_reply_unsaved(db_session) -> None:
    world = await make_world(db_session)

    async def take(_: dict[str, Any]) -> None:
        await _pause_conversation(world)

    result, lines = await _run(world, CheckpointPipeline(during=take))

    assert await outbound_rows(world) == []
    [inbound] = await inbound_rows(world)
    assert inbound.no_reply_reason == "human_takeover"
    done = _done(lines)
    assert done["outcome"] == "gated_mid_turn"
    assert done["reason"] == "human_takeover"
    record = await _turn_record(world, str(inbound.turn_id))
    assert record["state"] == "gated"
    assert record["reason"] == "human_takeover"
    assert result.get("turn") == "gated_mid_turn"


@pytest.mark.parametrize("what", ["agent", "channel", "tenant"])
async def test_a_pause_mid_turn_does_the_same_with_paused(db_session, what: str) -> None:
    world = await make_world(db_session)

    async def pause(_: dict[str, Any]) -> None:
        if what == "agent":
            await _in_tenant(
                world,
                sa.update(Agent)
                .where(Agent.id == world.agent_id)
                .values(lifecycle="paused", pause_reason="manual"),
            )
        elif what == "channel":
            await _in_tenant(
                world,
                sa.update(Channel)
                .where(Channel.id == world.channel_id)
                .values(status=ChannelStatus.PAUSED),
            )
        else:
            await _in_tenant(
                world,
                sa.update(Tenant)
                .where(Tenant.id == world.tenant_id)
                .values(status=TenantStatus.PAUSED),
            )

    _, lines = await _run(world, CheckpointPipeline(during=pause))

    assert await outbound_rows(world) == []
    [inbound] = await inbound_rows(world)
    assert inbound.no_reply_reason == "paused"
    done = _done(lines)
    assert done["outcome"] == "gated_mid_turn"
    assert done["reason"] == "paused"


async def test_the_turns_own_escalation_does_not_count(db_session) -> None:
    """Con Bandeja, el escalado del agente lo calla en la conversación
    (``operator_id='agent'``). Esa toma es del propio turno: su respuesta, la
    que avisa al cliente, se guarda."""
    world = await make_world(db_session)

    async def escalate(_: dict[str, Any]) -> None:
        await _pause_conversation(world, operator=inbox_lifecycle.AGENT)

    _, lines = await _run(
        world, CheckpointPipeline(during=escalate, response="Te paso con una persona.")
    )

    [reply] = await outbound_rows(world)
    assert reply.content == "Te paso con una persona."
    [inbound] = await inbound_rows(world)
    assert inbound.no_reply_reason is None
    assert _done(lines)["outcome"] == "replied"


async def test_the_check_never_resumes_an_expired_takeover(db_session) -> None:
    """Una toma vencida no impide guardar, y la comprobación no la reanuda:
    eso lo hace el turno siguiente al cargarse, no el guardado."""
    world = await make_world(db_session)

    async def expired(_: dict[str, Any]) -> None:
        conv = await conversation_of(world)
        await _in_tenant(
            world,
            sa.update(Conversation)
            .where(Conversation.id == conv.id)
            .values(
                agent_active=False,
                takeover_until=datetime.now(UTC) - timedelta(minutes=1),
                takeover_context={"operator_id": "luis@cultor"},
            ),
        )

    _, lines = await _run(world, CheckpointPipeline(during=expired))

    assert len(await outbound_rows(world)) == 1
    assert _done(lines)["outcome"] == "replied"
    conv = await conversation_of(world)
    assert conv.agent_active is False, "the check reads; it never resumes"


async def test_without_a_takeover_the_reply_is_saved(db_session) -> None:
    world = await make_world(db_session)

    _, lines = await _run(world, CheckpointPipeline())

    assert len(await outbound_rows(world)) == 1
    [inbound] = await inbound_rows(world)
    assert inbound.no_reply_reason is None
    assert _done(lines)["outcome"] == "replied"
    assert uuid.UUID(str(inbound.turn_id))

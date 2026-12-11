"""Spec 102, T016: lo que la cola de turnos no toma (2.6, 3.1).

``_UNTAKEN_SQL`` deja fuera los entrantes borrados (``deleted_at``), los que ya
tienen un motivo para no responder (``no_reply_reason``: ediciones, borrados,
reacciones…) y las reacciones, salvo la que abre turno (``details.opens_turn``,
el criterio 3.2).

Va con la base de verdad (la consulta es SQL): en ``apps/api/tests/integration``
y no en las pruebas unitarias del worker, que no tienen base.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from nexus_worker.runtime import turns
from nexus_worker.runtime.dispatcher import accept_inbound

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Message, MessageDirection

from ._turn_world import make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def _add(world: Any, conversation_id: Any, wamid: str, **values: Any) -> None:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        s.add(
            Message(
                tenant_id=world.tenant_id,
                conversation_id=conversation_id,
                direction=MessageDirection.INBOUND,
                content=values.pop("content", wamid),
                provider_message_id=wamid,
                tool_calls=[],
                **values,
            )
        )
        await s.commit()


async def test_the_queue_skips_deleted_answered_and_reactions(db_session) -> None:
    world = await make_world(db_session)
    first = await accept_inbound(world.event("hola", wamid="w.text"))
    conversation_id = first.conversation_id
    assert conversation_id is not None
    await _add(world, conversation_id, "w.deleted", content="", deleted_at=datetime.now(UTC))
    await _add(world, conversation_id, "w.edit", content="", kind="edit", no_reply_reason="edit")
    await _add(world, conversation_id, "w.closing", content="gracias", no_reply_reason="closing")
    await _add(
        world,
        conversation_id,
        "w.reaction",
        kind="reaction",
        reaction_emoji="👍",
        reaction_target_wamid="w.out1",
    )
    await _add(
        world,
        conversation_id,
        "w.reaction.opens",
        kind="reaction",
        reaction_emoji="👍",
        reaction_target_wamid="w.out2",
        details={"opens_turn": True},
    )

    claim = await turns.claim_turn(world.tenant_id, conversation_id)

    assert claim.kind == "claimed" and claim.turn is not None
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        taken = {
            m.provider_message_id
            for m in (await s.execute(Message.__table__.select())).all()
            if m.turn_id == claim.turn.turn_id
        }
    assert taken == {"w.text", "w.reaction.opens"}

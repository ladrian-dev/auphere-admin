"""Spec 102, garantías 1 y 8: una edición o un borrado solo tocan un mensaje del
mismo cliente final en la misma conversación (requisito 2.8).

El id del mensaje que se edita o se borra llega de fuera, en el webhook. Nada
garantiza que sea de quien lo manda: el servidor lo busca solo entre los
entrantes de **esa** conversación (mismo negocio, mismo canal, mismo cliente).

- T020: con el id de un mensaje de otro cliente del mismo negocio, no cambia.
- T021: con el id de un mensaje de otro negocio, no cambia. Lo impiden la RLS
  **y** el filtro de conversación, cada uno por su lado.
- T022: con el id de un mensaje saliente de la misma conversación, no cambia.
"""

from __future__ import annotations

from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.runtime.dispatcher import accept_inbound
from nexus_worker.runtime.message_changes import find_target

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Message, MessageDirection

from ..integration._turn_world import World, make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

ANA = "+34600111222"
LUIS = "+34600999888"


def _change(world: World, kind: str, target: str, *, user: str = ANA) -> Any:
    return world.event(
        "texto cambiado" if kind == "edit" else "",
        user=user,
        kind=kind,
        provider="meta_instagram",
        wamid=f"{kind}:{target}:{user}",
        details={"target_provider_id": target},
    )


async def _row(world: World, wamid: str) -> Message:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        row = (
            await s.execute(sa.select(Message).where(Message.provider_message_id == wamid))
        ).scalar_one()
        s.expunge(row)
        return row


def _untouched(row: Message, content: str) -> None:
    assert row.content == content
    assert row.edited_at is None and row.previous_content is None
    assert row.deleted_at is None
    assert not (row.interactive_payload or {}).get("unsent")


@pytest.mark.parametrize("kind", ["edit", "delete"])
async def test_another_customer_same_tenant(db_session, kind: str) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event("mi DNI es 123", wamid="mid.luis", user=LUIS))
    await accept_inbound(world.event("hola", wamid="mid.ana"))

    accepted = await accept_inbound(_change(world, kind, "mid.luis"))

    assert accepted.no_turn == kind
    _untouched(await _row(world, "mid.luis"), "mi DNI es 123")
    change = await _row(world, f"{kind}:mid.luis:{ANA}")
    assert change.details == {"target_provider_id": "mid.luis", "has_target": False}


@pytest.mark.parametrize("kind", ["edit", "delete"])
async def test_another_tenant(db_session, kind: str) -> None:
    a = await make_world(db_session)
    b = await make_world(db_session)
    await accept_inbound(b.event("datos del negocio B", wamid="mid.b"))
    first = await accept_inbound(a.event("hola", wamid="mid.a"))
    assert first.conversation_id is not None

    # RLS y filtro juntos: el camino de verdad.
    await accept_inbound(_change(a, kind, "mid.b"))
    _untouched(await _row(b, "mid.b"), "datos del negocio B")

    # El filtro solo: dentro del negocio B (la RLS deja ver su mensaje), buscar
    # el original en la conversación del negocio A no lo encuentra.
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, b.tenant_id):
        visible = await s.scalar(
            sa.select(Message.id).where(Message.provider_message_id == "mid.b")
        )
        assert visible is not None, "la RLS de B sí deja verlo"
        assert (
            await find_target(s, conversation_id=first.conversation_id, target_provider_id="mid.b")
            is None
        )


@pytest.mark.parametrize("kind", ["edit", "delete"])
async def test_outbound_message(db_session, kind: str) -> None:
    world = await make_world(db_session)
    first = await accept_inbound(world.event("hola", wamid="mid.in"))
    assert first.conversation_id is not None
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        s.add(
            Message(
                tenant_id=world.tenant_id,
                conversation_id=first.conversation_id,
                direction=MessageDirection.OUTBOUND,
                content="Tu cita es el lunes a las 10",
                provider_message_id="mid.out",
                tool_calls=[],
                actor_kind="agent",
            )
        )
        await s.commit()

    await accept_inbound(_change(world, kind, "mid.out"))

    _untouched(await _row(world, "mid.out"), "Tu cita es el lunes a las 10")

"""Spec 102, T014: una edición no abre turno (2.1, 2.1a, 2.2, 2.4, 3.1).

Por el despachador de verdad (``accept_inbound``) contra la base de verdad:

1. edición de Instagram de un mensaje ya respondido: el original guarda el texto
   nuevo, ``previous_content`` y ``edited_at``, y no hay turno;
2. edición de un mensaje que espera su turno: el turno lee el texto nuevo y hay
   una sola respuesta;
3. varias ediciones: queda la última, y ``previous_content`` es la penúltima;
4. edición de WhatsApp sin origen: fila ``kind='edit'`` con
   ``no_reply_reason='edit'``, sin turno y sin cambiar ningún mensaje;
5. edición con un id que no está en la conversación: se guarda sin origen, sin
   turno, y el otro mensaje no cambia.

Además, una edición no es un mensaje nuevo: no manda los ticks azules, no mueve
la ventana de 24 h ni el orden de la Bandeja y no reabre una conversación
cerrada.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from fakeredis import aioredis as fakeaioredis
from nexus_worker.runtime import turns
from nexus_worker.runtime.dispatcher import accept_inbound
from nexus_worker.streams import consumer as consumer_mod

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Conversation, ConversationStatus, Message

from .._turn_world import RecordingPipeline, conversation_of, inbound_rows, make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

ANA = "+34600111222"
LUIS = "+34600999888"
STREAM = "nexus:inbound:standard"
GROUP = "nexus-worker"
WINDOW_MS = 3000


def _edit(
    world: Any, target: str | None, text: str, *, n: int = 1, user: str = ANA, **extra: Any
) -> Any:
    details: dict[str, Any] = {"target_provider_id": target}
    if target is None:
        details["has_target"] = False
    else:
        details["num_edit"] = n
    return world.event(
        text if target else "[unsupported:edit]",
        user=user,
        kind="edit",
        provider="meta_instagram" if target else "meta",
        wamid=f"edit:{target}:{n}" if target else f"wamid.edit.{uuid.uuid4().hex[:8]}",
        details=details,
        **extra,
    )


async def _message(world: Any, wamid: str) -> Message:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        row = (
            await s.execute(sa.select(Message).where(Message.provider_message_id == wamid))
        ).scalar_one()
        s.expunge(row)
        return row


async def _answered(world: Any, conversation_id: uuid.UUID) -> None:
    """El turno del mensaje ya corrió y terminó."""
    claim = await turns.claim_turn(world.tenant_id, conversation_id)
    assert claim.kind == "claimed" and claim.turn is not None
    await turns.finish_turn(claim.turn, state="done")


async def test_an_edit_of_an_answered_message_changes_it_and_opens_no_turn(db_session) -> None:
    world = await make_world(db_session)
    first = await accept_inbound(world.event("Hola, si, confirmada v", wamid="mid.orig"))
    assert first.conversation_id is not None
    await _answered(world, first.conversation_id)

    accepted = await accept_inbound(_edit(world, "mid.orig", "Hola, sí, confirmada"))

    assert accepted.no_turn == "edit"
    original = await _message(world, "mid.orig")
    assert original.content == "Hola, sí, confirmada"
    assert original.previous_content == "Hola, si, confirmada v"
    assert original.edited_at is not None
    change = await _message(world, "edit:mid.orig:1")
    assert change.kind == "edit"
    assert change.no_reply_reason == "edit"
    assert change.content == ""
    assert change.details == {"target_provider_id": "mid.orig", "has_target": True}
    assert change.turn_id is None
    claim = await turns.claim_turn(world.tenant_id, first.conversation_id)
    assert claim.kind == "none", "la edición no deja nada que contestar"


async def test_an_edit_before_the_turn_is_read_by_the_turn_once(db_session) -> None:
    world = await make_world(db_session)
    redis = fakeaioredis.FakeRedis()
    await redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    pipeline = RecordingPipeline()

    async def consume(fields: dict[str, str]) -> None:
        await redis.xadd(STREAM, fields)
        resp = await redis.xreadgroup(groupname=GROUP, consumername="c1", streams={STREAM: ">"})
        entry_id, raw = resp[0][1][0]
        assert await consumer_mod.handle_entry(
            redis,
            pipeline=pipeline,
            stream=STREAM,
            group=GROUP,
            entry_id=entry_id,
            raw_fields=raw,
            coalesce_window_ms=WINDOW_MS,
        )

    base = {
        "tenant_id": str(world.tenant_id),
        "channel_id": str(world.channel_id),
        "user_id": ANA,
        "provider": "meta_instagram",
    }
    await consume({**base, "content": "quiero cita el lunes", "provider_message_id": "mid.p"})
    await consume(
        {
            **base,
            "content": "quiero cita el martes",
            "provider_message_id": "edit:mid.p:1",
            "kind": "edit",
            "details": '{"target_provider_id":"mid.p","num_edit":1}',
        }
    )
    ran = await consumer_mod.drain_due_turns(
        redis,
        queues=[turns.due_queue(STREAM)],
        pipeline=pipeline,
        now_ms=int(time.time() * 1000) + WINDOW_MS + 1,
    )

    assert ran == 1
    assert len(pipeline.calls) == 1, "una sola respuesta"
    said = pipeline.calls[0]["user_message"]
    assert "martes" in said and "lunes" not in said
    rows = await inbound_rows(world)
    taken = [r for r in rows if r.turn_id is not None]
    assert [r.provider_message_id for r in taken] == ["mid.p"]


async def test_several_edits_keep_the_last_text_and_the_one_before(db_session) -> None:
    world = await make_world(db_session)
    first = await accept_inbound(world.event("uno", wamid="mid.many"))
    assert first.conversation_id is not None
    await _answered(world, first.conversation_id)

    for n, text in enumerate(("dos", "tres", "cuatro"), start=1):
        assert (await accept_inbound(_edit(world, "mid.many", text, n=n))).no_turn == "edit"

    original = await _message(world, "mid.many")
    assert original.content == "cuatro"
    assert original.previous_content == "tres"


async def test_a_whatsapp_edit_without_its_original_changes_nothing(db_session) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event("Hola, si, confirmada v", wamid="wamid.ok"))
    before = {r.id: (r.content, r.edited_at) for r in await inbound_rows(world)}

    accepted = await accept_inbound(_edit(world, None, ""))

    assert accepted.no_turn == "edit"
    rows = await inbound_rows(world)
    (change,) = [r for r in rows if r.id not in before]
    assert change.kind == "edit"
    assert change.no_reply_reason == "edit"
    assert change.content == "", "ni la marca [unsupported:edit] ni nada que leer"
    assert change.details == {"target_provider_id": None, "has_target": False}
    assert {r.id: (r.content, r.edited_at) for r in rows if r.id in before} == before


async def test_an_edit_whose_original_is_not_in_the_conversation_is_kept_without_it(
    db_session,
) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event("mi dirección es la calle 5", wamid="mid.luis", user=LUIS))
    await accept_inbound(world.event("hola", wamid="mid.ana"))

    accepted = await accept_inbound(_edit(world, "mid.luis", "otra cosa"))

    assert accepted.no_turn == "edit"
    other = await _message(world, "mid.luis")
    assert other.content == "mi dirección es la calle 5"
    assert other.edited_at is None and other.previous_content is None
    change = await _message(world, "edit:mid.luis:1")
    assert change.details == {"target_provider_id": "mid.luis", "has_target": False}
    assert change.no_reply_reason == "edit"


async def test_an_edit_is_not_a_new_message(db_session, monkeypatch) -> None:
    """Sin ticks azules, sin mover la ventana de 24 h ni el orden de la Bandeja,
    y sin reabrir una conversación cerrada."""
    receipts: list[Any] = []

    async def receipt(**kw: Any) -> None:
        receipts.append(kw)

    monkeypatch.setattr("nexus_worker.runtime.dispatcher.send_read_receipt", receipt)
    world = await make_world(db_session)
    first = await accept_inbound(world.event("hola", wamid="mid.closed"))
    assert first.conversation_id is not None
    await _answered(world, first.conversation_id)
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        await s.execute(
            sa.update(Conversation)
            .where(Conversation.id == first.conversation_id)
            .values(status=ConversationStatus.CLOSED)
        )
        await s.commit()
    before = await conversation_of(world)

    await accept_inbound(_edit(world, "mid.closed", "hola!", mark_read=True))

    after = await conversation_of(world)
    assert after.status == ConversationStatus.CLOSED
    assert after.last_inbound_at == before.last_inbound_at
    assert after.last_message_at == before.last_message_at
    assert receipts == []


async def test_an_edit_from_someone_without_a_conversation_creates_nothing(db_session) -> None:
    world = await make_world(db_session)

    accepted = await accept_inbound(_edit(world, "mid.nowhere", "hola", user=LUIS))

    assert accepted.no_turn == "edit"
    assert accepted.message_id is None
    assert await inbound_rows(world) == []

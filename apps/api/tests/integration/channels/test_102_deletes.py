"""Spec 102, T015: un borrado no abre turno (2.5, 2.6, 2.7, 3.1).

1. Borrado de Instagram: vacía el contenido, los ``details`` y el archivo
   guardado, y pone ``deleted_at``; no hay turno.
2. Borrado de un mensaje que espera su turno: sale del turno, y si era el único
   no hay turno.
3. La Bandeja da por borrado un mensaje con ``deleted_at`` **o** con ``unsent``
   (filas escritas por el código de antes).
4. Borrado de WhatsApp sin origen: fila ``kind='delete'`` sin turno.
5. El archivo borrado sale del almacén solo si ninguna otra fila lo usa: la
   copia «[comprobante]» que una revisión de pago reenvía al revisor comparte la
   clave, y sobrevive al borrado del original.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.runtime import turns
from nexus_worker.runtime.dispatcher import accept_inbound

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Conversation, Message, MessageDirection
from nexus_api.services import inbox_view, payment_reviews
from nexus_api.services.agent_payment_review import Reviewer
from nexus_api.services.media_storage import storage as media_storage
from nexus_api.services.media_storage.storage import InMemoryMediaStorage, MediaStorageError

from .._turn_world import inbound_rows, make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

ANA = "+34600111222"
DANIELA = Reviewer(phone="+56991280655", name="Daniela")
RECEIPT = b"\xff\xd8\xff\xe0 comprobante"


def _delete(world: Any, target: str | None, *, user: str = ANA) -> Any:
    return world.event(
        "",
        user=user,
        kind="delete",
        provider="meta_instagram" if target else "meta",
        wamid=f"delete:{target}" if target else f"wamid.delete.{uuid.uuid4().hex[:8]}",
        details={"target_provider_id": target},
    )


async def _message(world: Any, wamid: str) -> Message:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        row = (
            await s.execute(sa.select(Message).where(Message.provider_message_id == wamid))
        ).scalar_one()
        s.expunge(row)
        return row


async def test_a_delete_empties_the_message_and_opens_no_turn(db_session) -> None:
    world = await make_world(db_session)
    first = await accept_inbound(
        world.event(
            "mi foto del DNI",
            wamid="mid.photo",
            kind="image",
            media_kind="image",
            media_s3_key=f"tenants/{world.tenant_id}/inbound/mid.photo.jpg",
            media_mime="image/jpeg",
            media_size_bytes=2048,
            media_filename="dni.jpg",
            details={"caption": "dni"},
        )
    )
    assert first.conversation_id is not None
    claim = await turns.claim_turn(world.tenant_id, first.conversation_id)
    assert claim.turn is not None
    await turns.finish_turn(claim.turn, state="done")

    accepted = await accept_inbound(_delete(world, "mid.photo"))

    assert accepted.no_turn == "delete"
    gone = await _message(world, "mid.photo")
    assert gone.content == ""
    assert gone.details is None and gone.previous_content is None
    assert gone.media_s3_key is None and gone.media_kind is None
    assert gone.media_filename is None and gone.media_mime is None
    assert gone.media_transcript is None
    assert gone.deleted_at is not None
    assert gone.interactive_payload == {"unsent": True}, "el código viejo lo sigue leyendo"
    change = await _message(world, "delete:mid.photo")
    assert change.kind == "delete"
    assert change.no_reply_reason == "delete"
    assert change.details == {"target_provider_id": "mid.photo", "has_target": True}
    assert (await turns.claim_turn(world.tenant_id, first.conversation_id)).kind == "none"


async def test_a_deleted_pending_message_leaves_the_turn(db_session) -> None:
    world = await make_world(db_session)
    only = await accept_inbound(world.event("hola", wamid="mid.only"))
    assert only.conversation_id is not None

    await accept_inbound(_delete(world, "mid.only"))

    claim = await turns.claim_turn(world.tenant_id, only.conversation_id)
    assert claim.kind == "none", "era el único: no hay turno"

    await accept_inbound(world.event("quiero cita", wamid="mid.keep"))
    await accept_inbound(world.event("perdón, me equivoqué", wamid="mid.drop"))
    await accept_inbound(_delete(world, "mid.drop"))
    claim = await turns.claim_turn(world.tenant_id, only.conversation_id)
    assert claim.kind == "claimed" and claim.turn is not None
    kept = await _message(world, "mid.keep")
    assert claim.turn.message_ids == (kept.id,)


async def test_the_inbox_reads_deleted_at_or_unsent(db_session) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event("borrado nuevo", wamid="mid.new"))
    await accept_inbound(world.event("borrado viejo", wamid="mid.old"))
    await accept_inbound(_delete(world, "mid.new"))
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        # Una fila escrita por el código de antes: solo la marca ``unsent``.
        await s.execute(
            sa.update(Message)
            .where(Message.provider_message_id == "mid.old")
            .values(content="", interactive_payload={"unsent": True})
        )
        await s.commit()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        conversation = (await s.execute(sa.select(Conversation))).scalar_one()
        items, _ = await inbox_view.thread(
            s, conversation, tenant_id=world.tenant_id, me="op", before=None, limit=50
        )
    deleted = {i.id for i in items if i.type == "message" and i.unsent}
    new = await _message(world, "mid.new")
    old = await _message(world, "mid.old")
    assert {new.id, old.id} <= deleted


async def test_a_whatsapp_delete_without_its_original_changes_nothing(db_session) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event("hola", wamid="wamid.stay"))
    before = {r.id: r.content for r in await inbound_rows(world)}

    accepted = await accept_inbound(_delete(world, None))

    assert accepted.no_turn == "delete"
    rows = await inbound_rows(world)
    (change,) = [r for r in rows if r.id not in before]
    assert change.kind == "delete"
    assert change.no_reply_reason == "delete"
    assert change.details == {"target_provider_id": None, "has_target": False}
    assert {r.id: r.content for r in rows if r.id in before} == before


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> InMemoryMediaStorage:
    """El almacén que lee el despachador (``get_media_storage``), solo para la prueba."""
    store = InMemoryMediaStorage()
    monkeypatch.setattr(media_storage, "_singleton", store)
    return store


async def _receipt(world: Any, storage: InMemoryMediaStorage) -> tuple[Any, str]:
    """Ana manda la foto del comprobante; el archivo ya está guardado."""
    key = f"tenants/{world.tenant_id}/inbound/mid.receipt.jpg"
    await storage.put_object(key=key, content=RECEIPT, content_type="image/jpeg")
    accepted = await accept_inbound(
        world.event(
            "[media:image]",
            wamid="mid.receipt",
            kind="image",
            media_kind="image",
            media_s3_key=key,
            media_mime="image/jpeg",
            media_size_bytes=len(RECEIPT),
        )
    )
    assert accepted.conversation_id is not None
    return accepted, key


async def _rows_with_key(world: Any, key: str) -> list[Message]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        rows = list(
            (await s.execute(sa.select(Message).where(Message.media_s3_key == key))).scalars()
        )
        for row in rows:
            s.expunge(row)
        return rows


async def test_a_receipt_forwarded_to_a_reviewer_survives_the_delete(
    db_session, storage: InMemoryMediaStorage
) -> None:
    world = await make_world(db_session)
    # La revisora escribió hoy al número (WhatsApp manda el número sin «+»): su
    # ventana de 24 h está abierta.
    await accept_inbound(world.event("hola", user=DANIELA.phone.lstrip("+")))
    first, key = await _receipt(world, storage)
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        conversation = await s.get(Conversation, first.conversation_id)
        assert conversation is not None
        opened = await payment_reviews.open_review(
            s,
            conversation=conversation,
            reviewers=[DANIELA],
            business="Barbería Cultor",
            method="transfer",
            summary={"total": "$10.000"},
        )
    assert opened.notified == 1
    (copy,) = [
        r for r in await _rows_with_key(world, key) if r.direction == MessageDirection.OUTBOUND
    ]
    assert copy.content == "[comprobante]"

    accepted = await accept_inbound(_delete(world, "mid.receipt"))

    assert accepted.no_turn == "delete"
    gone = await _message(world, "mid.receipt")
    assert gone.deleted_at is not None
    assert gone.media_s3_key is None, "la fila borrada pierde la clave igual"
    assert [r.id for r in await _rows_with_key(world, key)] == [copy.id]
    assert await storage.get_object(key) == (RECEIPT, "image/jpeg"), "la copia sigue viéndose"


async def test_without_a_copy_the_deleted_file_leaves_the_storage(
    db_session, storage: InMemoryMediaStorage
) -> None:
    world = await make_world(db_session)
    _, key = await _receipt(world, storage)

    await accept_inbound(_delete(world, "mid.receipt"))

    assert (await _message(world, "mid.receipt")).media_s3_key is None
    assert await _rows_with_key(world, key) == []
    with pytest.raises(MediaStorageError):
        await storage.get_object(key)

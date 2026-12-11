"""«Vaciar» y «Eliminar» un chat, y el filtro por canal de la Bandeja (owner,
2026-11-01). Lo que fija este archivo:

- vaciar deja el chat sin nada que leer y no mueve la ventana de Meta;
- eliminar lo saca de la Bandeja y su id deja de existir para ella;
- nada se borra de verdad (constitución §IV): las filas siguen ahí;
- las dos acciones quedan auditadas, sin contenido;
- otro cliente no alcanza la conversación;
- la lista se filtra por tipo de canal.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import (
    AuditLog,
    Channel,
    ChannelStatus,
    ChannelType,
    Conversation,
    ConversationStatus,
    Message,
    MessageDirection,
    MessageStatus,
)
from nexus_api.services.message_view import MessageFacts, view
from tests.conftest import make_inbox

pytestmark = pytest.mark.asyncio

BASE = "/console/lite/inbox/conversations"


async def _rows(db_session, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> int:
    async with tenant_scoped_session(db_session, tenant_id):
        count = await db_session.scalar(
            sa.select(sa.func.count())
            .select_from(Message)
            .where(Message.conversation_id == conversation_id)
        )
    await db_session.commit()
    return int(count or 0)


async def test_clear_empties_the_chat_and_keeps_the_rows(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0, c1 = inbox["conversations"]
    window = datetime.now(UTC) - timedelta(hours=3)
    await db_session.execute(
        sa.update(Conversation).where(Conversation.id == c0).values(last_inbound_at=window)
    )
    await db_session.commit()
    before = await _rows(db_session, w["tenant_id"], c0)
    assert before > 0

    r = await client.post(f"{BASE}/{c0}/clear", headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(c0)

    thread = (await client.get(f"{BASE}/{c0}/messages", headers=inbox["headers"]())).json()
    assert thread["items"] == []
    listed = (await client.get(BASE, headers=inbox["headers"]())).json()["items"]
    row = next(i for i in listed if i["id"] == str(c0))
    assert row["last_message"] is None
    # La otra conversación no se entera.
    other = (await client.get(f"{BASE}/{c1}/messages", headers=inbox["headers"]())).json()
    assert other["items"] != []

    assert await _rows(db_session, w["tenant_id"], c0) == before
    db_session.expire_all()
    async with tenant_scoped_session(db_session, w["tenant_id"]):
        conv = await db_session.get(Conversation, c0)
        assert conv is not None
        assert conv.last_inbound_at == window
        audit = await db_session.scalar(
            sa.select(AuditLog).where(
                AuditLog.action == "inbox.cleared", AuditLog.target == f"conversation:{c0}"
            )
        )
        assert audit is not None
        assert audit.after_json == {}
    await db_session.commit()


async def test_archive_takes_it_out_of_the_inbox(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0, c1 = inbox["conversations"]
    await db_session.execute(
        sa.update(Conversation)
        .where(Conversation.id == c0)
        .values(status=ConversationStatus.ESCALATED, agent_active=False)
    )
    await db_session.commit()
    before = await _rows(db_session, w["tenant_id"], c0)

    r = await client.post(f"{BASE}/{c0}/archive", headers=inbox["headers"]())
    assert r.status_code == 204, r.text

    assert (await client.get(f"{BASE}/{c0}", headers=inbox["headers"]())).status_code == 404
    for params in ({}, {"filter": "resolved"}, {"filter": "waiting"}):
        listed = await client.get(BASE, headers=inbox["headers"](), params=params)
        assert str(c0) not in [i["id"] for i in listed.json()["items"]]
    counts = (await client.get("/console/lite/inbox/counts", headers=inbox["headers"]())).json()
    assert counts["waiting"] == 0
    assert str(c1) in [
        i["id"] for i in (await client.get(BASE, headers=inbox["headers"]())).json()["items"]
    ]

    assert await _rows(db_session, w["tenant_id"], c0) == before
    db_session.expire_all()
    async with tenant_scoped_session(db_session, w["tenant_id"]):
        conv = await db_session.get(Conversation, c0)
        assert conv is not None
        assert conv.attended_at is None
        # Si vuelve a escribir, responde el agente.
        assert conv.status == ConversationStatus.CLOSED
        assert conv.agent_active is True
        assert await db_session.scalar(
            sa.select(AuditLog).where(
                AuditLog.action == "inbox.archived", AuditLog.target == f"conversation:{c0}"
            )
        )
    await db_session.commit()


async def test_another_clients_conversation_does_not_exist(
    client, db_session, console_world
) -> None:
    a, b = console_world["a"], console_world["b"]
    mine = await make_inbox(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    theirs = await make_inbox(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    target = theirs["conversations"][0]
    assert (
        await client.post(f"{BASE}/{target}/clear", headers=mine["headers"]())
    ).status_code == 404
    assert (
        await client.post(f"{BASE}/{target}/archive", headers=mine["headers"]())
    ).status_code == 404


async def test_the_list_filters_by_channel(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0, c1 = inbox["conversations"]
    async with tenant_scoped_session(db_session, w["tenant_id"]):
        conv = await db_session.get(Conversation, c1)
        assert conv is not None
        ig = Channel(
            tenant_id=w["tenant_id"],
            type=ChannelType.INSTAGRAM,
            provider="meta_instagram",
            provider_identifier=f"ig-{uuid.uuid4().hex[:8]}",
            status=ChannelStatus.ACTIVE,
            config={},
        )
        db_session.add(ig)
        await db_session.flush()
        conv.channel_id = ig.id
    await db_session.commit()

    async def ids(**params: str) -> list[str]:
        r = await client.get(BASE, headers=inbox["headers"](), params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert await ids(channel="instagram") == [str(c1)]
    assert await ids(channel="whatsapp") == [str(c0)]
    assert await ids(channel="messenger") == []
    assert sorted(await ids()) == sorted([str(c0), str(c1)])
    body = (await client.get(BASE, headers=inbox["headers"]())).json()
    assert body["channel_kinds"] == ["instagram", "whatsapp"]
    assert (
        await client.get(BASE, headers=inbox["headers"](), params={"channel": "paloma"})
    ).status_code == 422


async def test_a_reaction_reads_in_words_and_never_its_target() -> None:
    raw = "[reaction:❤:on=bmV3X2lnX2RtX2l0ZW06MTpJR01lc3NhZA]"
    facts = MessageFacts(direction="inbound", content=raw)
    assert view(facts).readable == "Reaccionó ❤ a un mensaje"
    assert view(facts).preview == "Reaccionó ❤ a un mensaje"
    assert "bmV3" not in view(facts).preview
    removed = MessageFacts(direction="inbound", content="[reaction:(removed):on=abc]")
    assert view(removed).preview == "Quitó su reacción a un mensaje"
    text = MessageFacts(direction="inbound", content="hello [reaction:x:on=y]")
    assert view(text).readable == "hello [reaction:x:on=y]"


async def test_the_list_preview_comes_from_the_view(client, db_session, console_world) -> None:
    """Spec 103 (T004, 3.1): el resumen de la lista sin marcas, con el nombre del
    formato y su dato breve; la fila de una edición no pasa por último mensaje."""
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0, c1 = inbox["conversations"]
    now = datetime.now(UTC)

    def _in(conv, seconds: int, **kw) -> Message:
        return Message(
            tenant_id=w["tenant_id"],
            conversation_id=conv,
            direction=MessageDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            created_at=now + timedelta(seconds=seconds),
            **kw,
        )

    db_session.add_all(
        [
            _in(
                c0,
                1,
                content="[media:document]",
                kind="document",
                media_kind="document",
                media_filename="menu.pdf",
                media_s3_key="k",
            ),
            _in(c1, 1, content="[location:lat=10.492600,lon=-66.852800]Casa"),
            # La fila de una edición (102, D9): no es el último mensaje.
            _in(c1, 2, content="", kind="edit", no_reply_reason="edit"),
        ]
    )
    await db_session.commit()

    r = await client.get(BASE, headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    last = {i["id"]: i["last_message"] for i in r.json()["items"]}
    assert last[str(c0)]["preview"] == "Documento · menu.pdf"
    assert last[str(c0)]["format"] == "document"
    assert last[str(c1)]["preview"] == "Ubicación: Casa"
    assert last[str(c1)]["format"] == "location"
    assert all("[" not in m["preview"] for m in last.values() if m)

    english = await client.get(BASE, headers={**inbox["headers"](), "Accept-Language": "en"})
    last_en = {i["id"]: i["last_message"] for i in english.json()["items"]}
    assert last_en[str(c0)]["preview"] == "Document · menu.pdf"


async def test_the_agent_forgets_what_the_inbox_stopped_showing(
    client, db_session, console_world
) -> None:
    from nexus_worker.runtime.pipeline import _load_recent_history

    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    cleared, archived = inbox["conversations"]
    assert await _load_recent_history(w["tenant_id"], str(cleared)) != []
    assert await _load_recent_history(w["tenant_id"], str(archived)) != []

    r = await client.post(f"{BASE}/{cleared}/clear", headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    assert await _load_recent_history(w["tenant_id"], str(cleared)) == []

    # Eliminada, el siguiente mensaje marca desde dónde se lee (``_mark_attended``).
    r = await client.post(f"{BASE}/{archived}/archive", headers=inbox["headers"]())
    assert r.status_code == 204, r.text
    now = datetime.now(UTC)
    await db_session.execute(
        sa.update(Conversation).where(Conversation.id == archived).values(attended_at=now)
    )
    await db_session.commit()
    assert await _load_recent_history(w["tenant_id"], str(archived)) == []


async def test_after_delete_the_contact_writes_into_an_open_chat_with_only_the_new_message(
    client, db_session, console_world
) -> None:
    """Spec 056 (16.3 y 16.4, retroactiva del commit ``87b7c4cc``). «Eliminar»
    resuelve sin borrar; cuando el contacto vuelve a escribir, el despachador
    (``upsert_conversation_for_customer`` y ``_mark_attended``) la trae de vuelta
    a «Abiertas» con solo el mensaje nuevo. Las dos acciones quedan en la
    auditoría con quién las hizo, ``client:<correo>``."""
    from nexus_worker.persistence.messages import (
        persist_inbound_message,
        upsert_conversation_for_customer,
    )
    from nexus_worker.runtime.dispatcher import _mark_attended

    from nexus_api.db.models import ClientMembership

    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    deleted, emptied = inbox["conversations"]
    me = inbox["headers"]
    assert (await client.post(f"{BASE}/{deleted}/archive", headers=me())).status_code == 204
    assert (await client.post(f"{BASE}/{emptied}/clear", headers=me())).status_code == 200

    async with tenant_scoped_session(db_session, w["tenant_id"]):
        old = await db_session.get(Conversation, deleted)
        assert old is not None
        conv = await upsert_conversation_for_customer(
            db_session, channel_id=old.channel_id, customer_id=old.customer_id
        )
        msg = await persist_inbound_message(
            db_session, conversation_id=conv.id, content="Hola otra vez"
        )
        _mark_attended(conv, [msg])
        conv.last_message_at = msg.created_at
    await db_session.commit()

    listed = (await client.get(BASE, headers=me())).json()["items"]
    row = next(i for i in listed if i["id"] == str(conv.id))
    assert row["state"] == "agent", "en «Abiertas», con el agente"
    thread = (await client.get(f"{BASE}/{conv.id}/messages", headers=me())).json()["items"]
    assert [i["text"] for i in thread if i["type"] == "message"] == ["Hola otra vez"]

    async with tenant_scoped_session(db_session, w["tenant_id"]):
        email = await db_session.scalar(
            sa.select(ClientMembership.email).where(
                ClientMembership.id == inbox["member"]["membership_id"]
            )
        )
        actors = dict(
            (
                await db_session.execute(
                    sa.select(AuditLog.action, AuditLog.actor).where(
                        AuditLog.action.in_(["inbox.archived", "inbox.cleared"])
                    )
                )
            ).all()
        )
    await db_session.commit()
    assert actors == {"inbox.archived": f"client:{email}", "inbox.cleared": f"client:{email}"}

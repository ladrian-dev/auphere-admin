"""Spec 103, T008 — la cita y la reacción no cruzan de conversación (1.4; garantías 1 y 8).

El hilo de la Bandeja enseña ahora el mensaje citado y las reacciones de cada
mensaje. Las dos se buscan por el id de la plataforma (``context_message_id`` y
``reaction_target_wamid`` contra ``provider_message_id``), que **no** es único en
la base. Lo que se fija aquí:

- una cita con el id de un mensaje de otra conversación del mismo negocio, o de
  otro negocio, da ``quote.missing`` y nada de su texto;
- una reacción de otra conversación, o de otro negocio, a un id que coincide con
  uno de esta conversación no aparece sobre él;
- lo que «Vaciar» dejó atrás (antes de ``attended_at``) tampoco se cita.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.db.models import Conversation, Message, MessageDirection, MessageStatus
from tests.conftest import make_inbox

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

BASE = "/console/lite/inbox/conversations"
SECRET_SAME_TENANT = "SECRETO-DE-OTRA-CONVERSACION"
SECRET_OTHER_TENANT = "SECRETO-DE-OTRO-NEGOCIO"
SECRET_CLEARED = "SECRETO-VACIADO"


def _inbound(tenant_id: Any, conv: Any, at: Any, **kw: Any) -> Message:
    return Message(
        tenant_id=tenant_id,
        conversation_id=conv,
        direction=MessageDirection.INBOUND,
        status=MessageStatus.DELIVERED,
        created_at=at,
        **kw,
    )


async def _first_at(db_session, conv) -> Any:
    return (
        await db_session.execute(
            sa.select(sa.func.min(Message.created_at)).where(Message.conversation_id == conv)
        )
    ).scalar_one()


async def test_a_quote_or_a_reaction_never_resolves_outside_its_conversation(
    client, db_session, console_world
) -> None:
    a, b = console_world["a"], console_world["b"]
    mine = await make_inbox(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    theirs = await make_inbox(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    c0, c1 = mine["conversations"]
    foreign = theirs["conversations"][0]
    at0 = await _first_at(db_session, c0)
    at1 = await _first_at(db_session, c1)
    atf = await _first_at(db_session, foreign)
    db_session.add_all(
        [
            # Los citados viven en otra conversación del mismo negocio y en otro negocio.
            _inbound(
                a["tenant_id"],
                c1,
                at1 + timedelta(seconds=20),
                content=SECRET_SAME_TENANT,
                provider_message_id="wamid.SAME",
            ),
            _inbound(
                b["tenant_id"],
                foreign,
                atf + timedelta(seconds=20),
                content=SECRET_OTHER_TENANT,
                provider_message_id="wamid.FOREIGN",
            ),
            # Un mensaje de esta conversación con el id que las otras reaccionan.
            _inbound(
                a["tenant_id"],
                c0,
                at0 + timedelta(seconds=20),
                content="el mío",
                provider_message_id="wamid.MINE",
            ),
            _inbound(
                a["tenant_id"],
                c1,
                at1 + timedelta(seconds=21),
                content="[reaction:🔥:on=wamid.MINE]",
                kind="reaction",
                reaction_emoji="🔥",
                reaction_target_wamid="wamid.MINE",
            ),
            _inbound(
                b["tenant_id"],
                foreign,
                atf + timedelta(seconds=21),
                content="[reaction:💀:on=wamid.MINE]",
                kind="reaction",
                reaction_emoji="💀",
                reaction_target_wamid="wamid.MINE",
            ),
            # Las citas, en esta conversación.
            _inbound(
                a["tenant_id"],
                c0,
                at0 + timedelta(seconds=22),
                content="cita a la vecina",
                context_message_id="wamid.SAME",
            ),
            _inbound(
                a["tenant_id"],
                c0,
                at0 + timedelta(seconds=23),
                content="cita a otro negocio",
                context_message_id="wamid.FOREIGN",
            ),
        ]
    )
    await db_session.commit()

    r = await client.get(f"{BASE}/{c0}/messages", headers=mine["headers"]())
    assert r.status_code == 200, r.text
    assert SECRET_SAME_TENANT not in r.text
    assert SECRET_OTHER_TENANT not in r.text
    assert "🔥" not in r.text and "💀" not in r.text
    by_text = {i["text"]: i for i in r.json()["items"]}
    for text in ("cita a la vecina", "cita a otro negocio"):
        quote = by_text[text]["quote"]
        assert quote["missing"] is True and quote["text"] is None and quote["author"] is None
    assert by_text["el mío"]["reactions"] == []


async def test_what_was_cleared_is_not_quoted_back(client, db_session, console_world) -> None:
    a = console_world["a"]
    mine = await make_inbox(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    c0 = mine["conversations"][0]
    at0 = await _first_at(db_session, c0)
    db_session.add(
        _inbound(
            a["tenant_id"],
            c0,
            at0 - timedelta(minutes=5),
            content=SECRET_CLEARED,
            provider_message_id="wamid.OLD",
        )
    )
    db_session.add(
        _inbound(
            a["tenant_id"],
            c0,
            at0 + timedelta(seconds=20),
            content="¿te acuerdas?",
            context_message_id="wamid.OLD",
        )
    )
    await db_session.execute(
        sa.update(Conversation).where(Conversation.id == c0).values(attended_at=at0)
    )
    await db_session.commit()

    r = await client.get(f"{BASE}/{c0}/messages", headers=mine["headers"]())
    assert r.status_code == 200, r.text
    assert SECRET_CLEARED not in r.text
    quoting = next(i for i in r.json()["items"] if i["text"] == "¿te acuerdas?")
    assert quoting["quote"]["missing"] is True

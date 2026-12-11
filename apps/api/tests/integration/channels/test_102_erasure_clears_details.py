"""Spec 102, T007: borrar a una persona vacía también los datos nuevos (1.5).

``erase_customer_in_channel`` ya vaciaba el contenido, el archivo y la
transcripción. Con la 102 el mensaje guarda además ``details`` (una ubicación,
unos teléfonos, el JSON de lo no soportado), el texto anterior a una edición y
la hora de la edición: se vacían igual. A otra persona no se le toca nada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Channel,
    ChannelStatus,
    ChannelType,
    Conversation,
    ConversationStatus,
    Customer,
    Message,
    MessageDirection,
    MessageStatus,
    Tenant,
    TenantPlan,
    TenantStatus,
)
from nexus_api.services.meta_social_retention import ERASED_TEXT, erase_customer_in_channel

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DETAILS = {"contacts": [{"name": "Luis P", "phones": ["+34 600 111 222"]}]}


async def _world(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID, dict[str, uuid.UUID]]:
    tid = uuid.uuid4()
    db.add(
        Tenant(
            id=tid,
            name="Erase",
            slug=f"erase-{tid.hex[:6]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db.commit()
    channel = Channel(
        tenant_id=tid,
        type=ChannelType.INSTAGRAM,
        provider="meta_instagram",
        provider_identifier=f"IG{tid.hex[:8]}",
        status=ChannelStatus.ACTIVE,
        config={},
    )
    db.add(channel)
    await db.commit()
    people: dict[str, uuid.UUID] = {}
    for igsid in ("IGSID_1", "IGSID_2"):
        customer = Customer(tenant_id=tid, identifier=igsid, preferences={})
        db.add(customer)
        await db.commit()
        conv = Conversation(
            tenant_id=tid,
            channel_id=channel.id,
            customer_id=customer.id,
            status=ConversationStatus.OPEN,
        )
        db.add(conv)
        await db.commit()
        db.add(
            Message(
                tenant_id=tid,
                conversation_id=conv.id,
                direction=MessageDirection.INBOUND,
                status=MessageStatus.DELIVERED,
                content=f"texto nuevo de {igsid}",
                tool_calls=[],
                kind="contacts",
                details=DETAILS,
                previous_content=f"texto viejo de {igsid}",
                edited_at=datetime.now(UTC),
            )
        )
        await db.commit()
        people[igsid] = customer.id
    return tid, channel.id, people


async def _rows(tid: uuid.UUID) -> dict[uuid.UUID, tuple[object, ...]]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, tid):
        rows = await s.execute(
            # By id: the erasure anonymises the identifier too.
            select(
                Customer.id,
                Message.content,
                Message.details,
                Message.previous_content,
                Message.edited_at,
                Message.kind,
            )
            .join(Conversation, Conversation.customer_id == Customer.id)
            .join(Message, Message.conversation_id == Conversation.id)
        )
        return {r[0]: tuple(r[1:]) for r in rows}


async def test_erasing_a_person_empties_details_and_the_edit_trail(db_session) -> None:
    tid, channel_id, people = await _world(db_session)
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, tid):
        emptied = await erase_customer_in_channel(
            s, channel_id=channel_id, customer_id=people["IGSID_1"]
        )
        await s.commit()
    assert emptied == 1

    rows = await _rows(tid)
    content, details, previous, edited_at, kind = rows[people["IGSID_1"]]
    assert (content, details, previous, edited_at) == (ERASED_TEXT, None, None, None)
    # The kind says what it was, not what it said: it stays.
    assert kind == "contacts"

    other = rows[people["IGSID_2"]]
    assert other[0] == "texto nuevo de IGSID_2"
    assert other[1] == DETAILS
    assert other[2] == "texto viejo de IGSID_2"
    assert other[3] is not None

"""Spec 086 — un cliente con contactos en varios canales, para la búsqueda.

Lo comparten la prueba de la búsqueda (``test_086_contacts.py``) y su barrido de
aislamiento (``tests/isolation/test_086_contacts_scope.py``).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import (
    Channel,
    ChannelStatus,
    ChannelType,
    Conversation,
    ConversationStatus,
    Customer,
)

#: Un id de Instagram: Meta lo da en cifras. Nunca es un teléfono.
IG_ID = "17841400000000001"


async def add_channels(db: AsyncSession, tenant_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """WhatsApp, Instagram, Messenger y el Playground del cliente."""
    rows = {
        "whatsapp": Channel(
            tenant_id=tenant_id,
            type=ChannelType.WHATSAPP,
            provider="meta",
            provider_identifier=f"+3460{uuid.uuid4().int % 10**7:07d}",
            config={"phone_number_id": f"PN{uuid.uuid4().hex[:6]}"},
            status=ChannelStatus.ACTIVE,
        ),
        "instagram": Channel(
            tenant_id=tenant_id,
            type=ChannelType.INSTAGRAM,
            provider="meta_instagram",
            provider_identifier=f"ig-{uuid.uuid4().hex[:10]}",
            config={},
            status=ChannelStatus.ACTIVE,
        ),
        "messenger": Channel(
            tenant_id=tenant_id,
            type=ChannelType.MESSENGER,
            provider="meta_messenger",
            provider_identifier=f"page-{uuid.uuid4().hex[:10]}",
            config={},
            status=ChannelStatus.ACTIVE,
        ),
        "playground": Channel(
            tenant_id=tenant_id,
            type=ChannelType.WEB,
            provider="qa_playground",
            provider_identifier=f"qa-{uuid.uuid4().hex[:8]}",
            config={"qa_playground": True},
            status=ChannelStatus.ACTIVE,
        ),
    }
    db.add_all(rows.values())
    await db.flush()
    out = {kind: ch.id for kind, ch in rows.items()}
    await db.commit()
    return out


async def add_contact(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    identifier: str,
    talks: Sequence[tuple[uuid.UUID, datetime | None]] = (),
    **fields: Any,
) -> uuid.UUID:
    """Un contacto y una conversación por cada ``(canal, último mensaje)``."""
    cust = Customer(tenant_id=tenant_id, identifier=identifier, preferences={}, **fields)
    db.add(cust)
    await db.flush()
    for channel_id, last in talks:
        db.add(
            Conversation(
                tenant_id=tenant_id,
                channel_id=channel_id,
                customer_id=cust.id,
                status=ConversationStatus.OPEN,
                last_message_at=last,
                last_inbound_at=last,
                attended_at=last,
            )
        )
    await db.flush()
    cid = cust.id
    await db.commit()
    return cid


__all__ = ["IG_ID", "add_channels", "add_contact"]

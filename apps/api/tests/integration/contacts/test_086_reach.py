"""Spec 086 (T028, requisitos 4.1, 4.3 y 4.5) — a qué teléfono de WhatsApp se le
escribe a una persona.

``whatsapp_phone``: el teléfono de la cita; si no, el teléfono guardado del
contacto; si no, su identificador, solo si es un teléfono de WhatsApp (tiene una
conversación de WhatsApp y ninguna en un canal cuyo identificador es el id de la
plataforma). Nunca el id de Meta de Instagram o Messenger, ni un BSUID.

Y el envío (``streams/outbound.py``): en WhatsApp, el id de Meta de un contacto de
Instagram o Messenger nunca es el destinatario. Lo de siempre no cambia: quien
tiene teléfono recibe en su teléfono; quien solo tiene BSUID, por su BSUID.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
import pytest_asyncio
import sqlalchemy as sa
from nexus_worker.streams.outbound import _drain_tenant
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
from nexus_api.services.contacts.reach import whatsapp_phone
from tests.integration.channels.conftest import FakeWhatsAppAdapter

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BSUID = "CL.300000000000000001"
IG_ID = "17841400000000001"  # id de Meta: cifras, como un teléfono largo
PSID = "24000000000000001"
WA_LINE = "+56933334441"


@pytest_asyncio.fixture
async def shop(db_session: AsyncSession) -> dict[str, Any]:
    tid = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tid,
            name="Alcance",
            slug=f"alcance-{tid.hex[:6]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            owner_phone="+56999990031",
        )
    )
    await db_session.commit()
    lines = {
        "whatsapp": (ChannelType.WHATSAPP, "meta", WA_LINE),
        "instagram": (ChannelType.INSTAGRAM, "meta_instagram", "17841499999999999"),
        "messenger": (ChannelType.MESSENGER, "meta_messenger", "100000000000099"),
    }
    out: dict[str, Any] = {"tenant_id": tid}
    for key, (kind, provider, ident) in lines.items():
        ch = Channel(
            tenant_id=tid,
            type=kind,
            provider=provider,
            provider_identifier=ident,
            status=ChannelStatus.ACTIVE,
        )
        db_session.add(ch)
        await db_session.commit()
        out[key] = ch.id
    return out


@asynccontextmanager
async def scoped(tid: uuid.UUID) -> AsyncIterator[AsyncSession]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, tid):
        yield s


async def _person(
    shop: dict[str, Any], identifier: str, *, on: tuple[str, ...] = (), **kw: Any
) -> uuid.UUID:
    """Un contacto con una conversación en cada canal de ``on``."""
    tid = shop["tenant_id"]
    async with scoped(tid) as s:
        c = Customer(tenant_id=tid, identifier=identifier, preferences={}, **kw)
        s.add(c)
        await s.flush()
        for key in on:
            s.add(
                Conversation(
                    tenant_id=tid,
                    channel_id=shop[key],
                    customer_id=c.id,
                    status=ConversationStatus.OPEN,
                )
            )
        return c.id


async def _reach(shop: dict[str, Any], cid: uuid.UUID | None, booking: str | None = None) -> Any:
    async with scoped(shop["tenant_id"]) as s:
        c = await s.get(Customer, cid) if cid is not None else None
        return await whatsapp_phone(s, c, booking)


# ── whatsapp_phone ──────────────────────────────────────────────────────────


async def test_the_booking_phone_comes_first(shop) -> None:
    ana = await _person(shop, BSUID, bsuid=BSUID, phone="56911112222", on=("whatsapp",))
    assert await _reach(shop, ana, "+52 55 1234 5678") == "525512345678"
    assert await _reach(shop, None, "+56 9 5555 6666") == "56955556666"


async def test_then_the_saved_phone(shop) -> None:
    """BE-2: un contacto de WhatsApp con BSUID tiene su teléfono guardado aparte."""
    ana = await _person(shop, BSUID, bsuid=BSUID, phone="56911112222", on=("whatsapp",))
    assert await _reach(shop, ana) == "56911112222"
    assert await _reach(shop, ana, "123") == "56911112222"  # lo que no es teléfono no cuenta
    # Un contacto de Instagram al que se le guardó el teléfono también tiene WhatsApp.
    gali = await _person(shop, IG_ID, phone="34600111222", on=("instagram",))
    assert await _reach(shop, gali) == "34600111222"


async def test_then_the_identifier_of_a_whatsapp_contact(shop) -> None:
    legacy = await _person(shop, "56911112222", on=("whatsapp",))
    assert await _reach(shop, legacy) == "56911112222"
    plus = await _person(shop, "+56933334444", on=("whatsapp",))
    assert await _reach(shop, plus) == "56933334444"


async def test_an_identifier_without_a_whatsapp_conversation_is_not_a_phone(shop) -> None:
    nowhere = await _person(shop, "56911112222")
    assert await _reach(shop, nowhere) is None


async def test_a_meta_id_is_never_a_phone(shop) -> None:
    gali = await _person(shop, IG_ID, on=("instagram",))
    assert await _reach(shop, gali) is None
    marta = await _person(shop, PSID, on=("messenger",))
    assert await _reach(shop, marta) is None


async def test_a_meta_id_with_a_stray_whatsapp_conversation_is_not_a_phone(shop) -> None:
    """Lo que dejaba el outbox de antes (research R3): el id de Meta tomado por un
    teléfono abría una conversación de WhatsApp en el contacto de Instagram. Esa
    conversación no convierte el id de Meta en un teléfono."""
    gali = await _person(shop, IG_ID, on=("instagram", "whatsapp"))
    assert await _reach(shop, gali) is None


async def test_a_bsuid_is_never_a_phone(shop) -> None:
    ana = await _person(shop, BSUID, bsuid=BSUID, on=("whatsapp",))
    assert await _reach(shop, ana) is None


async def test_a_booking_phone_that_is_the_contacts_own_platform_id_is_not_a_phone(shop) -> None:
    """Las citas del agente de antes de la spec 086 guardaban las cifras del
    identificador como teléfono de la cita: el id de Meta o las cifras del BSUID."""
    gali = await _person(shop, IG_ID, on=("instagram",))
    assert await _reach(shop, gali, f"+{IG_ID}") is None
    marta = await _person(shop, PSID, phone="34600111222", on=("messenger",))
    assert await _reach(shop, marta, f"+{PSID}") == "34600111222"
    ana = await _person(shop, BSUID, bsuid=BSUID, on=("whatsapp",))
    assert await _reach(shop, ana, "+300000000000000001") is None
    # Un contacto de la agenda de antes: su identificador sí es su teléfono.
    legacy = await _person(shop, "56911112222")
    assert await _reach(shop, legacy, "+56911112222") == "56911112222"


async def test_quedate_signs_up_with_the_same_phone(shop) -> None:
    """El alta de Quédate (spec 061, 3.2) usa la misma regla, con ``+``."""
    from nexus_mcp.servers.quedate.accounts import _DbStore

    tid = shop["tenant_id"]
    gali = await _person(shop, IG_ID, on=("instagram", "whatsapp"))
    ana = await _person(shop, BSUID, bsuid=BSUID, phone="56911112222", on=("whatsapp",))
    legacy = await _person(shop, "56933334444", on=("whatsapp",))
    store = _DbStore()
    assert await store.customer_phone(tid, gali) is None
    assert await store.customer_phone(tid, ana) == "+56911112222"
    assert await store.customer_phone(tid, legacy) == "+56933334444"


async def test_nobody_and_no_phone_is_none(shop) -> None:
    assert await _reach(shop, None) is None


# ── el envío: nunca al id de Meta por WhatsApp ──────────────────────────────


async def _pending_on_whatsapp(shop: dict[str, Any], cid: uuid.UUID) -> uuid.UUID:
    tid = shop["tenant_id"]
    async with scoped(tid) as s:
        conv_id = await s.scalar(
            sa.select(Conversation.id).where(
                Conversation.customer_id == cid,
                Conversation.channel_id == shop["whatsapp"],
            )
        )
        assert conv_id is not None
        msg = Message(
            tenant_id=tid,
            conversation_id=conv_id,
            direction=MessageDirection.OUTBOUND,
            status=MessageStatus.PENDING,
            content="Te recordamos tu cita",
            tool_calls=[],
            actor_kind="system",
        )
        s.add(msg)
        await s.flush()
        return msg.id


async def _drain(shop: dict[str, Any]) -> FakeWhatsAppAdapter:
    adapter = FakeWhatsAppAdapter()
    await _drain_tenant(get_sessionmaker(), shop["tenant_id"], {"meta": adapter}, batch_size=10)
    return adapter


async def _message(shop: dict[str, Any], mid: uuid.UUID) -> Message:
    async with scoped(shop["tenant_id"]) as s:
        m = await s.get(Message, mid)
        assert m is not None
        return m


async def test_whatsapp_never_writes_to_a_meta_id(shop) -> None:
    gali = await _person(shop, IG_ID, on=("instagram", "whatsapp"))
    mid = await _pending_on_whatsapp(shop, gali)

    adapter = await _drain(shop)

    assert adapter.text_calls == []
    msg = await _message(shop, mid)
    assert msg.status is MessageStatus.FAILED
    assert msg.failure_code == "no_whatsapp_phone"


async def test_a_meta_contact_with_a_saved_phone_is_written_to_that_phone(shop) -> None:
    gali = await _person(shop, IG_ID, phone="34600111222", on=("instagram", "whatsapp"))
    mid = await _pending_on_whatsapp(shop, gali)

    adapter = await _drain(shop)

    assert [c["recipient"] for c in adapter.text_calls] == ["34600111222"]
    assert (await _message(shop, mid)).status is MessageStatus.SENT


async def test_whatsapp_contacts_are_written_to_as_before(shop) -> None:
    """Un contacto de WhatsApp sin la columna ``phone`` recibe en su identificador;
    uno con BSUID y teléfono, en su teléfono; uno solo con BSUID, por su BSUID
    (spec 050: Meta lo admite como destinatario)."""
    legacy = await _person(shop, "56911112222", on=("whatsapp",))
    with_phone = await _person(shop, BSUID, bsuid=BSUID, phone="56922223333", on=("whatsapp",))
    only_bsuid = await _person(shop, "CL.300000000000000002", on=("whatsapp",))
    for cid in (legacy, with_phone, only_bsuid):
        await _pending_on_whatsapp(shop, cid)

    adapter = await _drain(shop)

    assert sorted(c["recipient"] for c in adapter.text_calls) == sorted(
        ["56911112222", "56922223333", "CL.300000000000000002"]
    )

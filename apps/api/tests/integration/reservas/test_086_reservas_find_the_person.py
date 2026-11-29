"""Spec 086 (T026, requisitos 1.1, 1.6 y 2.3) — Reservas encuentra a la persona
con la regla única.

Una cita o una entrada de la lista de espera hecha desde la consola, sin elegir
contacto, va al contacto que ya tiene ese teléfono: también si el teléfono está
guardado aparte del identificador (WhatsApp con BSUID) y si WhatsApp lo escribe
con ``521`` donde la persona escribió ``52``. Un contacto nuevo de Reservas guarda
el teléfono también como su teléfono.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.db.models import Customer, Reservation, ReservationWaitlist
from tests.conftest import future_day, make_reservas
from tests.integration.reservas._worker import scoped

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BASE = "/console/lite/reservas"
BSUID = "MX.200000000000000001"
MX_521 = "5215512345678"  # como lo escribe WhatsApp
MX_TYPED = "+52 55 1234 5678"  # como lo escribe la persona del equipo


@pytest.fixture
async def salon(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    return await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])


async def _contact(tid: uuid.UUID, identifier: str, **kw: Any) -> uuid.UUID:
    async with scoped(tid) as s:
        c = Customer(tenant_id=tid, identifier=identifier, preferences={}, **kw)
        s.add(c)
        await s.flush()
        return c.id


async def _count(tid: uuid.UUID) -> int:
    async with scoped(tid) as s:
        return int(await s.scalar(sa.select(sa.func.count()).select_from(Customer)) or 0)


async def _book(client: Any, salon: dict[str, Any], phone: str, *, at: str = "10:00") -> uuid.UUID:
    r = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json={
            "date": future_day().isoformat(),
            "time": at,
            "staff_id": str(salon["lucia"]),
            "service_id": str(salon["corte"]),
            "contact": {"name": "Ana Pérez", "phone": phone},
        },
    )
    assert r.status_code == 201, r.text
    async with scoped(salon["tenant_id"]) as s:
        res = await s.get(Reservation, uuid.UUID(r.json()["id"]))
        assert res is not None and res.customer_id is not None
        return res.customer_id


async def _wait(client: Any, salon: dict[str, Any], phone: str) -> uuid.UUID:
    r = await client.post(
        f"{BASE}/waitlist",
        headers=salon["headers"](),
        json={
            "name": "Ana Pérez",
            "phone": phone,
            "date": future_day().isoformat(),
            "service_id": str(salon["corte"]),
        },
    )
    assert r.status_code == 201, r.text
    async with scoped(salon["tenant_id"]) as s:
        entry = await s.get(ReservationWaitlist, uuid.UUID(r.json()["id"]))
        assert entry is not None and entry.customer_id is not None
        return entry.customer_id


async def test_a_booking_with_the_phone_of_a_bsuid_contact_goes_to_that_contact(
    client, salon
) -> None:
    tid = salon["tenant_id"]
    ana = await _contact(tid, BSUID, bsuid=BSUID, phone="56911112222", name="Ana")
    assert await _book(client, salon, "+56 9 1111 2222") == ana
    assert await _count(tid) == 1


async def test_a_waitlist_entry_with_the_phone_of_a_bsuid_contact_goes_to_that_contact(
    client, salon
) -> None:
    tid = salon["tenant_id"]
    ana = await _contact(tid, BSUID, bsuid=BSUID, phone="56911112222", name="Ana")
    assert await _wait(client, salon, "+56911112222") == ana
    assert await _count(tid) == 1


async def test_mexico_52_typed_goes_to_the_521_contact(client, salon) -> None:
    tid = salon["tenant_id"]
    by_column = await _contact(tid, BSUID, bsuid=BSUID, phone=MX_521)
    legacy = await _contact(tid, "5215598765432")  # de antes del BSUID: en el identificador
    assert await _book(client, salon, MX_TYPED) == by_column
    assert await _wait(client, salon, MX_TYPED) == by_column
    assert await _book(client, salon, "+52 55 9876 5432", at="11:00") == legacy
    assert await _count(tid) == 2


async def test_a_new_contact_from_reservas_keeps_the_phone_as_its_phone(client, salon) -> None:
    tid = salon["tenant_id"]
    cid = await _book(client, salon, MX_TYPED)
    async with scoped(tid) as s:
        c = await s.get(Customer, cid)
        assert c is not None
        assert (c.identifier, c.phone) == ("525512345678", "525512345678")
    # Y la persona, cuando escriba por WhatsApp con 521, es ese mismo contacto.
    assert await _wait(client, salon, MX_521) == cid
    assert await _count(tid) == 1


async def test_two_different_numbers_are_two_contacts(client, salon) -> None:
    tid = salon["tenant_id"]
    one = await _book(client, salon, "+52 55 1234 5678")
    two = await _book(client, salon, "+52 55 1234 5679", at="11:00")
    assert one != two
    assert await _count(tid) == 2


# ── el teléfono de la cita del agente (R3, 4.3) ─────────────────────────────


def _registry() -> Any:
    from nexus_mcp import build_default_registry
    from nexus_mcp.registry import reset_default_registry

    reset_default_registry()
    return build_default_registry()


async def _agent_books(
    salon: dict[str, Any], customer_id: uuid.UUID, key: str, **extra: Any
) -> Reservation:
    from nexus_api.core.tenant_context import customer_context, tenant_context

    registry = _registry()
    with tenant_context(salon["tenant_id"]), customer_context(customer_id):
        env = await registry.dispatch(
            "reservas.create",
            {
                "date": future_day().isoformat(),
                "time": "12:00" if key == "a" else "13:00",
                "service_id": str(salon["corte"]),
                "idempotency_key": key,
                **extra,
            },
            whitelist=["reservas.create"],
        )
    booking = env["result"]["booking"]
    assert booking is not None, env["result"]
    async with scoped(salon["tenant_id"]) as s:
        res = await s.get(Reservation, uuid.UUID(booking["id"]))
        assert res is not None
        return res


async def test_the_agent_never_books_a_meta_id_as_the_phone(db_session, salon) -> None:
    from nexus_api.db.models import Channel, ChannelStatus, ChannelType, Conversation

    tid = salon["tenant_id"]
    ig = Channel(
        tenant_id=tid,
        type=ChannelType.INSTAGRAM,
        provider="meta_instagram",
        provider_identifier="17841499999999987",
        status=ChannelStatus.ACTIVE,
    )
    db_session.add(ig)
    await db_session.commit()
    gali = await _contact(tid, "17841400000000087", name="Gali")
    db_session.add(Conversation(tenant_id=tid, channel_id=ig.id, customer_id=gali))
    await db_session.commit()

    # Fase 5 (4.4): sin teléfono al que escribir el agente lo pide (``phone_required``,
    # en test_086_agent_asks_the_phone); la cita lleva el que da, nunca el id de Meta.
    res = await _agent_books(salon, gali, "a", phone="+56 9 5555 6666")

    assert res.customer_id == gali
    assert res.contact_phone == "+56 9 5555 6666"  # como lo dio


async def test_the_agent_books_the_saved_phone_of_a_bsuid_contact(salon) -> None:
    tid = salon["tenant_id"]
    ana = await _contact(tid, BSUID, bsuid=BSUID, phone="56911112222", name="Ana")

    res = await _agent_books(salon, ana, "b")

    assert res.customer_id == ana
    assert res.contact_phone == "+56911112222"

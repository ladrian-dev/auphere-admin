"""Spec 086 (T032, requisitos 5.2 y 2.7) — los contactos son del cliente.

Garantía 1 (RLS) y garantía 8 (el cliente final dentro del tenant), con la
vecina más peligrosa: otro cliente **del mismo partner**, con un contacto que se
llama igual y tiene el mismo teléfono.

- La búsqueda y la ficha nunca devuelven un contacto de la vecina.
- El id de un contacto de la vecina responde el mismo ``404`` que uno que no
  existe, byte a byte: sin oráculo de enumeración.
- Crear una cita, una entrada de la lista de espera o una llegada sin cita con el
  ``customer_id`` de la vecina responde ``404 contact_not_found``, igual que con
  uno que no existe, y no crea nada en ningún cliente.

En rojo bloquea el merge.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from nexus_api.db.models import (
    Customer,
    PartnerTenant,
    Reservation,
    ReservationSettings,
    ReservationWaitlist,
    Tenant,
    TenantPlan,
)
from tests.conftest import future_day, make_reservas
from tests.integration.console.lite._contacts_world import IG_ID, add_channels, add_contact
from tests.integration.reservas._worker import scoped

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

CONTACTS = "/console/lite/contacts"
RESERVAS = "/console/lite/reservas"
NOW = datetime.now(ZoneInfo("UTC"))
ALL_DAY = {
    d: [{"from": "00:00", "to": "23:59"}]
    for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
}


async def _neighbour_with_gali(db: Any, partner_id: uuid.UUID) -> dict[str, Any]:
    """Otro cliente del mismo partner, con su «Gali» (mismo nombre, mismo teléfono)."""
    tid = uuid.uuid4()
    db.add(
        Tenant(
            id=tid,
            name="Vecina",
            slug=f"vecina-{tid.hex[:6]}",
            plan=TenantPlan.PRO,
            partner_id=partner_id,
        )
    )
    await db.flush()
    db.add(
        PartnerTenant(
            partner_id=partner_id,
            external_client_ref=f"vecina-{tid.hex[:6]}",
            tenant_id=tid,
            client_name="Vecina",
        )
    )
    await db.commit()
    ch = await add_channels(db, tid)
    gali = await add_contact(
        db,
        tid,
        identifier=IG_ID,
        name="Gali",
        username="gali.ok",
        phone="34600111222",
        talks=[(ch["instagram"], NOW), (ch["whatsapp"], NOW)],
    )
    return {"tenant_id": tid, "gali": gali}


async def _mine_with_gali(db: Any, tid: uuid.UUID) -> uuid.UUID:
    ch = await add_channels(db, tid)
    return await add_contact(
        db,
        tid,
        identifier="+34600111222",
        name="Gali",
        username="gali.ok",
        phone="34600111222",
        talks=[(ch["whatsapp"], NOW)],
    )


async def _counts(tid: uuid.UUID) -> tuple[int, int, int]:
    async with scoped(tid) as s:
        customers = await s.scalar(sa.select(sa.func.count()).select_from(Customer))
        bookings = await s.scalar(sa.select(sa.func.count()).select_from(Reservation))
        entries = await s.scalar(sa.select(sa.func.count()).select_from(ReservationWaitlist))
        return int(customers or 0), int(bookings or 0), int(entries or 0)


@pytest.fixture
async def salon(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    """Servicios, con la Bandeja y Reservas; su «Gali» y la de la vecina."""
    w = console_world["a"]
    out = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    out["gali"] = await _mine_with_gali(db_session, w["tenant_id"])
    out["neighbour"] = await _neighbour_with_gali(db_session, w["partner_id"])
    return out


@pytest.fixture
async def place(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    """Aforo abierto todo el día (para la llegada sin cita), y su vecina."""
    w = console_world["b"]
    out = await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], mode="capacity"
    )
    tenant = await db_session.get(Tenant, w["tenant_id"])
    tenant.business_hours = ALL_DAY
    settings = await db_session.get(ReservationSettings, w["tenant_id"])
    settings.schedule = {"model": "slots", "step_minutes": 30, "from": "00:00", "to": "23:30"}
    await db_session.commit()
    out["neighbour"] = await _neighbour_with_gali(db_session, w["partner_id"])
    return out


async def test_the_search_never_returns_the_neighbours_contacts(client, salon) -> None:
    foreign = str(salon["neighbour"]["gali"])
    for params in ({"q": "gali"}, {"q": "600111222"}, {"q": "@gali.ok"}, {}):
        r = await client.get(CONTACTS, headers=salon["headers"](), params=params)
        assert r.status_code == 200, r.text
        assert [i["id"] for i in r.json()["items"]] == [str(salon["gali"])], params
        assert foreign not in r.text


async def test_a_neighbours_contact_is_the_same_404_as_a_missing_one(client, salon) -> None:
    foreign = await client.get(
        f"{CONTACTS}/{salon['neighbour']['gali']}", headers=salon["headers"]()
    )
    ghost = await client.get(f"{CONTACTS}/{uuid.uuid4()}", headers=salon["headers"]())
    assert foreign.status_code == ghost.status_code == 404
    assert foreign.content == ghost.content


def _booking(salon: dict[str, Any], customer_id: str) -> dict[str, Any]:
    return {
        "date": future_day().isoformat(),
        "time": "10:00",
        "staff_id": str(salon["lucia"]),
        "service_id": str(salon["corte"]),
        "contact": {"name": "Gali", "phone": "+34600111222", "customer_id": customer_id},
    }


def _entry(salon: dict[str, Any], customer_id: str) -> dict[str, Any]:
    return {
        "name": "Gali",
        "phone": "+34600111222",
        "date": future_day().isoformat(),
        "service_id": str(salon["corte"]),
        "customer_id": customer_id,
    }


async def _same_refusal(
    client: Any, world: dict[str, Any], path: str, body: Any, tids: list[uuid.UUID]
) -> None:
    before = [await _counts(t) for t in tids]
    foreign = await client.post(
        path, headers=world["headers"](), json=body(str(world["neighbour"]["gali"]))
    )
    ghost = await client.post(path, headers=world["headers"](), json=body(str(uuid.uuid4())))
    assert foreign.status_code == ghost.status_code == 404, foreign.text
    assert foreign.json() == {"detail": {"code": "contact_not_found"}}
    assert foreign.content == ghost.content
    assert [await _counts(t) for t in tids] == before


async def test_a_booking_with_a_neighbours_contact_is_contact_not_found(client, salon) -> None:
    tids = [salon["tenant_id"], salon["neighbour"]["tenant_id"]]
    await _same_refusal(
        client, salon, f"{RESERVAS}/bookings", lambda cid: _booking(salon, cid), tids
    )


async def test_a_waitlist_entry_with_a_neighbours_contact_is_contact_not_found(
    client, salon
) -> None:
    tids = [salon["tenant_id"], salon["neighbour"]["tenant_id"]]
    await _same_refusal(client, salon, f"{RESERVAS}/waitlist", lambda cid: _entry(salon, cid), tids)


async def test_a_walkin_with_a_neighbours_contact_is_contact_not_found(client, place) -> None:
    tids = [place["tenant_id"], place["neighbour"]["tenant_id"]]
    await _same_refusal(
        client,
        place,
        f"{RESERVAS}/walkins",
        lambda cid: {"party_size": 2, "name": "Gali", "customer_id": cid},
        tids,
    )

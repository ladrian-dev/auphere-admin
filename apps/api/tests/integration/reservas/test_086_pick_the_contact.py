"""Spec 086 (T034, requisitos 2.2 a 2.7 y 1.4) — la cita va al contacto elegido.

Desde la consola o la app, una persona del equipo elige el contacto
(``customer_id``) al crear una cita, una entrada de la lista de espera o una
llegada sin cita (contrato §3):

- la cita va a ese contacto y no se crea ninguno (2.2);
- un contacto sin teléfono al que escribir pide uno (``422 phone_required``) en la
  cita y en la lista de espera; en la llegada sin cita, no: ya está en el local (2.4);
- el teléfono escrito se guarda en el contacto, con quién y cuándo (2.5);
- si ese teléfono es de otro contacto, queda solo en la cita y la respuesta lo
  dice (``phone_kept_on_booking``) (2.6);
- sin la Bandeja, un ``customer_id`` es ``403``;
- un contacto borrado entre tanto (la retención de Meta) es ``contact_not_found``,
  sin crear nada (2.7);
- y el freno de la cita (spec 080) encuentra la cita para la conversación de ese
  contacto: es el fallo BE-2.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.db.models import (
    Customer,
    Reservation,
    ReservationSettings,
    ReservationWaitlist,
    Tenant,
)
from tests.conftest import future_day, make_reservas
from tests.integration.console.lite._contacts_world import IG_ID, add_channels, add_contact
from tests.integration.reservas._worker import scoped

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BASE = "/console/lite/reservas"
ANA_PHONE = "34600111222"
NEW_PHONE = "+34 611 222 333"
ATTENDED = datetime.now(UTC) - timedelta(hours=1)
ALL_DAY = {
    d: [{"from": "00:00", "to": "23:59"}]
    for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
}


async def _people(db: Any, tid: uuid.UUID) -> dict[str, uuid.UUID]:
    """Gali, de Instagram y sin teléfono, con su conversación abierta; Ana, de
    WhatsApp, con su teléfono guardado."""
    ch = await add_channels(db, tid)
    gali = await add_contact(
        db,
        tid,
        identifier=IG_ID,
        name="Gali",
        username="gali.ok",
        talks=[(ch["instagram"], ATTENDED)],
    )
    ana = await add_contact(
        db,
        tid,
        identifier=f"+{ANA_PHONE}",
        name="Ana",
        phone=ANA_PHONE,
        talks=[(ch["whatsapp"], ATTENDED)],
    )
    return {"gali": gali, "ana": ana, **ch}


@pytest.fixture
async def salon(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    out = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    return {**out, **await _people(db_session, w["tenant_id"])}


@pytest.fixture
async def place(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    """Aforo abierto todo el día: siempre hay una franja ahora para quien llega."""
    w = console_world["b"]
    out = await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], mode="capacity"
    )
    tenant = await db_session.get(Tenant, w["tenant_id"])
    tenant.business_hours = ALL_DAY
    settings = await db_session.get(ReservationSettings, w["tenant_id"])
    settings.schedule = {"model": "slots", "step_minutes": 30, "from": "00:00", "to": "23:30"}
    await db_session.commit()
    return {**out, **await _people(db_session, w["tenant_id"])}


def _booking(salon: dict[str, Any], customer_id: Any, phone: str | None, **kw: Any) -> Any:
    contact: dict[str, Any] = {"name": "Gali", "customer_id": str(customer_id)}
    if phone is not None:
        contact["phone"] = phone
    return {
        "date": future_day().isoformat(),
        "time": kw.pop("at", "10:00"),
        "staff_id": str(salon["lucia"]),
        "service_id": str(salon["corte"]),
        "contact": contact,
        **kw,
    }


def _entry(salon: dict[str, Any], customer_id: Any, phone: str | None) -> Any:
    body: dict[str, Any] = {
        "name": "Gali",
        "date": future_day().isoformat(),
        "service_id": str(salon["corte"]),
        "customer_id": str(customer_id),
    }
    if phone is not None:
        body["phone"] = phone
    return body


def _walkin(customer_id: Any, phone: str | None) -> Any:
    body: dict[str, Any] = {"party_size": 2, "customer_id": str(customer_id)}
    if phone is not None:
        body["phone"] = phone
    return body


async def _customer(tid: uuid.UUID, cid: uuid.UUID) -> Customer:
    async with scoped(tid) as s:
        c = await s.get(Customer, cid)
        assert c is not None
        return c


async def _counts(tid: uuid.UUID) -> tuple[int, int, int]:
    async with scoped(tid) as s:
        customers = await s.scalar(sa.select(sa.func.count()).select_from(Customer))
        bookings = await s.scalar(sa.select(sa.func.count()).select_from(Reservation))
        entries = await s.scalar(sa.select(sa.func.count()).select_from(ReservationWaitlist))
        return int(customers or 0), int(bookings or 0), int(entries or 0)


async def _booking_row(tid: uuid.UUID, rid: str) -> Reservation:
    async with scoped(tid) as s:
        res = await s.get(Reservation, uuid.UUID(rid))
        assert res is not None
        return res


async def _entry_row(tid: uuid.UUID, eid: str) -> ReservationWaitlist:
    async with scoped(tid) as s:
        e = await s.get(ReservationWaitlist, uuid.UUID(eid))
        assert e is not None
        return e


# ── 2.2 — la cita va al contacto elegido ────────────────────────────────────


async def test_a_picked_contact_gets_the_booking_and_no_contact_is_created(client, salon) -> None:
    tid = salon["tenant_id"]
    people, _, _ = await _counts(tid)
    r = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, salon["gali"], NEW_PHONE),
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is False
    res = await _booking_row(tid, r.json()["id"])
    assert res.customer_id == salon["gali"]
    assert (await _counts(tid))[0] == people


async def test_a_picked_contact_gets_the_waitlist_entry(client, salon) -> None:
    tid = salon["tenant_id"]
    people, _, _ = await _counts(tid)
    r = await client.post(
        f"{BASE}/waitlist", headers=salon["headers"](), json=_entry(salon, salon["gali"], NEW_PHONE)
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is False
    assert (await _entry_row(tid, r.json()["id"])).customer_id == salon["gali"]
    assert (await _counts(tid))[0] == people


async def test_a_picked_contact_gets_the_walkin(client, place) -> None:
    tid = place["tenant_id"]
    people, _, _ = await _counts(tid)
    r = await client.post(
        f"{BASE}/walkins", headers=place["headers"](), json=_walkin(place["gali"], None)
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is False
    res = await _booking_row(tid, r.json()["id"])
    assert res.customer_id == place["gali"]
    # Sin nombre escrito, el del contacto.
    assert res.contact_name == "Gali"
    assert (await _counts(tid))[0] == people


# ── 2.4 — sin teléfono, se pide (salvo en la llegada sin cita) ──────────────


async def test_a_contact_without_a_phone_needs_one(client, salon) -> None:
    tid = salon["tenant_id"]
    before = await _counts(tid)
    for phone in (None, "", "123"):
        booking = await client.post(
            f"{BASE}/bookings",
            headers=salon["headers"](),
            json=_booking(salon, salon["gali"], phone),
        )
        assert booking.status_code == 422, (phone, booking.text)
        assert booking.json() == {"detail": {"code": "phone_required"}}
        entry = await client.post(
            f"{BASE}/waitlist", headers=salon["headers"](), json=_entry(salon, salon["gali"], phone)
        )
        assert entry.status_code == 422, (phone, entry.text)
        assert entry.json() == {"detail": {"code": "phone_required"}}
    assert await _counts(tid) == before


async def test_a_contact_with_a_phone_needs_none_and_the_booking_carries_it(client, salon) -> None:
    tid = salon["tenant_id"]
    r = await client.post(
        f"{BASE}/bookings", headers=salon["headers"](), json=_booking(salon, salon["ana"], None)
    )
    assert r.status_code == 201, r.text
    res = await _booking_row(tid, r.json()["id"])
    assert (res.customer_id, res.contact_phone) == (salon["ana"], f"+{ANA_PHONE}")
    e = await client.post(
        f"{BASE}/waitlist", headers=salon["headers"](), json=_entry(salon, salon["ana"], None)
    )
    assert e.status_code == 201, e.text
    assert (await _entry_row(tid, e.json()["id"])).contact_phone == f"+{ANA_PHONE}"


async def test_a_bsuid_contact_needs_no_phone_and_a_typed_one_stays_on_the_booking(
    client, db_session, salon
) -> None:
    """/cso final: un contacto de WhatsApp con BSUID y sin teléfono recibe por su
    BSUID (spec 050), así que no se le pide uno. Un teléfono escrito va solo a la
    cita: guardado en el contacto, el envío le mandaría todas sus respuestas a ese
    número. No es «de otro contacto»: ``phone_kept_on_booking`` es falso."""
    tid = salon["tenant_id"]
    bsuid = "CL.200000000000000861"
    bea = await add_contact(
        db_session,
        tid,
        identifier=bsuid,
        bsuid=bsuid,
        name="Bea",
        talks=[(salon["whatsapp"], ATTENDED)],
    )

    plain = await client.post(
        f"{BASE}/bookings", headers=salon["headers"](), json=_booking(salon, bea, None)
    )
    assert plain.status_code == 201, plain.text
    assert (await _booking_row(tid, plain.json()["id"])).contact_phone is None
    entry = await client.post(
        f"{BASE}/waitlist", headers=salon["headers"](), json=_entry(salon, bea, None)
    )
    assert entry.status_code == 201, entry.text

    typed = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, bea, NEW_PHONE, at="11:00"),
    )
    assert typed.status_code == 201, typed.text
    assert typed.json()["phone_kept_on_booking"] is False
    assert (await _booking_row(tid, typed.json()["id"])).contact_phone == NEW_PHONE
    cust = await _customer(tid, bea)
    assert cust.phone is None and "phone_by" not in cust.preferences


# ── 2.5 — el teléfono escrito se guarda en el contacto ──────────────────────


async def _assert_phone_kept_on_contact(tid: uuid.UUID, cid: uuid.UUID) -> None:
    gali = await _customer(tid, cid)
    assert gali.phone == "34611222333"
    assert gali.identifier == IG_ID  # el identificador no se reescribe nunca
    assert gali.preferences["phone_by"] == "person"
    at = datetime.fromisoformat(gali.preferences["phone_at"])
    assert datetime.now(UTC) - at < timedelta(minutes=5)


async def test_the_typed_phone_is_kept_on_the_contact(client, salon) -> None:
    tid = salon["tenant_id"]
    r = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, salon["gali"], NEW_PHONE),
    )
    assert r.status_code == 201, r.text
    await _assert_phone_kept_on_contact(tid, salon["gali"])
    # Ya tiene teléfono: la siguiente no lo pide, y la cita lo lleva.
    again = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, salon["gali"], None, at="11:00"),
    )
    assert again.status_code == 201, again.text
    assert (await _booking_row(tid, again.json()["id"])).contact_phone == "+34611222333"


async def test_the_waitlist_keeps_the_typed_phone_on_the_contact(client, salon) -> None:
    r = await client.post(
        f"{BASE}/waitlist", headers=salon["headers"](), json=_entry(salon, salon["gali"], NEW_PHONE)
    )
    assert r.status_code == 201, r.text
    await _assert_phone_kept_on_contact(salon["tenant_id"], salon["gali"])


async def test_the_walkin_keeps_the_typed_phone_on_the_contact(client, place) -> None:
    r = await client.post(
        f"{BASE}/walkins", headers=place["headers"](), json=_walkin(place["gali"], NEW_PHONE)
    )
    assert r.status_code == 201, r.text
    await _assert_phone_kept_on_contact(place["tenant_id"], place["gali"])


# ── 2.6 — el teléfono de otro contacto queda solo en la cita ────────────────


async def _assert_not_taken(tid: uuid.UUID, world: dict[str, Any]) -> None:
    gali = await _customer(tid, world["gali"])
    assert gali.phone is None
    assert "phone_by" not in gali.preferences
    ana = await _customer(tid, world["ana"])
    assert ana.phone == ANA_PHONE


async def test_a_phone_of_another_contact_stays_on_the_booking(client, salon) -> None:
    tid = salon["tenant_id"]
    people, _, _ = await _counts(tid)
    r = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, salon["gali"], "+34 600 111 222"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is True
    res = await _booking_row(tid, r.json()["id"])
    assert (res.customer_id, res.contact_phone) == (salon["gali"], "+34 600 111 222")
    await _assert_not_taken(tid, salon)
    assert (await _counts(tid))[0] == people


async def test_a_phone_of_another_contact_stays_on_the_waitlist_entry(client, salon) -> None:
    tid = salon["tenant_id"]
    r = await client.post(
        f"{BASE}/waitlist",
        headers=salon["headers"](),
        json=_entry(salon, salon["gali"], f"+{ANA_PHONE}"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is True
    entry = await _entry_row(tid, r.json()["id"])
    assert (entry.customer_id, entry.contact_phone) == (salon["gali"], f"+{ANA_PHONE}")
    await _assert_not_taken(tid, salon)


async def test_a_phone_of_another_contact_stays_on_the_walkin(client, place) -> None:
    tid = place["tenant_id"]
    r = await client.post(
        f"{BASE}/walkins", headers=place["headers"](), json=_walkin(place["gali"], ANA_PHONE)
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is True
    res = await _booking_row(tid, r.json()["id"])
    assert (res.customer_id, res.contact_phone) == (place["gali"], ANA_PHONE)
    await _assert_not_taken(tid, place)


async def test_the_contacts_own_phone_is_not_kept_on_the_booking(client, salon) -> None:
    """Escribir el teléfono que el contacto ya tiene, en otra forma, no es el de
    otro: ``phone_kept_on_booking`` es falso y el contacto no cambia."""
    r = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, salon["ana"], "+34 600 111 222"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is False
    ana = await _customer(salon["tenant_id"], salon["ana"])
    assert ana.phone == ANA_PHONE and "phone_by" not in ana.preferences


async def test_without_a_picked_contact_the_flag_is_false(client, salon) -> None:
    body = _booking(salon, salon["gali"], "+34 699 000 111")
    del body["contact"]["customer_id"]
    r = await client.post(f"{BASE}/bookings", headers=salon["headers"](), json=body)
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is False


# ── sin la Bandeja, no se elige contacto ────────────────────────────────────


async def test_without_the_inbox_a_customer_id_is_403(client, db_session, console_world) -> None:
    w = console_world["a"]
    salon = await make_reservas(
        db_session,
        partner_id=w["partner_id"],
        tenant_id=w["tenant_id"],
        modules=("panel", "reservas", "usage"),
    )
    salon.update(await _people(db_session, w["tenant_id"]))
    tid = w["tenant_id"]
    before = await _counts(tid)
    booking = await client.post(
        f"{BASE}/bookings", headers=salon["headers"](), json=_booking(salon, salon["ana"], None)
    )
    assert booking.status_code == 403, booking.text
    entry = await client.post(
        f"{BASE}/waitlist", headers=salon["headers"](), json=_entry(salon, salon["ana"], None)
    )
    assert entry.status_code == 403, entry.text
    assert await _counts(tid) == before
    # Sin ``customer_id``, como hoy.
    body = _booking(salon, salon["ana"], f"+{ANA_PHONE}")
    del body["contact"]["customer_id"]
    ok = await client.post(f"{BASE}/bookings", headers=salon["headers"](), json=body)
    assert ok.status_code == 201, ok.text


async def test_without_the_inbox_a_walkin_with_customer_id_is_403(
    client, db_session, console_world
) -> None:
    w = console_world["b"]
    place = await make_reservas(
        db_session,
        partner_id=w["partner_id"],
        tenant_id=w["tenant_id"],
        mode="capacity",
        modules=("panel", "reservas", "usage"),
    )
    tenant = await db_session.get(Tenant, w["tenant_id"])
    tenant.business_hours = ALL_DAY
    settings = await db_session.get(ReservationSettings, w["tenant_id"])
    settings.schedule = {"model": "slots", "step_minutes": 30, "from": "00:00", "to": "23:30"}
    await db_session.commit()
    people = await _people(db_session, w["tenant_id"])
    r = await client.post(
        f"{BASE}/walkins", headers=place["headers"](), json=_walkin(people["ana"], None)
    )
    assert r.status_code == 403, r.text


# ── 2.7 — un contacto borrado entre tanto ───────────────────────────────────


async def test_a_contact_deleted_meanwhile_is_contact_not_found(client, salon) -> None:
    tid = salon["tenant_id"]
    gone = await add_contact_scoped(tid, "Se borró")
    async with scoped(tid) as s:
        await s.execute(sa.delete(Customer).where(Customer.id == gone))
    before = await _counts(tid)
    for path, body in (
        ("bookings", _booking(salon, gone, NEW_PHONE)),
        ("waitlist", _entry(salon, gone, NEW_PHONE)),
    ):
        r = await client.post(f"{BASE}/{path}", headers=salon["headers"](), json=body)
        assert r.status_code == 404, (path, r.text)
        assert r.json() == {"detail": {"code": "contact_not_found"}}
    assert await _counts(tid) == before


async def add_contact_scoped(tid: uuid.UUID, name: str) -> uuid.UUID:
    async with scoped(tid) as s:
        c = Customer(tenant_id=tid, identifier=f"tmp-{uuid.uuid4().hex[:8]}", name=name)
        s.add(c)
        await s.flush()
        return c.id


# ── el freno encuentra la cita (BE-2) ───────────────────────────────────────


async def test_the_brake_finds_the_booking_for_the_contacts_conversation(client, salon) -> None:
    from nexus_worker.runtime.booking_brake import conversation_backed, load_customer_backing

    from nexus_api.db.models import Conversation

    tid = salon["tenant_id"]
    async with scoped(tid) as s:
        conv = await s.scalar(
            sa.select(Conversation).where(Conversation.customer_id == salon["gali"])
        )
        assert conv is not None
        since = conv.attended_at
        assert not await load_customer_backing(s, salon["gali"], since), "control: sin cita"
    assert not await conversation_backed(tid, conv.id)

    r = await client.post(
        f"{BASE}/bookings",
        headers=salon["headers"](),
        json=_booking(salon, salon["gali"], NEW_PHONE),
    )
    assert r.status_code == 201, r.text

    async with scoped(tid) as s:
        assert await load_customer_backing(s, salon["gali"], since)
    assert await conversation_backed(tid, conv.id)


# ── una llegada sin cita con teléfono y sin elegir contacto (requisito 1.1) ──


async def _walk_in_with_phone(client: Any, place: dict[str, Any], phone: str) -> Reservation:
    r = await client.post(
        f"{BASE}/walkins",
        headers=place["headers"](),
        json={"party_size": 2, "name": "Sin elegir", "phone": phone},
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone_kept_on_booking"] is False
    return await _booking_row(place["tenant_id"], r.json()["id"])


async def test_a_walkin_with_a_known_phone_lands_on_that_contact(client, db_session, place) -> None:
    """La regla única, también en la llegada sin cita: el teléfono de un contacto
    de WhatsApp con BSUID (en ``phone``) y el ``52`` escrito frente al ``521``
    que guarda WhatsApp llevan a ese contacto, sin duplicado."""
    tid = place["tenant_id"]
    bsuid = "CL.200000000000000086"
    with_bsuid = await add_contact(
        db_session, tid, identifier=bsuid, bsuid=bsuid, phone="56911112222", name="Ana"
    )
    mx = await add_contact(
        db_session,
        tid,
        identifier="MX.200000000000000086",
        bsuid="MX.200000000000000086",
        phone="5215512345678",
        name="Mariana",
    )
    people, _, _ = await _counts(tid)

    assert (await _walk_in_with_phone(client, place, "+56 9 1111 2222")).customer_id == with_bsuid
    assert (await _walk_in_with_phone(client, place, "+52 55 1234 5678")).customer_id == mx
    assert (await _counts(tid))[0] == people


async def test_a_walkin_with_a_new_phone_creates_one_contact_with_its_phone(client, place) -> None:
    tid = place["tenant_id"]
    people, _, _ = await _counts(tid)

    res = await _walk_in_with_phone(client, place, "+34 622 333 444")

    assert res.customer_id is not None
    assert (await _counts(tid))[0] == people + 1
    created = await _customer(tid, res.customer_id)
    assert (created.identifier, created.phone) == ("34622333444", "34622333444")
    # Y la siguiente llegada con ese número es el mismo contacto.
    again = await _walk_in_with_phone(client, place, "34622333444")
    assert again.customer_id == res.customer_id
    assert (await _counts(tid))[0] == people + 1

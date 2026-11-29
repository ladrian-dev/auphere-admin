"""Spec 086 (T043, requisitos 4.4 y 2.9) — el agente pide el teléfono.

``reservas.create`` gana ``phone``, el teléfono **del propio cliente del turno**:

- sin teléfono al que escribir (R3) y sin ``phone``, no reserva: ``phone_required``;
- con ``phone``, reserva y lo guarda en el contacto del turno (``phone_by: agent``);
- con el teléfono de otro contacto, reserva con él en la cita, no lo guarda, y la
  respuesta es idéntica (sin oráculo);
- un contacto que ya tiene teléfono al que escribir lo conserva, y la cita también:
  un ``phone`` distinto se ignora y los avisos van a su teléfono, nunca al dictado
  (/cso final: el agente no desvía los avisos de nadie), sin que el modelo lo note;
- un contacto de WhatsApp con BSUID y sin teléfono no lo da: se le escribe por su
  BSUID. Un ``phone`` dictado va solo a la cita y el contacto no cambia, así que sus
  respuestas siguen saliendo por su BSUID (/cso final);
- el canal de la cita sale de la conversación del turno, en el servidor;
- quien ya dio un teléfono en una cita anterior no vuelve a dar ninguno: se usa el
  de su última cita (nunca el id de Meta ni las cifras del BSUID de una cita vieja).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.streams.outbound import _drain_tenant
from nexus_worker.streams.reservation_outbox_cron import process_tenant as send_outbox

from nexus_api.core.tenant_context import customer_context, tenant_context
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
    Reservation,
    ReservationOutbox,
)
from nexus_api.services.contacts import find_person, phone_key
from nexus_api.services.reservations import core
from nexus_api.services.whatsapp_templates import TemplateOut
from tests.conftest import future_day, make_reservas
from tests.integration.channels.conftest import FakeWhatsAppAdapter
from tests.integration.reservas._worker import scoped

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

MX_TYPED = "+52 55 1234 5678"  # como lo da la persona
MX_KEY = "525512345678"


def _registry() -> Any:
    from nexus_mcp import build_default_registry
    from nexus_mcp.registry import reset_default_registry

    reset_default_registry()
    return build_default_registry()


@pytest.fixture
async def shop(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    shop = await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], mode="capacity"
    )
    tid = w["tenant_id"]
    out: dict[str, Any] = {**shop, "registry": _registry()}
    for key, kind, provider in (
        ("whatsapp", ChannelType.WHATSAPP, "meta"),
        ("instagram", ChannelType.INSTAGRAM, "meta_instagram"),
    ):
        ch = Channel(
            tenant_id=tid,
            type=kind,
            provider=provider,
            provider_identifier=f"{key}-{uuid.uuid4().hex[:12]}",
            status=ChannelStatus.ACTIVE,
        )
        db_session.add(ch)
        await db_session.commit()
        out[key] = ch.id
    return out


async def _person(
    shop: dict[str, Any],
    identifier: str,
    *,
    on: str,
    inbound: datetime | None = None,
    **kw: Any,
) -> uuid.UUID:
    """Un contacto con una conversación en el canal ``on`` (con su último mensaje
    entrante en ``inbound``: dentro de la ventana, los avisos salen como texto)."""
    tid = shop["tenant_id"]
    async with scoped(tid) as s:
        c = Customer(tenant_id=tid, identifier=identifier, preferences={}, **kw)
        s.add(c)
        await s.flush()
        s.add(
            Conversation(
                tenant_id=tid,
                channel_id=shop[on],
                customer_id=c.id,
                status=ConversationStatus.OPEN,
                last_inbound_at=inbound,
                last_message_at=inbound,
            )
        )
        return c.id


async def _create(
    shop: dict[str, Any], customer_id: uuid.UUID, key: str, **extra: Any
) -> dict[str, Any]:
    with tenant_context(shop["tenant_id"]), customer_context(customer_id):
        env = await shop["registry"].dispatch(
            "reservas.create",
            {
                "date": future_day().isoformat(),
                "time": "13:00",
                "party_size": 2,
                "idempotency_key": key,
                **extra,
            },
            whitelist=["reservas.create"],
        )
    return dict(env["result"])


async def _customer(shop: dict[str, Any], cid: uuid.UUID) -> Customer:
    async with scoped(shop["tenant_id"]) as s:
        c = await s.get(Customer, cid)
        assert c is not None
        return c


async def _booking(shop: dict[str, Any], out: dict[str, Any]) -> Reservation:
    assert out["booking"] is not None, out
    async with scoped(shop["tenant_id"]) as s:
        res = await s.get(Reservation, uuid.UUID(out["booking"]["id"]))
        assert res is not None
        return res


def _masked(out: dict[str, Any]) -> dict[str, Any]:
    """Lo que ve el modelo, sin el id de la cita (lo único que cambia por fuerza)."""
    booking = dict(out["booking"] or {})
    booking.pop("id", None)
    return {**out, "booking": booking}


async def test_without_a_phone_the_agent_does_not_book(shop) -> None:
    gali = await _person(shop, "17841400000000087", on="instagram", name="Gali")

    out = await _create(shop, gali, "sin-telefono")

    assert out["refused"] == "phone_required"
    assert out["booking"] is None
    async with scoped(shop["tenant_id"]) as s:
        assert await s.scalar(sa.select(sa.func.count()).select_from(Reservation)) == 0


async def test_a_phone_that_is_not_a_phone_is_asked_again(shop) -> None:
    gali = await _person(shop, "17841400000000087", on="instagram", name="Gali")

    out = await _create(shop, gali, "corto", phone="123")

    assert out["refused"] == "phone_required"
    assert out["booking"] is None
    assert (await _customer(shop, gali)).phone is None


async def test_with_a_phone_it_books_and_saves_it_on_the_turn_contact(shop) -> None:
    gali = await _person(shop, "17841400000000087", on="instagram", name="Gali")

    out = await _create(shop, gali, "con-telefono", phone=MX_TYPED)

    res = await _booking(shop, out)
    assert res.customer_id == gali
    assert phone_key(res.contact_phone) == MX_KEY
    cust = await _customer(shop, gali)
    assert cust.phone == MX_KEY
    assert cust.preferences["phone_by"] == "agent"
    # Ya tiene teléfono: la siguiente cita no lo pide.
    again = await _create(shop, gali, "segunda")
    assert again["booking"] is not None, again


async def test_another_contacts_phone_books_but_is_not_saved_and_answers_the_same(shop) -> None:
    bruno = await _person(shop, "5215512345678", on="whatsapp", phone="5215512345678")
    gali = await _person(shop, "17841400000000087", on="instagram", name="Gali")
    hana = await _person(shop, "17841400000000088", on="instagram", name="Hana")

    free = await _create(shop, gali, "libre", phone="+56 9 4444 5555")
    taken = await _create(shop, hana, "de-otro", phone=MX_TYPED)

    assert _masked(taken) == _masked(free)
    res = await _booking(shop, taken)
    assert res.customer_id == hana
    assert phone_key(res.contact_phone) == MX_KEY
    assert (await _customer(shop, hana)).phone is None
    assert (await _customer(shop, bruno)).phone == "5215512345678"


async def test_a_reachable_contact_keeps_its_phone_and_the_dictated_one_is_ignored(
    shop,
) -> None:
    """/cso final: un ``phone`` dictado al agente no desvía los avisos de quien ya
    tiene un teléfono al que escribir. La cita lleva el suyo y el modelo responde
    lo mismo que sin ``phone``."""
    # WhatsApp sin ``phone``: se le escribe por su identificador (R3).
    ana = await _person(shop, "56911110000", on="whatsapp", name="Ana")
    # WhatsApp con su teléfono guardado.
    eva = await _person(shop, "56922220000", on="whatsapp", phone="56922220000", name="Eva")

    out_ana = await _create(shop, ana, "ana", phone="+56 9 3333 4444")
    out_eva = await _create(shop, eva, "eva", phone="+56 9 3333 5555")
    plain_ana = await _create(shop, ana, "ana-2")
    plain_eva = await _create(shop, eva, "eva-2")

    assert (await _booking(shop, out_ana)).contact_phone == "+56911110000"
    assert (await _booking(shop, out_eva)).contact_phone == "+56922220000"
    assert (await _booking(shop, plain_ana)).contact_phone == "+56911110000"
    assert (await _booking(shop, plain_eva)).contact_phone == "+56922220000"
    assert _masked(out_ana) == _masked(plain_ana)
    assert _masked(out_eva) == _masked(plain_eva)
    assert (await _customer(shop, ana)).phone is None
    assert (await _customer(shop, eva)).phone == "56922220000"


async def _remind_and_send(shop: dict[str, Any], res_id: uuid.UUID) -> list[str]:
    """El recordatorio de la cita, por el outbox y el envío de verdad: a quién sale."""
    tid = shop["tenant_id"]
    async with scoped(tid) as s:
        await core.enqueue_message(
            s,
            tenant_id=tid,
            kind="reminder",
            dedupe_key=f"reminder:{res_id}",
            reservation_id=res_id,
        )
    async with scoped(tid) as s:
        await send_outbox(s, tid, datetime.now(UTC) + timedelta(minutes=1))
    async with scoped(tid) as s:
        row = await s.scalar(
            sa.select(ReservationOutbox).where(ReservationOutbox.reservation_id == res_id)
        )
        assert row is not None
        assert row.status == "sent", (row.status, row.skip_reason, row.last_error)
    adapter = FakeWhatsAppAdapter()
    await _drain_tenant(get_sessionmaker(), tid, {"meta": adapter}, batch_size=10)
    return [c["recipient"] for c in [*adapter.text_calls, *adapter.template_calls]]


async def test_the_reminder_goes_to_the_contact_never_to_the_dictated_phone(
    shop, monkeypatch
) -> None:
    # Fuera de la ventana (un número nuevo) saldría la plantilla: aprobada, para que
    # la prueba diga a quién sale y no se quede en que falta la plantilla.
    async def _approved(_session: Any, *, use_cache: bool = True) -> Any:
        return [
            TemplateOut(id="t", name="reserva_recordatorio", language="es", status="APPROVED")
        ], "waba-1"

    monkeypatch.setattr("nexus_api.services.whatsapp_templates.fetch_templates", _approved)
    ana = await _person(shop, "56911110000", on="whatsapp", name="Ana", inbound=datetime.now(UTC))
    async with scoped(shop["tenant_id"]) as s:
        people = await s.scalar(sa.select(sa.func.count()).select_from(Customer))

    res = await _booking(shop, await _create(shop, ana, "ana", phone="+56 9 3333 4444"))

    assert await _remind_and_send(shop, res.id) == ["56911110000"]
    async with scoped(shop["tenant_id"]) as s:
        assert await find_person(s, phone="56933334444") is None
        assert await s.scalar(sa.select(sa.func.count()).select_from(Customer)) == people


async def _bsuid_person(shop: dict[str, Any], bsuid: str) -> uuid.UUID:
    return await _person(shop, bsuid, on="whatsapp", bsuid=bsuid, name="Bea")


async def test_a_bsuid_contact_is_not_asked_for_a_phone(shop) -> None:
    """Spec 050: quien solo tiene BSUID recibe por su BSUID. Ya hay por dónde
    hablarle: el agente no le pide un teléfono (/cso final)."""
    bea = await _bsuid_person(shop, "CL.300000000000000861")

    out = await _create(shop, bea, "bea")

    assert out["refused"] is None, out
    res = await _booking(shop, out)
    assert (res.customer_id, res.contact_phone) == (bea, None)


async def test_a_dictated_phone_does_not_change_a_bsuid_contact(shop) -> None:
    """Un ``phone`` dictado a un contacto con BSUID va solo a la cita. Guardado en el
    contacto, el envío le mandaría todas las respuestas a ese número (/cso final)."""
    bsuid = "CL.300000000000000862"
    bea = await _bsuid_person(shop, bsuid)

    out = await _create(shop, bea, "bea", phone=MX_TYPED)

    res = await _booking(shop, out)
    assert res.customer_id == bea
    assert phone_key(res.contact_phone) == MX_KEY
    cust = await _customer(shop, bea)
    assert cust.phone is None
    assert "phone_by" not in cust.preferences
    # Y lo que se le responde en su conversación sigue saliendo por su BSUID.
    tid = shop["tenant_id"]
    async with scoped(tid) as s:
        conv_id = await s.scalar(sa.select(Conversation.id).where(Conversation.customer_id == bea))
        s.add(
            Message(
                tenant_id=tid,
                conversation_id=conv_id,
                direction=MessageDirection.OUTBOUND,
                status=MessageStatus.PENDING,
                content="¡Listo!",
                tool_calls=[],
                actor_kind="agent",
            )
        )
    adapter = FakeWhatsAppAdapter()
    await _drain_tenant(get_sessionmaker(), tid, {"meta": adapter}, batch_size=10)
    assert [c["recipient"] for c in adapter.text_calls] == [bsuid]


async def test_an_instagram_contact_that_gave_a_phone_before_is_not_asked_again(shop) -> None:
    await _person(shop, "5215512345678", on="whatsapp", phone="5215512345678")
    hana = await _person(shop, "17841400000000088", on="instagram", name="Hana")
    # Lo dio en la primera cita; era de otro contacto, así que no se le guardó.
    await _create(shop, hana, "primera", phone=MX_TYPED)

    again = await _create(shop, hana, "segunda")

    res = await _booking(shop, again)
    assert res.customer_id == hana
    assert phone_key(res.contact_phone) == MX_KEY
    assert (await _customer(shop, hana)).phone is None


async def test_an_old_booking_with_a_meta_id_or_bsuid_as_its_phone_does_not_count(shop) -> None:
    """Antes de la 086 el agente guardaba en la cita las cifras del identificador
    del contacto. Esa cita no es un teléfono que la persona diera: el de Instagram
    lo vuelve a dar; el de BSUID no da ninguno (se le escribe por su BSUID) y la
    cita nueva no lleva esas cifras."""
    await _person(shop, "5215512345678", on="whatsapp", phone="5215512345678")
    bsuid = "MX.200000000000000001"
    gali = await _person(shop, "17841400000000088", on="instagram")
    bea = await _person(shop, bsuid, on="whatsapp", bsuid=bsuid)
    people = {gali: "+17841400000000088", bea: "+200000000000000001"}
    for cid, old_phone in people.items():
        first = await _booking(shop, await _create(shop, cid, f"vieja-{cid}", phone=MX_TYPED))
        async with scoped(shop["tenant_id"]) as s:
            await s.execute(
                sa.update(Reservation)
                .where(Reservation.id == first.id)
                .values(contact_phone=old_phone)
            )

    again = await _create(shop, gali, "nueva-gali")
    assert again["refused"] == "phone_required", again
    assert again["booking"] is None

    res = await _booking(shop, await _create(shop, bea, "nueva-bea"))
    assert (res.customer_id, res.contact_phone) == (bea, None)


async def test_only_the_agent_falls_back_to_the_last_booking_phone(shop) -> None:
    """Un solo camino (``create_booking``): el agente (``phone_by="agent"``) usa el
    teléfono de la última cita del contacto; la consola (``"person"``) lo sigue
    pidiendo (2.4)."""
    from datetime import UTC, datetime, time

    from nexus_api.services.reservations.core import (
        Actor,
        NewBooking,
        ReservationError,
        create_booking,
        load_ctx,
    )

    await _person(shop, "5215512345678", on="whatsapp", phone="5215512345678")
    hana = await _person(shop, "17841400000000088", on="instagram", name="Hana")
    await _create(shop, hana, "primera", phone=MX_TYPED)
    tid = shop["tenant_id"]

    def booking(**kw: Any) -> NewBooking:
        return NewBooking(day=future_day(), at=time(13, 0), party_size=2, customer_id=hana, **kw)

    async with scoped(tid) as s:
        ctx = await load_ctx(s, tid)
        assert ctx is not None
        with pytest.raises(ReservationError) as refused:
            await create_booking(
                s,
                ctx,
                booking(origin="person", channel="phone", phone_by="person"),
                actor=Actor("person", "Equipo"),
                now=datetime.now(UTC),
            )
        assert refused.value.code == "phone_required"
        res, _replay = await create_booking(
            s,
            ctx,
            booking(origin="agent", channel="whatsapp", phone_by="agent", as_agent=True),
            actor=Actor("agent"),
            now=datetime.now(UTC),
        )
        assert res.customer_id == hana
        assert phone_key(res.contact_phone) == MX_KEY
        assert res.contact_phone is not None


async def test_the_booking_channel_comes_from_the_conversation(shop, monkeypatch) -> None:
    from nexus_mcp.servers.reservas import tools

    ana = await _person(shop, "56911110000", on="whatsapp", name="Ana")
    gali = await _person(shop, "17841400000000087", on="instagram", name="Gali")

    async with scoped(shop["tenant_id"]) as s:
        wa_conv = await s.scalar(sa.select(Conversation.id).where(Conversation.customer_id == ana))
        ig_conv = await s.scalar(sa.select(Conversation.id).where(Conversation.customer_id == gali))
        assert await tools._booking_channel(s, wa_conv) == "whatsapp"
        # La cita solo admite los canales de ``reservations.channel``: uno que no
        # cabe ahí vuelve a ``whatsapp``, por donde se le avisa.
        assert await tools._booking_channel(s, ig_conv) == "whatsapp"
        assert await tools._booking_channel(s, None) == "whatsapp"
        # Si la cita admite el canal de la conversación, es el suyo: no va fijo.
        monkeypatch.setattr(tools, "BOOKING_CHANNELS", (*tools.BOOKING_CHANNELS, "instagram"))
        assert await tools._booking_channel(s, ig_conv) == "instagram"
    monkeypatch.undo()

    # Y la reserva por Instagram se crea (la restricción de la tabla no salta).
    res = await _booking(shop, await _create(shop, gali, "ig", phone=MX_TYPED))
    assert res.channel == "whatsapp"
    assert res.conversation_id == ig_conv

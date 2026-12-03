"""Spec 043 — ``reservation-outbox-cron`` (T016, Requisitos 5.6 y 7.6).

Dentro de la ventana de 24 h sale texto; fuera, la plantilla aprobada del
número; sin plantilla, sin teléfono, sin número o con la baja pedida, no sale
nada y el historial lo dice (``notify_failed``). Los errores se reintentan con
espera y, al tercero, la fila queda ``failed``: nunca se reintenta para siempre.

Spec 091 (T037): el texto dice «hoy» o «mañana» desde el momento de enviar (4.2);
un aviso de la hora vieja de una reserva movida sale ``stale`` (5.9); y antes de
cada intento el remitente mira la hora del aviso: pasados 15 min o ya dentro de
la franja sin avisos, ``late`` (5.6, 5.14). En Aforo, como antes salvo lo tarde
(5.13): una petición por reserva y, si se movió, sale con la hora nueva.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from nexus_worker.persistence.messages import upsert_conversation_for_customer
from nexus_worker.streams.reservation_outbox_cron import process_tenant as send_outbox
from nexus_worker.streams.reservations_cron import process_tenant as reservations_tick

from nexus_api.db.models import (
    BusinessProfile,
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
    ReservationSettings,
    Tenant,
    WhatsAppOptOut,
)
from nexus_api.services.reservations import automation, core, waitlist
from nexus_api.services.whatsapp_templates import TemplateOut
from tests.conftest import future_day, make_reservas
from tests.integration.reservas._worker import (
    DIGITS,
    PHONE,
    add_line,
    book,
    events,
    local,
    messages,
    outbox,
    scoped,
    when,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BUSINESS = "Client A One"
ALL_TEMPLATES = (
    "reserva_confirmada",
    "reserva_pide_confirmacion",
    "reserva_recordatorio",
    "reserva_cambiada",
    "reserva_cancelada",
    "reserva_hueco_libre",
)


def _approved(*names: str) -> list[TemplateOut]:
    return [
        TemplateOut(id=f"t-{n}", name=n, language="es", status="APPROVED", components=[])
        for n in names
    ]


@pytest.fixture
def templates(monkeypatch) -> dict[str, Any]:
    """Lo que Meta dice de las plantillas del número. Por defecto, todas las de
    Reservas aprobadas; cada prueba puede cambiarlo (o hacer que falle)."""
    state: dict[str, Any] = {"list": _approved(*ALL_TEMPLATES), "error": None, "calls": 0}

    async def _fake_fetch(_session, *, use_cache: bool = True):
        state["calls"] += 1
        if state["error"] is not None:
            raise state["error"]
        return list(state["list"]), "waba-1"

    monkeypatch.setattr("nexus_api.services.whatsapp_templates.fetch_templates", _fake_fetch)
    return state


@pytest.fixture
async def salon(db_session, console_world) -> dict[str, Any]:
    w = console_world["a"]
    out = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    out["channel_id"] = await add_line(db_session, w["tenant_id"])
    return out


@pytest.fixture
async def resto(db_session, console_world) -> dict[str, Any]:
    w = console_world["a"]
    out = await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], mode="capacity"
    )
    out["channel_id"] = await add_line(db_session, w["tenant_id"])
    return out


async def _send(tenant_id, now) -> int:
    async with scoped(tenant_id) as s:
        return await send_outbox(s, tenant_id, now)


async def _tick(tenant_id, now) -> None:
    async with scoped(tenant_id) as s:
        await reservations_tick(s, tenant_id, now)


async def _open_conversation(tenant_id, channel_id, *, last_inbound_at) -> Conversation:
    async with scoped(tenant_id) as s:
        customer = await s.scalar(sa.select(Customer).where(Customer.identifier == DIGITS))
        assert customer is not None
        conv = await upsert_conversation_for_customer(
            s, channel_id=channel_id, customer_id=customer.id
        )
        conv.last_inbound_at = last_inbound_at
        return conv


async def _row(tenant_id, dedupe_key: str) -> ReservationOutbox:
    rows = [r for r in await outbox(tenant_id) if r.dedupe_key == dedupe_key]
    assert len(rows) == 1, [r.dedupe_key for r in await outbox(tenant_id)]
    return rows[0]


async def _ask(salon, *, status: str = "pending", phone: str | None = PHONE):
    """Una cita de Corte con Marcos y su primer aviso encolado a su hora (24 h
    antes): la petición de confirmación o, si ya confirmó, el recordatorio."""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid,
        day=day,
        at="12:00",
        status=status,
        phone=phone,
        staff=salon["marcos"],
        service=salon["corte"],
    )
    # En horas reales, como el código (con la zona de Santiago, restar sería de reloj
    # de pared y el fin de semana del cambio de hora caería 1 h corrido).
    now = local(day, "12:00").astimezone(UTC) - timedelta(hours=24)
    await _tick(tid, now)
    return rid, now, local(day, "12:00")


def _first(rid, start) -> str:
    """La clave del primer aviso de esa reserva a esa hora (spec 091, 5.3)."""
    return automation.notice_key(1, rid, start)


async def test_inside_the_window_it_goes_as_text(salon, templates) -> None:
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)
    conv = await _open_conversation(
        tid, salon["channel_id"], last_inbound_at=now - timedelta(hours=1)
    )

    assert await _send(tid, now) == 1

    msgs = await messages(tid)
    assert len(msgs) == 1
    msg = msgs[0]
    assert msg.template_payload is None
    assert msg.conversation_id == conv.id
    assert msg.direction == MessageDirection.OUTBOUND
    assert msg.status == MessageStatus.PENDING
    assert msg.actor_kind == "system"
    assert msg.content == (
        f"Hola, Ana. Te esperamos {when(start, now=now)} en {BUSINESS} (Corte con Marcos). "
        "¿Nos confirmas que vienes? Responde SÍ o NO."
    )
    row = await _row(tid, _first(rid, start))
    assert row.status == "sent"
    assert row.message_id == msg.id
    history = await events(tid, rid)
    assert ("confirmation_requested", "system", {"notice": 1}) in history
    assert (
        "notified",
        "system",
        {"kind": "ask_confirmation", "via": "text", "notice": 1},
    ) in history
    assert templates["calls"] == 0  # dentro de la ventana no hace falta preguntar a Meta


async def test_outside_the_window_it_goes_as_the_approved_template(salon, templates) -> None:
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon, status="confirmed")  # confirmada → recordatorio
    await _open_conversation(tid, salon["channel_id"], last_inbound_at=now - timedelta(hours=30))

    await _send(tid, now)

    [msg] = await messages(tid)
    assert msg.template_payload == {
        "name": "reserva_recordatorio",
        "language": "es",
        "params": {
            "body": {
                "nombre": "Ana",
                "negocio": BUSINESS,
                "cuando": when(start, now=now),
                "detalle": "Corte con Marcos",
            }
        },
    }
    assert msg.content.startswith("[template:reserva_recordatorio] Hola, Ana.")
    row = await _row(tid, _first(rid, start))
    assert (row.status, row.message_id) == ("sent", msg.id)
    kinds = [(k, d) for k, _, d in await events(tid, rid)]
    assert ("reminder_sent", {"kind": "reminder", "via": "template", "notice": 1}) in kinds
    assert not [k for k, _ in kinds if k == "notified"]


async def test_a_first_contact_gets_a_conversation_and_the_template(salon, templates) -> None:
    tid = salon["tenant_id"]
    _rid, now, _start = await _ask(salon)

    await _send(tid, now)

    [msg] = await messages(tid)
    assert msg.template_payload["name"] == "reserva_pide_confirmacion"
    async with scoped(tid) as s:
        conv = await s.get(Conversation, msg.conversation_id)
        assert conv is not None
        assert conv.channel_id == salon["channel_id"]


async def test_without_an_approved_template_nothing_goes_out_and_history_says_so(
    salon, templates
) -> None:
    tid = salon["tenant_id"]
    templates["list"] = [
        TemplateOut(name="reserva_pide_confirmacion", language="es", status="PENDING"),
        *_approved("reserva_recordatorio"),
    ]
    rid, now, start = await _ask(salon)

    await _send(tid, now)

    assert await messages(tid) == []
    row = await _row(tid, _first(rid, start))
    assert (row.status, row.skip_reason) == ("skipped", "no_template")
    assert (
        "notify_failed",
        "system",
        {"kind": "ask_confirmation", "why": "no_template"},
    ) in await events(tid, rid)
    # Nada a medias: ni conversación nueva para un mensaje que no salió.
    async with scoped(tid) as s:
        assert (await s.scalar(sa.select(sa.func.count()).select_from(Conversation))) == 0


async def test_without_a_phone_nothing_goes_out_and_history_says_so(salon, templates) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="12:00", phone=None, staff=salon["marcos"], service=salon["corte"]
    )
    async with scoped(tid) as s:
        await core.enqueue_message(
            s, tenant_id=tid, kind="reminder", dedupe_key=f"reminder:{rid}", reservation_id=rid
        )

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    row = await _row(tid, f"reminder:{rid}")
    assert (row.status, row.skip_reason) == ("skipped", "no_phone")
    assert ("notify_failed", "system", {"kind": "reminder", "why": "no_phone"}) in await events(
        tid, rid
    )


async def test_a_customers_stop_does_not_stop_the_appointment_reminder(salon, templates) -> None:
    """Owner's decision (QA 2026-10-30, INC-18): the store decides who stops
    getting reminders, not the customer. A «BAJA» only stops marketing."""
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)
    async with scoped(tid) as s:
        s.add(
            WhatsAppOptOut(
                tenant_id=tid,
                channel_id=salon["channel_id"],
                recipient_phone=DIGITS,
                reason="keyword_stop",
                trigger_keyword="BAJA",
                opted_out_at=now - timedelta(days=10),
            )
        )

    await _send(tid, now)

    assert len(await messages(tid)) == 1
    row = await _row(tid, _first(rid, start))
    assert row.skip_reason is None


async def test_who_the_business_opted_out_is_not_written_to(salon, templates) -> None:
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)
    async with scoped(tid) as s:
        s.add(
            WhatsAppOptOut(
                tenant_id=tid,
                channel_id=salon["channel_id"],
                recipient_phone=DIGITS,
                source="operator",
                reason="operator_manual",
                opted_out_at=now - timedelta(days=10),
            )
        )

    await _send(tid, now)

    assert await messages(tid) == []
    row = await _row(tid, _first(rid, start))
    assert (row.status, row.skip_reason) == ("skipped", "opted_out")
    assert any(
        k == "notify_failed" and d["why"] == "opted_out" for k, _, d in await events(tid, rid)
    )


async def test_without_a_whatsapp_line_it_is_skipped(db_session, console_world, templates) -> None:
    w = console_world["a"]
    salon = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)

    await _send(tid, now)

    row = await _row(tid, _first(rid, start))
    assert (row.status, row.skip_reason) == ("skipped", "no_channel")
    assert any(
        k == "notify_failed" and d["why"] == "no_channel" for k, _, d in await events(tid, rid)
    )


async def test_a_question_that_no_longer_applies_is_not_sent(salon, templates) -> None:
    """Confirmó (o se canceló) antes de que saliera: preguntar ya no tiene
    sentido. No es un fallo de aviso: no se apunta ``notify_failed``."""
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)
    async with scoped(tid) as s:
        await s.execute(
            sa.update(Reservation).where(Reservation.id == rid).values(status="confirmed")
        )

    await _send(tid, now)

    assert await messages(tid) == []
    row = await _row(tid, _first(rid, start))
    assert (row.status, row.skip_reason) == ("skipped", "stale")
    assert not [k for k, _, _ in await events(tid, rid) if k == "notify_failed"]


async def test_errors_back_off_and_stop_after_three_attempts(salon, templates) -> None:
    tid = salon["tenant_id"]
    templates["error"] = RuntimeError("graph down")
    rid, t0, start = await _ask(salon)
    key = _first(rid, start)

    await _send(tid, t0)
    row = await _row(tid, key)
    assert (row.status, row.attempts) == ("pending", 1)
    assert row.next_attempt_at == t0 + timedelta(minutes=1)
    assert "graph down" in (row.last_error or "")

    await _send(tid, t0 + timedelta(seconds=30))  # todavía no toca
    assert (await _row(tid, key)).attempts == 1

    t1 = t0 + timedelta(minutes=1)
    await _send(tid, t1)
    row = await _row(tid, key)
    assert (row.status, row.attempts) == ("pending", 2)
    assert row.next_attempt_at == t1 + timedelta(minutes=5)

    t2 = t1 + timedelta(minutes=5)
    await _send(tid, t2)
    row = await _row(tid, key)
    assert (row.status, row.attempts) == ("failed", 3)
    assert ("notify_failed", "system", {"kind": "ask_confirmation", "why": "send_failed"}) in (
        await events(tid, rid)
    )

    await _send(tid, t2 + timedelta(hours=1))
    assert (await _row(tid, key)).attempts == 3
    assert await messages(tid) == []


async def test_one_bad_row_does_not_stop_the_others(salon, templates) -> None:
    """Un error en un aviso se queda en esa fila: los demás del lote salen."""
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)
    day = future_day(3)
    other = await book(
        tid,
        day=day,
        at="12:00",
        status="pending",
        phone="+56955556666",
        name="Carla",
        staff=salon["lucia"],
        service=salon["corte"],
    )
    await _tick(tid, now)
    # Carla escribió hace un rato (texto); a Ana le toca plantilla y Meta falla.
    async with scoped(tid) as s:
        carla = await s.scalar(sa.select(Customer).where(Customer.identifier == "56955556666"))
        assert carla is not None
        conv = await upsert_conversation_for_customer(
            s, channel_id=salon["channel_id"], customer_id=carla.id
        )
        conv.last_inbound_at = now - timedelta(minutes=10)
    templates["error"] = RuntimeError("graph down")

    await _send(tid, now)

    assert (await _row(tid, _first(rid, start))).status == "pending"
    assert (await _row(tid, _first(other, start))).status == "sent"
    assert len(await messages(tid)) == 1


async def test_a_waitlist_offer_says_the_slot_and_the_minutes(salon, templates) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid,
        day=day,
        at="12:00",
        phone="+56955556666",
        name="Carla",
        staff=salon["marcos"],
        service=salon["corte"],
    )
    async with scoped(tid) as s:
        ctx = await core.load_ctx(s, tid)
        assert ctx is not None
        cust = await core.contact_customer(s, ctx, PHONE, "Ana")
        await waitlist.join(
            s,
            ctx,
            waitlist.NewEntry(
                contact_name="Ana",
                contact_phone=PHONE,
                joined_by_kind="person",
                customer_id=cust,
                service_id=salon["corte"],
            ),
        )
    now = datetime.now(UTC)
    async with scoped(tid) as s:
        ctx = await core.load_ctx(s, tid)
        assert ctx is not None
        res = await core.get_booking(s, rid)
        await core.cancel_booking(
            s, ctx, res, by="business", actor=core.Actor("person", "V"), now=now, notify=False
        )
        offer = await waitlist.open_after_cancel(s, ctx, res, now)
        assert offer is not None

    # La fila nace con ``next_attempt_at = now()`` de la base, algo después.
    await _send(tid, now + timedelta(minutes=1))

    [msg] = await messages(tid)
    assert msg.template_payload["name"] == "reserva_hueco_libre"
    assert msg.template_payload["params"]["body"] == {
        "nombre": "Ana",
        "negocio": BUSINESS,
        "cuando": when(local(day, "12:00"), now=now),
        "detalle": "Corte con Marcos",
        "minutos": "5",
    }
    assert msg.content == (
        f"[template:reserva_hueco_libre] Hola, Ana. Mensaje automático de {BUSINESS}: "
        "se liberó un hueco "
        f"{when(local(day, '12:00'), now=now)} (Corte con Marcos). ¿Lo quieres? Responde SÍ en los "
        "próximos 5 minutos y te lo reservamos."
    )
    [row] = [r for r in await outbox(tid) if r.kind == "offer"]
    assert row.status == "sent"


async def test_what_goes_out_is_metered_like_any_message(salon, templates, monkeypatch) -> None:
    """T042: el aviso de Reservas lo entrega el despachador de salida, que lo mide
    como un ``channel.message`` del cliente, igual que uno del agente. Ningún
    camino propio que se salte el medidor."""
    from nexus_worker.streams import outbound

    from nexus_api.db.base import get_sessionmaker
    from tests.integration.channels.conftest import FakeWhatsAppAdapter

    metered: list[dict[str, Any]] = []

    async def _message(**kw: Any) -> None:
        metered.append(kw)

    monkeypatch.setattr(outbound, "record_channel_message", _message)

    tid = salon["tenant_id"]
    _rid, now, _start = await _ask(salon)
    conv = await _open_conversation(
        tid, salon["channel_id"], last_inbound_at=now - timedelta(hours=1)
    )
    assert await _send(tid, now) == 1

    adapter = FakeWhatsAppAdapter()
    await outbound._drain_tenant(get_sessionmaker(), tid, {"meta": adapter}, batch_size=10)

    (msg,) = await messages(tid)
    assert msg.status == MessageStatus.SENT
    assert len(adapter.text_calls) == 1
    (measure,) = metered
    assert measure["tenant_id"] == tid
    assert measure["conversation_id"] == conv.id
    assert measure["provider_message_id"] == msg.provider_message_id


# ── spec 091 (T037): cuándo sale lo que ya está en la cola ──────────────────


async def _notice_row(
    tenant_id, rid, *, notice: int, start, send_at, kind: str = "reminder"
) -> str:
    """Una fila de aviso en la cola, como la deja ``reservations-cron``."""
    key = automation.notice_key(notice, rid, start)
    async with scoped(tenant_id) as s:
        assert await automation.enqueue_once(
            s,
            tenant_id=tenant_id,
            kind=kind,
            dedupe_key=key,
            reservation_id=rid,
            notice=notice,
            for_starts_at=start,
            send_at=send_at,
        )
    return key


async def _quiet_from(tenant_id, hour: int) -> None:
    async with scoped(tenant_id) as s:
        await s.execute(
            sa.update(ReservationSettings)
            .where(ReservationSettings.tenant_id == tenant_id)
            .values(quiet_from_hour=hour)
        )


async def test_today_and_tomorrow_are_counted_from_the_sending(salon, templates) -> None:
    """4.2: una petición preparada a las 23:59 y enviada a las 00:01 dice «hoy a
    las…», no «mañana». (Un aviso automático de Servicios nunca sale a esas horas,
    que son de la franja: la prueba usa la petición a mano, que no tiene franja.)"""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="10:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    prepared = local(day, "00:00") - timedelta(minutes=1)
    async with scoped(tid) as s:
        ctx = await core.load_ctx(s, tid)
        assert ctx is not None
        res = await core.get_booking(s, rid)
        await core.transition(
            s, ctx, res, "request_confirmation", actor=core.Actor("person", "V"), now=prepared
        )

    sent = local(day, "00:01")
    await _send(tid, sent)

    [msg] = await messages(tid)
    assert msg.template_payload["params"]["body"]["cuando"] == "hoy a las 10:00"
    assert when(local(day, "10:00"), now=prepared) == "mañana a las 10:00"


async def test_a_notice_for_the_old_time_of_a_moved_booking_is_stale(salon, templates) -> None:
    """5.9: la fila se decidió para las 12:00 y la reserva ya es a las 13:00. No sale
    (no diría la hora nueva con el aviso de la vieja) y no es un fallo: sin evento."""
    tid = salon["tenant_id"]
    rid, now, start = await _ask(salon)
    async with scoped(tid) as s:
        ctx = await core.load_ctx(s, tid)
        assert ctx is not None
        res = await core.get_booking(s, rid)
        await core.move_booking(
            s,
            ctx,
            res,
            day=start.date(),
            at=time(13, 0),
            staff_id=None,
            party_size=None,
            notify=False,
            actor=core.Actor("person", "V"),
            now=datetime.now(UTC),
        )

    await _send(tid, now + timedelta(minutes=1))

    assert await messages(tid) == []
    row = await _row(tid, _first(rid, start))
    assert (row.status, row.skip_reason) == ("skipped", "stale")
    assert not [k for k, _, _ in await events(tid, rid) if k in ("notify_failed", "notice_skipped")]


async def test_a_notice_that_reaches_the_quiet_window_does_not_go(salon, templates) -> None:
    """5.6 y 5.14: una fila de las 20:58 que el remitente toma a las 21:01 ya está
    en la franja sin avisos: ``late``, con su evento, y sin mensaje. Con la franja
    del negocio desde las 22:00, la misma fila sale."""
    tid = salon["tenant_id"]
    day = future_day(3)
    start = local(day, "12:00") + timedelta(days=1)
    rid = await book(
        tid, day=start.date(), at="12:00", staff=salon["marcos"], service=salon["corte"]
    )
    key = await _notice_row(tid, rid, notice=1, start=start, send_at=local(day, "20:58"))

    await _send(tid, local(day, "21:01"))

    assert await messages(tid) == []
    row = await _row(tid, key)
    assert (row.status, row.skip_reason, row.attempts) == ("skipped", "late", 0)
    assert ("notice_skipped", "system", {"notice": 1, "why": "late"}) in await events(tid, rid)
    assert not [k for k, _, _ in await events(tid, rid) if k == "notify_failed"]

    other = await book(
        tid, day=start.date(), at="12:00", staff=salon["lucia"], service=salon["corte"]
    )
    other_key = await _notice_row(tid, other, notice=1, start=start, send_at=local(day, "20:58"))
    await _quiet_from(tid, 22)
    await _send(tid, local(day, "21:01"))
    assert (await _row(tid, other_key)).status == "sent"
    assert len(await messages(tid)) == 1


async def test_a_retry_past_fifteen_minutes_is_late_not_failed(salon, templates) -> None:
    """5.14: un error se reintenta a 1 y a 5 min. Si el reintento cae pasados 15 min
    de la hora del aviso, ya no sale: ``late``, no ``failed``, y el error se queda
    en la fila."""
    tid = salon["tenant_id"]
    templates["error"] = RuntimeError("graph down")
    rid, send_at, start = await _ask(salon, status="confirmed")
    key = _first(rid, start)

    await _send(tid, send_at + timedelta(minutes=10))
    await _send(tid, send_at + timedelta(minutes=11))
    row = await _row(tid, key)
    assert (row.status, row.attempts, row.next_attempt_at) == (
        "pending",
        2,
        send_at + timedelta(minutes=16),
    )

    await _send(tid, send_at + timedelta(minutes=16))

    row = await _row(tid, key)
    assert (row.status, row.skip_reason, row.attempts) == ("skipped", "late", 2)
    assert "graph down" in (row.last_error or "")
    history = await events(tid, rid)
    assert ("notice_skipped", "system", {"notice": 1, "why": "late"}) in history
    assert not [d for k, _, d in history if k == "notify_failed"]
    assert await messages(tid) == []


async def test_a_row_from_before_the_deploy_skips_the_time_rule(salon, templates) -> None:
    """Una fila ``pending`` sin ``notice`` (encolada antes del despliegue, o un
    aviso que no es de los automáticos) sale como hoy, sin mirar la franja."""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day + timedelta(days=1), at="12:00", staff=salon["marcos"], service=salon["corte"]
    )
    async with scoped(tid) as s:
        await core.enqueue_message(
            s, tenant_id=tid, kind="reminder", dedupe_key=f"reminder:{rid}", reservation_id=rid
        )

    await _send(tid, local(day, "21:30"))

    row = await _row(tid, f"reminder:{rid}")
    assert (row.status, row.notice) == ("sent", None)
    assert ("reminder_sent", {"kind": "reminder", "via": "template"}) in [
        (k, d) for k, _, d in await events(tid, rid)
    ]


async def test_the_second_notice_says_today_in_the_business_format(
    db_session, salon, templates
) -> None:
    """4.3 y 5.10: el segundo aviso, fuera de la ventana, sale por la plantilla
    aprobada; en Venezuela, ``{{cuando}}`` es «hoy a las 4:00 p. m.». El historial
    dice qué aviso salió."""
    tid = salon["tenant_id"]
    caracas = ZoneInfo("America/Caracas")
    await db_session.execute(
        sa.update(Tenant).where(Tenant.id == tid).values(timezone="America/Caracas")
    )
    await db_session.commit()
    day = future_day(3)
    rid = await book(tid, day=day, at="16:00", staff=salon["lucia"], service=salon["corte"])
    async with scoped(tid) as s:
        s.add(
            BusinessProfile(
                tenant_id=tid, niche="Peluquería", timezone="America/Caracas", country="VE"
            )
        )
    start = datetime.combine(day, time(16, 0), tzinfo=caracas)
    second = start - timedelta(hours=6)

    await _tick(tid, second)
    await _send(tid, second)

    [msg] = await messages(tid)
    assert msg.template_payload["name"] == "reserva_recordatorio"
    assert msg.template_payload["params"]["body"]["cuando"] == "hoy a las 4:00 p. m."
    row = await _row(tid, automation.notice_key(2, rid, start))
    assert (row.status, row.notice, row.send_at) == ("sent", 2, second)
    assert ("reminder_sent", {"kind": "reminder", "via": "template", "notice": 2}) in [
        (k, d) for k, _, d in await events(tid, rid)
    ]


async def _ask_capacity(resto) -> tuple[uuid.UUID, datetime, Any]:
    """Una cena de Aforo a las 19:00 con su petición encolada a su hora (24 h antes,
    en horas reales)."""
    tid = resto["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    asked = local(day, "19:00").astimezone(UTC) - timedelta(hours=24)
    await _tick(tid, asked)
    return rid, asked, day


async def test_a_moved_capacity_booking_keeps_its_question_with_the_new_time(
    resto, templates
) -> None:
    """5.13: en Aforo, como antes de la 091. Una sola petición por reserva
    (``ask:{id}:auto``): movida después de pedirla, la que espera no sale ``stale``
    aunque se decidió para las 19:00, sino con la hora nueva; a la hora de la cita
    nueva no se pide otra; y el historial dice lo de siempre, sin número de aviso."""
    tid = resto["tenant_id"]
    rid, asked, day = await _ask_capacity(resto)
    row = await _row(tid, f"ask:{rid}:auto")
    assert (row.status, row.notice, row.send_at, row.for_starts_at) == (
        "pending",
        1,
        asked,
        local(day, "19:00"),
    )
    async with scoped(tid) as s:
        ctx = await core.load_ctx(s, tid)
        assert ctx is not None
        res = await core.get_booking(s, rid)
        await core.move_booking(
            s,
            ctx,
            res,
            day=day,
            at=time(19, 30),
            staff_id=None,
            party_size=None,
            notify=False,
            actor=core.Actor("person", "V"),
            now=asked + timedelta(minutes=1),
        )

    sent = asked + timedelta(minutes=2)
    await _send(tid, sent)

    [msg] = await messages(tid)
    assert msg.template_payload["name"] == "reserva_pide_confirmacion"
    assert msg.template_payload["params"]["body"]["cuando"] == when(local(day, "19:30"), now=sent)
    assert (await _row(tid, f"ask:{rid}:auto")).status == "sent"

    new_time = local(day, "19:30").astimezone(UTC) - timedelta(hours=24)
    await _tick(tid, new_time)
    await _tick(tid, new_time + timedelta(minutes=1))
    assert [(r.kind, r.dedupe_key) for r in await outbox(tid)] == [
        ("ask_confirmation", f"ask:{rid}:auto")
    ]
    history = await events(tid, rid)
    assert [(a, d) for k, a, d in history if k == "confirmation_requested"] == [("system", {})]
    assert [d for k, _, d in history if k == "notified"] == [
        {"kind": "ask_confirmation", "via": "template"}
    ]


async def test_a_capacity_question_taken_late_does_not_go(resto, templates) -> None:
    """5.14 también en Aforo, sin franja: la petición que el remitente toma pasados
    sus 15 minutos no sale; ``late``, no un fallo."""
    tid = resto["tenant_id"]
    rid, asked, _ = await _ask_capacity(resto)

    await _send(tid, asked + timedelta(minutes=16))

    assert await messages(tid) == []
    row = await _row(tid, f"ask:{rid}:auto")
    assert (row.status, row.skip_reason) == ("skipped", "late")
    kinds = [k for k, _, _ in await events(tid, rid)]
    assert "notice_skipped" in kinds and "notify_failed" not in kinds


# ── spec 086 (T028): a quién se le escribe ──────────────────────────────────
#
# El teléfono del aviso sale de la regla única (``contacts.reach``): el de la cita;
# si no, el guardado del contacto; si no, su identificador solo si es un teléfono
# de WhatsApp. Nunca el id de Meta de Instagram o Messenger, ni un BSUID. Y los
# avisos de Reservas salen siempre por WhatsApp.

BSUID_086 = "CL.400000000000000001"
IG_086 = "17841400000000086"


async def _contact_086(
    db_session, tenant_id, identifier: str, *, on: tuple[uuid.UUID, ...] = (), **kw: Any
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """Un contacto con una conversación en cada canal de ``on``."""
    c = Customer(tenant_id=tenant_id, identifier=identifier, preferences={}, **kw)
    db_session.add(c)
    await db_session.commit()
    convs: list[uuid.UUID] = []
    for channel_id in on:
        conv = Conversation(
            tenant_id=tenant_id,
            channel_id=channel_id,
            customer_id=c.id,
            status=ConversationStatus.OPEN,
        )
        db_session.add(conv)
        await db_session.commit()
        convs.append(conv.id)
    return c.id, convs


async def _instagram_line(db_session, tenant_id) -> uuid.UUID:
    ch = Channel(
        tenant_id=tenant_id,
        type=ChannelType.INSTAGRAM,
        provider="meta_instagram",
        provider_identifier="17841499999999986",
        status=ChannelStatus.ACTIVE,
    )
    db_session.add(ch)
    await db_session.commit()
    return ch.id


async def _reminder_for(
    salon,
    customer_id: uuid.UUID,
    *,
    conversation_id: uuid.UUID | None = None,
    phone: str | None = None,
) -> uuid.UUID:
    """Una cita del contacto (sin teléfono en la cita, salvo ``phone``), con su
    recordatorio en cola."""
    tid = salon["tenant_id"]
    async with scoped(tid) as s:
        ctx = await core.load_ctx(s, tid)
        assert ctx is not None
        res, _ = await core.create_booking(
            s,
            ctx,
            core.NewBooking(
                day=future_day(3),
                at=time(12, 0),
                origin="agent",
                channel="whatsapp",
                contact_name="Gali",
                contact_phone=phone,
                staff_id=salon["marcos"],
                service_id=salon["corte"],
                notify=False,
                status="confirmed",
                customer_id=customer_id,
                conversation_id=conversation_id,
            ),
            actor=core.Actor("agent"),
            now=datetime.now(UTC),
        )
        await core.enqueue_message(
            s,
            tenant_id=tid,
            kind="reminder",
            dedupe_key=f"reminder:{res.id}",
            reservation_id=res.id,
        )
        return res.id


async def _drain_086(tenant_id) -> list[dict[str, Any]]:
    from nexus_worker.streams import outbound

    from nexus_api.db.base import get_sessionmaker
    from tests.integration.channels.conftest import FakeWhatsAppAdapter

    adapter = FakeWhatsAppAdapter()
    await outbound._drain_tenant(get_sessionmaker(), tenant_id, {"meta": adapter}, batch_size=10)
    return [*adapter.text_calls, *adapter.template_calls]


async def _count_086(tenant_id, model: Any) -> int:
    async with scoped(tenant_id) as s:
        return int(await s.scalar(sa.select(sa.func.count()).select_from(model)) or 0)


async def test_a_bsuid_contact_gets_the_reminder_at_its_saved_phone(
    db_session, salon, templates
) -> None:
    tid = salon["tenant_id"]
    ana, _ = await _contact_086(
        db_session, tid, BSUID_086, bsuid=BSUID_086, phone="56911112222", on=(salon["channel_id"],)
    )
    rid = await _reminder_for(salon, ana)

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    row = await _row(tid, f"reminder:{rid}")
    assert (row.status, row.skip_reason) == ("sent", None)
    [msg] = await messages(tid)
    async with scoped(tid) as s:
        conv = await s.get(Conversation, msg.conversation_id)
        assert conv is not None and (conv.customer_id, conv.channel_id) == (
            ana,
            salon["channel_id"],
        )
    [call] = await _drain_086(tid)
    assert call["recipient"] == "56911112222"
    assert await _count_086(tid, Customer) == 1


async def test_an_instagram_contact_without_phone_gets_no_whatsapp(
    db_session, salon, templates
) -> None:
    tid = salon["tenant_id"]
    ig_line = await _instagram_line(db_session, tid)
    gali, [ig_conv] = await _contact_086(db_session, tid, IG_086, name="Gali", on=(ig_line,))
    rid = await _reminder_for(salon, gali, conversation_id=ig_conv)

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    row = await _row(tid, f"reminder:{rid}")
    assert (row.status, row.skip_reason) == ("skipped", "no_channel")
    assert ("notify_failed", "system", {"kind": "reminder", "why": "no_channel"}) in await events(
        tid, rid
    )
    # Nada a medias: ni mensaje, ni conversación de WhatsApp, ni contacto nuevo.
    assert await messages(tid) == []
    assert await _count_086(tid, Conversation) == 1
    assert await _count_086(tid, Customer) == 1
    assert await _drain_086(tid) == []


async def test_a_reservation_notice_never_goes_by_instagram(db_session, salon, templates) -> None:
    """Una cita que el agente cerró por Instagram, de un contacto al que se le
    guardó el teléfono: el aviso sale por la línea de WhatsApp, a ese teléfono, en
    ese mismo contacto; por Instagram no sale nada."""
    tid = salon["tenant_id"]
    ig_line = await _instagram_line(db_session, tid)
    gali, [ig_conv] = await _contact_086(
        db_session, tid, IG_086, name="Gali", phone="34600111222", on=(ig_line,)
    )
    rid = await _reminder_for(salon, gali, conversation_id=ig_conv)

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    assert (await _row(tid, f"reminder:{rid}")).status == "sent"
    [msg] = await messages(tid)
    async with scoped(tid) as s:
        conv = await s.get(Conversation, msg.conversation_id)
        assert conv is not None
        assert (conv.customer_id, conv.channel_id) == (gali, salon["channel_id"])
        on_instagram = await s.scalar(
            sa.select(sa.func.count())
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.channel_id == ig_line)
        )
        assert on_instagram == 0
    [call] = await _drain_086(tid)
    assert call["recipient"] == "34600111222"
    assert call["from_phone"] != "17841499999999986"


# Las citas del agente de antes de la spec 086 llevan como teléfono las cifras del
# identificador del contacto (``_contact`` de entonces): en Instagram o Messenger,
# el id de Meta; con solo BSUID, las cifras del BSUID. La «cita vieja» de la spec:
# no hay a dónde avisar, y la agenda lo enseña.


async def test_an_old_agent_booking_with_the_meta_id_as_phone_gets_no_whatsapp(
    db_session, salon, templates
) -> None:
    tid = salon["tenant_id"]
    ig_line = await _instagram_line(db_session, tid)
    gali, [ig_conv] = await _contact_086(db_session, tid, IG_086, name="Gali", on=(ig_line,))
    rid = await _reminder_for(salon, gali, conversation_id=ig_conv, phone=f"+{IG_086}")

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    row = await _row(tid, f"reminder:{rid}")
    assert (row.status, row.skip_reason) == ("skipped", "no_channel")
    assert ("notify_failed", "system", {"kind": "reminder", "why": "no_channel"}) in await events(
        tid, rid
    )
    assert await messages(tid) == []
    assert await _count_086(tid, Conversation) == 1


async def test_an_old_agent_booking_with_the_bsuid_digits_uses_the_saved_phone(
    db_session, salon, templates
) -> None:
    tid = salon["tenant_id"]
    ana, _ = await _contact_086(
        db_session, tid, BSUID_086, bsuid=BSUID_086, phone="56911112222", on=(salon["channel_id"],)
    )
    rid = await _reminder_for(salon, ana, phone="+400000000000000001")  # cifras del BSUID

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    assert (await _row(tid, f"reminder:{rid}")).status == "sent"
    [call] = await _drain_086(tid)
    assert call["recipient"] == "56911112222"


async def test_a_console_contact_from_before_still_gets_its_notice(
    db_session, salon, templates
) -> None:
    """Un contacto creado desde la agenda antes de la spec 086: el teléfono en el
    identificador, sin ``phone`` y sin conversaciones. La cita lleva ese teléfono, y
    el aviso sale a él."""
    tid = salon["tenant_id"]
    legacy, _ = await _contact_086(db_session, tid, DIGITS, name="Ana")
    rid = await _reminder_for(salon, legacy, phone=PHONE)

    await _send(tid, datetime.now(UTC) + timedelta(minutes=1))

    assert (await _row(tid, f"reminder:{rid}")).status == "sent"
    [msg] = await messages(tid)
    async with scoped(tid) as s:
        conv = await s.get(Conversation, msg.conversation_id)
        assert conv is not None and conv.customer_id == legacy
    [call] = await _drain_086(tid)
    assert call["recipient"] == DIGITS

"""Spec 043 — ``reservations-cron`` con el reloj fijado (T014, Requisito 7).

Pedir confirmación y recordar a su hora, una sola vez por reserva, por aviso y por
hora (spec 091, T036: los dos avisos de Servicios con la franja sin avisos; Aforo,
uno, según ``confirm_when``, con su clave de siempre, ``ask:{id}:auto``); liberar en
Aforo la que sigue sin confirmar 1 h antes; pasar a ``done`` lo terminado en los dos modos; caducar entradas de la
lista; abrir ofertas de Aforo cuando hay sitio.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
import structlog
from nexus_worker.streams import reservations_cron
from nexus_worker.streams.reservations_cron import process_tenant

from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Reservation,
    ReservationEvent,
    ReservationOffer,
    ReservationOfferCandidate,
    ReservationOutbox,
    ReservationSettings,
    ReservationWaitlist,
)
from nexus_api.services.reservations import automation, core, waitlist
from tests.conftest import OPEN_EVERY_DAY, future_day, make_reservas
from tests.integration.reservas._worker import (
    book,
    events,
    local,
    outbox,
    reservation,
    scoped,
    set_status,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


@pytest.fixture
async def salon(db_session, console_world) -> dict[str, Any]:
    w = console_world["a"]
    return await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])


@pytest.fixture
async def resto(db_session, console_world) -> dict[str, Any]:
    w = console_world["a"]
    return await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], mode="capacity"
    )


async def _tick(tenant_id, now) -> Any:
    async with scoped(tenant_id) as s:
        return await process_tenant(s, tenant_id, now)


async def _settings(tenant_id, **values: Any) -> None:
    async with scoped(tenant_id) as s:
        await s.execute(
            sa.update(ReservationSettings)
            .where(ReservationSettings.tenant_id == tenant_id)
            .values(**values)
        )


async def _join(tenant_id, **entry: Any) -> ReservationWaitlist:
    async with scoped(tenant_id) as s:
        ctx = await core.load_ctx(s, tenant_id)
        assert ctx is not None
        return await waitlist.join(
            s,
            ctx,
            waitlist.NewEntry(
                contact_name=entry.pop("name", "Bea"),
                contact_phone=entry.pop("phone", "+56933334444"),
                joined_by_kind="person",
                **entry,
            ),
        )


async def _offers(tenant_id) -> list[ReservationOffer]:
    async with scoped(tenant_id) as s:
        rows = await s.execute(sa.select(ReservationOffer).order_by(ReservationOffer.starts_at))
        return list(rows.scalars())


# ── pedir confirmación y recordar: los dos avisos (spec 091) ────────────────
#
# El salón de las pruebas nace como un cliente nuevo (``apply_defaults``): el primer
# aviso 24 h antes, el segundo 6 h antes y la franja sin avisos de 21:00 a 8:00, en
# la hora de Santiago.


def _ago(at: datetime, **delta: float) -> datetime:
    """``at`` menos ``delta`` en horas reales, como cuenta el código. Restar a una
    hora con zona es aritmética de reloj de pared: el fin de semana en que Santiago
    cambia la hora, la pasada caería 1 h corrida y el aviso, fuera de sus 15 min."""
    return at.astimezone(UTC) - timedelta(**delta)


def _key(notice: int, rid, start) -> str:
    return automation.notice_key(notice, rid, start)


async def _made_at(tenant_id, rid, when) -> None:
    """La reserva se hizo a esa hora (la de las pruebas nace ahora, días antes)."""
    async with scoped(tenant_id) as s:
        await s.execute(sa.update(Reservation).where(Reservation.id == rid).values(created_at=when))


async def _events_at(rid, kind: str, when) -> None:
    """El historial lleva la hora de la base (``now()``), no la del reloj fijado:
    se le pone la de la prueba. El historial es de solo añadir para ``nexus_app``
    (0172), así que va por la conexión de las pruebas, sin acotar."""
    async with get_sessionmaker()() as s, s.begin():
        await s.execute(
            sa.update(ReservationEvent)
            .where(ReservationEvent.reservation_id == rid, ReservationEvent.kind == kind)
            .values(created_at=when)
        )


async def _ask_by_hand(tenant_id, rid, when) -> None:
    """El equipo pulsa «Pedir confirmación» a esa hora."""
    async with scoped(tenant_id) as s:
        ctx = await core.load_ctx(s, tenant_id)
        assert ctx is not None
        res = await core.get_booking(s, rid)
        await core.transition(
            s, ctx, res, "request_confirmation", actor=core.Actor("person", "Valeria"), now=when
        )
    await _events_at(rid, "confirmation_requested", when)


async def _move(tenant_id, rid, *, day, at: str, when) -> None:
    async with scoped(tenant_id) as s:
        ctx = await core.load_ctx(s, tenant_id)
        assert ctx is not None
        res = await core.get_booking(s, rid)
        await core.move_booking(
            s,
            ctx,
            res,
            day=day,
            at=time.fromisoformat(at),
            staff_id=None,
            party_size=None,
            notify=False,
            actor=core.Actor("person", "Valeria"),
            now=when,
        )
    await _events_at(rid, "moved", when)


def _rows(rows: list[ReservationOutbox]) -> list[tuple[str, str, str, str | None]]:
    return [(r.kind, r.dedupe_key, r.status, r.skip_reason) for r in rows]


async def test_each_notice_goes_once_with_its_own_key(salon) -> None:
    """5.3: una vez por reserva, por aviso y por hora; los dos avisos, por separado.
    A la pendiente se le pide confirmación las dos veces; a la confirmada, se le
    recuerda."""
    tid = salon["tenant_id"]
    day = future_day(3)
    pending = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    confirmed = await book(tid, day=day, at="16:00", staff=salon["lucia"], service=salon["corte"])
    start = local(day, "16:00")
    first, second = _ago(start, hours=24), _ago(start, hours=6)

    await _tick(tid, _ago(first, minutes=1))
    assert await outbox(tid) == []

    for now in (first, first + timedelta(minutes=1), first + timedelta(hours=2)):
        await _tick(tid, now)
    rows = await outbox(tid)
    assert sorted(_rows(rows)) == sorted(
        [
            ("ask_confirmation", _key(1, pending, start), "pending", None),
            ("reminder", _key(1, confirmed, start), "pending", None),
        ]
    )
    assert {(r.notice, r.for_starts_at, r.send_at) for r in rows} == {(1, start, first)}
    assert (await reservation(tid, pending)).confirmation_requested_at == first

    for now in (second, second + timedelta(minutes=1), second + timedelta(hours=1)):
        await _tick(tid, now)
    rows = await outbox(tid)
    assert sorted(_rows(rows)) == sorted(
        [
            ("ask_confirmation", _key(1, pending, start), "pending", None),
            ("reminder", _key(1, confirmed, start), "pending", None),
            ("ask_confirmation", _key(2, pending, start), "pending", None),
            ("reminder", _key(2, confirmed, start), "pending", None),
        ]
    )
    assert {r.send_at for r in rows if r.notice == 2} == {second}
    asks = [e for e in await events(tid, pending) if e[0] == "confirmation_requested"]
    assert asks == [
        ("confirmation_requested", "system", {"notice": 1}),
        ("confirmation_requested", "system", {"notice": 2}),
    ]
    # El recordatorio no es una petición de confirmación: el historial no la apunta
    # (el «recordatorio enviado» lo escribe el envío).
    assert not [e for e in await events(tid, confirmed) if e[0] == "confirmation_requested"]


async def test_without_confirmation_both_notices_remind(salon) -> None:
    """5.2: sin «pedir confirmación», a la pendiente también se le recuerda."""
    tid = salon["tenant_id"]
    day = future_day(3)
    pending = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    await _settings(tid, confirm_enabled=False)
    start = local(day, "16:00")

    await _tick(tid, _ago(start, hours=24))
    await _tick(tid, _ago(start, hours=6))

    assert sorted(_rows(await outbox(tid))) == sorted(
        [
            ("reminder", _key(1, pending, start), "pending", None),
            ("reminder", _key(2, pending, start), "pending", None),
        ]
    )
    assert (await reservation(tid, pending)).confirmation_requested_at is None


async def test_without_reminders_a_confirmed_booking_gets_nothing(salon) -> None:
    """5.2 y 5.11: con «recordatorio» apagado, a la confirmada no se le avisa; a la
    pendiente se le sigue pidiendo confirmación."""
    tid = salon["tenant_id"]
    day = future_day(3)
    confirmed = await book(tid, day=day, at="13:00", staff=salon["lucia"], service=salon["corte"])
    pending = await book(
        tid, day=day, at="13:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    await _settings(tid, reminder_enabled=False)
    start = local(day, "13:00")

    await _tick(tid, _ago(start, hours=24))
    await _tick(tid, _ago(start, hours=6))

    rows = await outbox(tid)
    assert {r.reservation_id for r in rows} == {pending}
    assert confirmed not in {r.reservation_id for r in rows}


async def test_with_both_switches_off_there_is_no_notice(salon) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    await book(tid, day=day, at="12:00", staff=salon["marcos"], service=salon["corte"])
    await book(
        tid, day=day, at="13:00", status="pending", staff=salon["lucia"], service=salon["corte"]
    )
    await _settings(tid, confirm_enabled=False, reminder_enabled=False)
    for hhmm in ("12:00", "13:00"):
        await _tick(tid, _ago(local(day, hhmm), hours=24))
        await _tick(tid, _ago(local(day, hhmm), hours=6))
    assert await outbox(tid) == []


async def test_with_both_notices_off_there_is_no_notice(salon) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    await book(
        tid, day=day, at="12:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    await _settings(tid, first_notice_enabled=False, second_notice_enabled=False)
    await _tick(tid, _ago(local(day, "12:00"), hours=24))
    await _tick(tid, _ago(local(day, "12:00"), hours=6))
    assert await outbox(tid) == []


async def test_nobody_to_write_to_is_not_asked(salon) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    await book(
        tid,
        day=day,
        at="12:00",
        status="pending",
        phone=None,
        staff=salon["marcos"],
        service=salon["corte"],
    )
    await _tick(tid, _ago(local(day, "12:00"), hours=24))
    await _tick(tid, _ago(local(day, "12:00"), hours=6))
    assert await outbox(tid) == []


async def test_a_booking_made_after_a_notice_time_skips_that_notice_and_says_why(salon) -> None:
    """5.4 y 5.10: hecha la noche anterior, el de 24 h no sale y el de 6 h sí. La
    decisión queda en la cola (``skipped`` con su motivo, una sola vez), en el
    historial (``notice_skipped``) y en el log, sin teléfono ni texto."""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    start = local(day, "16:00")
    await _made_at(tid, rid, _ago(start, hours=19))  # las 21:00 de la víspera

    with structlog.testing.capture_logs() as logs:
        await _tick(tid, _ago(start, hours=6))
        await _tick(tid, _ago(start, hours=5))

    assert sorted(_rows(await outbox(tid))) == sorted(
        [
            ("ask_confirmation", _key(1, rid, start), "skipped", "booked_after"),
            ("ask_confirmation", _key(2, rid, start), "pending", None),
        ]
    )
    skipped = [e for e in await events(tid, rid) if e[0] == "notice_skipped"]
    assert skipped == [("notice_skipped", "system", {"notice": 1, "why": "booked_after"})]
    said = [entry for entry in logs if entry["event"] == "reservas.notice.skipped"]
    assert said == [
        {
            "event": "reservas.notice.skipped",
            "log_level": "info",
            "tenant_id": str(tid),
            "reservation_id": str(rid),
            "notice": 1,
            "why": "booked_after",
        }
    ]
    assert "56911112222" not in str(logs) and "Ana" not in str(logs)


async def test_a_booking_made_three_hours_before_gets_no_notice(salon) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    start = local(day, "16:00")
    await _made_at(tid, rid, _ago(start, hours=3))
    await _tick(tid, _ago(start, hours=3) + timedelta(minutes=1))
    assert sorted((r.notice, r.status, r.skip_reason) for r in await outbox(tid)) == [
        (1, "skipped", "booked_after"),
        (2, "skipped", "booked_after"),
    ]


async def test_an_early_appointment_is_decided_before_it_starts(db_session, console_world) -> None:
    """Cita a las 7:30 en un salón que abre a las 7:00: el de 6 h caería a la 1:30
    y, al final de la franja (8:00), la cita ya habría empezado. No sale, y el
    historial lo dice: se decide 1 h antes de la cita, mientras la reserva sigue
    viva."""
    w = console_world["a"]
    early_hours = {d: [{"from": "07:00", "to": "21:00"}] for d in OPEN_EVERY_DAY}
    salon = await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], hours=early_hours
    )
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="07:30", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    start = local(day, "07:30")
    await _tick(tid, _ago(start, hours=24))
    await _tick(tid, _ago(start, minutes=61))
    assert [r.notice for r in await outbox(tid)] == [1]
    await _tick(tid, _ago(start, hours=1))
    [second] = [r for r in await outbox(tid) if r.notice == 2]
    assert (second.status, second.skip_reason) == ("skipped", "night")
    assert second.send_at == local(day, "08:00")
    assert ("notice_skipped", "system", {"notice": 2, "why": "night"}) in await events(tid, rid)


async def test_rows_from_before_the_deploy_count_as_the_first_notice(salon) -> None:
    """5.12: una fila ``ask:{id}:auto`` o ``reminder:{id}``, en cualquier estado,
    cuenta como primer aviso. Una pasada sobre una base «del día del despliegue»
    (filas de antes, ajustes migrados: el segundo aviso apagado) no encola ningún
    ``pending``."""
    tid = salon["tenant_id"]
    day = future_day(3)
    await _settings(tid, second_notice_enabled=False)
    asked = await book(
        tid, day=day, at="12:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    reminded = await book(tid, day=day, at="13:00", staff=salon["marcos"], service=salon["corte"])
    failed = await book(
        tid, day=day, at="14:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    inside = await book(
        tid, day=day, at="15:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    await _made_at(tid, inside, _ago(local(day, "15:00"), hours=10))
    old = {
        f"ask:{asked}:auto": ("ask_confirmation", asked, "sent", None),
        f"reminder:{reminded}": ("reminder", reminded, "pending", None),
        f"ask:{failed}:auto": ("ask_confirmation", failed, "skipped", "no_template"),
    }
    async with scoped(tid) as s:
        for key, (kind, rid, status, why) in old.items():
            s.add(
                ReservationOutbox(
                    tenant_id=tid,
                    reservation_id=rid,
                    kind=kind,
                    dedupe_key=key,
                    status=status,
                    skip_reason=why,
                )
            )
    before = {r.id for r in await outbox(tid)}

    for hhmm in ("12:00", "13:00", "14:00", "15:00"):
        await _tick(tid, _ago(local(day, hhmm), hours=24))
    await _tick(tid, local(day, "09:00"))

    new = [r for r in await outbox(tid) if r.id not in before]
    assert [(r.reservation_id, r.status, r.skip_reason) for r in new] == [
        (inside, "skipped", "booked_after")
    ]
    assert {r.dedupe_key: r.status for r in await outbox(tid) if r.id in before} == {
        key: status for key, (_k, _r, status, _w) in old.items()
    }


async def test_a_new_client_still_gets_the_second_notice_after_an_old_first_one(salon) -> None:
    """El límite aceptado de 5.12: lo que ya salió cuenta como primer aviso, y el
    segundo, si está encendido, sale igual."""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="16:00", staff=salon["marcos"], service=salon["corte"])
    async with scoped(tid) as s:
        s.add(
            ReservationOutbox(
                tenant_id=tid,
                reservation_id=rid,
                kind="reminder",
                dedupe_key=f"reminder:{rid}",
                status="sent",
            )
        )
    start = local(day, "16:00")
    await _tick(tid, _ago(start, hours=24))
    await _tick(tid, _ago(start, hours=6))
    assert sorted(r.dedupe_key for r in await outbox(tid)) == sorted(
        [f"reminder:{rid}", _key(2, rid, start)]
    )


async def test_a_request_by_hand_brakes_the_automatic_notice(salon) -> None:
    """5.8: el equipo pidió confirmación a las 10:58; el aviso de las 11:00 no sale."""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="17:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    start = local(day, "17:00")
    await _tick(tid, _ago(start, hours=24))
    await _ask_by_hand(tid, rid, local(day, "10:58"))

    await _tick(tid, local(day, "11:00"))

    [second] = [r for r in await outbox(tid) if r.notice == 2]
    assert (second.status, second.skip_reason) == ("skipped", "asked_by_hand")
    assert ("notice_skipped", "system", {"notice": 2, "why": "asked_by_hand"}) in await events(
        tid, rid
    )


async def test_the_automatic_request_is_not_a_request_by_hand(salon) -> None:
    """5.8 lee la petición **de una persona**: el primer aviso (12 h, movido a las
    8:00) también apunta ``confirmation_requested``, del sistema, y no frena el
    segundo de las 10:00."""
    tid = salon["tenant_id"]
    day = future_day(3)
    await _settings(tid, first_notice_hours=12)
    rid = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    await _tick(tid, local(day, "08:00"))
    await _events_at(rid, "confirmation_requested", local(day, "08:00"))

    await _tick(tid, local(day, "10:00"))

    assert sorted((r.notice, r.status, r.skip_reason) for r in await outbox(tid)) == [
        (1, "pending", None),
        (2, "pending", None),
    ]


async def test_a_request_by_hand_brakes_the_notice_in_capacity_too(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    await _settings(tid, confirm_when="3h")
    await _ask_by_hand(tid, rid, local(day, "15:00"))

    await _tick(tid, local(day, "16:00"))

    # La petición a mano tiene su propia fila (``ask:{id}:{ts}``, sin ``notice``).
    assert _rows([r for r in await outbox(tid) if r.notice is not None]) == [
        ("ask_confirmation", f"ask:{rid}:auto", "skipped", "asked_by_hand")
    ]


async def test_a_capacity_booking_made_after_its_time_is_not_asked_as_before(resto) -> None:
    """5.13: en Aforo no hay ``booked_after``. La reserva hecha después de la hora de
    preguntar no se pregunta, como antes de la 091: sin fila y sin historial."""
    tid = resto["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    await _settings(tid, confirm_when="3h")
    await _made_at(tid, rid, local(day, "16:30"))

    await _tick(tid, local(day, "16:31"))
    await _tick(tid, local(day, "17:00"))

    assert await outbox(tid) == []
    assert "notice_skipped" not in [k for k, _, _ in await events(tid, rid)]


async def test_a_late_question_in_capacity_keeps_its_usual_key(resto) -> None:
    """5.14 también en Aforo: con el cron parado, la pregunta de las 16:00 no sale a
    las 16:16; queda ``late`` con la clave de siempre. El historial lo dice sin
    número de aviso (Aforo tiene uno: «Aviso», 5.13)."""
    tid = resto["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    await _settings(tid, confirm_when="3h")

    await _tick(tid, local(day, "16:16"))

    rows = await outbox(tid)
    assert _rows(rows) == [("ask_confirmation", f"ask:{rid}:auto", "skipped", "late")]
    assert (rows[0].notice, rows[0].send_at) == (1, local(day, "16:00"))
    skipped = [d for k, _, d in await events(tid, rid) if k == "notice_skipped"]
    assert skipped == [{"notice": None, "why": "late"}]


async def test_a_moved_booking_gets_new_keys(salon) -> None:
    """5.9 y 5.4: los avisos de la hora nueva se deciden desde cero, con claves
    nuevas; el de la hora vieja se queda donde está (el remitente lo descarta como
    ``stale``). Movida antes de la hora de un aviso, sale; movida después,
    ``booked_after``: cuenta como hecha al moverla."""
    tid = salon["tenant_id"]
    day = future_day(3)
    early = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    late = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["lucia"], service=salon["corte"]
    )
    old, new = local(day, "16:00"), local(day, "17:00")
    await _tick(tid, _ago(old, hours=24))
    await _move(tid, early, day=day, at="17:00", when=_ago(new, hours=24, minutes=30))
    await _tick(tid, _ago(new, hours=24))
    await _move(tid, late, day=day, at="17:00", when=_ago(new, hours=20))
    await _tick(tid, _ago(new, hours=6))

    keys = {r.dedupe_key: (r.status, r.skip_reason) for r in await outbox(tid)}
    assert keys == {
        _key(1, early, old): ("pending", None),
        _key(1, early, new): ("pending", None),
        _key(2, early, new): ("pending", None),
        _key(1, late, old): ("pending", None),
        _key(1, late, new): ("skipped", "booked_after"),
        _key(2, late, new): ("pending", None),
    }


async def test_a_moved_booking_before_its_first_notice_gets_it_at_the_new_time(salon) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="16:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    old, new = local(day, "16:00"), local(day, "17:00")
    await _move(tid, rid, day=day, at="17:00", when=_ago(old, hours=48))
    await _tick(tid, _ago(old, hours=24))
    assert await outbox(tid) == []
    await _tick(tid, _ago(new, hours=24))
    assert _rows(await outbox(tid)) == [("ask_confirmation", _key(1, rid, new), "pending", None)]


async def test_turning_on_the_second_notice_does_not_send_the_past_ones(client, salon) -> None:
    """5.14: un ``PATCH`` que enciende el segundo aviso, y una pasada: las reservas
    cuya hora del segundo pasó hace más de 15 min no reciben nada (``late``)."""
    tid = salon["tenant_id"]
    day = future_day(3)
    await _settings(tid, second_notice_enabled=False)
    rid = await book(
        tid, day=day, at="18:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    start = local(day, "18:00")
    await _tick(tid, _ago(start, hours=24))

    r = await client.patch(
        "/console/lite/reservas/settings",
        headers={**salon["headers"](), "If-Match": "1"},
        json={"notices": {"second": {"enabled": True}}},
    )
    assert r.status_code == 200, r.text
    await _tick(tid, local(day, "14:00"))

    rows = await outbox(tid)
    assert [r.dedupe_key for r in rows if r.status == "pending"] == [_key(1, rid, start)]
    [second] = [r for r in rows if r.notice == 2]
    assert (second.status, second.skip_reason, second.send_at) == (
        "skipped",
        "late",
        local(day, "12:00"),
    )


async def test_raising_the_first_notice_does_not_send_the_past_ones(client, salon) -> None:
    """5.14: subir el primer aviso de 24 a 72 h no manda de golpe los de las citas
    cuya hora de 72 h ya pasó."""
    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid, day=day, at="12:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    start = local(day, "12:00")
    await _made_at(tid, rid, _ago(start, days=5))

    r = await client.patch(
        "/console/lite/reservas/settings",
        headers={**salon["headers"](), "If-Match": "1"},
        json={"notices": {"first": {"hours": 72}}},
    )
    assert r.status_code == 200, r.text
    await _tick(tid, _ago(start, hours=48))

    assert _rows(await outbox(tid)) == [
        ("ask_confirmation", _key(1, rid, start), "skipped", "late")
    ]


async def test_each_business_uses_its_own_quiet_window(db_session, console_world) -> None:
    """5.6: en la misma pasada, el negocio con la franja hasta las 7:00 encola a las
    7:00 el aviso que caía a las 3:00, y el de la franja por defecto, a las 8:00."""
    a, b = console_world["a"], console_world["b"]
    shops = [
        await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
        for w in (a, b)
    ]
    await _settings(shops[0]["tenant_id"], quiet_until_hour=7)
    day = future_day(3)
    rids = [
        await book(
            shop["tenant_id"], day=day, at="09:00", staff=shop["marcos"], service=shop["corte"]
        )
        for shop in shops
    ]
    start = local(day, "09:00")

    await reservations_cron.cron_pass(now=local(day, "07:00"))
    await reservations_cron.cron_pass(now=local(day, "08:00"))

    for shop, rid, send_at in zip(shops, rids, ("07:00", "08:00"), strict=True):
        rows = {r.notice: r for r in await outbox(shop["tenant_id"])}
        assert (rows[1].status, rows[1].skip_reason) == ("skipped", "late")
        assert rows[2].dedupe_key == _key(2, rid, start)
        assert (rows[2].status, rows[2].send_at) == ("pending", local(day, send_at))


@pytest.mark.parametrize(
    ("confirm_when", "before", "after"),
    [
        ("24h", "-24:01", "-24:00"),
        ("same_day_12", "11:59", "12:00"),
        ("3h", "15:59", "16:00"),
    ],
)
async def test_capacity_asks_when_the_business_said(
    resto, confirm_when: str, before: str, after: str
) -> None:
    """5.13: Aforo sigue con ``confirm_when``, un solo aviso, sin franja y con la
    clave de antes (``ask:{id}:auto``): una por reserva, no por hora."""
    tid = resto["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    await _settings(tid, confirm_when=confirm_when)
    start = local(day, "19:00")

    def at(raw: str):
        if raw.startswith("-"):
            h, m = raw[1:].split(":")
            return start - timedelta(hours=int(h), minutes=int(m))
        return local(day, raw)

    await _tick(tid, at(before))
    assert await outbox(tid) == []
    await _tick(tid, at(after))
    await _tick(tid, at(after) + timedelta(minutes=1))
    rows = await outbox(tid)
    assert _rows(rows) == [("ask_confirmation", f"ask:{rid}:auto", "pending", None)]
    assert (rows[0].notice, rows[0].send_at, rows[0].for_starts_at) == (1, at(after), start)


async def test_capacity_does_not_remind_confirmed_bookings(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    await book(tid, day=day, at="19:00", party=4)
    await _tick(tid, _ago(local(day, "19:00"), hours=24))
    await _tick(tid, _ago(local(day, "19:00"), hours=2))
    assert await outbox(tid) == []


# ── liberar (Aforo) ─────────────────────────────────────────────────────────


async def _mark_sent(tenant_id, res_id) -> None:
    async with scoped(tenant_id) as s:
        await s.execute(
            sa.update(ReservationOutbox)
            .where(
                ReservationOutbox.reservation_id == res_id,
                ReservationOutbox.kind == "ask_confirmation",
            )
            .values(status="sent")
        )


async def test_capacity_releases_the_unconfirmed_one_hour_before(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    start = local(day, "19:00")
    asked = await book(tid, day=day, at="19:00", status="pending", party=54)
    never_asked = await book(
        tid, day=day, at="19:00", status="pending", party=2, phone="+56955556666", name="Carla"
    )
    await _tick(tid, _ago(start, hours=24))
    await _mark_sent(tid, asked)
    # Lo de Carla no salió (nadie le preguntó de verdad): no se libera.
    async with scoped(tid) as s:
        await s.execute(
            sa.update(ReservationOutbox)
            .where(ReservationOutbox.reservation_id == never_asked)
            .values(status="skipped", skip_reason="no_template")
        )
    await _settings(tid, waitlist_lead_minutes=60)
    # Alguien espera a las 20:00 y hoy no cabe: 54 siguen dentro.
    await _join(tid, party_size=6, desired_day=day, desired_time=local(day, "20:00").time())

    await _tick(tid, _ago(start, minutes=61))
    assert (await reservation(tid, asked)).status == "pending"
    assert await _offers(tid) == []

    await _tick(tid, _ago(start, minutes=59))
    res = await reservation(tid, asked)
    assert res.status == "cancelled"
    assert res.cancelled_by == "system"
    assert res.cancel_cause == "release_unconfirmed"
    kinds = [(k, a) for k, a, _ in await events(tid, asked)]
    assert ("cancelled", "system") in kinds
    assert ("released", "system") in kinds
    assert f"cancelled:{asked}" in {r.dedupe_key for r in await outbox(tid)}
    assert (await reservation(tid, never_asked)).status == "pending"
    # El sitio que deja vuelve a la lista: a las 20:00 ya caben los 6.
    offers = await _offers(tid)
    assert [(o.status, o.starts_at) for o in offers] == [("running", local(day, "20:00"))]

    # Una segunda pasada no hace nada más.
    await _tick(tid, _ago(start, minutes=58))
    assert [k for k, _, _ in await events(tid, asked)].count("released") == 1


async def test_capacity_keeps_unconfirmed_bookings_when_release_is_off(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    start = local(day, "19:00")
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    await _tick(tid, _ago(start, hours=24))
    await _mark_sent(tid, rid)
    await _settings(tid, release_unconfirmed=False)
    await _tick(tid, _ago(start, minutes=30))
    assert (await reservation(tid, rid)).status == "pending"


# ── terminar ────────────────────────────────────────────────────────────────


async def test_services_marks_done_what_ended(salon) -> None:
    tid = salon["tenant_id"]
    day = future_day(3)
    ended_pending = await book(
        tid, day=day, at="12:00", status="pending", staff=salon["marcos"], service=salon["corte"]
    )
    ended_confirmed = await book(
        tid, day=day, at="12:00", staff=salon["lucia"], service=salon["corte"]
    )
    running = await book(tid, day=day, at="12:30", staff=salon["marcos"], service=salon["corte"])
    cancelled = await book(tid, day=day, at="11:00", staff=salon["marcos"], service=salon["corte"])
    await set_status(tid, cancelled, "cancelled")

    await _tick(tid, local(day, "12:30"))

    assert (await reservation(tid, ended_pending)).status == "done"
    assert (await reservation(tid, ended_confirmed)).status == "done"
    assert (await reservation(tid, running)).status == "confirmed"
    assert (await reservation(tid, cancelled)).status == "cancelled"
    assert ("done", "system", {}) in await events(tid, ended_pending)
    assert (await reservation(tid, ended_pending)).version == 2


async def test_capacity_marks_done_only_who_arrived(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    arrived = await book(tid, day=day, at="12:00", party=2)
    await set_status(tid, arrived, "arrived")
    never_came = await book(tid, day=day, at="12:00", party=2, phone="+56955556666")

    await _tick(tid, local(day, "13:29"))
    assert (await reservation(tid, arrived)).status == "arrived"

    await _tick(tid, local(day, "13:30"))
    assert (await reservation(tid, arrived)).status == "done"
    # La confirmada que nunca llegó no se marca sola: el «No vino» es del negocio.
    assert (await reservation(tid, never_came)).status == "confirmed"


# ── lista de espera ─────────────────────────────────────────────────────────


async def test_waitlist_entries_expire_when_their_day_passed(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    old = await _join(tid, party_size=2, desired_day=day, desired_time=local(day, "19:00").time())
    # Más allá de mañana: el cron no le abre oferta y sigue esperando.
    later = await _join(
        tid,
        party_size=2,
        desired_day=day + timedelta(days=3),
        desired_time=local(day, "19:00").time(),
    )

    await _tick(tid, local(day + timedelta(days=1), "10:00"))

    async with scoped(tid) as s:
        status = dict(
            (await s.execute(sa.select(ReservationWaitlist.id, ReservationWaitlist.status))).all()
        )
    assert status[old.id] == "expired"
    assert status[later.id] == "waiting"


async def test_capacity_opens_one_offer_per_slot_with_fifteen_minutes(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    at = local(day, "19:00").time()
    first = await _join(tid, party_size=4, desired_day=day, desired_time=at, name="Bea")
    second = await _join(
        tid, party_size=2, desired_day=day, desired_time=at, name="Dani", phone="+56977778888"
    )
    now = local(day, "08:00")

    await _tick(tid, now)
    await _tick(tid, now + timedelta(minutes=1))

    offers = await _offers(tid)
    assert len(offers) == 1
    offer = offers[0]
    assert offer.status == "running"
    assert offer.starts_at == local(day, "19:00")
    assert offer.window_minutes == 15
    async with scoped(tid) as s:
        cands = (
            (
                await s.execute(
                    sa.select(ReservationOfferCandidate).order_by(
                        ReservationOfferCandidate.position
                    )
                )
            )
            .scalars()
            .all()
        )
    assert [(c.waitlist_id, c.status) for c in cands] == [
        (first.id, "waiting"),
        (second.id, "queued"),
    ]
    assert cands[0].deadline_at == now + timedelta(minutes=15)
    assert [r.kind for r in await outbox(tid)] == ["offer"]


async def test_capacity_does_not_offer_inside_the_lead_time(resto) -> None:
    tid = resto["tenant_id"]
    day = future_day(3)
    await _join(tid, party_size=2, desired_day=day, desired_time=local(day, "19:00").time())
    await _tick(tid, local(day, "17:30"))  # faltan 90 min; la antelación es de 120
    assert await _offers(tid) == []
    await _join(
        tid,
        party_size=2,
        desired_day=day,
        desired_time=local(day, "19:30").time(),
        phone="+56977778888",
    )
    await _tick(tid, local(day, "17:30"))  # 120 min justos: sí
    assert [o.starts_at for o in await _offers(tid)] == [local(day, "19:30")]


# ── a quién recorre el cron ─────────────────────────────────────────────────


async def test_cron_pass_covers_clients_with_reservas_settings(db_session, console_world) -> None:
    """Un cliente con ajustes y sin el módulo sigue recibiendo lo comprometido
    (sus reservas futuras se recuerdan) pero no se le abren ofertas nuevas; un
    cliente sin Reservas no se toca."""
    a = console_world["a"]
    w = await make_reservas(
        db_session,
        partner_id=a["partner_id"],
        tenant_id=a["tenant_id"],
        mode="capacity",
        modules=("panel", "inbox", "usage"),
    )
    tid = w["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="19:00", status="pending", party=4)
    await _join(
        tid,
        party_size=2,
        desired_day=day,
        desired_time=local(day, "19:30").time(),
        phone="+56977778888",
    )

    await reservations_cron.cron_pass(now=_ago(local(day, "19:00"), hours=24))

    assert [(r.dedupe_key, r.status) for r in await outbox(tid)] == [(f"ask:{rid}:auto", "pending")]
    assert await _offers(tid) == []
    assert await outbox(console_world["b"]["tenant_id"]) == []

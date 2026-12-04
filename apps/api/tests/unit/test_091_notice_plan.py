"""Spec 091, T034 — cuándo sale cada aviso: ``automation.notice_plan``, pura.

Reloj fijo y negocio en Caracas (UTC-4, sin cambio de hora) salvo donde se dice.
La franja sin avisos por defecto va de 21:00 a 8:00. Los pasos son los de
research D11:

1. ``due = starts_at - N h``, en horas reales;
2. hecha o movida después de ``due``: ``booked_after``;
3. ``due`` dentro de la franja: ``send_at`` al final de la franja;
4. menos de 1 h a la cita en ``send_at``: ``under_one_hour``, o ``night`` si fue
   por la franja;
5. el primero, movido, después del segundo o a menos de 2 h: ``next_to_second``;
6. una petición a mano desde 2 h antes de ``send_at`` o después: ``asked_by_hand``;
7. ``now ≥ send_at`` y pasados 15 min, o ``now`` en la franja (Servicios): ``late``.

Aforo pasa por la misma función con un aviso (el de ``confirm_when``), sin franja y
como antes de la 091 salvo los pasos 6 y 7 (5.13): la reserva hecha después de su
hora no tiene aviso, y moverla no cuenta. Requisitos 5.4 a 5.8, 5.13 y 5.14.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from nexus_api.db.models import Reservation, ReservationSettings
from nexus_api.db.models.reservation import LATE_AFTER, NOTICE_SKIP_REASONS
from nexus_api.services.business.clock import BusinessClock
from nexus_api.services.reservations import automation
from nexus_api.services.reservations.automation import NoticePlan, notice_plan, on_time
from nexus_api.services.reservations.core import Ctx

CARACAS = ZoneInfo("America/Caracas")
MADRID = ZoneInfo("Europe/Madrid")
VE = BusinessClock.of("America/Caracas", country="VE")
ES = BusinessClock.of("Europe/Madrid", country="ES")


def at(day: int, hh: int, mm: int = 0, *, zone: ZoneInfo = CARACAS) -> datetime:
    """Diciembre de 2026 a esa hora del negocio. El 2 es miércoles."""
    return datetime(2026, 12, day, hh, mm, tzinfo=zone)


def settings(
    mode: str = "services",
    *,
    first: tuple[bool, int] = (True, 24),
    second: tuple[bool, int] = (True, 6),
    quiet: tuple[int, int] = (21, 8),
    confirm_when: str = "24h",
) -> ReservationSettings:
    return ReservationSettings(
        mode=mode,
        confirm_enabled=True,
        reminder_enabled=True,
        confirm_when=confirm_when,
        first_notice_enabled=first[0],
        first_notice_hours=first[1],
        second_notice_enabled=second[0],
        second_notice_hours=second[1],
        quiet_from_hour=quiet[0],
        quiet_until_hour=quiet[1],
    )


def booking(starts_at: datetime, *, created_at: datetime | None = None) -> Reservation:
    """Una reserva hecha (por defecto) tres días antes de la cita."""
    return Reservation(
        id=uuid.uuid4(),
        mode="services",
        status="pending",
        starts_at=starts_at,
        created_at=created_at or starts_at - timedelta(days=3),
    )


def plans(
    res: Reservation,
    s: ReservationSettings,
    now: datetime,
    *,
    clock: BusinessClock = VE,
    moved_at: datetime | None = None,
    asked_by_hand_at: datetime | None = None,
) -> dict[int, NoticePlan]:
    out = notice_plan(res, s, clock, now, moved_at=moved_at, asked_by_hand_at=asked_by_hand_at)
    return {p.notice: p for p in out}


# ── los escenarios de la Historia 2 ─────────────────────────────────────────


def test_booked_three_days_before_gets_both_notices() -> None:
    res = booking(at(5, 16))
    first = plans(res, settings(), at(4, 16))[1]
    assert (first.due, first.send_at, first.why) == (at(4, 16), at(4, 16), None)
    assert first.will_send
    second = plans(res, settings(), at(5, 10))[2]
    assert (second.due, second.send_at, second.why) == (at(5, 10), at(5, 10), None)


def test_booked_the_night_before_gets_only_the_second() -> None:
    """La clienta del audio: reserva a las 21:00 para mañana a las 16:00. El de 24 h
    ya pasó; el de 6 h sale a las 10:00."""
    res = booking(at(5, 16), created_at=at(4, 21))
    p = plans(res, settings(), at(5, 10))
    assert p[1].why == "booked_after"
    assert p[2].why is None
    assert p[2].send_at == at(5, 10)


def test_booked_three_hours_before_gets_none() -> None:
    res = booking(at(5, 16), created_at=at(5, 13))
    p = plans(res, settings(), at(5, 13, 1))
    assert (p[1].why, p[2].why) == ("booked_after", "booked_after")


def test_a_notice_inside_the_quiet_window_moves_to_its_end() -> None:
    """Cita a las 11:00: el de 6 h caería a las 5:00; sale a las 8:00 (faltan 3 h)."""
    p = plans(booking(at(5, 11)), settings(), at(5, 8))[2]
    assert (p.due, p.send_at, p.why) == (at(5, 5), at(5, 8), None)


def test_an_early_appointment_without_room_after_the_window_gets_no_second_notice() -> None:
    """Cita a las 8:30: a las 8:00 faltaría media hora. Se decide ya a las 7:30 (1 h
    antes de la cita), antes de que la cita empiece y la reserva salga del cron."""
    p = plans(booking(at(5, 8, 30)), settings(), at(5, 7, 30))[2]
    assert (p.send_at, p.why) == (at(5, 8), "night")
    assert p.decide_at == at(5, 7, 30)
    assert not p.will_send


def test_what_a_notice_says_comes_from_the_two_switches() -> None:
    """Escenario 5: el segundo aviso a quien confirmó con el primero es un
    recordatorio sin pregunta; a quien no, una petición de confirmación."""
    s = settings()
    ctx = Ctx(
        tenant_id=uuid.uuid4(), settings=s, tz=CARACAS, hours=None, currency="VES", business_name=""
    )
    res = booking(at(5, 16))
    assert automation.automatic_kind(ctx, res) == "ask_confirmation"
    res.status = "confirmed"
    assert automation.automatic_kind(ctx, res) == "reminder"
    s.reminder_enabled = False
    assert automation.automatic_kind(ctx, res) is None


def test_asked_by_hand_two_minutes_before_brakes_the_notice() -> None:
    """Escenario 6: el equipo pidió confirmación a las 10:58; el aviso de las 11:00
    no sale."""
    res = booking(at(5, 17))
    p = plans(res, settings(), at(5, 11), asked_by_hand_at=at(5, 10, 58))[2]
    assert (p.send_at, p.why) == (at(5, 11), "asked_by_hand")


def test_asked_by_hand_after_the_notice_time_also_brakes_it() -> None:
    res = booking(at(5, 17))
    p = plans(res, settings(), at(5, 11, 6), asked_by_hand_at=at(5, 11, 5))[2]
    assert p.why == "asked_by_hand"


def test_asked_by_hand_more_than_two_hours_before_does_not_brake_it() -> None:
    res = booking(at(5, 17))
    p = plans(res, settings(), at(5, 11), asked_by_hand_at=at(5, 8, 59))[2]
    assert p.why is None


def test_a_quiet_window_of_the_business_own() -> None:
    """Escenario 7: la franja de 22:00 a 7:00. El de 6 h de una cita a las 9:00
    caería a las 3:00 y sale a las 7:00; el de una cita a las 3:30 cae a las 21:30,
    fuera de la franja, y sale a su hora; con una cita a las 7:45, el de la noche no
    sale."""
    s = settings(quiet=(22, 7))
    nine = plans(booking(at(5, 9)), s, at(5, 7))[2]
    assert (nine.due, nine.send_at, nine.why) == (at(5, 3), at(5, 7), None)
    half_past_nine = plans(booking(at(5, 3, 30)), s, at(4, 21, 30))[2]
    assert (half_past_nine.send_at, half_past_nine.why) == (at(4, 21, 30), None)
    early = plans(booking(at(5, 7, 45)), s, at(5, 6, 45))[2]
    assert (early.send_at, early.why) == (at(5, 7), "night")


@pytest.mark.parametrize(
    ("quiet", "outside", "inside_evening", "inside_morning"),
    [
        ((21, 8), (20, 59), (21, 0), (7, 59)),
        ((18, 5), (17, 59), (18, 0), (4, 59)),
        ((23, 11), (22, 59), (23, 0), (10, 59)),
    ],
)
def test_the_window_margins_behave_like_the_default_one(
    quiet: tuple[int, int],
    outside: tuple[int, int],
    inside_evening: tuple[int, int],
    inside_morning: tuple[int, int],
) -> None:
    """Con los márgenes de 18 a 23 y de 5 a 11 la franja siempre cruza la medianoche:
    dentro es ``hora >= desde o hora < hasta``, en horas en punto del negocio."""
    s = settings(quiet=quiet, second=(True, 12), first=(True, 72))
    lead = timedelta(hours=12)

    def second_of(day: int, hh: int, mm: int) -> NoticePlan:
        due = at(day, hh, mm)
        return plans(booking(due + lead), s, due)[2]

    assert second_of(4, *outside).send_at == at(4, *outside)
    assert second_of(4, *inside_evening).send_at == at(5, quiet[1])
    assert second_of(5, *inside_morning).send_at == at(5, quiet[1])
    assert second_of(5, quiet[1], 0).send_at == at(5, quiet[1])


def test_the_first_notice_moved_next_to_the_second_does_not_go() -> None:
    """El primero (12 h) de una cita a las 14:00 caería a las 2:00 y se movería a
    las 8:00, a la misma hora que el segundo (6 h): sale solo el segundo."""
    s = settings(first=(True, 12))
    p = plans(booking(at(5, 14)), s, at(5, 8))
    assert (p[1].send_at, p[1].why) == (at(5, 8), "next_to_second")
    assert (p[2].send_at, p[2].why) == (at(5, 8), None)


def test_the_first_notice_moved_two_hours_before_the_second_goes() -> None:
    s = settings(first=(True, 12))
    p = plans(booking(at(5, 16)), s, at(5, 8))
    assert (p[1].send_at, p[1].why) == (at(5, 8), None)
    assert (p[2].send_at, p[2].why) == (at(5, 10), None)


def test_the_first_notice_moved_goes_when_the_second_is_off() -> None:
    s = settings(first=(True, 12), second=(False, 6))
    p = plans(booking(at(5, 14)), s, at(5, 8))
    assert list(p) == [1]
    assert (p[1].send_at, p[1].why) == (at(5, 8), None)


def test_a_notice_not_moved_is_never_next_to_second() -> None:
    """Con 12 h y 11 h y ninguno en la franja salen los dos, a 1 h el uno del otro:
    la regla es del primero **movido** al final de la franja (5.7)."""
    s = settings(first=(True, 12), second=(True, 11))
    p = plans(booking(at(5, 22)), s, at(5, 10))
    assert (p[1].send_at, p[1].why) == (at(5, 10), None)
    assert (p[2].send_at, p[2].why) == (at(5, 11), None)


def test_under_one_hour_is_the_net_of_5_5() -> None:
    """Con los márgenes de hoy (el segundo, 2 h como poco) solo se llega a menos de
    1 h por la franja, y eso es ``night``. La regla queda como red: un aviso que
    no movió la franja y deja menos de 1 h no sale."""
    s = settings(second=(True, 0))
    p = plans(booking(at(5, 16)), s, at(5, 15))[2]
    assert p.why == "under_one_hour"


def test_booked_after_is_measured_against_due_not_the_moved_time() -> None:
    """Cita a las 11:00: el de 6 h tocaba a las 5:00 y se movería a las 8:00. Hecha
    (o movida) a las 6:00 ya no lo recibe; movida a las 4:00, sí."""
    s = settings()
    made = plans(booking(at(5, 11), created_at=at(5, 6)), s, at(5, 8))[2]
    assert made.why == "booked_after"
    moved = plans(booking(at(5, 11)), s, at(5, 8), moved_at=at(5, 6))[2]
    assert moved.why == "booked_after"
    moved_before = plans(booking(at(5, 11)), s, at(5, 8), moved_at=at(5, 4))[2]
    assert moved_before.why is None


# ── llegar tarde (paso 7) ───────────────────────────────────────────────────


def test_turning_on_the_second_notice_after_its_time_does_not_send_it() -> None:
    """Encendido a las 14:00 para una cita a las 18:00: su hora eran las 12:00."""
    p = plans(booking(at(5, 18)), settings(), at(5, 14))[2]
    assert (p.send_at, p.why) == (at(5, 12), "late")


def test_raising_the_first_notice_to_72h_does_not_send_the_past_ones() -> None:
    s = settings(first=(True, 72))
    p = plans(booking(at(7, 12), created_at=at(1, 9)), s, at(5, 12))[1]
    assert (p.due, p.why) == (at(4, 12), "late")


def test_a_cron_that_comes_sixteen_minutes_late_does_not_send() -> None:
    res = booking(at(5, 16))
    assert plans(res, settings(), at(5, 10, 15))[2].why is None
    assert plans(res, settings(), at(5, 10, 16))[2].why == "late"
    # Un aviso de las 20:50 mirado a las 21:06: tarde (y además, dentro de la franja).
    evening = plans(booking(at(6, 2, 50)), settings(), at(5, 21, 6))[2]
    assert (evening.send_at, evening.why) == (at(5, 20, 50), "late")


def test_the_quiet_window_with_the_real_clock() -> None:
    """``send_at`` 20:55 y ``now`` 21:05: tarde, aunque solo pasaron 10 min, porque
    ya es la franja. A las 20:58, sale. Con la franja desde las 22:00, a las 21:05
    sale. En Aforo no hay franja."""
    res = booking(at(6, 2, 55))
    assert plans(res, settings(), at(5, 21, 5))[2].why == "late"
    assert plans(res, settings(), at(5, 20, 58))[2].why is None
    assert plans(res, settings(quiet=(22, 8)), at(5, 21, 5))[2].why is None
    dinner = booking(at(5, 23, 55))
    capacity = settings("capacity", confirm_when="3h")
    [aforo] = notice_plan(dinner, capacity, VE, at(5, 21, 5))
    assert (aforo.notice, aforo.send_at, aforo.why) == (1, at(5, 20, 55), None)


def test_on_time_is_the_rule_of_step_7() -> None:
    s = settings()
    send_at = at(5, 10)
    assert on_time(send_at, at(5, 9), VE, s)  # aún no toca: no llega tarde
    assert on_time(send_at, at(5, 10), VE, s)
    assert on_time(send_at, send_at + LATE_AFTER, VE, s)
    assert not on_time(send_at, send_at + LATE_AFTER + timedelta(seconds=1), VE, s)
    assert not on_time(at(5, 20, 55), at(5, 21, 0), VE, s)
    assert on_time(at(5, 20, 55), at(5, 21, 0), VE, settings("capacity"))


def test_a_window_changed_while_a_notice_waits() -> None:
    """El de 7 h de una cita a las 10:00 cae a las 3:00 y espera a las 8:00. A las
    7:00 el cliente adelanta el final a las 6:00: su hora pasa a ser las 6:00, ya
    más de 15 min atrás, y no sale. Si lo atrasa a las 9:00, sale a las 9:00."""
    res = booking(at(5, 10))
    waiting = plans(res, settings(second=(True, 7)), at(5, 7))[2]
    assert (waiting.send_at, waiting.why) == (at(5, 8), None)
    earlier = plans(res, settings(second=(True, 7), quiet=(21, 6)), at(5, 7))[2]
    assert (earlier.send_at, earlier.why) == (at(5, 6), "late")
    later = plans(res, settings(second=(True, 7), quiet=(21, 9)), at(5, 9))[2]
    assert (later.send_at, later.why) == (at(5, 9), None)


# ── horas reales y Aforo ────────────────────────────────────────────────────


def test_hours_are_real_hours_across_a_clock_change() -> None:
    """Madrid, domingo 25 de octubre de 2026: a las 3:00 vuelven a ser las 2:00. 24 h
    antes de una cita a las 16:00 (15:00 UTC) son las 15:00 UTC del sábado, las
    17:00 de Madrid, no las 16:00."""
    res = booking(datetime(2026, 10, 25, 16, tzinfo=MADRID))
    first = plans(res, settings(), datetime(2026, 10, 24, 17, tzinfo=MADRID), clock=ES)[1]
    assert first.due == datetime(2026, 10, 24, 15, tzinfo=UTC)
    assert first.due.astimezone(MADRID).hour == 17
    assert first.why is None
    # El segundo, 6 h antes: las 9:00 UTC, las 10:00 de Madrid ya en invierno.
    second = plans(res, settings(), datetime(2026, 10, 25, 10, tzinfo=MADRID), clock=ES)[2]
    assert second.due == datetime(2026, 10, 25, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("confirm_when", "starts", "due"),
    [
        ("24h", (5, 19), (4, 19)),
        ("3h", (5, 19), (5, 16)),
        ("same_day_12", (5, 19), (5, 12)),
        ("same_day_12", (5, 14), (5, 11)),
    ],
)
def test_capacity_has_one_notice_from_confirm_when(
    confirm_when: str, starts: tuple[int, int], due: tuple[int, int]
) -> None:
    s = settings("capacity", confirm_when=confirm_when)
    [p] = notice_plan(booking(at(*starts)), s, VE, at(*due))
    assert (p.notice, p.due, p.send_at, p.why) == (1, at(*due), at(*due), None)


def test_capacity_has_no_quiet_window_but_brakes_by_hand_and_when_late() -> None:
    s = settings("capacity", confirm_when="3h")
    late_dinner = booking(at(6, 1))
    [p] = notice_plan(late_dinner, s, VE, at(5, 22))
    assert (p.send_at, p.why) == (at(5, 22), None)
    [by_hand] = notice_plan(late_dinner, s, VE, at(5, 22), asked_by_hand_at=at(5, 21))
    assert by_hand.why == "asked_by_hand"
    [late] = notice_plan(late_dinner, s, VE, at(5, 22, 16))
    assert late.why == "late"


def test_capacity_keeps_its_rule_for_bookings_made_or_moved_after_its_time() -> None:
    """5.13: en Aforo no hay ``booked_after``. Hecha después de la hora de preguntar,
    como antes: no se pregunta, sin aviso que decidir. Movida, cuenta solo cuándo se
    hizo: la pregunta de la hora nueva sale a su hora."""
    s = settings("capacity", confirm_when="3h")
    made_late = booking(at(6, 1), created_at=at(5, 22, 30))
    assert notice_plan(made_late, s, VE, at(5, 23)) == ()
    [moved] = notice_plan(booking(at(6, 1)), s, VE, at(5, 22, 5), moved_at=at(5, 22, 1))
    assert (moved.send_at, moved.why) == (at(5, 22), None)


def test_switched_off_notices_have_no_plan() -> None:
    res = booking(at(5, 16))
    assert list(plans(res, settings(first=(False, 24)), at(5, 10))) == [2]
    assert notice_plan(res, settings(first=(False, 24), second=(False, 6)), VE, at(5, 10)) == ()


def test_every_reason_is_a_known_one() -> None:
    assert set(NOTICE_SKIP_REASONS) == {
        "booked_after",
        "under_one_hour",
        "night",
        "next_to_second",
        "asked_by_hand",
        "late",
    }


def test_the_keys_are_one_per_reservation_notice_and_time() -> None:
    rid = uuid.uuid4()
    start = at(5, 16)
    assert automation.notice_key(1, rid, start) == f"notice1:{rid}:{int(start.timestamp())}"
    assert automation.notice_key(2, rid, start) == f"notice2:{rid}:{int(start.timestamp())}"
    assert automation.notice_key(1, rid, start + timedelta(hours=1)) != automation.notice_key(
        1, rid, start
    )

"""Spec 087, requisito 7: el reloj de SLA con el horario que promete Auphere.

Lunes a viernes, de 9:00 a 18:00 hora de Madrid, sin festivos. Un fallo que bloquea:
4 horas laborables. Otro fallo o una pregunta: el final del siguiente día
laborable. Ideas y tareas: sin reloj.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from nexus_api.services.support_tickets.sla import (
    SLA_NONE,
    SLA_OVERDUE,
    SLA_PAUSED,
    SLA_RUNNING,
    add_business_hours,
    due_for,
    end_of_next_business_day,
    sla_state,
)

MADRID = ZoneInfo("Europe/Madrid")


def _m(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    """A Madrid wall-clock time, as the UTC instant the code receives."""
    return datetime(y, mo, d, h, mi, tzinfo=MADRID).astimezone(UTC)


def _local(dt: datetime) -> tuple[int, int, int, int, int]:
    loc = dt.astimezone(MADRID)
    return (loc.year, loc.month, loc.day, loc.hour, loc.minute)


# 2026-12-07 is a Monday.


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        (_m(2026, 12, 7, 10), (2026, 12, 7, 14, 0)),  # lunes en horario
        (_m(2026, 12, 11, 16), (2026, 12, 14, 11, 0)),  # viernes tarde → lunes
        (_m(2026, 12, 12, 11), (2026, 12, 14, 13, 0)),  # sábado → lunes 9 + 4
        (_m(2026, 12, 8, 7, 30), (2026, 12, 8, 13, 0)),  # antes de las 9 → desde las 9
        (_m(2026, 12, 8, 19), (2026, 12, 9, 13, 0)),  # después de las 18 → día siguiente
        (_m(2026, 12, 8, 17, 30), (2026, 12, 9, 12, 30)),  # media hora hoy, 3,5 mañana
    ],
)
def test_add_business_hours(start: datetime, expected: tuple[int, ...]) -> None:
    out = add_business_hours(start, 4)
    assert out.tzinfo is not None and out.utcoffset() == timedelta(0)
    assert _local(out) == expected


def test_add_business_hours_across_the_march_clock_change() -> None:
    # 2027-03-28 (domingo) cambia la hora. Viernes 26 a las 16 + 4 h laborables.
    assert _local(add_business_hours(_m(2027, 3, 26, 16), 4)) == (2027, 3, 29, 11, 0)


def test_add_business_hours_across_the_october_clock_change() -> None:
    # 2026-10-25 (domingo) cambia la hora. Viernes 23 a las 17 + 4 h laborables.
    assert _local(add_business_hours(_m(2026, 10, 23, 17), 4)) == (2026, 10, 26, 12, 0)


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        (_m(2026, 12, 8, 10), (2026, 12, 9, 18, 0)),  # martes → miércoles 18
        (_m(2026, 12, 11, 10), (2026, 12, 14, 18, 0)),  # viernes → lunes 18
        (_m(2026, 12, 12, 10), (2026, 12, 14, 18, 0)),  # sábado → lunes 18
        (_m(2026, 12, 13, 23), (2026, 12, 14, 18, 0)),  # domingo noche → lunes 18
        (_m(2026, 12, 8, 23, 30), (2026, 12, 9, 18, 0)),  # martes noche → miércoles 18
    ],
)
def test_end_of_next_business_day(start: datetime, expected: tuple[int, ...]) -> None:
    assert _local(end_of_next_business_day(start)) == expected


def test_due_for_maps_kind_and_impact() -> None:
    start = _m(2026, 12, 7, 10)
    four_hours = add_business_hours(start, 4)
    next_day = end_of_next_business_day(start)
    assert due_for("bug", "blocking", start) == four_hours
    assert due_for("bug", "not_blocking", start) == next_day
    assert due_for("bug", None, start) == next_day
    assert due_for("question", None, start) == next_day
    assert due_for("idea", None, start) is None
    assert due_for("task", None, start) is None


def test_due_for_respects_the_companion_engine() -> None:
    start = _m(2026, 12, 7, 10)
    assert due_for("question", None, start, legacy_sla="business_hours") == add_business_hours(
        start, 4
    )
    assert due_for(
        "question", None, start, legacy_sla="next_business_day"
    ) == end_of_next_business_day(start)
    assert due_for("idea", None, start, legacy_sla="best_effort") is None


def _ticket(**kw: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "status": "in_progress",
        "kind": "bug",
        "response_due_at": None,
        "partner_visible": True,
    }
    base.update(kw)
    return SimpleNamespace(**base)


def test_sla_state() -> None:
    now = _m(2026, 12, 7, 12)
    assert sla_state(_ticket(response_due_at=now + timedelta(hours=1)), now) == (
        SLA_RUNNING,
        now + timedelta(hours=1),
    )
    assert sla_state(_ticket(response_due_at=now - timedelta(minutes=5)), now)[0] == SLA_OVERDUE
    assert sla_state(_ticket(status="waiting_on_partner"), now) == (SLA_PAUSED, None)
    assert sla_state(_ticket(), now) == (SLA_NONE, None)
    assert sla_state(_ticket(kind="idea", status="planned"), now) == (SLA_NONE, None)
    assert sla_state(_ticket(status="closed", response_due_at=now), now) == (SLA_NONE, None)

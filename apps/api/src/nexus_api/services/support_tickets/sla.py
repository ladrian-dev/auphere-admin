"""The SLA clock of a support ticket (spec 087, requisito 7; research R6).

Auphere's hours are Monday to Friday, 9:00 to 18:00 in Madrid, with no public
holidays (Luis, 2026-12-01). A blocking bug gets a first answer within 4
business hours; any other bug or a question, before the end of the next
business day; ideas and tasks have no clock.

Pure functions, no database: the arithmetic happens in Madrid wall-clock time
(so clock changes take care of themselves, since 9-18 never falls in the
02:00-03:00 gap) and every result comes back as a UTC instant.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

MADRID: Final = ZoneInfo("Europe/Madrid")
OPENS: Final = time(9, 0)
CLOSES: Final = time(18, 0)
BLOCKING_HOURS: Final = 4

#: The three values of F4's ``sla`` column (``companion/tools/support.py``).
LEGACY_BUSINESS_HOURS: Final = "business_hours"
LEGACY_NEXT_BUSINESS_DAY: Final = "next_business_day"
LEGACY_BEST_EFFORT: Final = "best_effort"

SLA_RUNNING: Final = "running"
SLA_OVERDUE: Final = "overdue"
SLA_PAUSED: Final = "paused"
SLA_NONE: Final = "none"

_NO_CLOCK_STATUSES: Final = frozenset({"resolved", "closed", "shipped", "declined"})


def _is_business_day(day: date) -> bool:
    return day.weekday() < 5


def _next_business_day(day: date) -> date:
    nxt = day + timedelta(days=1)
    while not _is_business_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def _at(day: date, at: time) -> datetime:
    """A naive Madrid wall-clock datetime."""
    return datetime.combine(day, at)


def _to_utc(local: datetime) -> datetime:
    return local.replace(tzinfo=MADRID).astimezone(UTC)


def _local(instant: datetime) -> datetime:
    if instant.tzinfo is None:
        raise ValueError("expected an aware datetime")
    return instant.astimezone(MADRID).replace(tzinfo=None)


def add_business_hours(start: datetime, hours: int) -> datetime:
    """``start`` plus ``hours`` of Auphere's business hours, as UTC."""
    current = _local(start)
    remaining = timedelta(hours=hours)
    while True:
        day = current.date()
        if not _is_business_day(day) or current.time() >= CLOSES:
            current = _at(_next_business_day(day), OPENS)
            continue
        if current.time() < OPENS:
            current = _at(day, OPENS)
        available = _at(day, CLOSES) - current
        if remaining <= available:
            return _to_utc(current + remaining)
        remaining -= available
        current = _at(_next_business_day(day), OPENS)


def end_of_next_business_day(start: datetime) -> datetime:
    """18:00 of the first business day after the day of ``start``, as UTC."""
    return _to_utc(_at(_next_business_day(_local(start).date()), CLOSES))


def due_for(
    kind: str,
    impact: str | None,
    start: datetime,
    *,
    legacy_sla: str | None = None,
) -> datetime | None:
    """When the answer is due for a ticket opened (or answered) at ``start``.

    ``legacy_sla`` is the Companion's own engine (``sla_for``); when present it
    decides, mapped onto the same calendar.
    """
    if legacy_sla is not None:
        if legacy_sla == LEGACY_BUSINESS_HOURS:
            return add_business_hours(start, BLOCKING_HOURS)
        if legacy_sla == LEGACY_NEXT_BUSINESS_DAY:
            return end_of_next_business_day(start)
        return None
    if kind == "bug" and impact == "blocking":
        return add_business_hours(start, BLOCKING_HOURS)
    if kind in ("bug", "question"):
        return end_of_next_business_day(start)
    return None


def legacy_sla_for(kind: str, impact: str | None) -> str:
    """The F4 ``sla`` label of a console ticket, kept for aggregation."""
    if kind == "bug" and impact == "blocking":
        return LEGACY_BUSINESS_HOURS
    if kind in ("bug", "question"):
        return LEGACY_NEXT_BUSINESS_DAY
    return LEGACY_BEST_EFFORT


def sla_state(ticket: Any, now: datetime) -> tuple[str, datetime | None]:
    """``(state, due_at)`` for the inbox: running, overdue, paused or none."""
    status = str(ticket.status)
    if status in _NO_CLOCK_STATUSES or ticket.kind == "idea":
        return (SLA_NONE, None)
    if status == "waiting_on_partner":
        return (SLA_PAUSED, None)
    due: datetime | None = ticket.response_due_at
    if due is None:
        return (SLA_NONE, None)
    return (SLA_RUNNING if now < due else SLA_OVERDUE, due)


__all__ = [
    "BLOCKING_HOURS",
    "LEGACY_BEST_EFFORT",
    "LEGACY_BUSINESS_HOURS",
    "LEGACY_NEXT_BUSINESS_DAY",
    "MADRID",
    "SLA_NONE",
    "SLA_OVERDUE",
    "SLA_PAUSED",
    "SLA_RUNNING",
    "add_business_hours",
    "due_for",
    "end_of_next_business_day",
    "legacy_sla_for",
    "sla_state",
]

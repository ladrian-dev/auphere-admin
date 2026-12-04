"""Spec 091, T015 — las horas que las herramientas dan al modelo, en el negocio.

Requisitos 3.3, 3.4 y 3.5; contrato en ``contracts/tool-outputs.md``:

- ``reservas.*``: ``BookingBrief`` sin ``starts_at``, con ``start_said``/``end_said``
  en 12 h y sin ellos en 24 h; ``find_slots`` con ``said`` y ``first_fit_said``.
- ``client.get_history``: ``date``, ``start`` y ``start_said``, sin ``starts_at``.
- ``notification.schedule_reminder``: un ``run_at`` sin desfase es hora del negocio;
  la salida, local con desfase y ``run_at_said``.
- ``booking.*``: instantes locales con desfase y ``start_said``; los días, cortados
  en la zona. ``commission.*``: los días, cortados en la zona.
- Los argumentos de entrada no cambian.

Sin base, como ``test_escalate_marks_waiting.py``: la sesión es falsa y devuelve los
instantes en UTC, como la de verdad. El reloj del negocio sale de verdad de
``load_clock``, que lee el ``Tenant`` y la ficha de esa sesión. El formato va fijado
en la ficha (``time_format``) y no depende de la tabla de países.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from types import ModuleType, SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from nexus_api.core.tenant_context import customer_context, tenant_context
from nexus_api.db.models import (
    Appointment,
    AppointmentStatus,
    BusinessProfile,
    Conversation,
    Reservation,
    Tenant,
)

from nexus_mcp.base import ToolBase
from nexus_mcp.servers.booking import tools as booking_tools
from nexus_mcp.servers.booking.tools import BOOKING_TOOLS
from nexus_mcp.servers.client import tools as client_tools
from nexus_mcp.servers.client.tools import CLIENT_TOOLS
from nexus_mcp.servers.commission import tools as commission_tools
from nexus_mcp.servers.commission.tools import COMMISSION_TOOLS
from nexus_mcp.servers.notification import tools as notification_tools
from nexus_mcp.servers.notification.tools import NOTIFICATION_TOOLS, ReminderPolicy
from nexus_mcp.servers.reservas import tools as reservas_tools
from nexus_mcp.servers.reservas.tools import RESERVAS_TOOLS

pytestmark = [pytest.mark.unit]

CCS = ZoneInfo("America/Caracas")  # -04:00 todo el año
MAD = ZoneInfo("Europe/Madrid")  # +01:00 en diciembre
#: (zona, país, formato elegido en la ficha).
CARACAS_12H = ("America/Caracas", "VE", "12h")
MADRID_24H = ("Europe/Madrid", "ES", "24h")
SAID = ("start_said", "end_said", "said", "first_fit_said", "run_at_said")


# ── la sesión falsa ─────────────────────────────────────────────────────────


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> _Result:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def __iter__(self) -> Iterator[Any]:
        return iter(list(self._rows))

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class FakeSession:
    """``get`` por modelo; ``execute`` devuelve las filas de la entidad que consulta
    y apunta la consulta; ``refresh`` deja los instantes en UTC, como la base."""

    def __init__(
        self,
        clock: tuple[str, str, str],
        *,
        rows: dict[type, list[Any]] | None = None,
        objects: dict[type, Any] | None = None,
    ) -> None:
        zone, country, chosen = clock
        self.objects: dict[type, Any] = {
            Tenant: SimpleNamespace(timezone=zone),
            BusinessProfile: SimpleNamespace(timezone=zone, country=country, time_format=chosen),
            **(objects or {}),
        }
        self.rows = rows or {}
        self.statements: list[Any] = []
        self.added: list[Any] = []

    async def get(self, model: type, _key: Any) -> Any:
        return self.objects.get(model)

    async def execute(self, stmt: Any, *_a: Any, **_kw: Any) -> _Result:
        self.statements.append(stmt)
        descriptions = getattr(stmt, "column_descriptions", None) or [{}]
        return _Result(list(self.rows.get(descriptions[0].get("entity"), [])))

    async def scalar(self, stmt: Any) -> Any:
        return (await self.execute(stmt)).scalar_one_or_none()

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()

    async def refresh(self, obj: Any) -> None:
        for name in ("run_at", "starts_at", "ends_at"):
            value = getattr(obj, name, None)
            if isinstance(value, datetime):
                at = value.replace(tzinfo=UTC) if value.tzinfo is None else value
                setattr(obj, name, at.astimezone(UTC))

    async def rollback(self) -> None:
        return None

    def instants(self) -> list[datetime]:
        """Los instantes con los que se consultó, en orden."""
        found: list[datetime] = []
        for stmt in self.statements:
            for value in stmt.compile().params.values():
                if isinstance(value, datetime):
                    found.append(value)
        return sorted(found)


def _use(monkeypatch: pytest.MonkeyPatch, module: ModuleType, session: FakeSession) -> None:
    @asynccontextmanager
    async def fake_tool_session() -> AsyncIterator[FakeSession]:
        yield session

    monkeypatch.setattr(module, "tool_session", fake_tool_session)


@pytest.fixture
def turn() -> Iterator[uuid.UUID]:
    customer_id = uuid.uuid4()
    with tenant_context(uuid.uuid4()), customer_context(customer_id):
        yield customer_id


def _no_said_anywhere(data: Any) -> None:
    if isinstance(data, dict):
        assert not set(data) & set(SAID), data
        for value in data.values():
            _no_said_anywhere(value)
    elif isinstance(data, list):
        for value in data:
            _no_said_anywhere(value)


# ── reservas.* ──────────────────────────────────────────────────────────────


class FakeCtx:
    """Lo que las herramientas de Reservas leen de ``Ctx``: la zona, el modo y unos
    ajustes; abierto todos los días."""

    def __init__(self, zone: ZoneInfo, mode: str = "services") -> None:
        self.tz = zone
        self.mode = mode
        self.hours = object()
        self.settings = SimpleNamespace(
            mode=mode, max_party=None, agent_min_notice_minutes=0, agent_max_days_ahead=30
        )

    def day_ranges(self, _day: date) -> list[tuple[time, time]]:
        return [(time(9, 0), time(20, 0))]

    def local(self, at: datetime) -> datetime:
        return at.astimezone(self.tz)

    def at(self, day: date, t: time) -> datetime:
        return datetime.combine(day, t, tzinfo=self.tz)

    def today(self, now: datetime) -> date:
        return now.astimezone(self.tz).date()


def _reservas(
    monkeypatch: pytest.MonkeyPatch, session: FakeSession, zone: ZoneInfo, mode: str = "services"
) -> None:
    _use(monkeypatch, reservas_tools, session)

    async def fake_ctx(_session: Any) -> FakeCtx:
        return FakeCtx(zone, mode)

    monkeypatch.setattr(reservas_tools, "_ctx", fake_ctx)
    # Jueves 3 de diciembre de 2026, 08:00 en Caracas.
    monkeypatch.setattr(reservas_tools, "_now", lambda: datetime(2026, 12, 3, 12, 0, tzinfo=UTC))


def _reservation(customer_id: uuid.UUID, starts_at: datetime, minutes: int = 60) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        customer_id=customer_id,
        status="confirmed",
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=minutes),
        party_size=1,
        service_name="Corte",
        staff_id=None,
        note=None,
        price_minor=1500,
        currency="USD",
    )


async def test_a_booking_in_12h_says_its_hours_and_has_no_utc_instant(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    booking = _reservation(turn, datetime(2026, 12, 4, 19, 0, tzinfo=UTC))
    session = FakeSession(CARACAS_12H, rows={Reservation: [booking]})
    _reservas(monkeypatch, session, CCS)

    env = await reservas_tools.ListMine().invoke({"only_upcoming": False})

    assert env["result"]["bookings"] == [
        {
            "id": str(booking.id),
            "status": "confirmed",
            "date": "2026-12-04",
            "start": "15:00",
            "end": "16:00",
            "start_said": "3:00 p. m.",
            "end_said": "4:00 p. m.",
            "party_size": 1,
            "service_name": "Corte",
            "staff_name": None,
            "note": None,
        }
    ]


async def test_a_booking_in_24h_reads_as_today_without_the_utc_instant(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    booking = _reservation(turn, datetime(2026, 12, 4, 14, 0, tzinfo=UTC))
    session = FakeSession(MADRID_24H, rows={Reservation: [booking]})
    _reservas(monkeypatch, session, MAD)

    env = await reservas_tools.ListMine().invoke({"only_upcoming": False})

    assert env["result"]["bookings"] == [
        {
            "id": str(booking.id),
            "status": "confirmed",
            "date": "2026-12-04",
            "start": "15:00",
            "end": "16:00",
            "party_size": 1,
            "service_name": "Corte",
            "staff_name": None,
            "note": None,
        }
    ]


def _capacity(monkeypatch: pytest.MonkeyPatch, zone: ZoneInfo) -> None:
    day = date(2026, 12, 4)
    slots = [
        SimpleNamespace(at=datetime.combine(day, time(15, 0), tzinfo=zone)),
        SimpleNamespace(at=datetime.combine(day, time(16, 30), tzinfo=zone)),
    ]

    async def fake_capacity_day(_session: Any, _ctx: Any, _day: date) -> Any:
        return SimpleNamespace(slots=slots, blocked=[], people=[], rules=None)

    monkeypatch.setattr(reservas_tools, "capacity_day", fake_capacity_day)
    monkeypatch.setattr(
        reservas_tools, "capacity_fit", lambda *_a, **_kw: SimpleNamespace(fits=True, left=2)
    )
    monkeypatch.setattr(reservas_tools, "first_fit", lambda *_a, **_kw: slots[0].at)


async def test_find_slots_says_each_time_and_the_first_fit_in_12h(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    _reservas(monkeypatch, FakeSession(CARACAS_12H), CCS, mode="capacity")
    _capacity(monkeypatch, CCS)

    env = await reservas_tools.FindSlots().invoke({"date": "2026-12-04", "party_size": 2})

    result = env["result"]
    assert result["slots"] == [
        {"time": "15:00", "staff": [], "left": 2, "said": "3:00 p. m."},
        {"time": "16:30", "staff": [], "left": 2, "said": "4:30 p. m."},
    ]
    assert (result["first_fit"], result["first_fit_said"]) == ("15:00", "3:00 p. m.")


async def test_find_slots_in_24h_is_what_it_was(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    _reservas(monkeypatch, FakeSession(MADRID_24H), MAD, mode="capacity")
    _capacity(monkeypatch, MAD)

    env = await reservas_tools.FindSlots().invoke({"date": "2026-12-04", "party_size": 2})

    result = env["result"]
    assert result["slots"] == [
        {"time": "15:00", "staff": [], "left": 2},
        {"time": "16:30", "staff": [], "left": 2},
    ]
    assert result["first_fit"] == "15:00"
    _no_said_anywhere(result)


async def test_the_first_free_times_without_a_date_say_their_time_too(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    _reservas(monkeypatch, FakeSession(CARACAS_12H), CCS, mode="services")
    service = SimpleNamespace(id=uuid.uuid4(), name="Corte", bookable=True)
    lucia = SimpleNamespace(id=uuid.uuid4(), name="Lucía")

    async def fake_pick(*_a: Any, **_kw: Any) -> Any:
        return reservas_tools._Pick(service=service)

    async def fake_staff_for_service(*_a: Any) -> list[Any]:
        return [lucia]

    async def fake_services_free(*_a: Any, **_kw: Any) -> dict[str, list[uuid.UUID]]:
        return {"13:00": [lucia.id]}

    async def fake_turn_agent(_session: Any) -> None:
        return None

    monkeypatch.setattr(reservas_tools, "_pick", fake_pick)
    monkeypatch.setattr(reservas_tools, "staff_for_service", fake_staff_for_service)
    monkeypatch.setattr(reservas_tools, "services_free", fake_services_free)
    monkeypatch.setattr(reservas_tools, "_turn_agent", fake_turn_agent)

    env = await reservas_tools.FindSlots().invoke({"service_name": "corte"})

    slots = env["result"]["slots"]
    assert slots, env["result"]
    assert {(s["time"], s.get("said")) for s in slots} == {("13:00", "1:00 p. m.")}
    assert all("date" in s and "weekday" in s for s in slots)


# ── client.get_history ──────────────────────────────────────────────────────


def _appointment(starts_at: datetime) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=30),
        service_name="Barba",
        barber_id=None,
        status=SimpleNamespace(value="completed"),
        price_cents=800,
        currency="USD",
    )


async def test_the_history_gives_the_local_day_and_hour_without_starts_at(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    # 02:00 UTC del 21 son las 22:00 del 20 en Caracas: el día es el del negocio.
    late = _reservation(turn, datetime(2026, 11, 21, 2, 0, tzinfo=UTC))
    older = _appointment(datetime(2026, 11, 20, 19, 0, tzinfo=UTC))
    session = FakeSession(CARACAS_12H, rows={Reservation: [late], Appointment: [older]})
    _use(monkeypatch, client_tools, session)

    env = await client_tools.GetHistory().invoke({"limit": 10})

    rows = env["result"]["appointments"]
    assert [r["appointment_id"] for r in rows] == [str(late.id), str(older.id)]
    assert [(r.get("date"), r.get("start"), r.get("start_said")) for r in rows] == [
        ("2026-11-20", "22:00", "10:00 p. m."),
        ("2026-11-20", "15:00", "3:00 p. m."),
    ]
    assert not any("starts_at" in r for r in rows)


async def test_the_history_in_24h_has_no_said(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    older = _appointment(datetime(2026, 11, 20, 19, 0, tzinfo=UTC))
    session = FakeSession(MADRID_24H, rows={Appointment: [older]})
    _use(monkeypatch, client_tools, session)

    env = await client_tools.GetHistory().invoke({"limit": 10})

    [row] = env["result"]["appointments"]
    assert (row.get("date"), row.get("start")) == ("2026-11-20", "20:00")
    assert "starts_at" not in row
    _no_said_anywhere(row)


# ── notification.schedule_reminder ──────────────────────────────────────────


def _reminders(monkeypatch: pytest.MonkeyPatch, clock: tuple[str, str, str]) -> FakeSession:
    conv = SimpleNamespace(id=uuid.uuid4(), customer_id=uuid.uuid4())
    session = FakeSession(clock, objects={Conversation: conv})
    _use(monkeypatch, notification_tools, session)
    policy = ReminderPolicy(
        templates=frozenset({"recordatorio"}), per_customer_per_day=3, days_ahead=30
    )

    async def fake_policy(*_a: Any) -> ReminderPolicy:
        return policy

    async def no_quota(*_a: Any, **_kw: Any) -> None:
        return None

    monkeypatch.setattr(notification_tools, "_reminder_policy", fake_policy)
    monkeypatch.setattr(notification_tools, "_assert_reminder_quota", no_quota)
    session.conversation_id = conv.id  # type: ignore[attr-defined]
    return session


async def _schedule(session: FakeSession, run_at: str) -> dict[str, Any]:
    env = await notification_tools.ScheduleReminder().invoke(
        {
            "conversation_id": str(session.conversation_id),  # type: ignore[attr-defined]
            "run_at": run_at,
            "template_name": "recordatorio",
        }
    )
    return dict(env["result"])


async def test_a_run_at_without_offset_is_the_business_hour(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = _reminders(monkeypatch, CARACAS_12H)

    result = await _schedule(session, "2026-12-04T10:00")

    [job] = session.added
    assert job.run_at == datetime(2026, 12, 4, 14, 0, tzinfo=UTC)
    assert result["run_at"] == "2026-12-04T10:00:00-04:00"
    assert result["run_at_said"] == "10:00 a. m."


async def test_a_run_at_with_an_offset_is_kept(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = _reminders(monkeypatch, CARACAS_12H)

    result = await _schedule(session, "2026-12-04T10:00:00+00:00")

    [job] = session.added
    assert job.run_at == datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    assert result["run_at"] == "2026-12-04T06:00:00-04:00"
    assert result["run_at_said"] == "6:00 a. m."


async def test_a_reminder_in_24h_has_no_said(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = _reminders(monkeypatch, MADRID_24H)

    result = await _schedule(session, "2026-12-04T10:00")

    [job] = session.added
    assert job.run_at == datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    assert result["run_at"] == "2026-12-04T10:00:00+01:00"
    _no_said_anywhere(result)


def test_the_run_at_description_says_it_is_the_business_hour() -> None:
    schema = notification_tools.ScheduleReminder.input_model.model_json_schema()
    assert schema["properties"]["run_at"]["description"] == RUN_AT_NOW


# ── booking.* ───────────────────────────────────────────────────────────────


async def test_get_appointments_cuts_the_days_in_the_business_zone(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = FakeSession(CARACAS_12H, rows={Appointment: []})
    _use(monkeypatch, booking_tools, session)

    await booking_tools.GetAppointments().invoke(
        {"from_date": "2026-12-04", "to_date": "2026-12-05"}
    )

    lo, hi = session.instants()
    assert lo == datetime(2026, 12, 4, 0, 0, tzinfo=CCS)
    assert datetime(2026, 12, 5, 23, 59, tzinfo=CCS) < hi <= datetime(2026, 12, 6, tzinfo=CCS)


async def test_appointments_are_local_with_offset_and_said_in_12h(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    row = _appointment(datetime(2026, 12, 4, 19, 0, tzinfo=UTC))
    row.status = AppointmentStatus.BOOKED
    session = FakeSession(CARACAS_12H, rows={Appointment: [row]})
    _use(monkeypatch, booking_tools, session)

    env = await booking_tools.GetAppointments().invoke({})

    [appt] = env["result"]["appointments"]
    assert appt["starts_at"] == "2026-12-04T15:00:00-04:00"
    assert appt["ends_at"] == "2026-12-04T15:30:00-04:00"
    assert appt["start_said"] == "3:00 p. m."


async def test_appointments_in_24h_are_local_without_said(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    row = _appointment(datetime(2026, 12, 4, 14, 0, tzinfo=UTC))
    row.status = AppointmentStatus.BOOKED
    session = FakeSession(MADRID_24H, rows={Appointment: [row]})
    _use(monkeypatch, booking_tools, session)

    env = await booking_tools.GetAppointments().invoke({})

    [appt] = env["result"]["appointments"]
    assert appt["starts_at"] == "2026-12-04T15:00:00+01:00"
    _no_said_anywhere(appt)


async def test_check_availability_gives_local_slots_with_said(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = FakeSession(CARACAS_12H)
    _use(monkeypatch, booking_tools, session)
    start = datetime(2026, 12, 4, 13, 0, tzinfo=UTC)

    async def fake_free_slots(*_a: Any, **_kw: Any) -> list[Any]:
        return [(start, start + timedelta(minutes=30), None)]

    async def not_a_sibling(*_a: Any) -> bool:
        return False

    monkeypatch.setattr(booking_tools, "find_free_slots", fake_free_slots)
    monkeypatch.setattr(booking_tools, "_sibling_service", not_a_sibling)

    env = await booking_tools.CheckAvailability().invoke(
        {"on_date": "2026-12-04", "service_name": "corte"}
    )

    assert env["result"]["slots"] == [
        {
            "starts_at": "2026-12-04T09:00:00-04:00",
            "ends_at": "2026-12-04T09:30:00-04:00",
            "start_said": "9:00 a. m.",
            "barber_id": None,
        }
    ]


async def test_create_appointment_reads_a_starts_at_without_offset_in_the_zone(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = FakeSession(CARACAS_12H, rows={Appointment: []})
    _use(monkeypatch, booking_tools, session)

    async def not_a_sibling(*_a: Any) -> bool:
        return False

    monkeypatch.setattr(booking_tools, "_sibling_service", not_a_sibling)

    env = await booking_tools.CreateAppointment().invoke(
        {"service_name": "corte", "starts_at": "2026-12-04T15:00", "idempotency_key": "k1"}
    )

    [row] = session.added
    assert row.starts_at == datetime(2026, 12, 4, 19, 0, tzinfo=UTC)
    appt = env["result"]["appointment"]
    assert (appt["starts_at"], appt["start_said"]) == ("2026-12-04T15:00:00-04:00", "3:00 p. m.")


async def test_modify_appointment_reads_a_new_start_without_offset_in_the_zone(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    appt = _appointment(datetime(2026, 12, 4, 19, 0, tzinfo=UTC))
    appt.customer_id, appt.status, appt.service_duration_min = turn, AppointmentStatus.BOOKED, 30
    session = FakeSession(CARACAS_12H, objects={Appointment: appt})
    _use(monkeypatch, booking_tools, session)

    env = await booking_tools.ModifyAppointment().invoke(
        {"appointment_id": str(appt.id), "new_starts_at": "2026-12-04T16:00"}
    )

    assert appt.starts_at == datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
    out = env["result"]["appointment"]
    assert (out["starts_at"], out["start_said"]) == ("2026-12-04T16:00:00-04:00", "4:00 p. m.")


# ── commission.* ────────────────────────────────────────────────────────────


async def test_the_daily_report_cuts_the_day_in_the_business_zone(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = FakeSession(CARACAS_12H, rows={Appointment: [], Reservation: []})
    _use(monkeypatch, commission_tools, session)

    await commission_tools.GetDailyReport().invoke({"on_date": "2026-12-04"})

    instants = session.instants()
    assert instants, "the report reads the day"
    assert min(instants) == datetime(2026, 12, 4, 0, 0, tzinfo=CCS)
    hi = max(instants)
    assert datetime(2026, 12, 4, 23, 59, tzinfo=CCS) < hi <= datetime(2026, 12, 5, tzinfo=CCS)


async def test_the_earnings_cut_the_days_in_the_business_zone(
    monkeypatch: pytest.MonkeyPatch, turn: uuid.UUID
) -> None:
    session = FakeSession(CARACAS_12H, rows={Appointment: []})
    _use(monkeypatch, commission_tools, session)

    await commission_tools.GetBarberEarnings().invoke(
        {"barber_id": str(uuid.uuid4()), "from_date": "2026-12-04", "to_date": "2026-12-05"}
    )

    lo, hi = session.instants()
    assert lo == datetime(2026, 12, 4, 0, 0, tzinfo=CCS)
    assert datetime(2026, 12, 5, 23, 59, tzinfo=CCS) < hi <= datetime(2026, 12, 6, tzinfo=CCS)


# ── los argumentos de entrada no cambian ────────────────────────────────────

#: La descripción de ``run_at`` que pide el contrato (3.4) y la de antes: el único
#: cambio de los esquemas de entrada.
RUN_AT_NOW = "Local time of the business (its timezone) unless an offset is given"
RUN_AT_BEFORE = "When to fire the reminder. Tenant-TZ aware on the caller side; stored as UTC."

#: ``sha256`` del ``model_json_schema()`` de entrada de cada herramienta, tomado de
#: ``develop`` d947da25 antes de tocar nada (``json.dumps(sort_keys=True)``).
INPUT_SCHEMAS_BEFORE: dict[str, str] = {
    "booking.cancel_appointment": "58377425be20ee78dc2b7c1bbabe692aad97c3fb97f07d4043c99b705bcd30f8",
    "booking.check_availability": "178a4afd4720c2c66d75ee41eb3d681f55987a9447b4ae7ba97eecb92a0e5a0c",
    "booking.create_appointment": "4626ff1c501333a511930a6c0f42958616a10cc8fcee50bbf803e2bc292f2a5e",
    "booking.get_appointments": "73d6a055b87141194852ae424267e57d103f554ef4d72a90e016d8ec1446758d",
    "booking.modify_appointment": "afe492b34332a99fb2b1d7181effb599b83c20a5d68eb237d3b9dc534fb30754",
    "client.get_history": "db789360c1069d23c0f93f26783498f138cfa5b4b8bd4c30ba6c0e13636917ba",
    "client.get_preferences": "7021b7995ccfce3a07c16d1ce11ea2d3a11e24ecfb97f29b788f57f1d319cac0",
    "client.update_preferences": "51f33e4172ef3518e677936c98d0fdd8910b93ec182a891ce7aae91d48b08294",
    "commission.calculate_commission": "84d1ae0874738a2eb19ee8c75493b9b7ad37e74483b2824aa65cc4f5dc894930",
    "commission.get_barber_earnings": "f40234229db9a6b748984f44235b6ad318e66eb3e46fe60b203643d4a4e14727",
    "commission.get_daily_report": "aebaaf31e63ce4234ef9fbaae1a1953781799bc7fa018e66a2a2638a7541cab4",
    "notification.cancel_scheduled": "b4dd25f4d106079b63186060ec0e1b7f319405c919fc6aa9eb0ac1a539cc302d",
    "notification.schedule_reminder": "d3420824dd219edf6d43843070ec37e35847861bfefc06d032e0afada21124b0",
    "notification.send_audio": "026c19e33385d0618ea71cddbc926a9ecff71c2e6f75d76d2b63b7731ef074ee",
    "notification.send_document": "92e9e94ce16fbfd5e1d262d8cecd7a5e7ad1bb7142d8ea23e656be222c7da8e4",
    "notification.send_image": "b45f301b3184f623484616c5896076ee9173bcaa0786b2922438d0040d1a4520",
    "notification.send_location": "b32d4586b0410650e9299ed11d74f4855a5af99277bd053ab698fcfcaf8e2318",
    "notification.send_reaction": "d644e13174b29b492a5c3bfc14bd9b67cb57abb84172b212e73400e646d718b3",
    "notification.send_template": "7cf6b3e3a76df9276d6f9986492a21785777bb216ba0f6288b88d57b9eb95eef",
    "notification.send_text": "737ecaa7bfc5cff46bb3d1d28cd69cd331111ac02621540054aa84c9b79718d8",
    "notification.send_video": "1145b67286eac58fca0a2a9ad68131b6c1d474082b21a01ca43c88d848ed77b3",
    "reservas.answer_offer": "e26a278f4abbbfa9f6cd580c2ad86e6005c41ba59d4decaf797be7fcb9b69c8a",
    "reservas.cancel": "607a51a75254575bac80d613a4ddd855ba0cc4925c5d71339d881864e00fe1ab",
    "reservas.confirm_attendance": "256217bf3de4eb7807693b28d8e4abc83beb5185b7c91426309b774e09b6ec3a",
    "reservas.create": "9a2d9823808afdf9207dd0d054b0a9fd45d065113a1a2922e06590b7f446348b",
    "reservas.find_slots": "82f1123ce710303b236091096fc024e84eeaeac76953a8678bfc8a4585ce1483",
    "reservas.join_waitlist": "344417e9e155b951f7c3dc2ac83ba61b4caa530e79332ad02257ad9e3495b1b3",
    "reservas.list_mine": "f17e308d107eb54c5add782c08e630c0a6570f06a2e2c70ce73da747ed0f03f1",
    "reservas.reschedule": "3308e966e5d3864b415b4db688d6f2352cb4ee982241f20d163adaf48fba0f8f",
    "reservas.services": "fa99ff868d49380dce99873e5cb06afd65b48a5ea9e193f38394229bd0654b5d",
    "response.send_interactive": "e949c40f9a91a06bad2c9ce449713a8237ef1579c8159443b4ef38c70418455c",
}

TOUCHED: tuple[type[ToolBase], ...] = (
    *BOOKING_TOOLS,
    *CLIENT_TOOLS,
    *COMMISSION_TOOLS,
    *NOTIFICATION_TOOLS,
    *RESERVAS_TOOLS,
)


def _digest(schema: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(schema, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def test_the_input_schemas_are_those_of_today() -> None:
    now: dict[str, str] = {}
    for tool in TOUCHED:
        schema = copy.deepcopy(tool.input_model.model_json_schema())
        if tool.name == "notification.schedule_reminder":
            assert schema["properties"]["run_at"]["description"] == RUN_AT_NOW
            schema["properties"]["run_at"]["description"] = RUN_AT_BEFORE
        now[tool.name] = _digest(schema)
    assert now == INPUT_SCHEMAS_BEFORE

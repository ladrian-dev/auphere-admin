"""Spec 100, requisitos 2, 3, 7 y 8 — el calendario del centro en la pasada.

Con el doble de Google de ``_center.py``: nunca la red. **Lo que aquí se prueba es nuestro
lado; contra Google real no se ha probado nada.**
"""

from __future__ import annotations

import time as clock
import uuid
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services.reservations import calendar_sync, center_calendar
from nexus_api.services.reservations.calendar_sync import (
    CENTER_MARK,
    MARK,
    Busy,
    ComposioGoogleCalendar,
    Connection,
    GoogleCalendarError,
)
from nexus_api.services.reservations.core import load_ctx
from tests.conftest import future_day, make_reservas
from tests.integration.reservas._calendars import center_connected, connected
from tests.integration.reservas._center import CenterAccounts, Written
from tests.integration.reservas._worker import book
from tests.integration.reservas.test_calendario_por_profesional import (
    TZ,
    _business_google,
    _operator,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BASE = "/console/lite/reservas"
CENTRO = "centro@group.calendar.google.com"


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> CenterAccounts:
    fake = CenterAccounts()
    monkeypatch.setattr(calendar_sync, "default_gateway", lambda: fake)
    return fake


async def _shop(db_session: Any, w: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], **kw
    )


async def _pass(tenant_id: uuid.UUID, fake: Any, *, now: datetime | None = None) -> dict[str, int]:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        ctx = await load_ctx(session, tenant_id)
        assert ctx is not None
        return await calendar_sync.sync_tenant(session, ctx, fake, now=now or datetime.now(UTC))


async def _book(
    client: Any, shop: dict[str, Any], who: str = "lucia", at: str = "10:00", name: str = "Ana"
) -> str:
    made = await client.post(
        f"{BASE}/bookings",
        headers=shop["headers"](),
        json={
            "date": future_day().isoformat(),
            "time": at,
            "staff_id": str(shop[who]),
            "service_id": str(shop["corte"]),
            "contact": {"name": name, "phone": "+34600000000"},
        },
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _sql(tenant_id: uuid.UUID, sql: str, **params: Any) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        result = await session.execute(sa.text(sql), params)
        return result.all() if result.returns_rows else None


async def _row(tenant_id: uuid.UUID) -> Any:
    rows = await _sql(
        tenant_id,
        "SELECT connection_status, last_error, calendar_id, last_sync_at "
        "FROM reservation_center_calendar",
    )
    return rows[0] if rows else None


def _events(google: CenterAccounts, calendar_id: str = CENTRO) -> list[Written]:
    return sorted(
        (ev for (cal, _), ev in google.center.items() if cal == calendar_id),
        key=lambda e: e.start,
    )


# ── 2. Qué lleva ────────────────────────────────────────────────────────────


async def test_every_live_booking_of_any_professional_shows_in_the_center(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    await connected(w["tenant_id"], shop["marcos"], calendar_id="marcos@gmail.com")
    await center_connected(w["tenant_id"])
    ids = [
        await _book(client, shop, "lucia", "10:00", "Ana"),
        await _book(client, shop, "lucia", "11:00", "Bea"),
        await _book(client, shop, "marcos", "12:00", "Carla"),
    ]

    await _pass(w["tenant_id"], google)

    events = _events(google)
    assert [e.title for e in events] == [
        "Corte · Ana (con Lucía)",
        "Corte · Bea (con Lucía)",
        "Corte · Carla (con Marcos)",
    ]
    assert [e.description for e in events] == [f"{CENTER_MARK}{i}" for i in ids]
    assert {e.timezone for e in events} == {str(TZ)}
    assert {e.connection_id for e in events} == {"ca_centro"}
    assert all("600000000" not in e.title + e.description for e in events), "never the phone"
    assert events[0].start == datetime.combine(future_day(), time(10), tzinfo=TZ)
    # Each professional still gets only their own «Ocupado», with their mark.
    staff = [b for (cal, _), b in google.events.items() if cal != CENTRO]
    assert len(staff) == 3
    assert {b.marker for b in staff} == set(ids)
    row = await _row(w["tenant_id"])
    assert row.last_error is None and row.last_sync_at is not None


async def test_the_real_gateway_writes_the_title_in_the_business_zone_and_tells_nobody() -> None:
    sent: list[dict[str, Any]] = []

    class Provider:
        async def execute_tool(self, **kw: Any) -> Any:
            sent.append(kw)
            return SimpleNamespace(data={"id": "ev1"}, error=None)

    start = datetime(2026, 12, 20, 13, 0, tzinfo=UTC)
    event_id = await ComposioGoogleCalendar(Provider()).create_event(
        Connection("tenant_x_center", "ca"),
        CENTRO,
        start,
        start + timedelta(minutes=90),
        title="Corte · Ana (con Marta)",
        description=f"{CENTER_MARK}{uuid.uuid4()}",
        timezone="America/Santiago",
    )

    assert event_id == "ev1"
    args = sent[0]["arguments"]
    assert sent[0]["tool_slug"] == "GOOGLECALENDAR_CREATE_EVENT"
    assert args["summary"] == "Corte · Ana (con Marta)"
    assert args["timezone"] == "America/Santiago"
    assert args["start_datetime"] == "2026-12-20T10:00:00"  # 13:00 UTC in Santiago
    assert (args["event_duration_hour"], args["event_duration_minutes"]) == (1, 30)
    assert args["send_updates"] == "none"
    assert "attendees" not in args
    assert set(args) <= {
        "calendar_id",
        "summary",
        "description",
        "start_datetime",
        "timezone",
        "event_duration_hour",
        "event_duration_minutes",
        "transparency",
        "send_updates",
    }


# ── 3. Al día ───────────────────────────────────────────────────────────────


async def test_a_change_that_keeps_the_time_rewrites_the_title_once(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    rid = await _book(client, shop, "lucia", "10:00", "Ana")
    await _pass(w["tenant_id"], google)

    await _sql(
        w["tenant_id"],
        "UPDATE reservations SET staff_id = :s, contact_name = 'Ana María' WHERE id = :r",
        s=shop["marcos"],
        r=rid,
    )
    await _pass(w["tenant_id"], google)
    assert [e.title for e in _events(google)] == ["Corte · Ana María (con Marcos)"]

    await _sql(w["tenant_id"], "UPDATE reservations SET status = 'pending' WHERE id = :r", r=rid)
    await _pass(w["tenant_id"], google)
    assert [e.title for e in _events(google)] == ["Por confirmar · Corte · Ana María (con Marcos)"]

    calls = len(google.calls)
    await _pass(w["tenant_id"], google)
    assert not [c for c in google.calls[calls:] if c[0] == "create_event"], "nothing changed"


async def test_moving_the_booking_leaves_one_event_at_the_new_time(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    rid = await _book(client, shop, "lucia", "10:00")
    await _pass(w["tenant_id"], google)

    await _sql(
        w["tenant_id"],
        "UPDATE reservations SET starts_at = starts_at + interval '2 hours', "
        "ends_at = ends_at + interval '2 hours' WHERE id = :r",
        r=rid,
    )
    await _pass(w["tenant_id"], google)

    events = _events(google)
    assert len(events) == 1
    assert events[0].start == datetime.combine(future_day(), time(12), tzinfo=TZ)


@pytest.mark.parametrize("status", ["cancelled", "noshow"])
async def test_a_booking_that_is_no_longer_live_leaves_the_center(
    client, db_session, console_world, google: CenterAccounts, status: str
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    rid = await _book(client, shop)
    await _pass(w["tenant_id"], google)
    assert len(_events(google)) == 1

    await _sql(
        w["tenant_id"], "UPDATE reservations SET status = :st WHERE id = :r", st=status, r=rid
    )
    await _pass(w["tenant_id"], google)

    assert _events(google) == []
    left = await _sql(w["tenant_id"], "SELECT 1 FROM reservation_center_events")
    assert left == []


async def test_an_event_deleted_or_moved_by_hand_comes_back_in_the_next_pass(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop, "lucia", "10:00", "Ana")
    await _book(client, shop, "lucia", "11:00", "Bea")
    await _pass(w["tenant_id"], google)
    first, second = sorted(google.center, key=lambda k: google.center[k].start)

    google.center.pop(first)  # deleted by hand
    moved = google.center[second]
    moved.start += timedelta(days=1)  # moved by hand
    moved.end += timedelta(days=1)
    await _pass(w["tenant_id"], google)

    events = _events(google)
    assert [e.title for e in events] == ["Corte · Ana (con Lucía)", "Corte · Bea (con Lucía)"]
    assert events[1].start == datetime.combine(future_day(), time(11), tzinfo=TZ)
    booked = await _sql(w["tenant_id"], "SELECT starts_at FROM reservations ORDER BY starts_at")
    assert booked[1].starts_at == datetime.combine(future_day(), time(11), tzinfo=TZ)


async def test_a_title_changed_by_hand_is_left_alone(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    await _pass(w["tenant_id"], google)
    _events(google)[0].title = "Ana, la de siempre"

    await _pass(w["tenant_id"], google)

    assert [e.title for e in _events(google)] == ["Ana, la de siempre"]


# ── 3.5, 3.6 y 8. Lo ajeno ──────────────────────────────────────────────────


async def test_what_someone_writes_in_the_center_blocks_nothing(
    db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    start = datetime.combine(future_day(), time(16), tzinfo=TZ)
    google.by_calendar[CENTRO] = [Busy(start, start + timedelta(hours=1), "ajeno", None)]
    google.center[(CENTRO, "ajeno")] = Written(
        CENTRO, start, start + timedelta(hours=1), "Dentista", "", str(TZ), "ca_centro"
    )

    await _pass(w["tenant_id"], google)

    assert ("read", "ca_centro") not in google.calls, "its busy time is never read"
    busy = await _sql(w["tenant_id"], "SELECT 1 FROM reservation_busy")
    assert busy == []
    assert (CENTRO, "ajeno") in google.center, "and never removed"


async def test_a_lost_center_event_is_adopted_and_a_stray_one_removed(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    live = await _book(client, shop, "lucia", "10:00", "Ana")
    gone = await _book(client, shop, "lucia", "11:00", "Bea")
    await _sql(w["tenant_id"], "UPDATE reservations SET status = 'cancelled' WHERE id = :r", r=gone)
    at = datetime.combine(future_day(), time(10), tzinfo=TZ)
    for event_id, marker in (("lost", live), ("stray", gone), ("nobody", str(uuid.uuid4()))):
        google.center[(CENTRO, event_id)] = Written(
            CENTRO, at, at + timedelta(minutes=30), "x", f"{CENTER_MARK}{marker}", "", "ca_centro"
        )

    await _pass(w["tenant_id"], google)

    assert set(google.center) == {(CENTRO, "lost")}
    assert not [c for c in google.calls if c[0] == "create_event"]
    refs = await _sql(
        w["tenant_id"], "SELECT reservation_id, event_id FROM reservation_center_events"
    )
    assert [(str(r.reservation_id), r.event_id) for r in refs] == [(live, "lost")]


async def test_a_professionals_calendar_never_counts_a_center_event_as_busy() -> None:
    """3.5 and 8.2: in a professional's calendar or in the old business Google."""

    class Provider:
        async def execute_tool(self, **_: Any) -> Any:
            return SimpleNamespace(
                data={
                    "items": [
                        {
                            "id": "c",
                            "start": {"dateTime": "2026-11-05T10:00:00Z"},
                            "end": {"dateTime": "2026-11-05T11:00:00Z"},
                            "description": f"{CENTER_MARK}{uuid.uuid4()}",
                        },
                        {
                            "id": "r",
                            "start": {"dateTime": "2026-11-05T12:00:00Z"},
                            "end": {"dateTime": "2026-11-05T13:00:00Z"},
                            "description": f"{MARK}{uuid.uuid4()}",
                        },
                    ]
                },
                error=None,
            )

    window = (datetime(2026, 11, 5, tzinfo=UTC), datetime(2026, 11, 6, tzinfo=UTC))
    gateway = ComposioGoogleCalendar(Provider())
    busy = await gateway.busy(Connection("u", "ca"), "cal", *window, tz=TZ)
    assert [b.event_id for b in busy] == ["r"]
    marked = await gateway.marked_events(Connection("u", "ca"), "cal", *window, tz=TZ)
    assert [b.event_id for b in marked] == ["c"]


async def test_the_old_business_google_is_never_written_to(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await _business_google(db_session, w["tenant_id"])
    await _book(client, shop)

    await _pass(w["tenant_id"], google)
    assert not [c for c in google.calls if c[0] in ("create_event", "create")]

    await center_connected(w["tenant_id"])
    await _pass(w["tenant_id"], google)
    writes = {c[1] for c in google.calls if c[0] == "create_event"}
    assert writes == {"ca_centro"}


# ── 3.8. La pasada ──────────────────────────────────────────────────────────


async def test_a_center_failure_stays_in_its_row_and_the_professionals_go_on(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    google.refused.add("ca_centro")

    await _pass(w["tenant_id"], google)

    assert [b for (cal, _), b in google.events.items() if cal == "lucia@gmail.com"]
    row = await _row(w["tenant_id"])
    assert (row.connection_status, row.last_error) == ("needs_reauth", "auth")
    # 7.6: no more writing until someone connects again.
    calls = len(google.calls)
    await _book(client, shop, at="12:00")
    await _pass(w["tenant_id"], google)
    assert not [c for c in google.calls[calls:] if c[1] == "ca_centro"]


async def test_a_slow_center_stops_at_its_budget_and_the_pass_ends(
    client, db_session, console_world, google: CenterAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    await center_connected(w["tenant_id"])
    for at in ("10:00", "11:00", "12:00", "13:00"):
        await _book(client, shop, at=at)
    slow = CenterAccounts.create_event

    async def slower(self: CenterAccounts, *a: Any, **kw: Any) -> str:
        clock.sleep(0.15)
        return await slow(self, *a, **kw)

    monkeypatch.setattr(CenterAccounts, "create_event", slower)
    monkeypatch.setattr(center_calendar, "CENTER_BUDGET", 0.2)

    started = clock.monotonic()
    await _pass(w["tenant_id"], google)

    assert clock.monotonic() - started < 5
    assert 1 <= len(_events(google)) < 4
    assert len([b for (cal, _), b in google.events.items() if cal == "lucia@gmail.com"]) == 4
    row = await _row(w["tenant_id"])
    assert row.last_error is None and row.last_sync_at is None, "not done yet, not failed"

    monkeypatch.setattr(center_calendar, "CENTER_BUDGET", 0.0)
    await _sql(w["tenant_id"], "DELETE FROM reservation_center_events")
    google.center.clear()
    await _pass(w["tenant_id"], google)
    assert (await _row(w["tenant_id"])).last_error == center_calendar.ERROR_SLOW


async def test_at_most_so_many_writes_in_one_pass(
    client, db_session, console_world, google: CenterAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert center_calendar.CENTER_WRITES_PER_PASS == 100
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    for at in ("10:00", "11:00", "12:00"):
        await _book(client, shop, at=at)
    monkeypatch.setattr(center_calendar, "CENTER_WRITES_PER_PASS", 2)

    await _pass(w["tenant_id"], google)
    assert len(_events(google)) == 2
    await _pass(w["tenant_id"], google)
    assert len(_events(google)) == 3


async def test_the_pass_holds_no_lock_on_the_bookings(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    """043, 12.18: someone changing a booking never waits for the pass."""
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    rid = await _book(client, shop)
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        ctx = await load_ctx(session, w["tenant_id"])
        assert ctx is not None
        await calendar_sync.sync_tenant(session, ctx, google, now=datetime.now(UTC))
        # The pass's transaction is still open: another one changes the booking at once.
        async with sm() as other, tenant_scoped_session(other, w["tenant_id"]):
            await other.execute(sa.text("SET LOCAL lock_timeout = '1s'"))
            await other.execute(
                sa.text("UPDATE reservations SET note = 'x' WHERE id = :r"), {"r": rid}
            )
    assert len(_events(google)) == 1


# ── 7. Desconectar y ciclo de vida ──────────────────────────────────────────


async def _disconnect(tenant_id: uuid.UUID) -> None:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        await center_calendar.disconnect_center(session)


async def test_disconnecting_stops_at_once_and_removes_only_what_is_to_come(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop, at="10:00", name="Ana")
    await _book(client, shop, at="12:00", name="Bea")
    await _pass(w["tenant_id"], google)
    assert len(_events(google)) == 2

    await _disconnect(w["tenant_id"])
    await _book(client, shop, at="16:00", name="Carla")
    # Between the first booking's end and the second's start.
    later = datetime.combine(future_day(), time(11), tzinfo=TZ)
    await _pass(w["tenant_id"], google, now=later)

    assert [e.title for e in _events(google)] == ["Corte · Ana (con Lucía)"]
    assert "ca_centro" in google.revoked
    assert await _row(w["tenant_id"]) is None
    assert await _sql(w["tenant_id"], "SELECT 1 FROM reservation_center_events") == []


async def test_without_permission_it_lets_go_all_the_same_and_does_not_retry(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    await _pass(w["tenant_id"], google)
    google.refused.add("ca_centro")

    await _disconnect(w["tenant_id"])
    await _pass(w["tenant_id"], google)

    assert google.revoked == ["ca_centro"]
    assert await _row(w["tenant_id"]) is None
    calls = len(google.calls)
    await _pass(w["tenant_id"], google)
    assert len(google.calls) == calls


async def test_connecting_again_after_a_lost_permission_keeps_the_calendar(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    google.refused.add("ca_centro")
    await _pass(w["tenant_id"], google)
    assert (await _row(w["tenant_id"])).connection_status == "needs_reauth"

    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        ctx = await load_ctx(session, w["tenant_id"])
        assert ctx is not None
        await center_calendar.start_center(
            session,
            ctx,
            google,
            callback_url="https://back",
            now=datetime.now(UTC),
            started_by=None,
        )
    new = google.links[-1]["connection"]
    google.account(new, "negocio@gmail.com", CENTRO, primary="negocio@gmail.com")
    google.state[new] = "ACTIVE"
    await _pass(w["tenant_id"], google)

    row = await _row(w["tenant_id"])
    assert (row.connection_status, row.calendar_id, row.last_error) == ("connected", CENTRO, None)
    assert "ca_centro" in google.revoked
    assert {e.connection_id for e in _events(google)} == {new}


async def test_a_new_authorization_never_picks_the_primary_by_itself(
    db_session, console_world, google: CenterAccounts
) -> None:
    """5.3: the one who connects chooses; one only for bookings is recommended."""
    w = console_world["a"]
    await _shop(db_session, w)
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        ctx = await load_ctx(session, w["tenant_id"])
        assert ctx is not None
        await center_calendar.start_center(
            session,
            ctx,
            google,
            callback_url="https://back",
            now=datetime.now(UTC),
            started_by=None,
        )
    google.account("ca_1", "negocio@gmail.com", CENTRO, primary="negocio@gmail.com")
    google.state["ca_1"] = "ACTIVE"
    await _pass(w["tenant_id"], google)

    row = await _row(w["tenant_id"])
    assert (row.connection_status, row.calendar_id) == ("connected", None)
    tenant_slug = (
        await _sql(w["tenant_id"], "SELECT slug FROM tenants WHERE id = :t", t=w["tenant_id"])
    )[0].slug
    assert google.links[0]["user_id"] == f"tenant_{tenant_slug}_center"


async def test_a_calendar_that_no_longer_exists_says_so(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    google.gone.add(CENTRO)

    await _pass(w["tenant_id"], google)

    row = await _row(w["tenant_id"])
    assert row.last_error == "calendar_gone"
    assert _events(google) == []


async def test_the_pass_has_work_with_only_a_center(
    db_session, console_world, google: CenterAccounts
) -> None:
    """7.4: the cron visits every client with Reservas settings, on or off; with a centre
    row, there is work."""
    w = console_world["a"]
    await _shop(db_session, w, mode="capacity")
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        assert not await calendar_sync.has_work(session, now=datetime.now(UTC))
    await center_connected(w["tenant_id"])
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        assert await calendar_sync.has_work(session, now=datetime.now(UTC))


async def test_deleting_the_client_lets_go_of_the_center_connections(
    db_session, console_world, google: CenterAccounts
) -> None:
    """7.5: the row that knows which connection to revoke goes with the client."""
    from nexus_api.db.models import Tenant, TenantStatus
    from nexus_api.services.business.writes import drain_after_commit
    from nexus_api.services.tenant_lifecycle import hard_delete_tenant

    w = console_world["a"]
    await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _sql(
        w["tenant_id"],
        "UPDATE reservation_center_calendar SET previous_connection_id = 'ca_antes', "
        "previous_user_id = 'tenant_x_center'",
    )
    tenant = await db_session.get(Tenant, w["tenant_id"])
    assert tenant is not None
    tenant.status = TenantStatus.ARCHIVED
    await db_session.commit()

    await hard_delete_tenant(db_session, tenant, actor="test")
    await db_session.commit()
    await drain_after_commit()

    assert sorted(google.revoked) == ["ca_antes", "ca_centro"]


# ── Lo que falla a medias ───────────────────────────────────────────────────


async def test_one_delete_that_fails_blocks_nothing_else(
    client, db_session, console_world, google: CenterAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    first = await _book(client, shop, at="10:00", name="Ana")
    second = await _book(client, shop, at="11:00", name="Bea")
    await _pass(w["tenant_id"], google)
    stuck = next(k for k, e in google.center.items() if e.description.endswith(first))
    real = CenterAccounts.delete_busy

    async def picky(self: CenterAccounts, conn: Any, calendar_id: str, event_id: str) -> None:
        if (calendar_id, event_id) == stuck:
            raise RuntimeError("503")
        await real(self, conn, calendar_id, event_id)

    monkeypatch.setattr(CenterAccounts, "delete_busy", picky)
    for rid in (first, second):
        await _sql(
            w["tenant_id"], "UPDATE reservations SET status = 'cancelled' WHERE id = :r", r=rid
        )
    await _book(client, shop, at="12:00", name="Carla")

    await _pass(w["tenant_id"], google)

    assert [e.title for e in _events(google)] == [
        "Corte · Ana (con Lucía)",  # the one that failed: tried again next pass
        "Corte · Carla (con Lucía)",
    ]
    refs = await _sql(w["tenant_id"], "SELECT reservation_id FROM reservation_center_events")
    assert {str(r.reservation_id) for r in refs} >= {first}
    monkeypatch.setattr(CenterAccounts, "delete_busy", real)
    await _pass(w["tenant_id"], google)
    assert [e.title for e in _events(google)] == ["Corte · Carla (con Lucía)"]


async def test_an_old_calendar_that_refuses_does_not_take_the_new_one_down(
    client, db_session, console_world, google: CenterAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    await _pass(w["tenant_id"], google)
    await _sql(w["tenant_id"], "UPDATE reservation_center_calendar SET calendar_id = 'nuevo@group'")
    real = CenterAccounts.delete_busy

    async def refused(self: CenterAccounts, conn: Any, calendar_id: str, event_id: str) -> None:
        if calendar_id == CENTRO:
            raise GoogleCalendarError("403", kind="auth")
        await real(self, conn, calendar_id, event_id)

    monkeypatch.setattr(CenterAccounts, "delete_busy", refused)
    await _pass(w["tenant_id"], google)

    row = await _row(w["tenant_id"])
    assert (row.connection_status, row.last_error) == ("connected", None)
    assert [e.title for e in _events(google, "nuevo@group")] == ["Corte · Ana (con Lucía)"]


@pytest.mark.parametrize("status", ["arrived", "done"])
async def test_a_booking_under_way_keeps_its_event(
    client, db_session, console_world, google: CenterAccounts, status: str
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    rid = await _book(client, shop)
    await _pass(w["tenant_id"], google)

    await _sql(
        w["tenant_id"], "UPDATE reservations SET status = :st WHERE id = :r", st=status, r=rid
    )
    await _pass(w["tenant_id"], google)
    await _sql(w["tenant_id"], "DELETE FROM reservation_center_events")
    await _pass(w["tenant_id"], google)  # without its reference, not a stray either

    assert [e.title for e in _events(google)] == ["Corte · Ana (con Lucía)"]


async def test_a_hung_center_call_ends_at_the_budget_and_the_professionals_stay(
    client, db_session, console_world, google: CenterAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    await center_connected(w["tenant_id"])
    await _book(client, shop)

    async def hang(self: CenterAccounts, *a: Any, **kw: Any) -> list[Busy]:
        await asyncio.sleep(3600)
        return []

    monkeypatch.setattr(CenterAccounts, "marked_events", hang)
    monkeypatch.setattr(center_calendar, "CENTER_BUDGET", 0.3)

    started = clock.monotonic()
    await _pass(w["tenant_id"], google)

    assert clock.monotonic() - started < 5
    assert [b for (cal, _), b in google.events.items() if cal == "lucia@gmail.com"]
    row = await _row(w["tenant_id"])
    assert row.last_error == center_calendar.ERROR_SLOW


async def test_disconnecting_gives_up_after_an_hour_of_failures(
    client, db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop)
    await _pass(w["tenant_id"], google)
    google.delete_error["ca_centro"] = RuntimeError("503")
    await _disconnect(w["tenant_id"])

    await _pass(w["tenant_id"], google)
    assert await _row(w["tenant_id"]) is not None, "tries again next pass"
    assert google.revoked == []

    await _pass(w["tenant_id"], google, now=datetime.now(UTC) + timedelta(hours=1, minutes=1))
    assert await _row(w["tenant_id"]) is None
    assert google.revoked == ["ca_centro"]


# ── H3. En aforo y al cambiar de modo (2.1, 2.3, 7.3, 7.4) ──────────────────


async def _client_access(client: Any, w: dict[str, Any], h: dict[str, str], body: Any) -> None:
    r = await client.put(f"/admin/tenants/{w['tenant_id']}/client-access", headers=h, json=body)
    assert r.status_code == 200, r.text


async def test_in_capacity_every_booking_goes_to_the_center_without_a_professional(
    db_session, console_world, google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w, mode="capacity")
    await center_connected(w["tenant_id"])
    await book(w["tenant_id"], day=future_day(), at="12:00", name="Ana", party=4)
    await book(w["tenant_id"], day=future_day(), at="13:00", name="Bea", party=1)

    await _pass(w["tenant_id"], google)

    assert [e.title for e in _events(google)] == ["4 personas · Ana", "1 persona · Bea"]
    assert google.events == {}, "no professional's calendar in capacity"
    row = await _row(w["tenant_id"])
    assert (row.connection_status, row.last_error) == ("connected", None)


async def test_from_services_to_capacity_the_center_stays_and_rewrites_in_the_new_mode(
    client, db_session, console_world, google: CenterAccounts, admin_headers: dict[str, str]
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    await center_connected(w["tenant_id"])
    await _book(client, shop, at="10:00", name="Ana")
    await _book(client, shop, at="11:00", name="Bea")
    await _pass(w["tenant_id"], google)
    assert len(_events(google)) == 2
    h = await _operator(db_session, admin_headers)

    await _client_access(
        client,
        w,
        h,
        {
            "enabled": True,
            "modules": ["panel", "reservas"],
            "reservas": {
                "mode": "capacity",
                "capacity_kind": "restaurant",
                "on_live": "cancel_and_notify",
            },
        },
    )
    row = await _row(w["tenant_id"])
    assert row.connection_status == "connected", "the change of mode leaves the centre alone"
    await _pass(w["tenant_id"], google)

    assert _events(google) == [], "the bookings the change cancelled leave the centre"
    assert google.revoked == [f"ca_{shop['lucia']}"], "only the professional lets go"
    await _sql(
        w["tenant_id"],
        "UPDATE reservation_settings SET schedule = CAST(:s AS jsonb)",
        s='{"model": "slots", "step_minutes": 30, "from": "10:00", "to": "20:00"}',
    )
    await book(w["tenant_id"], day=future_day(), at="12:00", name="Carla", party=3)
    await _pass(w["tenant_id"], google)

    assert [e.title for e in _events(google)] == ["3 personas · Carla"]
    row = await _row(w["tenant_id"])
    assert (row.connection_status, row.last_error) == ("connected", None)


async def test_with_the_module_off_the_center_keeps_writing(
    client, db_session, console_world, google: CenterAccounts, admin_headers: dict[str, str]
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    await _book(client, shop, at="10:00", name="Ana")
    h = await _operator(db_session, admin_headers)
    await _client_access(client, w, h, {"enabled": True, "modules": ["panel"]})

    await _pass(w["tenant_id"], google)
    # A change to what was booked before: it still reaches the centre.
    await _sql(
        w["tenant_id"],
        "UPDATE reservations SET contact_name = 'Bea', version = version + 1",
    )
    await _pass(w["tenant_id"], google)

    assert [e.title for e in _events(google)] == ["Corte · Bea (con Lucía)"]

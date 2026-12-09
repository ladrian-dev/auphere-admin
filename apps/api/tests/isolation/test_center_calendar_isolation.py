"""Spec 100, isolation guarantee 1 — the all-bookings calendar of a client touches
only that client (requisito 10).

One test per guarantee the spec declares (tasks T008 to T012):

(a) T008, 10.2 — the connection and the event references of client B are out of
    reach under client A's RLS: not read, not changed, not inserted;
(b) T009, 10.2 — an event reference cannot point to a booking of another client
    (the composite key ``(tenant_id, reservation_id)``);
(c) T010, 10.1 — the token of A's centre link reads and changes nothing of B, and
    the partner's centre routes of a client it does not carry answer the invented 404;
(d) T011, 10.3 — a pass of A's centre writes only A's bookings;
(e) T012, 10.4 — a used, voided or expired centre link never reaches the provider.

The sweep of every new partner route is ``test_console_scope.py`` (10.5).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError, IntegrityError

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services import channel_signup_links as links
from nexus_api.services.reservations import calendar_sync
from nexus_api.services.reservations.core import load_ctx
from tests.conftest import console_headers, make_reservas
from tests.integration.reservas._calendars import center_connected
from tests.integration.reservas._center import CenterAccounts
from tests.integration.reservas.test_calendario_por_profesional import _book

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

PUBLIC = "/console/channel-signup"


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> CenterAccounts:
    fake = CenterAccounts()
    monkeypatch.setattr(calendar_sync, "default_gateway", lambda: fake)
    return fake


async def _shops(db_session: Any, world: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    a, b = world["a"], world["b"]
    shop_a = await make_reservas(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    shop_b = await make_reservas(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    return shop_a, shop_b


async def _scalar(tenant_id: uuid.UUID, sql: str, **params: Any) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return await session.scalar(sa.text(sql), params)


async def _execute(tenant_id: uuid.UUID, sql: str, **params: Any) -> int:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        result = await session.execute(sa.text(sql), params)
        return int(getattr(result, "rowcount", 0) or 0)


async def _mint_center(tenant_id: uuid.UUID) -> links.MintedLink:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return await links.mint_center_link(
            session, tenant_id=tenant_id, actor="console:test@example.com"
        )


def _token(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


async def _reference(tenant_id: uuid.UUID, reservation_id: str) -> None:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        await session.execute(
            sa.text(
                "INSERT INTO reservation_center_events (tenant_id, reservation_id, calendar_id, "
                "event_id, fingerprint) VALUES (:t, :r, 'cal', 'ev', :f)"
            ),
            {"t": tenant_id, "r": reservation_id, "f": "0" * 32},
        )


# ── (a) T008: the connection and the references, under RLS ─────────────────


async def test_a_another_clients_center_calendar_is_out_of_reach(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    a, b = console_world["a"], console_world["b"]
    _, shop_b = await _shops(db_session, console_world)
    await center_connected(b["tenant_id"])
    booking = await _book(client, shop_b)
    await _reference(b["tenant_id"], booking["id"])

    for table in ("reservation_center_calendar", "reservation_center_events"):
        assert await _scalar(b["tenant_id"], f"SELECT count(*) FROM {table}") == 1, table
        # Read: nothing of B under A.
        assert await _scalar(a["tenant_id"], f"SELECT count(*) FROM {table}") == 0, table
        # Change: nothing of B under A.
        changed = await _execute(
            a["tenant_id"],
            f"UPDATE {table} SET calendar_id = 'otro' WHERE tenant_id = :b",
            b=b["tenant_id"],
        )
        assert changed == 0, table
        gone = await _execute(
            a["tenant_id"], f"DELETE FROM {table} WHERE tenant_id = :b", b=b["tenant_id"]
        )
        assert gone == 0, table
    # Insert: a row with B's id under A's RLS is refused (WITH CHECK).
    with pytest.raises(DBAPIError):
        await _execute(
            a["tenant_id"],
            "INSERT INTO reservation_center_calendar (tenant_id, connection_status) "
            "VALUES (:b, 'pending')",
            b=b["tenant_id"],
        )
    assert await _scalar(b["tenant_id"], "SELECT calendar_id FROM reservation_center_calendar") == (
        "centro@group.calendar.google.com"
    )


# ── (b) T009: a reference cannot point to another client's booking ─────────


async def test_b_a_reference_to_another_clients_booking_is_refused(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop_a, _ = await _shops(db_session, console_world)
    theirs = await _book(client, shop_a)
    # Under B's own RLS, with B's tenant_id: the composite key finds no (B, A's booking).
    with pytest.raises(IntegrityError):
        await _reference(b["tenant_id"], theirs["id"])
    assert await _scalar(a["tenant_id"], "SELECT count(*) FROM reservation_center_events") == 0


# ── (c) T010: A's link and A's partner do not reach B ──────────────────────


async def test_c_the_center_link_and_routes_of_a_reach_nothing_of_b(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    a, b = console_world["a"], console_world["b"]
    await _shops(db_session, console_world)
    await center_connected(b["tenant_id"], connection_id="ca_b")
    minted = await _mint_center(a["tenant_id"])
    token = _token(minted.url)

    info = await client.get(f"{PUBLIC}/{token}", headers=_svc())
    assert info.status_code == 200, info.text
    body = info.json()
    assert body["channel"] == "calendar_center"
    assert body["business_name"] == "Client A One"

    started = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert started.status_code == 200, started.text
    tenant_slug = await _scalar(
        a["tenant_id"], "SELECT slug FROM tenants WHERE id = :t", t=a["tenant_id"]
    )
    assert [link["user_id"] for link in google.links] == [f"tenant_{tenant_slug}_center"]
    # The authorization landed on A: B's row is as it was, and B has no new link.
    assert (
        await _scalar(b["tenant_id"], "SELECT connection_id FROM reservation_center_calendar")
        == "ca_b"
    )
    assert (
        await _scalar(a["tenant_id"], "SELECT connection_status FROM reservation_center_calendar")
        == "pending"
    )
    assert (
        await _scalar(
            b["tenant_id"],
            # No RLS on the links (097): the tenant is said here.
            "SELECT count(*) FROM channel_signup_links "
            "WHERE channel = 'calendar_center' AND tenant_id = :t",
            t=b["tenant_id"],
        )
        == 0
    )

    # A's partner on B's ref: the same 404 as an invented ref, on every centre route.
    for method, path in (
        ("POST", "/center-calendar/link"),
        ("DELETE", "/center-calendar/link"),
        ("DELETE", "/center-calendar"),
        ("POST", "/center-calendar/refresh"),
    ):
        theirs = await client.request(
            method, f"/console/clients/{b['ref']}/reservas{path}", headers=a["headers"]()
        )
        invented = await client.request(
            method,
            f"/console/clients/no-existe-{uuid.uuid4().hex[:6]}/reservas{path}",
            headers=a["headers"](),
        )
        assert theirs.status_code == 404, (method, path, theirs.text)
        assert theirs.json() == invented.json(), (method, path)
    assert (
        await _scalar(b["tenant_id"], "SELECT connection_status FROM reservation_center_calendar")
        == "connected"
    )


# ── (d) T011: a pass of A's centre writes only A's bookings ────────────────


async def test_d_a_center_pass_writes_only_its_own_clients_bookings(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop_a, shop_b = await _shops(db_session, console_world)
    await center_connected(a["tenant_id"], connection_id="ca_a")
    await center_connected(b["tenant_id"], connection_id="ca_b", calendar_id="centro-b")
    mine = await _book(client, shop_a)
    theirs = await _book(client, shop_b, at="11:00")

    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, a["tenant_id"]):
        ctx = await load_ctx(session, a["tenant_id"])
        assert ctx is not None
        await calendar_sync.sync_tenant(session, ctx, google, now=datetime.now(UTC))

    markers = {
        ev.description.removeprefix(calendar_sync.CENTER_MARK) for ev in google.center.values()
    }
    assert markers == {mine["id"]}
    assert theirs["id"] not in markers
    assert {ev.connection_id for ev in google.center.values()} == {"ca_a"}
    assert await _scalar(b["tenant_id"], "SELECT count(*) FROM reservation_center_events") == 0


# ── (e) T012: a dead link never reaches the provider ───────────────────────


@pytest.mark.parametrize("how", ["used", "revoked", "expired"])
async def test_e_a_dead_center_link_never_creates_an_authorization(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts, how: str
) -> None:
    a = console_world["a"]
    await _shops(db_session, console_world)
    minted = await _mint_center(a["tenant_id"])
    column = {"used": "consumed_at", "revoked": "revoked_at", "expired": "expires_at"}[how]
    at = datetime.now(UTC) - timedelta(minutes=1)
    await _execute(
        a["tenant_id"],
        f"UPDATE channel_signup_links SET {column} = :at WHERE id = :id",
        at=at,
        id=minted.link.id,
    )
    token = _token(minted.url)
    answers = [
        await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc()),
        await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc()),
        await client.put(f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "x"}),
    ]
    for answer in answers:
        assert answer.status_code == 410, answer.text
    assert google.links == []
    assert await _scalar(a["tenant_id"], "SELECT count(*) FROM reservation_center_calendar") == 0

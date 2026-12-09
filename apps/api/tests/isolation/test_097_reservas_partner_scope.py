"""Spec 097, isolation guarantee 1 — a partner touches only the clients it
carries, and a calendar link only its professional (requisito 13).

Checked here, against the real routes and the real database:

(a) a professional, block or link of another client answers every new route of
    ``/console/clients/{ref}/reservas/*`` with the same 404 as an invented one;
(b) the token of client A's link reads and changes nothing of client B on the
    public page (``GET /{token}``, ``calendar/start``, ``calendar/refresh`` and
    ``PUT calendar``);
(c) a used, revoked or expired link never calls the provider's gateway;
(d) the database refuses a link to a professional of another client (the
    composite key ``(tenant_id, staff_id)``);
(e) the new lite route ``calendar/link`` answers the partner 403, and the
    partner's routes answer the client's person 403.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services import channel_signup_links as links
from nexus_api.services.reservations import calendar_sync
from tests.conftest import console_headers, future_day, make_reservas
from tests.integration.reservas._calendars import connected
from tests.integration.reservas.test_calendario_por_profesional import Accounts

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

LITE = "/console/lite/reservas"
PUBLIC = "/console/channel-signup"


def _partner(w: dict[str, Any]) -> str:
    return f"/console/clients/{w['ref']}/reservas"


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


async def _mint(tenant_id: uuid.UUID, staff_id: uuid.UUID) -> links.MintedLink:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return await links.mint_calendar_link(
            session, tenant_id=tenant_id, staff_id=staff_id, actor="console:test@example.com"
        )


def _token(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


async def _one(tenant_id: uuid.UUID, sql: str, **params: Any) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return (await session.execute(sa.text(sql), params)).first()


class Counting(Accounts):
    """The provider's double, counting every call that leaves for it."""

    def __init__(self) -> None:
        super().__init__()
        self.reached: list[str] = []

    def __getattribute__(self, name: str) -> Any:
        found = super().__getattribute__(name)
        if callable(found) and not name.startswith("_") and name != "account":
            super().__getattribute__("reached").append(name)
        return found


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Counting:
    fake = Counting()
    monkeypatch.setattr(calendar_sync, "default_gateway", lambda: fake)
    return fake


async def _shops(db_session: Any, world: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    a, b = world["a"], world["b"]
    shop_a = await make_reservas(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    shop_b = await make_reservas(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    return shop_a, shop_b


# ── (a) another client's professional, block or link: the invented 404 ─────


PREFIX = "/console/clients/{ref}/reservas"
Call = tuple[str, str, dict[str, Any] | None]
TEAM: list[Call] = [
    ("PATCH", "/staff/{staff_id}", {"name": "Otra"}),
    ("POST", "/staff/{staff_id}/archive", None),
]
CALENDAR: list[Call] = [
    ("POST", "/staff/{staff_id}/calendar/link", None),
    ("DELETE", "/staff/{staff_id}/calendar/link", None),
    ("DELETE", "/staff/{staff_id}/calendar", None),
    ("POST", "/staff/{staff_id}/calendar/refresh", None),
]
BLOCKS: list[Call] = [("POST", "/blocks/{block_id}/remove", None)]


def _registered() -> set[tuple[str, str]]:
    """Every partner route of Reservas that takes the id of something of the client."""
    from fastapi.routing import APIRoute

    from nexus_api.main import app

    return {
        (method, route.path.removeprefix(PREFIX))
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith(PREFIX)
        and ("{staff_id}" in route.path or "{block_id}" in route.path)
        for method in route.methods
    }


def test_a_every_route_with_an_id_is_checked_here() -> None:
    """A route added later with a professional's or a block's id must join the lists
    below, or this fails: «every new route» stays true after H2 and H3."""
    checked = {(method, path) for method, path, _ in [*TEAM, *CALENDAR, *BLOCKS]}
    assert _registered() == checked


async def _foreign_staff_is_unknown(
    client: Any, a: dict[str, Any], shop_b: dict[str, Any], calls: list[Call]
) -> None:
    missing = {(m, p) for m, p, _ in calls} - _registered()
    assert not missing, f"not mounted yet: {sorted(missing)}"
    base = _partner(a)
    for staff_key in ("lucia", "marcos"):
        for method, path, body in calls:
            theirs = await client.request(
                method,
                base + path.format(staff_id=shop_b[staff_key]),
                headers=a["headers"](),
                json=body,
            )
            invented = await client.request(
                method,
                base + path.format(staff_id=uuid.uuid4()),
                headers=a["headers"](),
                json=body,
            )
            assert theirs.status_code == 404, (method, path, theirs.text)
            assert theirs.json() == invented.json(), (method, path)


async def _b_did_not_move(b: dict[str, Any], shop_b: dict[str, Any], gateway: Counting) -> None:
    row = await _one(
        b["tenant_id"],
        "SELECT s.archived_at, c.connection_status FROM reservation_staff s "
        "JOIN reservation_staff_calendars c ON c.staff_id = s.id WHERE s.id = :s",
        s=shop_b["lucia"],
    )
    assert row is not None and row[0] is None and row[1] == "connected"
    live = await _one(
        b["tenant_id"],
        "SELECT count(*) FROM channel_signup_links WHERE staff_id = :s "
        "AND consumed_at IS NULL AND revoked_at IS NULL",
        s=shop_b["marcos"],
    )
    assert live is not None and live[0] == 1
    assert gateway.reached == [], "nothing of B reached the provider"


async def test_a_another_clients_professional_is_as_unknown_as_an_invented_one(
    client: Any, db_session: Any, console_world: dict[str, Any], gateway: Counting
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop_a, shop_b = await _shops(db_session, console_world)
    await connected(b["tenant_id"], shop_b["lucia"], calendar_id="cal-b", account="b@gmail.com")
    await _mint(b["tenant_id"], shop_b["marcos"])
    base = _partner(a)
    # A's own professional answers: a 404 below means "not yours", not "no such route".
    own = await client.patch(
        f"{base}/staff/{shop_a['lucia']}", headers=a["headers"](), json={"name": "Lucía A"}
    )
    assert own.status_code == 200, own.text
    await _foreign_staff_is_unknown(client, a, shop_b, TEAM)
    # A's partner does not reach B through B's ref either.
    other = await client.get(f"/console/clients/{b['ref']}/reservas/staff", headers=a["headers"]())
    assert other.status_code == 404
    await _b_did_not_move(b, shop_b, gateway)


async def test_a_another_clients_professional_calendar_is_as_unknown_as_an_invented_one(
    client: Any, db_session: Any, console_world: dict[str, Any], gateway: Counting
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop_a, shop_b = await _shops(db_session, console_world)
    await connected(b["tenant_id"], shop_b["lucia"], calendar_id="cal-b", account="b@gmail.com")
    await _mint(b["tenant_id"], shop_b["marcos"])
    # A's own professional gets a link: the route is real.
    own = await client.post(
        f"{_partner(a)}/staff/{shop_a['lucia']}/calendar/link", headers=a["headers"]()
    )
    assert own.status_code == 201, own.text
    gateway.reached.clear()
    await _foreign_staff_is_unknown(client, a, shop_b, CALENDAR)
    await _b_did_not_move(b, shop_b, gateway)


async def test_a_another_clients_block_is_as_unknown_as_an_invented_one(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    a, b = console_world["a"], console_world["b"]
    await make_reservas(
        db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"], mode="capacity"
    )
    shop_b = await make_reservas(
        db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"], mode="capacity"
    )
    made = await client.post(
        f"{LITE}/blocks",
        headers=shop_b["headers"](),
        json={
            "date": future_day().isoformat(),
            "from": "12:00",
            "until": "13:00",
            "label": "Evento",
        },
    )
    assert made.status_code == 201, made.text
    block_id = made.json()["block"]["id"]
    base = _partner(a)
    missing = {(m, p) for m, p, _ in BLOCKS} - _registered()
    assert not missing, f"not mounted yet: {sorted(missing)}"
    theirs = await client.post(f"{base}/blocks/{block_id}/remove", headers=a["headers"]())
    invented = await client.post(f"{base}/blocks/{uuid.uuid4()}/remove", headers=a["headers"]())
    assert theirs.status_code == 404, theirs.text
    assert theirs.json() == invented.json()
    day = future_day().isoformat()
    listed = await client.get(
        f"{base}/blocks", headers=a["headers"](), params={"from": day, "to": day}
    )
    assert listed.status_code == 200, listed.text
    assert block_id not in listed.text
    still = await _one(
        b["tenant_id"], "SELECT removed_at FROM reservation_blocks WHERE id = :i", i=block_id
    )
    assert still is not None and still[0] is None


# ── (b) a link of client A reads and changes nothing of client B ────────────


async def test_b_a_link_reaches_only_its_own_professional(
    client: Any, db_session: Any, console_world: dict[str, Any], gateway: Counting
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop_a, shop_b = await _shops(db_session, console_world)
    await connected(
        b["tenant_id"], shop_b["lucia"], calendar_id="cal-b", name="Agenda B", account="b@gmail.com"
    )
    token = _token((await _mint(a["tenant_id"], shop_a["lucia"])).url)

    info = await client.get(f"{PUBLIC}/{token}", headers=_svc())
    assert info.status_code == 200, info.text
    assert info.json()["channel"] == "calendar"
    assert info.json()["business_name"] == "Client A One"
    for foreign in ("Client B One", "b@gmail.com", "cal-b", "Agenda B", str(shop_b["lucia"])):
        assert foreign not in info.text

    started = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert started.status_code == 200, started.text
    assert [link["user_id"].rsplit("_staff_", 1)[-1] for link in gateway.links] == [
        str(shop_a["lucia"])
    ]
    connection = gateway.links[0]["connection"]
    gateway.state[connection] = "ACTIVE"
    gateway.calendars[connection] = [{"id": "cal-a", "name": "Agenda A", "primary": False}]

    refreshed = await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["status"] == "needs_calendar"
    assert [c["id"] for c in refreshed.json()["calendars"]] == ["cal-a"]
    assert "cal-b" not in refreshed.text and "b@gmail.com" not in refreshed.text

    # B's calendar is not A's to choose, even knowing its id.
    chosen = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "cal-b"}
    )
    assert chosen.status_code == 422, chosen.text
    assert chosen.json()["detail"]["code"] == "unknown_calendar"

    row = await _one(
        b["tenant_id"],
        "SELECT calendar_id, account_label, connection_status, connection_id "
        "FROM reservation_staff_calendars WHERE staff_id = :s",
        s=shop_b["lucia"],
    )
    assert tuple(row) == ("cal-b", "b@gmail.com", "connected", f"ca_{shop_b['lucia']}")
    others = await _one(
        b["tenant_id"],
        "SELECT count(*) FROM reservation_staff_calendars WHERE staff_id = :s",
        s=shop_b["marcos"],
    )
    assert others is not None and others[0] == 0
    audit_b = await _one(
        b["tenant_id"],
        "SELECT count(*) FROM audit_log WHERE tenant_id = :t AND actor LIKE 'link:%'",
        t=b["tenant_id"],
    )
    assert audit_b is not None and audit_b[0] == 0


# ── (c) a link that is not valid never reaches the provider ─────────────────


@pytest.mark.parametrize("state", ["used", "revoked", "expired"])
async def test_c_a_dead_link_never_calls_the_provider(
    client: Any, db_session: Any, console_world: dict[str, Any], gateway: Counting, state: str
) -> None:
    a = console_world["a"]
    shop_a = await make_reservas(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    token = _token((await _mint(a["tenant_id"], shop_a["lucia"])).url)
    column = {"used": "consumed_at", "revoked": "revoked_at", "expired": "expires_at"}[state]
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, a["tenant_id"]):
        await session.execute(
            sa.text(f"UPDATE channel_signup_links SET {column} = :at WHERE staff_id = :s"),
            {"at": datetime.now(UTC) - timedelta(minutes=1), "s": shop_a["lucia"]},
        )
    gateway.reached.clear()

    answers = [
        await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc()),
        await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc()),
        await client.put(f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "x"}),
    ]
    for answer in answers:
        assert answer.status_code == 410, answer.text
        assert answer.json()["detail"]["code"] == f"link_{state}"
    assert gateway.reached == [], gateway.reached


# ── (e) each console keeps to its own routes ────────────────────────────────


async def test_e_the_lite_link_route_is_not_the_partners_and_back(
    client: Any, db_session: Any, console_world: dict[str, Any], gateway: Counting
) -> None:
    a = console_world["a"]
    shop_a = await make_reservas(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    lite_link = f"{LITE}/staff/{shop_a['lucia']}/calendar/link"
    # The partner's credential does not open the client's console.
    assert (await client.post(lite_link, headers=a["headers"]())).status_code == 403
    # The client's person does not open the partner's routes.
    base = _partner(a)
    for method, path in [
        ("GET", "/staff"),
        ("GET", "/settings"),
        ("POST", f"/staff/{shop_a['lucia']}/calendar/link"),
        ("DELETE", f"/staff/{shop_a['lucia']}/calendar"),
    ]:
        r = await client.request(method, base + path, headers=shop_a["headers"]())
        assert r.status_code == 403, (method, path, r.status_code)
    # And the lite route exists for the client's person (red until T032).
    own = await client.post(lite_link, headers=shop_a["headers"]())
    assert own.status_code == 201, own.text
    assert gateway.reached == ["configured"]


# ── (d) the composite key ───────────────────────────────────────────────────


async def test_d_a_link_cannot_point_at_a_professional_of_another_client(
    db_session: Any, console_world: dict[str, Any]
) -> None:
    shop_a, shop_b = await _shops(db_session, console_world)
    insert = sa.text(
        "INSERT INTO channel_signup_links (tenant_id, token_hash, channel, mode, created_by, "
        "expires_at, staff_id) VALUES (:tenant, :hash, 'calendar', 'google_calendar', "
        "'console:test@example.com', :expires, :staff)"
    )
    expires = datetime.now(UTC) + timedelta(days=7)
    # Its own professional: fine.
    async with db_session.begin_nested():
        await db_session.execute(
            insert,
            {
                "tenant": shop_a["tenant_id"],
                "hash": secrets.token_hex(32),
                "expires": expires,
                "staff": shop_a["lucia"],
            },
        )
    # B's professional under A's link: the key refuses it, whatever the code does.
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.execute(
                insert,
                {
                    "tenant": shop_a["tenant_id"],
                    "hash": secrets.token_hex(32),
                    "expires": expires,
                    "staff": shop_b["lucia"],
                },
            )
    # An invented professional too.
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.execute(
                insert,
                {
                    "tenant": shop_a["tenant_id"],
                    "hash": secrets.token_hex(32),
                    "expires": expires,
                    "staff": uuid.uuid4(),
                },
            )

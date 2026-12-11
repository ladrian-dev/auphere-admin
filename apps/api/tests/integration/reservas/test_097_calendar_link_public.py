"""Spec 097, H3 — the professional's page behind the calendar link (requisito 8).

The professional has no account: the link's token is what lets them connect their own
Google Calendar for that professional row, and nothing else. The console's server calls
these routes with its service credential; each token has its own small rate limit.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ReservationStaff
from nexus_api.db.models.channel_signup_link import ChannelSignupLink
from nexus_api.services import channel_signup_links as links
from nexus_api.services.reservations import calendar_sync
from tests.conftest import console_headers, make_reservas
from tests.integration.reservas._calendars import connected, set_state
from tests.integration.reservas.test_calendario_por_profesional import Accounts, _pass

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

PUBLIC = "/console/channel-signup"


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Accounts:
    fake = Accounts()
    monkeypatch.setattr(calendar_sync, "default_gateway", lambda: fake)
    return fake


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


async def _mint(tenant_id: uuid.UUID, staff_id: uuid.UUID) -> links.MintedLink:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return await links.mint_calendar_link(
            session, tenant_id=tenant_id, staff_id=staff_id, actor="console:owner-a@example.com"
        )


async def _shop_and_token(
    db_session: Any, console_world: dict[str, Any]
) -> tuple[dict[str, Any], str, uuid.UUID]:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    minted = await _mint(w["tenant_id"], shop["lucia"])
    return shop, minted.token, minted.link.id


async def _link(tenant_id: uuid.UUID, link_id: uuid.UUID) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return (
            await session.execute(
                sa.text("SELECT consumed_at, revoked_at FROM channel_signup_links WHERE id = :i"),
                {"i": link_id},
            )
        ).one()


async def _trail(tenant_id: uuid.UUID) -> list[Any]:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return list(
            await session.execute(
                sa.text(
                    "SELECT action, actor, after_json FROM audit_log WHERE tenant_id = :t "
                    "AND action LIKE 'reservations.calendar%' ORDER BY created_at, action"
                ),
                {"t": tenant_id},
            )
        )


# ── T027: the page ──────────────────────────────────────────────────────────


async def test_the_page_says_who_it_is_for_and_no_account_before_connecting(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    _, token, _ = await _shop_and_token(db_session, console_world)
    info = await client.get(f"{PUBLIC}/{token}", headers=_svc())
    assert info.status_code == 200, info.text
    body = info.json()
    assert body["state"] == "valid"
    assert body["channel"] == "calendar"
    assert body["mode"] == "google_calendar"
    assert body["business_name"] == "Client A One"
    assert body["staff_name"] == "Lucía"
    assert body["calendar"] == {"status": "none", "account": None, "calendar_name": None}
    # Nothing of WhatsApp's page.
    assert body["meta_app_id"] is None and body["meta_config_id"] is None


async def test_start_goes_to_google_and_comes_back_to_the_page(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    shop, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    started = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert started.status_code == 200, started.text
    assert started.json() == {"redirect_url": "https://google.test/auth/ca_1"}
    assert google.links[0]["callback"].endswith("/connect/calendar?vuelta=1")
    assert google.links[0]["user_id"].endswith(f"_staff_{shop['lucia']}")
    assert (await _link(w["tenant_id"], link_id)).consumed_at is None, "starting is not using"
    started_rows = [
        r.actor
        for r in await _trail(w["tenant_id"])
        if r.action == "reservations.calendar_connect_started"
    ]
    assert started_rows == [f"link:{link_id}"]


async def test_coming_back_connected_uses_the_link_with_the_account(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    _, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    google.account("ca_1", "lucia@gmail.com")
    google.state["ca_1"] = "ACTIVE"
    back = await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())
    assert back.status_code == 200, back.text
    assert back.json() == {
        "status": "connected",
        "account": "lucia@gmail.com",
        "calendar_name": "lucia@gmail.com",
        "calendars": None,
    }
    assert (await _link(w["tenant_id"], link_id)).consumed_at is not None
    used = [r for r in await _trail(w["tenant_id"]) if r.action.endswith("link_used")]
    assert [(r.actor, r.after_json) for r in used] == [
        (f"link:{link_id}", {"staff": "Lucía", "account": "lucia@gmail.com"})
    ]
    # Opened again: used, and it still says which account came in.
    again = await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())
    assert again.status_code == 410 and again.json()["detail"]["code"] == "link_used"
    info = (await client.get(f"{PUBLIC}/{token}", headers=_svc())).json()
    assert info["state"] == "used"
    assert info["calendar"] == {
        "status": "connected",
        "account": "lucia@gmail.com",
        "calendar_name": "lucia@gmail.com",
    }
    assert info["business_name"] is None and info["staff_name"] is None


async def test_without_a_main_calendar_the_page_lets_them_choose(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    shop, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    google.calendars["ca_1"] = [
        {"id": "trabajo", "name": "Trabajo", "primary": False},
        {"id": "casa", "name": "Casa", "primary": False},
    ]
    google.state["ca_1"] = "ACTIVE"
    back = await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())
    assert back.status_code == 200, back.text
    assert back.json()["status"] == "needs_calendar"
    assert [c["id"] for c in back.json()["calendars"]] == ["trabajo", "casa"]
    assert (await _link(w["tenant_id"], link_id)).consumed_at is None

    unknown = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "ajeno"}
    )
    assert unknown.status_code == 422, unknown.text
    assert unknown.json()["detail"]["code"] == "unknown_calendar"
    await connected(w["tenant_id"], shop["marcos"], calendar_id="casa", name="Casa")
    taken = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "casa"}
    )
    assert taken.status_code == 409, taken.text
    # The lite's answer since 043 (12.4): who uses it, as ``used_by``.
    assert taken.json()["detail"] == {"code": "calendar_in_use", "used_by": "Marcos"}
    refused_null = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": None}
    )
    assert refused_null.status_code == 422

    chosen = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "trabajo"}
    )
    assert chosen.status_code == 200, chosen.text
    assert chosen.json() == {"status": "connected", "account": None, "calendar_name": "Trabajo"}
    assert (await _link(w["tenant_id"], link_id)).consumed_at is not None
    actions = [(r.action, r.actor) for r in await _trail(w["tenant_id"])]
    assert ("reservations.calendar_changed", f"link:{link_id}") in actions
    assert ("reservations.calendar_link_used", f"link:{link_id}") in actions


async def test_reconnecting_by_link_keeps_the_chosen_calendar(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    """043, 12.7: a row that needs a new authorization keeps its calendar."""
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    await connected(
        w["tenant_id"], shop["lucia"], calendar_id="trabajo", name="Trabajo", account="l@gmail.com"
    )
    await set_state(w["tenant_id"], shop["lucia"], last_error="auth")
    minted = await _mint(w["tenant_id"], shop["lucia"])
    info = (await client.get(f"{PUBLIC}/{minted.token}", headers=_svc())).json()
    assert info["calendar"] == {"status": "needs_reauth", "account": None, "calendar_name": None}
    started = await client.post(f"{PUBLIC}/{minted.token}/calendar/start", headers=_svc())
    assert started.status_code == 200, started.text
    google.account("ca_1", "casa", "trabajo", primary="casa")
    google.state["ca_1"] = "ACTIVE"
    back = await client.post(f"{PUBLIC}/{minted.token}/calendar/refresh", headers=_svc())
    assert back.status_code == 200, back.text
    # The one it had, not the account's main one.
    assert (back.json()["status"], back.json()["calendar_name"]) == ("connected", "trabajo")
    assert (await _link(w["tenant_id"], minted.link.id)).consumed_at is not None


async def test_a_working_connection_is_not_started_again(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    shop, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    await connected(w["tenant_id"], shop["lucia"], calendar_id="c", account="l@gmail.com")
    r = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "calendar_already_connected"
    assert google.links == []
    assert (await _link(w["tenant_id"], link_id)).consumed_at is None


async def test_a_provider_that_is_down_leaves_the_link_valid(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    from nexus_api.services.connectors.composio_client import ComposioUnavailable

    _, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    google.link_error = ComposioUnavailable("down")
    r = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "calendar_unavailable"
    assert (await _link(w["tenant_id"], link_id)).consumed_at is None


@pytest.mark.parametrize("state", ["used", "revoked", "expired"])
async def test_a_dead_link_is_gone_and_says_why(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts, state: str
) -> None:
    _, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    column = {"used": "consumed_at", "revoked": "revoked_at", "expired": "expires_at"}[state]
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        await session.execute(
            sa.text(f"UPDATE channel_signup_links SET {column} = :at WHERE id = :i"),
            {"at": datetime.now(UTC) - timedelta(minutes=1), "i": link_id},
        )
    for method, path, body in [
        ("POST", "/calendar/start", None),
        ("POST", "/calendar/refresh", None),
        ("PUT", "/calendar", {"calendar_id": "x"}),
    ]:
        r = await client.request(method, f"{PUBLIC}/{token}{path}", headers=_svc(), json=body)
        assert r.status_code == 410, (path, r.text)
        assert r.json()["detail"]["code"] == f"link_{state}"
    info = (await client.get(f"{PUBLIC}/{token}", headers=_svc())).json()
    assert info["state"] == state
    assert info["business_name"] is None and info["staff_name"] is None
    assert google.links == []


async def test_only_the_console_server_and_not_too_often(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    _, token, _ = await _shop_and_token(db_session, console_world)
    assert (await client.post(f"{PUBLIC}/{token}/calendar/start")).status_code in (401, 403)
    codes = [
        (await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())).status_code
        for _ in range(12)
    ]
    assert 429 in codes


async def test_an_unknown_token_says_nothing_of_any_business(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    await _shop_and_token(db_session, console_world)
    info = await client.get(f"{PUBLIC}/no-such-token", headers=_svc())
    assert info.json() == {
        "state": "unknown",
        "business_name": None,
        "channel": None,
        "mode": None,
        "expires_at": None,
        "meta_app_id": None,
        "meta_config_id": None,
        "meta_graph_version": None,
        "meta_signup_version": None,
        "meta_page_config_id": None,
        "staff_name": None,
        "calendar": None,
    }
    for method, path in [("POST", "/calendar/start"), ("POST", "/calendar/refresh")]:
        r = await client.request(method, f"{PUBLIC}/no-such-token{path}", headers=_svc())
        assert r.status_code == 404 and r.json()["detail"] == {"code": "link_unknown"}


async def test_a_whatsapp_link_does_not_open_the_calendar(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        minted = await links.mint_link(
            session,
            tenant_id=w["tenant_id"],
            mode="cloud_api",
            actor="console:owner-a@example.com",
        )
    r = await client.post(f"{PUBLIC}/{minted.token}/calendar/start", headers=_svc())
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "link_channel_mismatch"
    assert google.links == []


# ── T028: what happens away from the page ───────────────────────────────────


async def test_the_workers_pass_uses_the_link_when_they_never_came_back(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    _, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    google.account("ca_1", "lucia@gmail.com")
    google.state["ca_1"] = "ACTIVE"
    await _pass(w["tenant_id"], google)
    assert (await _link(w["tenant_id"], link_id)).consumed_at is not None
    used = [r for r in await _trail(w["tenant_id"]) if r.action.endswith("link_used")]
    assert [r.after_json["account"] for r in used] == ["lucia@gmail.com"]


async def test_the_hour_running_out_leaves_the_link_valid(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    _, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    await _pass(w["tenant_id"], google, now=datetime.now(UTC) + timedelta(hours=2))
    row = await _link(w["tenant_id"], link_id)
    assert row.consumed_at is None and row.revoked_at is None
    info = (await client.get(f"{PUBLIC}/{token}", headers=_svc())).json()
    assert info["state"] == "valid"
    assert info["calendar"]["status"] == "none"


async def test_moving_the_client_voids_its_calendar_links(
    client: Any, db_session: Any, admin_headers: dict[str, str]
) -> None:
    from tests._move_088 import money_operator, move, move_world

    world = await move_world(db_session, origin_bags=False)
    lucia = ReservationStaff(tenant_id=world.tenant_id, name="Lucía")
    db_session.add(lucia)
    await db_session.flush()
    calendar_link = ChannelSignupLink(
        tenant_id=world.tenant_id,
        token_hash=links.hash_token(f"cal097{uuid.uuid4().hex}"),
        channel="calendar",
        mode="google_calendar",
        staff_id=lucia.id,
        created_by="console:owner@example.com",
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    db_session.add(calendar_link)
    await db_session.commit()
    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    assert moved.json()["closed"]["signup_links"] == 2
    await db_session.refresh(calendar_link)
    assert calendar_link.revoked_at is not None


async def test_the_partners_whatsapp_links_do_not_list_calendar_ones(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    await _shop_and_token(db_session, console_world)
    base = f"/console/clients/{w['ref']}/channels/whatsapp"
    assert (await client.post(f"{base}/signup-link", headers=w["headers"](), json={})).status_code
    listed = await client.get(f"{base}/signup-links", headers=w["headers"]())
    assert listed.status_code == 200, listed.text
    assert [r["channel"] for r in listed.json()] == ["whatsapp"]


# ── T045 (/cso): only the connection this link started is this link's ──────

LITE = "/console/lite/reservas"


async def test_a_link_never_lists_nor_chooses_for_an_account_it_did_not_bring(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    """Decision 4 (9.3, 11.3): the client authorized an account from its console and
    did not choose. A link the partner mints must not show that account's calendars
    nor choose one: the page offers «Conectar con Google» instead."""
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    lucia = shop["lucia"]
    # Connected without a calendar: «needs_calendar».
    await connected(w["tenant_id"], lucia, account="lucia@gmail.com")
    google.calendars[f"ca_{lucia}"] = [
        {"id": "trabajo", "name": "Trabajo", "primary": False},
        {"id": "casa", "name": "Casa", "primary": False},
    ]
    google.state[f"ca_{lucia}"] = "ACTIVE"
    minted = await _mint(w["tenant_id"], lucia)

    info = (await client.get(f"{PUBLIC}/{minted.token}", headers=_svc())).json()
    assert info["calendar"] == {"status": "none", "account": None, "calendar_name": None}
    back = await client.post(f"{PUBLIC}/{minted.token}/calendar/refresh", headers=_svc())
    assert back.status_code == 200, back.text
    assert back.json()["status"] == "none"
    assert back.json()["calendars"] is None
    assert "Trabajo" not in back.text and "lucia@gmail.com" not in back.text
    chose = await client.put(
        f"{PUBLIC}/{minted.token}/calendar", headers=_svc(), json={"calendar_id": "trabajo"}
    )
    assert chose.status_code == 409, chose.text
    assert chose.json()["detail"]["code"] == "calendar_not_started_here"
    calendar_id = await _calendar_id(w["tenant_id"], lucia)
    assert calendar_id is None, "nothing was chosen"


async def test_a_connection_the_client_starts_while_a_link_lives_is_not_the_links(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    shop, token, _ = await _shop_and_token(db_session, console_world)
    lucia = shop["lucia"]
    own = await client.post(
        f"{LITE}/staff/{lucia}/calendar/connect", headers=shop["headers"](), json={}
    )
    assert own.status_code == 200, own.text
    google.calendars["ca_1"] = [
        {"id": "trabajo", "name": "Trabajo", "primary": False},
        {"id": "casa", "name": "Casa", "primary": False},
    ]
    google.state["ca_1"] = "ACTIVE"
    looked = await client.post(f"{LITE}/staff/{lucia}/calendar/refresh", headers=shop["headers"]())
    assert looked.status_code == 200, looked.text
    assert looked.json()["calendar"]["status"] == "needs_calendar"

    back = await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())
    assert back.status_code == 200, back.text
    assert (back.json()["status"], back.json()["calendars"]) == ("none", None)
    chose = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "trabajo"}
    )
    assert chose.status_code == 409, chose.text
    assert chose.json()["detail"]["code"] == "calendar_not_started_here"


async def test_voiding_the_link_stops_the_authorization_it_started(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    """The partner voids a link someone already took to Google: finishing there
    within the hour must not connect that account."""
    shop, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    started = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert started.status_code == 200, started.text
    void = await client.delete(
        f"/console/clients/{w['ref']}/reservas/staff/{shop['lucia']}/calendar/link",
        headers=w["headers"](),
    )
    assert void.status_code == 204, void.text
    google.account("ca_1", "intruso@gmail.com")
    google.state["ca_1"] = "ACTIVE"
    await _pass(w["tenant_id"], google)
    row = await _calendar_row(w["tenant_id"], shop["lucia"])
    assert row is None or (row.connection_status != "connected" and row.account_label is None)
    assert "ca_1" in google.revoked, "the abandoned authorization is let go"
    assert not [r for r in await _trail(w["tenant_id"]) if r.action.endswith("link_used")]
    assert (await _link(w["tenant_id"], link_id)).consumed_at is None


async def test_a_link_closed_by_another_way_says_who_connected(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    """10.2: the client connects from its console while the link lives. The link
    stops working, and the trail says the client did it, not the link."""
    shop, token, link_id = await _shop_and_token(db_session, console_world)
    w = console_world["a"]
    lucia = shop["lucia"]
    await client.post(f"{LITE}/staff/{lucia}/calendar/connect", headers=shop["headers"](), json={})
    google.account("ca_1", "dueno@gmail.com")
    google.state["ca_1"] = "ACTIVE"
    looked = await client.post(f"{LITE}/staff/{lucia}/calendar/refresh", headers=shop["headers"]())
    assert looked.json()["calendar"]["status"] == "connected", looked.text

    trail = await _trail(w["tenant_id"])
    assert not [r for r in trail if r.action == "reservations.calendar_link_used"]
    closed = [r for r in trail if r.action == "reservations.calendar_link_closed"]
    assert len(closed) == 1
    assert closed[0].actor.startswith("client:")
    assert closed[0].after_json == {"staff": "Lucía", "account": "dueno@gmail.com"}
    row = await _link(w["tenant_id"], link_id)
    assert row.consumed_at is None and row.revoked_at is not None
    info = (await client.get(f"{PUBLIC}/{token}", headers=_svc())).json()
    assert info == {**info, "state": "revoked", "calendar": None}


async def _calendar_row(tenant_id: uuid.UUID, staff_id: uuid.UUID) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return (
            await session.execute(
                sa.text(
                    "SELECT connection_status, account_label, calendar_id "
                    "FROM reservation_staff_calendars WHERE staff_id = :s"
                ),
                {"s": staff_id},
            )
        ).one_or_none()


async def _calendar_id(tenant_id: uuid.UUID, staff_id: uuid.UUID) -> str | None:
    row = await _calendar_row(tenant_id, staff_id)
    return row.calendar_id if row else None

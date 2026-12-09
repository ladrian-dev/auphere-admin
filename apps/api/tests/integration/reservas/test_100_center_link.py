"""Spec 100, requisitos 4, 5, 6 y 9 — conectar el calendario del centro.

El partner manda un enlace de un solo uso y nunca ve la lista de calendarios; el cliente
conecta desde su consola; el dueño elige en la página del enlace. Con el doble de Google:
contra Google real no se ha probado nada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services import channel_signup_links as links
from nexus_api.services.reservations import calendar_sync
from tests.conftest import add_console_member, console_headers, future_day, make_reservas
from tests.integration.reservas._calendars import center_connected, connected
from tests.integration.reservas._center import CenterAccounts
from tests.integration.reservas.test_calendario_del_centro import _pass

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

LITE = "/console/lite/reservas"
PUBLIC = "/console/channel-signup"
CENTRO = "centro@group.calendar.google.com"


def _base(w: dict[str, Any]) -> str:
    return f"/console/clients/{w['ref']}/reservas"


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> CenterAccounts:
    fake = CenterAccounts()
    monkeypatch.setattr(calendar_sync, "default_gateway", lambda: fake)
    return fake


async def _rows(tenant_id: uuid.UUID, sql: str, **params: Any) -> list[Any]:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return list(await session.execute(sa.text(sql), params))


async def _trail(tenant_id: uuid.UUID, action: str) -> list[Any]:
    return await _rows(
        tenant_id,
        "SELECT actor, target, after_json FROM audit_log WHERE tenant_id = :t AND action = :a "
        "ORDER BY created_at",
        t=tenant_id,
        a=action,
    )


async def _center(client: Any, url: str, headers: dict[str, str]) -> dict[str, Any]:
    r = await client.get(f"{url}/settings", headers=headers)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()["center_calendar"]
    return found


def _token(url: str) -> str:
    return url.rsplit("/", 1)[-1]


async def _shop(db_session: Any, w: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], **kw
    )


# ── 4. El partner ───────────────────────────────────────────────────────────


async def test_the_partner_sends_a_link_and_only_the_last_one_lives(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    first = await client.post(f"{_base(w)}/center-calendar/link", headers=w["headers"]())
    assert first.status_code == 201, first.text
    assert set(first.json()) == {"url", "expires_at"}
    assert "/connect/calendar/" in first.json()["url"]
    second = await client.post(f"{_base(w)}/center-calendar/link", headers=w["headers"]())
    assert second.status_code == 201

    live = await _rows(
        w["tenant_id"],
        "SELECT id FROM channel_signup_links WHERE channel = 'calendar_center' "
        "AND consumed_at IS NULL AND revoked_at IS NULL",
    )
    assert len(live) == 1
    row = await _center(client, _base(w), w["headers"]())
    assert row["status"] == "none"
    assert row["link"]["created_by"].startswith("console:")
    assert row["calendar_name"] is None

    voided = await client.delete(f"{_base(w)}/center-calendar/link", headers=w["headers"]())
    assert voided.status_code == 204
    assert (await _center(client, _base(w), w["headers"]())).get("link") is None
    again = await client.delete(f"{_base(w)}/center-calendar/link", headers=w["headers"]())
    assert again.status_code == 204
    assert len(await _trail(w["tenant_id"], "reservations.center_calendar_link_created")) == 2
    assert len(await _trail(w["tenant_id"], "reservations.center_calendar_link_revoked")) == 2


async def test_in_capacity_mode_too(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w, mode="capacity")
    r = await client.post(f"{_base(w)}/center-calendar/link", headers=w["headers"]())
    assert r.status_code == 201, r.text
    assert (await _center(client, _base(w), w["headers"]()))["status"] == "none"


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ("works", "calendar_already_connected"),
        ("disconnecting", "calendar_disconnecting"),
        ("unconfigured", "calendar_unavailable"),
    ],
)
async def test_no_link_when_it_would_not_serve(
    client: Any,
    db_session: Any,
    console_world: dict[str, Any],
    google: CenterAccounts,
    setup: str,
    code: str,
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    if setup == "works":
        await center_connected(w["tenant_id"])
    elif setup == "disconnecting":
        await center_connected(w["tenant_id"], status="disconnecting")
    else:
        google.not_configured = True

    r = await client.post(f"{_base(w)}/center-calendar/link", headers=w["headers"]())

    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == code


async def test_the_partner_disconnects_and_sees_no_client_data(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    missing = await client.delete(f"{_base(w)}/center-calendar", headers=w["headers"]())
    assert missing.status_code == 404

    await center_connected(w["tenant_id"])
    row = await _center(client, _base(w), w["headers"]())
    assert row["status"] == "connected"
    assert row["account"] == "negocio@gmail.com"
    assert row["calendar_name"] is None, "the partner never sees the calendar (097, 11.3)"
    assert row["business_busy"] is False

    refreshed = await client.post(f"{_base(w)}/center-calendar/refresh", headers=w["headers"]())
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["calendar_name"] is None
    assert "ca_centro" not in refreshed.text and "tenant_" not in refreshed.text

    gone = await client.delete(f"{_base(w)}/center-calendar", headers=w["headers"]())
    assert gone.status_code == 204
    assert (await _center(client, _base(w), w["headers"]()))["status"] == "none"
    trail = await _trail(w["tenant_id"], "reservations.center_calendar_disconnected")
    assert trail[0].after_json["account"] == "negocio@gmail.com"
    assert trail[0].actor.startswith("console:")


async def test_refresh_looks_at_google_at_most_every_few_seconds(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    for _ in range(3):
        r = await client.post(f"{_base(w)}/center-calendar/refresh", headers=w["headers"]())
        assert r.status_code == 200
    assert len([c for c in google.calls if c[0] == "read_center"]) == 1


async def test_the_analyst_reads_and_changes_nothing(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    analyst = await add_console_member(db_session, partner_id=w["partner_id"], role="analyst")
    assert (await _center(client, _base(w), analyst["headers"]()))["status"] == "none"
    for method, path in [
        ("POST", "/center-calendar/link"),
        ("DELETE", "/center-calendar/link"),
        ("DELETE", "/center-calendar"),
        ("POST", "/center-calendar/refresh"),
    ]:
        r = await client.request(method, f"{_base(w)}{path}", headers=analyst["headers"]())
        assert r.status_code == 403, (path, r.text)


async def test_the_partner_has_no_list_nor_choice(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    await center_connected(w["tenant_id"])
    listed = await client.get(f"{_base(w)}/center-calendar/calendars", headers=w["headers"]())
    chosen = await client.put(
        f"{_base(w)}/center-calendar", headers=w["headers"](), json={"calendar_id": CENTRO}
    )
    assert listed.status_code in (404, 405)
    assert chosen.status_code in (404, 405)


# ── 5. La página del enlace ─────────────────────────────────────────────────


async def _minted(client: Any, w: dict[str, Any]) -> str:
    r = await client.post(f"{_base(w)}/center-calendar/link", headers=w["headers"]())
    assert r.status_code == 201, r.text
    return _token(r.json()["url"])


async def test_the_owner_connects_and_chooses_on_the_link_page(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    token = await _minted(client, w)

    info = await client.get(f"{PUBLIC}/{token}", headers=_svc())
    assert info.status_code == 200, info.text
    body = info.json()
    assert body["channel"] == "calendar_center"
    assert body["business_name"] == "Client A One"
    assert body.get("staff_name") is None
    assert body["state"] == "valid"

    started = await client.post(f"{PUBLIC}/{token}/calendar/start", headers=_svc())
    assert started.status_code == 200, started.text
    slug = (
        await _rows(w["tenant_id"], "SELECT slug FROM tenants WHERE id = :t", t=w["tenant_id"])
    )[0].slug
    assert google.links[-1]["user_id"] == f"tenant_{slug}_center"
    assert google.links[-1]["callback"].endswith("/connect/calendar?vuelta=1")

    connection = google.links[-1]["connection"]
    google.account(
        connection, "negocio@gmail.com", CENTRO, "lucia@gmail.com", primary="negocio@gmail.com"
    )
    google.state[connection] = "ACTIVE"
    back = await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())
    assert back.status_code == 200, back.text
    got = back.json()
    assert got["status"] == "needs_calendar", "never the primary by itself (5.3)"
    assert got["account"] == "negocio@gmail.com"
    by_id = {c["id"]: c for c in got["calendars"]}
    assert by_id["lucia@gmail.com"]["used_by"] == "Lucía"
    assert by_id[CENTRO]["used_by"] is None

    taken = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "lucia@gmail.com"}
    )
    assert taken.status_code == 409
    assert taken.json()["detail"] == {"code": "calendar_in_use", "used_by": "Lucía"}
    strange = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": "ajeno"}
    )
    assert strange.status_code == 422
    assert strange.json()["detail"]["code"] == "unknown_calendar"

    chosen = await client.put(
        f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": CENTRO}
    )
    assert chosen.status_code == 200, chosen.text
    used = await _trail(w["tenant_id"], "reservations.center_calendar_link_used")
    assert len(used) == 1 and used[0].actor.startswith("link:")
    assert used[0].after_json["account"] == "negocio@gmail.com"
    assert len(await _trail(w["tenant_id"], "reservations.center_calendar_chosen")) == 1
    assert len(await _trail(w["tenant_id"], "reservations.center_calendar_connected")) == 1
    row = await _center(client, _base(w), w["headers"]())
    assert row["status"] == "connected"
    after = (await client.get(f"{PUBLIC}/{token}", headers=_svc())).json()
    assert after["state"] == "used" and after["business_name"] is None
    # 9.4: who did it, never the provider's identity nor the connection.
    trail = await _rows(
        w["tenant_id"],
        "SELECT action, actor, target, after_json::text AS after FROM audit_log "
        "WHERE tenant_id = :t AND action LIKE 'reservations.center_calendar_%'",
        t=w["tenant_id"],
    )
    assert {r.action.removeprefix("reservations.center_calendar_") for r in trail} == {
        "link_created",
        "connected",
        "chosen",
        "link_used",
    }
    for r in trail:
        text = f"{r.actor} {r.target} {r.after}"
        assert connection not in text and f"tenant_{slug}_center" not in text, r.action


async def test_the_page_chooses_only_for_the_connection_it_started(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    token = await _minted(client, w)
    # The client starts its own connection from its console.
    r = await client.post(f"{LITE}/center-calendar/connect", headers=shop["headers"](), json={})
    assert r.status_code == 200, r.text
    connection = google.links[-1]["connection"]
    google.account(connection, "negocio@gmail.com", CENTRO)
    google.state[connection] = "ACTIVE"

    r = await client.put(f"{PUBLIC}/{token}/calendar", headers=_svc(), json={"calendar_id": CENTRO})

    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "calendar_not_started_here"


@pytest.mark.parametrize("state", ["used", "revoked", "expired"])
async def test_a_dead_link_says_its_state_and_nothing_of_the_business(
    client: Any,
    db_session: Any,
    console_world: dict[str, Any],
    google: CenterAccounts,
    state: str,
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    token = await _minted(client, w)
    column = {"used": "consumed_at", "revoked": "revoked_at", "expired": "expires_at"}[state]
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        await session.execute(
            sa.text(f"UPDATE channel_signup_links SET {column} = :at WHERE token_hash = :h"),
            {"at": datetime.now(UTC) - timedelta(minutes=1), "h": links.hash_token(token)},
        )

    for method, path, body in [
        ("POST", "/calendar/start", None),
        ("POST", "/calendar/refresh", None),
        ("PUT", "/calendar", {"calendar_id": CENTRO}),
    ]:
        r = await client.request(method, f"{PUBLIC}/{token}{path}", headers=_svc(), json=body)
        assert r.status_code == 410, (path, r.text)
    info = (await client.get(f"{PUBLIC}/{token}", headers=_svc())).json()
    assert info["state"] == state
    assert info["business_name"] is None
    assert google.links == []


async def test_the_link_page_is_not_tried_too_often(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    token = await _minted(client, w)
    codes = [
        (await client.post(f"{PUBLIC}/{token}/calendar/refresh", headers=_svc())).status_code
        for _ in range(12)
    ]
    assert 429 in codes


# ── 4.5, 6 y 9.1. La consola del cliente ────────────────────────────────────


async def test_the_client_connects_chooses_and_changes_from_its_console(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    h = shop["headers"]
    shared = await client.post(f"{LITE}/center-calendar/connect", headers=h(), json={"share": True})
    assert shared.status_code == 422
    assert shared.json()["detail"]["code"] == "use_calendar_link"

    r = await client.post(f"{LITE}/center-calendar/connect", headers=h(), json={})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "redirect_url": f"https://google.test/auth/{google.links[-1]['connection']}"
    }
    assert google.links[-1]["callback"].endswith("/reservas?tab=settings&calendar_return=center")
    connection = google.links[-1]["connection"]
    google.account(
        connection, "negocio@gmail.com", CENTRO, "otro@group", primary="negocio@gmail.com"
    )
    google.state[connection] = "ACTIVE"
    assert (await client.post(f"{LITE}/center-calendar/refresh", headers=h())).status_code == 200

    listed = await client.get(f"{LITE}/center-calendar/calendars", headers=h())
    assert listed.status_code == 200, listed.text
    assert {c["id"] for c in listed.json()["items"]} == {"negocio@gmail.com", CENTRO, "otro@group"}

    chosen = await client.put(f"{LITE}/center-calendar", headers=h(), json={"calendar_id": CENTRO})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["calendar_name"] == CENTRO
    row = await _center(client, LITE, h())
    assert (row["status"], row["calendar_name"]) == ("connected", CENTRO)
    actor = (await _trail(w["tenant_id"], "reservations.center_calendar_chosen"))[0].actor
    assert actor.startswith("client:")

    # A booking, written; then another calendar: the events to come move.
    made = await client.post(
        f"{LITE}/bookings",
        headers=h(),
        json={
            "date": future_day().isoformat(),
            "time": "10:00",
            "staff_id": str(shop["lucia"]),
            "service_id": str(shop["corte"]),
            "contact": {"name": "Ana", "phone": None},
        },
    )
    assert made.status_code == 201, made.text
    await _pass(w["tenant_id"], google)
    assert google.titles(CENTRO) == ["Corte · Ana (con Lucía)"]
    moved = await client.put(
        f"{LITE}/center-calendar", headers=h(), json={"calendar_id": "otro@group"}
    )
    assert moved.status_code == 200
    await _pass(w["tenant_id"], google)
    assert google.titles(CENTRO) == []
    assert google.titles("otro@group") == ["Corte · Ana (con Lucía)"]

    off = await client.put(f"{LITE}/center-calendar", headers=h(), json={"calendar_id": None})
    assert off.status_code == 200
    assert off.json()["status"] == "none"


async def test_the_client_cannot_take_a_professionals_calendar(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await connected(w["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com")
    await center_connected(w["tenant_id"], calendar_id=None)
    google.account("ca_centro", "negocio@gmail.com", "lucia@gmail.com")

    taken = await client.put(
        f"{LITE}/center-calendar",
        headers=shop["headers"](),
        json={"calendar_id": "lucia@gmail.com"},
    )
    assert taken.status_code == 409
    assert taken.json()["detail"] == {"code": "calendar_in_use", "used_by": "Lucía"}
    strange = await client.put(
        f"{LITE}/center-calendar", headers=shop["headers"](), json={"calendar_id": "ajeno"}
    )
    assert strange.status_code == 422


async def test_the_partner_cannot_use_the_clients_routes(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    w = console_world["a"]
    await _shop(db_session, w)
    r = await client.post(f"{LITE}/center-calendar/link", headers=w["headers"]())
    assert r.status_code == 403


async def test_a_professional_never_gets_the_centers_calendar(
    client: Any, db_session: Any, console_world: dict[str, Any], google: CenterAccounts
) -> None:
    """6.1 and 6.3, the other way: the centre's calendar is not a professional's."""
    w = console_world["a"]
    shop = await _shop(db_session, w)
    await center_connected(w["tenant_id"], calendar_id="negocio@gmail.com")
    r = await client.post(
        f"{LITE}/staff/{shop['lucia']}/calendar/connect", headers=shop["headers"](), json={}
    )
    assert r.status_code == 200, r.text
    connection = google.links[-1]["connection"]
    google.account(connection, "negocio@gmail.com", "lucia@group", primary="negocio@gmail.com")
    google.state[connection] = "ACTIVE"
    await _pass(w["tenant_id"], google)
    staff = (await client.get(f"{LITE}/staff", headers=shop["headers"]())).json()["items"]
    lucia = next(s for s in staff if s["id"] == str(shop["lucia"]))["calendar"]
    assert lucia["status"] == "needs_calendar"
    assert lucia["last_error"] == "calendar_in_use"

    chosen = await client.put(
        f"{LITE}/staff/{shop['lucia']}/calendar",
        headers=shop["headers"](),
        json={"calendar_id": "negocio@gmail.com"},
    )
    assert chosen.status_code == 409
    assert chosen.json()["detail"] == {"code": "calendar_in_use", "used_by": "center"}


# ── T049. Identidades que no se pisan ───────────────────────────────────────


@pytest.mark.parametrize("slug", ["a", "spa-jemma", "center", "a-center", "x1-staff-2", "b-c"])
async def test_the_center_identity_never_matches_another_identity(slug: str) -> None:
    """Un slug válido no lleva guion bajo (``_SLUG_RE``): ``tenant_<slug>_center`` no puede ser
    la identidad del negocio ni la de un profesional, de este cliente o de otro."""
    import re

    from nexus_api.schemas.tenant import _SLUG_RE
    from nexus_api.services.reservations.calendar_sync import staff_user_id
    from nexus_api.services.reservations.center_calendar import center_user_id

    assert _SLUG_RE.match(slug)
    center = center_user_id(slug)
    assert center == f"tenant_{slug}_center"
    # The business's own identity (023) is ``tenant_<slug>``: it would need a slug with «_».
    business = re.fullmatch(r"tenant_(.+)", center)
    assert business is not None and not _SLUG_RE.match(business.group(1))
    # A professional's is ``tenant_<slug>_staff_<uuid>``: never ends in «_center».
    assert not staff_user_id(slug, uuid.uuid4()).endswith("_center")
    for other in ("b", "spa", "a-center-x"):
        assert center_user_id(other) != center or other == slug

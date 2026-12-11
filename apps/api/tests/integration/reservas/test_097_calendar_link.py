"""Spec 097, H3 — the calendar link from both consoles (requisitos 7, 9, 10 y 11).

The partner and the client ask for a 7-day, single-use link and send it to the
professional. The partner can void it and disconnect a calendar, but never chooses
one nor sees the account's calendars (decision 4).
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services.reservations import calendar_sync
from nexus_api.services.reservations.calendar_sync import Busy
from tests.conftest import future_day, make_reservas
from tests.integration.reservas._calendars import connected, set_state
from tests.integration.reservas.test_calendario_por_profesional import Accounts, _pass

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

LITE = "/console/lite/reservas"


def _base(w: dict[str, Any]) -> str:
    return f"/console/clients/{w['ref']}/reservas"


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Accounts:
    fake = Accounts()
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


async def _staff(client: Any, url: str, headers: dict[str, str], staff_id: Any) -> dict[str, Any]:
    items = (await client.get(url, headers=headers)).json()["items"]
    found: dict[str, Any] = next(s for s in items if s["id"] == str(staff_id))
    return found


async def test_both_consoles_mint_and_only_the_last_link_lives(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    partner = await client.post(
        f"{_base(w)}/staff/{shop['lucia']}/calendar/link", headers=w["headers"]()
    )
    assert partner.status_code == 201, partner.text
    assert set(partner.json()) == {"url", "expires_at"}
    assert "/connect/calendar/" in partner.json()["url"]

    lite = await client.post(
        f"{LITE}/staff/{shop['lucia']}/calendar/link", headers=shop["headers"]()
    )
    assert lite.status_code == 201, lite.text
    assert lite.json()["url"] != partner.json()["url"]

    live = await _rows(
        w["tenant_id"],
        "SELECT created_by FROM channel_signup_links WHERE staff_id = :s "
        "AND consumed_at IS NULL AND revoked_at IS NULL",
        s=shop["lucia"],
    )
    assert len(live) == 1 and live[0].created_by.startswith("client:")

    # Both rows show the live link: when it ends and who asked for it.
    row = await _staff(client, f"{_base(w)}/staff", w["headers"](), shop["lucia"])
    assert row["calendar"]["link"]["created_by"] == live[0].created_by
    assert row["calendar"]["link"]["expires_at"] == lite.json()["expires_at"]
    seen = await _staff(client, f"{LITE}/staff", shop["headers"](), shop["lucia"])
    assert seen["calendar"]["link"] == row["calendar"]["link"]

    created = await _trail(w["tenant_id"], "reservations.calendar_link_created")
    assert [r.actor.split(":")[0] for r in created] == ["console", "client"]
    assert created[0].actor == "console:owner-a@example.com"
    replaced = await _trail(w["tenant_id"], "reservations.calendar_link_revoked")
    assert [(r.actor.split(":")[0], r.after_json["reason"]) for r in replaced] == [
        ("client", "replaced")
    ]


async def test_a_working_connection_is_not_replaced_by_a_link(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    url = f"{_base(w)}/staff/{shop['lucia']}/calendar/link"
    await connected(w["tenant_id"], shop["lucia"], calendar_id="cal-l", account="l@gmail.com")
    works = await client.post(url, headers=w["headers"]())
    assert works.status_code == 409, works.text
    assert works.json()["detail"]["code"] == "calendar_already_connected"

    for error in ("auth", "read"):  # needs_reauth, error: a link is the way out
        await set_state(w["tenant_id"], shop["lucia"], last_error=error)
        again = await client.post(url, headers=w["headers"]())
        assert again.status_code == 201, (error, again.text)

    google.not_configured = True
    other = await client.post(
        f"{_base(w)}/staff/{shop['marcos']}/calendar/link", headers=w["headers"]()
    )
    assert other.status_code == 409, other.text
    assert other.json()["detail"]["code"] == "calendar_unavailable"


async def test_voiding_leaves_no_live_link_and_says_who(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    url = f"{_base(w)}/staff/{shop['lucia']}/calendar/link"
    assert (await client.post(url, headers=w["headers"]())).status_code == 201
    gone = await client.delete(url, headers=w["headers"]())
    assert gone.status_code == 204, gone.text
    twice = await client.delete(url, headers=w["headers"]())
    assert twice.status_code == 204, twice.text
    row = await _staff(client, f"{_base(w)}/staff", w["headers"](), shop["lucia"])
    assert row["calendar"]["link"] is None
    revoked = await _trail(w["tenant_id"], "reservations.calendar_link_revoked")
    assert [(r.actor, r.after_json["reason"]) for r in revoked] == [
        ("console:owner-a@example.com", "revoked")
    ]


async def test_the_partner_refreshes_and_disconnects_but_never_chooses(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    base = f"{_base(w)}/staff/{shop['lucia']}"
    await connected(w["tenant_id"], shop["lucia"], calendar_id="cal-l", account="l@gmail.com")
    google.calendars[f"ca_{shop['lucia']}"] = [{"id": "cal-l", "name": "Lucía", "primary": True}]
    google.state[f"ca_{shop['lucia']}"] = "ACTIVE"

    refreshed = await client.post(f"{base}/calendar/refresh", headers=w["headers"]())
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["calendar"]["status"] == "connected"
    assert refreshed.json()["calendar"]["account"] == "l@gmail.com"
    assert "calendars" not in refreshed.json()

    # No list of the account's calendars, no choosing (spec 9.3 and 11.3).
    assert (await client.get(f"{base}/calendars", headers=w["headers"]())).status_code == 404
    choose = await client.put(
        f"{base}/calendar", headers=w["headers"](), json={"calendar_id": "cal-l"}
    )
    assert choose.status_code == 405, choose.text

    off = await client.delete(f"{base}/calendar", headers=w["headers"]())
    assert off.status_code == 204, off.text
    status = await _rows(
        w["tenant_id"],
        "SELECT connection_status FROM reservation_staff_calendars WHERE staff_id = :s",
        s=shop["lucia"],
    )
    assert [r.connection_status for r in status] == ["disconnecting"]
    trail = await _trail(w["tenant_id"], "reservations.calendar_disconnected")
    assert [(r.actor, r.after_json) for r in trail] == [
        ("console:owner-a@example.com", {"staff": "Lucía", "account": "l@gmail.com"})
    ]
    # Nothing left to disconnect.
    nothing = await client.delete(
        f"{_base(w)}/staff/{shop['marcos']}/calendar", headers=w["headers"]()
    )
    assert nothing.status_code == 404, nothing.text


async def test_disconnecting_frees_the_hours_the_calendar_held(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    """The partner's ``DELETE`` does what the lite's ``PUT null`` does (043, 12.8)."""
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    await connected(w["tenant_id"], shop["lucia"], calendar_id="cal-l", account="l@gmail.com")
    start = datetime.combine(future_day(), time(16, 0), tzinfo=ZoneInfo("America/Santiago"))
    google.foreign = [Busy(start, start + timedelta(hours=1), "theirs")]
    await _pass(w["tenant_id"], google)
    held = "SELECT count(*) AS n FROM reservation_busy"
    assert (await _rows(w["tenant_id"], held))[0].n == 1
    off = await client.delete(f"{_base(w)}/staff/{shop['lucia']}/calendar", headers=w["headers"]())
    assert off.status_code == 204, off.text
    assert (await _rows(w["tenant_id"], held))[0].n == 0
    assert google.revoked == [], "its events still need this connection"


async def test_the_lite_connect_no_longer_shares(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    url = f"{LITE}/staff/{shop['lucia']}/calendar/connect"
    shared = await client.post(url, headers=shop["headers"](), json={"share": True})
    assert shared.status_code == 422, shared.text
    assert shared.json()["detail"]["code"] == "use_calendar_link"
    assert google.links == []
    own = await client.post(url, headers=shop["headers"](), json={})
    assert own.status_code == 200, own.text
    assert "/reservas?tab=settings&calendar_return=" in google.links[0]["callback"]


async def test_no_partner_answer_carries_the_providers_identity(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    """T031 (11.2 y 13.1): the account shows, the provider's connection and user never do."""
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    lucia = shop["lucia"]
    await connected(w["tenant_id"], lucia, calendar_id="cal-l", account="l@gmail.com")
    google.calendars[f"ca_{lucia}"] = [{"id": "cal-l", "name": "Lucía", "primary": True}]
    google.state[f"ca_{lucia}"] = "ACTIVE"
    base, headers = _base(w), w["headers"]
    answers = [
        await client.get(f"{base}/staff", headers=headers()),
        await client.get(f"{base}/settings", headers=headers()),
        await client.post(f"{base}/staff/{lucia}/calendar/refresh", headers=headers()),
        await client.post(f"{base}/staff/{shop['marcos']}/calendar/link", headers=headers()),
        await client.get(f"{base}/staff", headers=headers()),
    ]
    for answer in answers:
        assert answer.status_code in (200, 201), answer.text
        assert f"ca_{lucia}" not in answer.text, answer.request.url
        assert f"tenant_x_staff_{lucia}" not in answer.text, answer.request.url
    assert "l@gmail.com" in answers[0].text, "the professional's account does show (11.4)"

"""Spec 097, H1 — the partner sets up the client's team (requisitos 1, 2, 3 y 10).

The routes hang from ``/console/clients/{ref}/reservas`` and do what the client's
console (lite) does, with the partner's member as the actor.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services import channel_signup_links as links
from tests.conftest import add_console_member, future_day, make_reservas
from tests.integration.reservas._calendars import connected
from tests.integration.reservas.test_calendario_por_profesional import Accounts

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

LITE = "/console/lite/reservas"


def _base(w: dict[str, Any]) -> str:
    return f"/console/clients/{w['ref']}/reservas"


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Accounts:
    from nexus_api.services.reservations import calendar_sync

    fake = Accounts()
    monkeypatch.setattr(calendar_sync, "default_gateway", lambda: fake)
    return fake


async def _trail(tenant_id: uuid.UUID, action: str) -> list[Any]:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        rows = await session.execute(
            sa.text(
                "SELECT actor, target, after_json FROM audit_log "
                "WHERE tenant_id = :t AND action = :a ORDER BY created_at"
            ),
            {"t": tenant_id, "a": action},
        )
        return list(rows)


async def _book(client: Any, shop: dict[str, Any], who: str) -> None:
    made = await client.post(
        f"{LITE}/bookings",
        headers=shop["headers"](),
        json={
            "date": future_day().isoformat(),
            "time": "10:00",
            "staff_id": str(shop[who]),
            "service_id": str(shop["corte"]),
            "contact": {"name": "Ana Pérez", "phone": None},
        },
    )
    assert made.status_code == 201, made.text


async def test_the_partner_creates_edits_and_the_client_sees_it(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    base = _base(w)
    key = str(uuid.uuid4())
    body = {"name": "Nora", "hours": {"monday": [{"from": "10:00", "to": "18:00"}]}}
    one = await client.post(
        f"{base}/staff", headers={**w["headers"](), "Idempotency-Key": key}, json=body
    )
    two = await client.post(
        f"{base}/staff", headers={**w["headers"](), "Idempotency-Key": key}, json=body
    )
    assert one.status_code == two.status_code == 201, two.text
    assert one.json() == two.json()
    nora = one.json()["id"]

    edited = await client.patch(
        f"{base}/staff/{nora}", headers=w["headers"](), json={"name": "Nora Díaz"}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["name"] == "Nora Díaz"

    listed = await client.get(f"{base}/staff", headers=w["headers"]())
    assert listed.status_code == 200, listed.text
    assert [s["name"] for s in listed.json()["items"]] == ["Lucía", "Marcos", "Nora Díaz"]

    # The client's console sees what the partner made, and only one Nora.
    seen = (await client.get(f"{LITE}/staff", headers=shop["headers"]())).json()["items"]
    assert [s["name"] for s in seen] == ["Lucía", "Marcos", "Nora Díaz"]

    email = "owner-a@example.com"
    created = await _trail(w["tenant_id"], "reservations.staff_created")
    updated = await _trail(w["tenant_id"], "reservations.staff_updated")
    assert [(r.actor, r.target) for r in created] == [
        (f"console:{email}", f"reservation_staff:{nora}")
    ]
    assert [r.actor for r in updated] == [f"console:{email}"]


async def test_archiving_refuses_live_bookings_and_otherwise_lets_go_of_the_calendar(
    client: Any, db_session: Any, console_world: dict[str, Any], google: Accounts
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    base = _base(w)
    await _book(client, shop, "lucia")
    refused = await client.post(f"{base}/staff/{shop['lucia']}/archive", headers=w["headers"]())
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "live_reservations", "count": 1}

    await connected(w["tenant_id"], shop["marcos"], calendar_id="cal-m", account="m@gmail.com")
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        await links.mint_calendar_link(
            session, tenant_id=w["tenant_id"], staff_id=shop["marcos"], actor="client:x@y.z"
        )
    ok = await client.post(f"{base}/staff/{shop['marcos']}/archive", headers=w["headers"]())
    assert ok.status_code == 204, ok.text

    async with sm() as session, tenant_scoped_session(session, w["tenant_id"]):
        status = await session.scalar(
            sa.text(
                "SELECT connection_status FROM reservation_staff_calendars WHERE staff_id = :s"
            ),
            {"s": shop["marcos"]},
        )
        alive = await session.scalar(
            sa.text(
                "SELECT count(*) FROM channel_signup_links WHERE staff_id = :s "
                "AND consumed_at IS NULL AND revoked_at IS NULL"
            ),
            {"s": shop["marcos"]},
        )
    assert status == "disconnecting"
    assert alive == 0
    archived = await _trail(w["tenant_id"], "reservations.staff_archived")
    off = await _trail(w["tenant_id"], "reservations.calendar_disconnected")
    assert [r.actor for r in archived] == ["console:owner-a@example.com"]
    assert [(r.actor, r.after_json) for r in off] == [
        ("console:owner-a@example.com", {"staff": "Marcos", "account": "m@gmail.com"})
    ]


async def test_the_analyst_only_reads(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    analyst = await add_console_member(db_session, partner_id=w["partner_id"], role="analyst")
    await db_session.commit()
    base = _base(w)
    h = analyst["headers"]
    assert (await client.get(f"{base}/staff", headers=h())).status_code == 200
    for method, path, body in [
        ("POST", "/staff", {"name": "Nora"}),
        ("PATCH", f"/staff/{shop['lucia']}", {"name": "Otra"}),
        ("POST", f"/staff/{shop['lucia']}/archive", None),
    ]:
        r = await client.request(method, base + path, headers=h(), json=body)
        assert r.status_code == 403, (method, path, r.text)


async def test_without_reservas_or_in_tables_mode_the_team_says_why(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    a, b = console_world["a"], console_world["b"]
    off = await client.get(f"{_base(a)}/staff", headers=a["headers"]())
    assert off.status_code == 409
    assert off.json()["detail"]["code"] == "not_configured"
    await make_reservas(
        db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"], mode="capacity"
    )
    tables = await client.post(f"{_base(b)}/staff", headers=b["headers"](), json={"name": "Nora"})
    assert tables.status_code == 409
    assert tables.json()["detail"]["code"] == "wrong_mode"


async def test_a_business_service_takes_only_active_staff_of_this_client(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop = await make_reservas(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    shop_b = await make_reservas(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    services = f"/console/clients/{a['ref']}/business/services"
    h = a["headers"]
    assert (
        await client.post(f"{_base(a)}/staff/{shop['marcos']}/archive", headers=h())
    ).status_code == 204

    async def _revision() -> str:
        got = await client.get(services, headers=h())
        return str(got.json()["revision"])

    body = {
        "name": "Barba",
        "bookable": True,
        "duration_min": 30,
        "price": {"kind": "amount", "amount_minor": 1500},
    }
    for staff in (shop["marcos"], shop_b["lucia"], uuid.uuid4()):
        r = await client.post(
            services,
            headers={**h(), "If-Match": await _revision()},
            json={**body, "staff": [str(staff)]},
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["field"] == "staff"

    made = await client.post(
        services,
        headers={**h(), "If-Match": await _revision()},
        json={**body, "staff": [str(shop["lucia"])]},
    )
    assert made.status_code == 201, made.text
    barba = next(s for s in made.json()["items"] if s["name"] == "Barba")
    assert barba["staff"] == [str(shop["lucia"])]
    assert barba["warnings"] == []

    # Lucía leaves: the service says nobody does it (the client's words, 3.2).
    await client.patch(
        f"{_base(a)}/staff/{shop['lucia']}",
        headers=h(),
        json={
            "hours": {
                d: []
                for d in (
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "sunday",
                )
            }
        },
    )
    after = (await client.get(services, headers=h())).json()["items"]
    barba = next(s for s in after if s["name"] == "Barba")
    assert barba["warnings"] == ["does_not_fit"]

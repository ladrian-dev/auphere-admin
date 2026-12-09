"""Spec 097, H2 — the partner adjusts the client's Reservas settings (requisitos 4, 5 y 6).

Reminders, waitlist, confirmation and notice; in tables mode, capacity and blocks; and
how the Reservas templates stand. The same rules and the same version as the client's
console, with the partner's member as the actor.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from tests.conftest import add_console_member, future_day, make_reservas
from tests.integration.reservas._meta_templates import SIX

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

LITE = "/console/lite/reservas"


def _base(w: dict[str, Any]) -> str:
    return f"/console/clients/{w['ref']}/reservas"


async def _actors(tenant_id: uuid.UUID, action: str) -> list[str]:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        rows = await session.scalars(
            sa.text(
                "SELECT actor FROM audit_log WHERE tenant_id = :t AND action = :a "
                "ORDER BY created_at"
            ),
            {"t": tenant_id, "a": action},
        )
        return list(rows)


async def test_settings_need_the_version_and_keep_the_rules(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    url = f"{_base(w)}/settings"
    h = w["headers"]
    read = await client.get(url, headers=h())
    assert read.status_code == 200, read.text
    version = read.json()["version"]

    change = {"agent": {"min_notice_minutes": 60}}
    blind = await client.patch(url, headers=h(), json=change)
    assert blind.status_code == 428, blind.text
    garbled = await client.patch(url, headers={**h(), "If-Match": "abc"}, json=change)
    assert garbled.status_code == 400, garbled.text
    stale = await client.patch(url, headers={**h(), "If-Match": str(version + 7)}, json=change)
    assert stale.status_code == 412, stale.text
    assert stale.json()["detail"] == {"code": "stale", "version": version}

    for forbidden in ({"mode": "capacity"}, {"capacity_kind": "restaurant"}):
        r = await client.patch(url, headers={**h(), "If-Match": str(version)}, json=forbidden)
        assert r.status_code == 422, (forbidden, r.text)

    wild = await client.patch(
        url,
        headers={**h(), "If-Match": str(version)},
        json={"notices": {"quiet": {"until": 12}}},
    )
    assert wild.status_code == 422, wild.text
    assert wild.json()["detail"]["field"] == "notices.quiet.until"

    ok = await client.patch(url, headers={**h(), "If-Match": str(version)}, json=change)
    assert ok.status_code == 200, ok.text
    assert ok.json()["version"] == version + 1
    assert ok.json()["agent"]["min_notice_minutes"] == 60

    # The client's console sees the partner's change, at the same version.
    seen = (await client.get(f"{LITE}/settings", headers=shop["headers"]())).json()
    assert seen["agent"]["min_notice_minutes"] == 60
    assert seen["version"] == version + 1
    assert await _actors(w["tenant_id"], "reservations.settings_changed") == [
        "console:owner-a@example.com"
    ]


async def test_the_analyst_reads_the_settings_and_changes_nothing(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    analyst = await add_console_member(db_session, partner_id=w["partner_id"], role="analyst")
    await db_session.commit()
    url = f"{_base(w)}/settings"
    read = await client.get(url, headers=analyst["headers"]())
    assert read.status_code == 200, read.text
    r = await client.patch(
        url,
        headers={**analyst["headers"](), "If-Match": str(read.json()["version"])},
        json={"reminder_enabled": False},
    )
    assert r.status_code == 403, r.text


async def test_in_tables_mode_the_partner_blocks_and_unblocks(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    resto = await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], mode="capacity"
    )
    base = _base(w)
    day = future_day().isoformat()
    body = {"date": day, "from": "12:00", "until": "13:00", "label": "Evento privado"}
    key = str(uuid.uuid4())
    one = await client.post(
        f"{base}/blocks", headers={**w["headers"](), "Idempotency-Key": key}, json=body
    )
    two = await client.post(
        f"{base}/blocks", headers={**w["headers"](), "Idempotency-Key": key}, json=body
    )
    assert one.status_code == two.status_code == 201, two.text
    assert one.json()["block"]["id"] == two.json()["block"]["id"]
    block_id = one.json()["block"]["id"]

    listed = await client.get(
        f"{base}/blocks", headers=w["headers"](), params={"from": day, "to": day}
    )
    assert [b["id"] for b in listed.json()["items"]] == [block_id]
    # The client's console sees the same block.
    lite = await client.get(
        f"{LITE}/blocks", headers=resto["headers"](), params={"from": day, "to": day}
    )
    assert [b["id"] for b in lite.json()["items"]] == [block_id]

    gone = await client.post(f"{base}/blocks/{block_id}/remove", headers=w["headers"]())
    assert gone.status_code == 204, gone.text
    after = await client.get(
        f"{base}/blocks", headers=w["headers"](), params={"from": day, "to": day}
    )
    assert after.json()["items"] == []
    assert await _actors(w["tenant_id"], "reservations.block_created") == [
        "console:owner-a@example.com"
    ]
    assert await _actors(w["tenant_id"], "reservations.block_removed") == [
        "console:owner-a@example.com"
    ]

    # Capacity goes through the settings, with the version.
    settings = (await client.get(f"{base}/settings", headers=w["headers"]())).json()
    capacity = await client.patch(
        f"{base}/settings",
        headers={**w["headers"](), "If-Match": str(settings["version"])},
        json={"capacity": {"seats": 30}},
    )
    assert capacity.status_code == 200, capacity.text
    assert capacity.json()["capacity"]["seats"] == 30


async def test_blocks_are_for_tables_mode_only(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    r = await client.post(
        f"{_base(w)}/blocks",
        headers=w["headers"](),
        json={
            "date": future_day().isoformat(),
            "from": "12:00",
            "until": "13:00",
            "label": "x",
        },
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "wrong_mode"


async def test_templates_are_the_reservas_ones_and_say_when_there_is_no_number(
    client: Any, db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    r = await client.get(f"{_base(w)}/templates", headers=w["headers"]())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["whatsapp"] is False
    assert [i["name"] for i in body["items"]] == list(SIX)
    assert {(i["state"], i["why_not_created"]) for i in body["items"]} == {
        ("not_created", "no_whatsapp")
    }


async def test_without_reservas_the_settings_say_so(
    client: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    r = await client.get(f"{_base(w)}/settings", headers=w["headers"]())
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "not_configured"

"""Spec 087 T016 — abrir un ticket desde la consola (historia 1) y desde el Companion."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from structlog.testing import capture_logs

from nexus_api.services.support_tickets.sla import add_business_hours, end_of_next_business_day
from tests.integration.console._support_world import admin_rows, console_ticket, upload

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _ticket(ref: str) -> dict[str, Any]:
    [row] = await admin_rows(
        "SELECT to_jsonb(t) FROM tickets t WHERE ticket_ref = :r",
        r=ref,
    )
    return dict(row[0])


async def test_a_console_ticket_lands_with_its_images_and_context(
    client: Any, console_world: dict[str, Any], storage: Any, mails: list[Any]
) -> None:
    a = console_world["a"]
    ups = [(await upload(client, a["headers"]())).json()["id"] for _ in range(2)]
    with capture_logs() as logs:
        resp = await client.post(
            "/console/support/tickets",
            headers=a["headers"](),
            json=console_ticket(impact="blocking", client_ref=a["ref"], upload_ids=ups),
        )
    assert resp.status_code == 201, resp.text
    out = resp.json()
    assert out["ticket_ref"].startswith("AU-")
    assert (out["kind"], out["status"], out["category"]) == ("bug", "new", None)

    t = await _ticket(out["ticket_ref"])
    assert t["source"] == "console" and t["partner_visible"] is True
    assert t["partner_id"] == str(a["partner_id"]) and t["client_ref"] == a["ref"]
    assert t["impact"] == "blocking" and t["priority"] == "high"
    assert t["opened_by"] == "console:owner-a@example.com"
    assert t["opened_by_name"] == "Owner A"
    assert t["context"]["role"] == "owner", "el rol sale de la sesión"
    assert t["context"]["shell"] == "v2" and t["context"]["failed_request_ids"] == ["req_7f3a91c2"]

    [(opened_at, due)] = await admin_rows(
        "SELECT opened_at, response_due_at FROM tickets WHERE ticket_ref = :r",
        r=out["ticket_ref"],
    )
    assert due == add_business_hours(opened_at, 4)

    attachments = await admin_rows(
        "SELECT message_id FROM ticket_attachments a JOIN tickets t ON t.id = a.ticket_id "
        "WHERE t.ticket_ref = :r",
        r=out["ticket_ref"],
    )
    assert [m for (m,) in attachments] == [None, None]
    assert await admin_rows("SELECT 1 FROM ticket_uploads WHERE id = ANY(:ids)", ids=ups) == []

    assert mails == [], "D6: ningún correo"
    notices = await admin_rows(
        "SELECT kind FROM console_notifications WHERE partner_id = :p AND kind LIKE 'support.%'",
        p=a["partner_id"],
    )
    assert notices == [], "10.5: abrir no avisa a quien abre"
    [line] = [entry for entry in logs if entry["event"] == "console.support.ticket_opened"]
    assert line["partner"] == a["slug"] and line["kind"] == "bug"

    audits = {
        (action, target)
        for action, target in await admin_rows(
            "SELECT action, target FROM audit_log WHERE after_json->>'ticket_ref' = :r",
            r=out["ticket_ref"],
        )
    }
    assert ("ticket.open", f"ticket:{out['ticket_ref']}") in audits
    assert ("console.support.ticket_opened", f"partner:{a['partner_id']}") in audits


@pytest.mark.parametrize(
    ("kind", "impact", "priority", "clock"),
    [("question", None, "normal", "next_day"), ("idea", None, "normal", None)],
)
async def test_the_clock_follows_kind_and_impact(
    client: Any,
    console_world: dict[str, Any],
    storage: Any,
    kind: str,
    impact: str | None,
    priority: str,
    clock: str | None,
) -> None:
    resp = await client.post(
        "/console/support/tickets",
        headers=console_world["a"]["headers"](),
        json=console_ticket(kind=kind, impact=impact),
    )
    assert resp.status_code == 201, resp.text
    [(opened_at, due, prio)] = await admin_rows(
        "SELECT opened_at, response_due_at, priority FROM tickets WHERE ticket_ref = :r",
        r=resp.json()["ticket_ref"],
    )
    assert prio == priority
    assert due == (end_of_next_business_day(opened_at) if clock else None)


async def test_impact_only_for_bugs(client: Any, console_world: dict[str, Any]) -> None:
    resp = await client.post(
        "/console/support/tickets",
        headers=console_world["a"]["headers"](),
        json=console_ticket(kind="idea", impact="blocking"),
    )
    assert resp.status_code == 422


async def test_a_foreign_client_or_ticket_is_the_same_opaque_404(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a, b = console_world["a"], console_world["b"]
    foreign = await client.post(
        "/console/support/tickets", headers=a["headers"](), json=console_ticket(client_ref=b["ref"])
    )
    assert foreign.status_code == 404
    theirs = (
        await client.post("/console/support/tickets", headers=b["headers"](), json=console_ticket())
    ).json()["ticket_ref"]
    for ref in (theirs, "AU-999999"):
        resp = await client.post(
            "/console/support/tickets", headers=a["headers"](), json=console_ticket(related_ref=ref)
        )
        assert resp.status_code == 404, ref
        assert resp.json() == {"detail": "Unknown ticket"}

    mine = (
        await client.post("/console/support/tickets", headers=a["headers"](), json=console_ticket())
    ).json()["ticket_ref"]
    linked = await client.post(
        "/console/support/tickets", headers=a["headers"](), json=console_ticket(related_ref=mine)
    )
    assert linked.status_code == 201
    [(related,)] = await admin_rows(
        "SELECT r.ticket_ref FROM tickets t JOIN tickets r ON r.id = t.related_ticket_id "
        "WHERE t.ticket_ref = :r",
        r=linked.json()["ticket_ref"],
    )
    assert related == mine


async def test_images_are_used_once_and_only_by_whoever_uploaded_them(
    client: Any, console_world: dict[str, Any], db_session: Any, storage: Any
) -> None:
    from tests.conftest import add_console_member

    a = console_world["a"]
    up = (await upload(client, a["headers"]())).json()["id"]
    colleague = await add_console_member(db_session, partner_id=a["partner_id"], role="builder")
    theirs = await client.post(
        "/console/support/tickets",
        headers=colleague["headers"](),
        json=console_ticket(upload_ids=[up]),
    )
    assert theirs.status_code == 409
    assert theirs.json() == {"detail": "upload_not_available"}

    first = await client.post(
        "/console/support/tickets", headers=a["headers"](), json=console_ticket(upload_ids=[up])
    )
    assert first.status_code == 201
    again = await client.post(
        "/console/support/tickets", headers=a["headers"](), json=console_ticket(upload_ids=[up])
    )
    assert again.status_code == 409

    six = await client.post(
        "/console/support/tickets",
        headers=a["headers"](),
        json=console_ticket(upload_ids=[str(uuid.uuid4()) for _ in range(6)]),
    )
    assert six.status_code == 422


async def test_seven_in_a_row_is_429(client: Any, console_world: dict[str, Any]) -> None:
    headers = console_world["a"]["headers"]
    codes = [
        (
            await client.post("/console/support/tickets", headers=headers(), json=console_ticket())
        ).status_code
        for _ in range(7)
    ]
    assert codes[:6] == [201] * 6 and codes[6] == 429


async def test_the_companion_keeps_its_body_and_lands_in_the_same_table(
    client: Any, console_world: dict[str, Any], mails: list[Any]
) -> None:
    a = console_world["a"]
    resp = await client.post(
        "/console/support/tickets",
        headers=a["headers"](),
        json={
            "category": "capability",
            "topic": "connector.shopify",
            "client_ref": a["ref"],
            "need": "Leer los pedidos de Shopify\ncon el estado del envío",
            "checked": ["Conectores activos"],
            "alternative": "Exportar a una hoja",
            "bridge": True,
        },
    )
    assert resp.status_code == 201, resp.text
    out = resp.json()
    assert {"ticket_ref", "category", "topic", "sla", "opened_at"} <= set(out)
    assert (out["category"], out["sla"], out["kind"]) == ("capability", "best_effort", "idea")
    t = await _ticket(out["ticket_ref"])
    assert (t["source"], t["kind"], t["status"]) == ("companion", "idea", "new")
    assert t["title"] == "Leer los pedidos de Shopify"
    assert "Conectores activos" in t["body"] and "Exportar a una hoja" in t["body"]
    assert mails == []

"""Spec 087 T029 — la bandeja y el detalle de trabajo del panel (historia 2).

Sustituye a ``test_admin_tickets.py`` de F4. Las lecturas piden el permiso
``read`` de la spec 079 y las escrituras ``operate`` (admin y qa_operator); toda
llamada dice qué operador la hace (``X-Operator-Id``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.integration.console._support_world import (
    admin_rows,
    console_ticket,
    mails,
    make_operator,
    seed_ticket,
    storage,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]
__all__ = ["mails", "storage"]


@pytest.fixture
async def ops(db_session: Any, admin_headers: dict[str, str]) -> dict[str, Any]:
    laura = await make_operator(db_session, role="admin", name="Laura Pérez")
    diego = await make_operator(db_session, role="qa_operator", name="Diego")
    vera = await make_operator(db_session, role="viewer", name="Vera")
    nameless = await make_operator(db_session, role="admin", name=None)
    gone = await make_operator(db_session, role="admin", name="Ido", disabled=True)

    def h(op: Any) -> dict[str, str]:
        return {**admin_headers, "X-Operator-Id": str(op.id)}

    return {
        "laura": laura,
        "diego": diego,
        "vera": vera,
        "nameless": nameless,
        "gone": gone,
        "h": h,
    }


async def _open(client: Any, world: dict[str, Any], label: str = "a", **over: Any) -> str:
    resp = await client.post(
        "/console/support/tickets", headers=world[label]["headers"](), json=console_ticket(**over)
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["ticket_ref"])


def _refs(resp: Any) -> list[str]:
    assert resp.status_code == 200, resp.text
    return [row["ticket_ref"] for row in resp.json()["items"]]


async def test_views_filters_order_and_counts(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any]
) -> None:
    h = ops["h"](ops["laura"])
    blocking = await _open(client, console_world, impact="blocking", title="Ningún cliente recibe")
    question = await _open(
        client, console_world, "b", kind="question", impact=None, title="¿Se factura?"
    )
    idea = await _open(client, console_world, kind="idea", impact=None, title="Conectar Shopify")
    internal = await seed_ticket(None, visible=False, kind="task", title="Rotar la clave")
    overdue = await seed_ticket(
        console_world["a"]["partner_id"],
        title="Vencido hace rato",
        response_due_at=datetime.now(UTC) - timedelta(hours=2),
    )

    listed = _refs(await client.get("/admin/tickets", headers=h))
    assert listed[0] == overdue, "lo vencido primero"
    assert listed.index(blocking) < listed.index(question) < listed.index(idea)
    assert set(listed) >= {blocking, question, idea, internal, overdue}

    assert internal in _refs(await client.get("/admin/tickets?view=internal", headers=h))
    assert blocking not in _refs(await client.get("/admin/tickets?view=internal", headers=h))
    assert _refs(await client.get("/admin/tickets?kind=idea", headers=h)) == [idea]
    only_b = _refs(
        await client.get(f"/admin/tickets?partner_id={console_world['b']['partner_id']}", headers=h)
    )
    assert only_b == [question]
    assert _refs(await client.get("/admin/tickets?priority=high", headers=h)) == [blocking]
    assert _refs(await client.get(f"/admin/tickets?q={blocking}", headers=h)) == [blocking]
    assert _refs(await client.get("/admin/tickets?q=shopify", headers=h)) == [idea]

    patched = await client.patch(
        f"/admin/tickets/{blocking}",
        headers=h,
        json={"assignee_operator_id": str(ops["laura"].id), "labels": ["whatsapp", "visión"]},
    )
    assert patched.status_code == 200, patched.text
    assert _refs(await client.get("/admin/tickets?view=mine", headers=h)) == [blocking]
    assert blocking not in _refs(await client.get("/admin/tickets?view=unassigned", headers=h))
    assert _refs(await client.get("/admin/tickets?label=whatsapp", headers=h)) == [blocking]

    counts = (await client.get("/admin/tickets/counts", headers=h)).json()
    assert counts["views"]["mine"] == 1
    assert counts["kinds"]["idea"] >= 1
    unassigned_new = await admin_rows(
        "SELECT count(*) FROM tickets WHERE status = 'new' AND assignee_operator_id IS NULL"
    )
    assert counts["nav"] == unassigned_new[0][0]

    extra = await client.get("/admin/tickets?tenant_id=x", headers=h)
    assert extra.status_code == 422

    row = next(
        r
        for r in (await client.get("/admin/tickets", headers=h)).json()["items"]
        if r["ticket_ref"] == internal
    )
    assert row["partner"] is None and row["partner_visible"] is False


async def test_detail_has_everything_the_team_needs(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any], storage: Any
) -> None:
    h = ops["h"](ops["laura"])
    ref = await _open(client, console_world, client_ref=console_world["a"]["ref"])
    await client.post(
        f"/admin/tickets/{ref}/notes", headers=h, json={"body": "Reproducido con HEIC"}
    )
    detail = await client.get(f"/admin/tickets/{ref}", headers=h)
    assert detail.status_code == 200, detail.text
    d = detail.json()
    assert d["ticket_ref"] == ref and d["source"] == "console" and d["priority"] == "normal"
    assert d["context"]["role"] == "owner" and d["context"]["shell"] == "v2"
    assert d["sla"]["state"] == "running"
    kinds = [item["type"] for item in d["timeline"]]
    assert "note" in kinds and "event" in kinds
    note = next(i for i in d["timeline"] if i["type"] == "note")
    assert note["body"] == "Reproducido con HEIC" and note["author_name"] == "Laura"
    card = d["partner_card"]
    assert card["name"] == "Console Partner A" and card["clients"] == 1
    assert set(card["links"]) == {"consumo", "modelos", "conocimiento", "auditoria"}
    assert "statuses" in d and "blocked" in d["statuses"]


async def test_changes_leave_events_and_audit_named_after_the_operator(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any], mails: list[Any]
) -> None:
    h = ops["h"](ops["laura"])
    ref = await _open(client, console_world)
    for body in (
        {"priority": "urgent"},
        {"status": "blocked"},
        {"due_on": "2026-12-15"},
    ):
        resp = await client.patch(f"/admin/tickets/{ref}", headers=h, json=body)
        assert resp.status_code == 200, (body, resp.text)
    events = {
        kind
        for (kind,) in await admin_rows(
            "SELECT e.kind FROM ticket_events e JOIN tickets t ON t.id = e.ticket_id "
            "WHERE t.ticket_ref = :r",
            r=ref,
        )
    }
    assert {"open", "priority", "status", "due"} <= events
    actors = {
        actor
        for (actor,) in await admin_rows(
            "SELECT actor FROM audit_log WHERE target = :t AND action <> 'ticket.open'",
            t=f"ticket:{ref}",
        )
    }
    assert actors == {f"operator:{ops['laura'].email}"}
    bad = await client.patch(f"/admin/tickets/{ref}", headers=h, json={"status": "planned"})
    assert bad.status_code == 409
    assert mails == []


async def test_a_reply_signs_with_a_first_name_and_rings_the_partners_bell(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any], mails: list[Any]
) -> None:
    a = console_world["a"]
    ref = await _open(client, console_world)
    resp = await client.post(
        f"/admin/tickets/{ref}/messages",
        headers=ops["h"](ops["laura"]),
        json={"body": "¿Pasa también con fotos de Android?", "upload_ids": []},
    )
    assert resp.status_code == 201, resp.text
    [(name, first, due)] = await admin_rows(
        "SELECT m.author_name, t.first_response_at, t.response_due_at FROM ticket_messages m "
        "JOIN tickets t ON t.id = m.ticket_id WHERE t.ticket_ref = :r",
        r=ref,
    )
    assert name == "Laura de Auphere" and first is not None and due is None

    bell = (await client.get("/console/notifications", headers=a["headers"]())).json()["items"]
    reply = next(n for n in bell if n["kind"] == "support.reply")
    assert reply["href"] == f"/soporte/{ref}"
    assert reply["data"]["ticket_ref"] == ref

    other = await _open(client, console_world)
    await client.post(
        f"/admin/tickets/{other}/messages",
        headers=ops["h"](ops["nameless"]),
        json={"body": "Mirándolo", "upload_ids": []},
    )
    [(team,)] = await admin_rows(
        "SELECT m.author_name FROM ticket_messages m JOIN tickets t ON t.id = m.ticket_id "
        "WHERE t.ticket_ref = :r",
        r=other,
    )
    assert team == "Equipo de Auphere"
    assert mails == []


async def test_a_hidden_ticket_takes_no_reply_and_writes_on_it_ring_no_bell(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any]
) -> None:
    h = ops["h"](ops["laura"])
    a = console_world["a"]
    hidden = await seed_ticket(a["partner_id"], visible=False, title="Oculto")
    internal = await seed_ticket(None, visible=False, kind="task", title="Interno")
    reply = await client.post(
        f"/admin/tickets/{hidden}/messages", headers=h, json={"body": "hola", "upload_ids": []}
    )
    assert reply.status_code == 409
    for ref in (hidden, internal):
        for body in (
            {"status": "in_progress"},
            {"priority": "high"},
            {"assignee_operator_id": str(ops["diego"].id)},
        ):
            resp = await client.patch(f"/admin/tickets/{ref}", headers=h, json=body)
            assert resp.status_code == 200, (ref, body, resp.text)
    rows = await admin_rows(
        "SELECT kind FROM console_notifications WHERE partner_id = :p AND kind LIKE 'support.%'",
        p=a["partner_id"],
    )
    assert rows == []


async def test_notes_ring_nothing_and_take_no_images(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any]
) -> None:
    h = ops["h"](ops["laura"])
    ref = await _open(client, console_world)
    note = await client.post(f"/admin/tickets/{ref}/notes", headers=h, json={"body": "Solo equipo"})
    assert note.status_code == 201, note.text
    with_images = await client.post(
        f"/admin/tickets/{ref}/notes", headers=h, json={"body": "x", "upload_ids": []}
    )
    assert with_images.status_code == 422
    rows = await admin_rows(
        "SELECT kind FROM console_notifications WHERE partner_id = :p AND kind LIKE 'support.%'",
        p=console_world["a"]["partner_id"],
    )
    assert rows == []


async def test_operators_to_assign_are_the_enabled_ones(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any]
) -> None:
    """Only someone who can act on a ticket can hold it: enabled and with
    ``operate`` (spec 087, clarification on 079 roles). A viewer only looks."""
    h = ops["h"](ops["laura"])
    resp = await client.get("/admin/tickets/operators", headers=h)
    assert resp.status_code == 200
    ids = {row["id"] for row in resp.json()}
    assert str(ops["diego"].id) in ids and str(ops["laura"].id) in ids
    assert str(ops["gone"].id) not in ids
    assert str(ops["vera"].id) not in ids
    ref = await _open(client, console_world)
    to_viewer = await client.patch(
        f"/admin/tickets/{ref}", headers=h, json={"assignee_operator_id": str(ops["vera"].id)}
    )
    assert to_viewer.status_code == 422, to_viewer.text
    created = await client.post(
        "/admin/tickets",
        headers=h,
        json={
            "kind": "task",
            "title": "x",
            "body": "y",
            "partner_visible": False,
            "assignee_operator_id": str(ops["vera"].id),
        },
    )
    assert created.status_code == 422, created.text


async def test_identity_and_the_079_permissions(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any], admin_headers: dict[str, str]
) -> None:
    ref = await _open(client, console_world)
    assert (await client.get("/admin/tickets", headers=admin_headers)).status_code == 400
    assert (await client.get("/admin/tickets", headers=ops["h"](ops["gone"]))).status_code == 400
    viewer = ops["h"](ops["vera"])
    assert (await client.get("/admin/tickets", headers=viewer)).status_code == 200
    assert (await client.get(f"/admin/tickets/{ref}", headers=viewer)).status_code == 200
    writes = [
        ("patch", f"/admin/tickets/{ref}", {"priority": "high"}),
        ("post", f"/admin/tickets/{ref}/messages", {"body": "x", "upload_ids": []}),
        ("post", f"/admin/tickets/{ref}/notes", {"body": "x"}),
        (
            "post",
            "/admin/tickets",
            {"kind": "task", "title": "x", "body": "y", "partner_visible": False},
        ),
    ]
    for method, path, body in writes:
        resp = await getattr(client, method)(path, headers=viewer, json=body)
        assert resp.status_code == 403, (path, resp.text)
    qa = ops["h"](ops["diego"])
    assert (
        await client.patch(f"/admin/tickets/{ref}", headers=qa, json={"priority": "high"})
    ).status_code == 200
    assert (await client.get("/admin/tickets/AU-999999", headers=qa)).status_code == 404


# ── Historia 6: tickets internos y en nombre de un partner (T057) ────────────


async def test_creating_from_the_panel_internal_hidden_and_visible(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any], mails: list[Any]
) -> None:
    a = console_world["a"]
    h = ops["h"](ops["laura"])

    bad = await client.post(
        "/admin/tickets",
        headers=h,
        json={"kind": "task", "title": "x", "body": "y", "partner_visible": True},
    )
    assert bad.status_code == 422, "visible sin partner"

    internal = await client.post(
        "/admin/tickets",
        headers=h,
        json={
            "kind": "task",
            "title": "Rotar la clave de Resend",
            "body": "Antes del 15",
            "due_on": "2026-12-15",
            "assignee_operator_id": str(ops["diego"].id),
        },
    )
    assert internal.status_code == 201, internal.text
    internal_ref = internal.json()["ticket_ref"]
    hidden = (
        await client.post(
            "/admin/tickets",
            headers=h,
            json={
                "kind": "bug",
                "title": "Sobre A, oculto",
                "body": "y",
                "partner_id": str(a["partner_id"]),
                "partner_visible": False,
            },
        )
    ).json()["ticket_ref"]
    visible = (
        await client.post(
            "/admin/tickets",
            headers=h,
            json={
                "kind": "question",
                "title": "Llamó por teléfono",
                "body": "y",
                "partner_id": str(a["partner_id"]),
                "partner_visible": True,
            },
        )
    ).json()["ticket_ref"]

    listed = (
        await client.get("/console/support/tickets?state=open", headers=a["headers"]())
    ).json()["items"]
    by_ref = {i["ticket_ref"]: i for i in listed}
    assert internal_ref not in by_ref and hidden not in by_ref
    assert by_ref[visible]["opened_by"] == {"kind": "auphere", "name": None, "is_me": False}
    for ref in (internal_ref, hidden):
        assert (
            await client.get(f"/console/support/tickets/{ref}", headers=a["headers"]())
        ).status_code == 404
    assert await admin_rows(
        "SELECT kind FROM console_notifications WHERE partner_id = :p AND kind = 'support.opened_by_auphere'",
        p=a["partner_id"],
    ) == [("support.opened_by_auphere",)]

    row = next(
        r
        for r in (await client.get("/admin/tickets?view=internal", headers=h)).json()["items"]
        if r["ticket_ref"] == internal_ref
    )
    assert (
        row["due_on"] == "2026-12-15"
        and row["assignee"]["name"] == "Diego"
        and row["sla"]["state"] == "none"
    )

    shown = await client.patch(
        f"/admin/tickets/{hidden}", headers=h, json={"partner_visible": True}
    )
    assert shown.status_code == 200 and shown.json()["partner_visible"] is True
    assert (
        await client.get(f"/console/support/tickets/{hidden}", headers=a["headers"]())
    ).status_code == 200
    rehide = await client.patch(
        f"/admin/tickets/{hidden}", headers=h, json={"partner_visible": False}
    )
    assert rehide.status_code == 409
    nothing = await client.patch(
        f"/admin/tickets/{internal_ref}", headers=h, json={"partner_visible": True}
    )
    assert nothing.status_code == 422, "sin partner no se puede mostrar"
    assert mails == []


async def test_a_task_comes_only_from_the_panel(client: Any, console_world: dict[str, Any]) -> None:
    resp = await client.post(
        "/console/support/tickets",
        headers=console_world["a"]["headers"](),
        json=console_ticket(kind="task", impact=None),
    )
    assert resp.status_code == 422


# ── Historia 7: las ideas (T059) ──────────────────────────────────────────────


async def test_an_idea_walks_its_own_states_with_no_clock(
    client: Any, console_world: dict[str, Any], ops: dict[str, Any]
) -> None:
    a = console_world["a"]
    h = ops["h"](ops["laura"])
    ref = await _open(client, console_world, kind="idea", impact=None, title="Conectar Shopify")
    detail = (await client.get(f"/admin/tickets/{ref}", headers=h)).json()
    assert detail["sla"]["state"] == "none"
    assert set(detail["statuses"]) == {"new", "under_review", "planned", "shipped", "declined"}

    for status in ("under_review", "planned"):
        assert (
            await client.patch(f"/admin/tickets/{ref}", headers=h, json={"status": status})
        ).status_code == 200
    early = await client.patch(
        f"/admin/tickets/{ref}", headers=h, json={"shipped_url": "https://auphere.com/novedades"}
    )
    assert early.status_code == 422, "el enlace solo con «Disponible»"
    plain = await client.patch(
        f"/admin/tickets/{ref}",
        headers=h,
        json={"status": "shipped", "shipped_url": "http://x.test"},
    )
    assert plain.status_code == 422, "solo https"
    shipped = await client.patch(
        f"/admin/tickets/{ref}",
        headers=h,
        json={"status": "shipped", "shipped_url": "https://auphere.com/novedades/shopify"},
    )
    assert shipped.status_code == 200, shipped.text

    seen = (await client.get(f"/console/support/tickets/{ref}", headers=a["headers"]())).json()
    assert (
        seen["status"] == "shipped"
        and seen["shipped_url"] == "https://auphere.com/novedades/shopify"
    )
    assert not seen["can_resolve"] and not seen["can_close"]
    notices = await admin_rows(
        "SELECT payload->>'status' FROM console_notifications WHERE partner_id = :p AND kind = 'support.idea_status' ORDER BY created_at",
        p=a["partner_id"],
    )
    assert [s for (s,) in notices] == ["under_review", "planned", "shipped"]

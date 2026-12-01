"""Spec 087 T039 — el partner sigue su ticket y contesta (historia 3, requisitos 4 y 5)."""

from __future__ import annotations

from typing import Any

import pytest

from tests.conftest import add_console_member
from tests.integration.console._support_world import (
    admin_rows,
    console_ticket,
    make_operator,
    upload,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.fixture
async def laura(db_session: Any, admin_headers: dict[str, str]) -> dict[str, str]:
    op = await make_operator(db_session, role="admin", name="Laura Pérez")
    return {**admin_headers, "X-Operator-Id": str(op.id)}


async def _open(client: Any, headers: dict[str, str], **over: Any) -> str:
    resp = await client.post(
        "/console/support/tickets", headers=headers, json=console_ticket(**over)
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["ticket_ref"])


async def test_the_list_is_the_whole_teams_with_who_opened_each(
    client: Any, console_world: dict[str, Any], db_session: Any
) -> None:
    a = console_world["a"]
    mine = await _open(client, a["headers"](), title="El agente no lee las fotos")
    colleague = await add_console_member(db_session, partner_id=a["partner_id"], role="builder")
    theirs = await _open(
        client, colleague["headers"](), kind="idea", impact=None, title="Exportar CSV"
    )
    companion = (
        await client.post(
            "/console/support/tickets",
            headers=a["headers"](),
            json={
                "category": "help",
                "topic": "platform.x",
                "need": "Desde el Companion",
                "checked": ["a"],
            },
        )
    ).json()["ticket_ref"]

    resp = await client.get("/console/support/tickets?state=open", headers=a["headers"]())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    by_ref = {i["ticket_ref"]: i for i in body["items"]}
    assert set(by_ref) >= {mine, theirs, companion}
    assert by_ref[mine]["opened_by"] == {"kind": "person", "name": "Owner A", "is_me": True}
    assert by_ref[theirs]["opened_by"]["is_me"] is False
    assert by_ref[companion]["opened_by"]["kind"] == "companion"
    assert body["counts"]["open"] >= 3 and body["counts"]["resolved"] == 0

    found = await client.get("/console/support/tickets?state=open&q=fotos", headers=a["headers"]())
    assert [i["ticket_ref"] for i in found.json()["items"]] == [mine]
    by_ref_q = await client.get(
        f"/console/support/tickets?state=open&q={theirs}", headers=a["headers"]()
    )
    assert [i["ticket_ref"] for i in by_ref_q.json()["items"]] == [theirs]


async def test_unread_is_per_person_and_reading_clears_it(
    client: Any, console_world: dict[str, Any], db_session: Any, laura: dict[str, str]
) -> None:
    a = console_world["a"]
    ref = await _open(client, a["headers"]())
    colleague = await add_console_member(db_session, partner_id=a["partner_id"], role="analyst")
    reply = await client.post(
        f"/admin/tickets/{ref}/messages",
        headers=laura,
        json={"body": "¿Y en Android?", "upload_ids": []},
    )
    assert reply.status_code == 201, reply.text

    for who in (a, colleague):
        assert (await client.get("/console/support/unread", headers=who["headers"]())).json() == {
            "tickets": 1
        }
    row = next(
        i
        for i in (
            await client.get("/console/support/tickets?state=open", headers=a["headers"]())
        ).json()["items"]
        if i["ticket_ref"] == ref
    )
    assert row["unread"] is True and row["last_activity"] == {
        "kind": "reply",
        "by_name": "Laura de Auphere",
        "is_me": False,
    }

    assert (
        await client.post(f"/console/support/tickets/{ref}/read", headers=a["headers"]())
    ).status_code == 204
    assert (await client.get("/console/support/unread", headers=a["headers"]())).json() == {
        "tickets": 0
    }
    assert (await client.get("/console/support/unread", headers=colleague["headers"]())).json() == {
        "tickets": 1
    }

    # The list says «Tú respondiste» to whoever wrote the last reply, and the
    # name to everyone else on the team, as the detail does.
    own = await client.post(
        f"/console/support/tickets/{ref}/messages",
        headers=a["headers"](),
        json={"body": "En Android también.", "upload_ids": []},
    )
    assert own.status_code == 201, own.text

    for who, is_me in ((a, True), (colleague, False)):
        items = (
            await client.get("/console/support/tickets?state=open", headers=who["headers"]())
        ).json()["items"]
        activity = next(i for i in items if i["ticket_ref"] == ref)["last_activity"]
        assert activity["kind"] == "reply" and activity["is_me"] is is_me, activity


async def test_the_detail_shows_what_the_partner_may_see_and_nothing_else(
    client: Any, console_world: dict[str, Any], laura: dict[str, str]
) -> None:
    a = console_world["a"]
    ref = await _open(client, a["headers"]())
    await client.post(f"/admin/tickets/{ref}/notes", headers=laura, json={"body": "solo equipo"})
    await client.patch(
        f"/admin/tickets/{ref}",
        headers=laura,
        json={"status": "blocked", "priority": "urgent", "labels": ["x"]},
    )
    await client.post(
        f"/admin/tickets/{ref}/messages",
        headers=laura,
        json={"body": "Lo miramos", "upload_ids": []},
    )

    resp = await client.get(f"/console/support/tickets/{ref}", headers=a["headers"]())
    assert resp.status_code == 200, resp.text
    d = resp.json()
    for hidden in ("priority", "assignee", "labels", "due_on", "partner_visible", "sla"):
        assert hidden not in d, hidden
    assert d["status"] == "in_progress", "Bloqueado se lee como En curso"
    types = {i["type"] for i in d["timeline"]}
    assert types == {"message", "event"}
    kinds = {i["kind"] for i in d["timeline"] if i["type"] == "event"}
    assert kinds <= {"open", "status", "reminder", "link"}
    assert "solo equipo" not in resp.text
    msg = next(i for i in d["timeline"] if i["type"] == "message")
    assert msg["author_name"] == "Laura de Auphere" and msg["is_me"] is False
    assert d["can_reply"] and d["can_resolve"] and not d["can_close"]


async def test_replying_reopens_what_waited_and_a_final_takes_no_reply(
    client: Any, console_world: dict[str, Any], laura: dict[str, str], storage: Any
) -> None:
    a = console_world["a"]
    ref = await _open(client, a["headers"]())
    await client.patch(
        f"/admin/tickets/{ref}", headers=laura, json={"status": "waiting_on_partner"}
    )
    up = (await upload(client, a["headers"]())).json()["id"]
    resp = await client.post(
        f"/console/support/tickets/{ref}/messages",
        headers=a["headers"](),
        json={"body": "Sí, también en Android", "upload_ids": [up]},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["attachments"][0]["available"] is True
    [(status, due)] = await admin_rows(
        "SELECT status, response_due_at FROM tickets WHERE ticket_ref = :r", r=ref
    )
    assert status == "in_progress" and due is not None, "el reloj vuelve a correr"
    notices = await admin_rows(
        "SELECT kind FROM console_notifications WHERE partner_id = :p AND kind = 'support.reply'",
        p=a["partner_id"],
    )
    assert notices == [], "10.5: lo que hace el partner no le avisa a él"

    await client.patch(f"/admin/tickets/{ref}", headers=laura, json={"status": "closed"})
    closed = await client.post(
        f"/console/support/tickets/{ref}/messages",
        headers=a["headers"](),
        json={"body": "x", "upload_ids": []},
    )
    assert closed.status_code == 409
    assert closed.json() == {"detail": "ticket_closed"}


async def test_the_three_partner_transitions(client: Any, console_world: dict[str, Any]) -> None:
    a = console_world["a"]
    ref = await _open(client, a["headers"]())

    async def act(action: str) -> Any:
        return await client.post(
            f"/console/support/tickets/{ref}/transitions",
            headers=a["headers"](),
            json={"action": action},
        )

    assert (await act("close")).status_code == 409
    resolved = await act("resolve")
    assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"
    assert resolved.json()["can_close"] and resolved.json()["can_reopen"]
    assert resolved.json()["auto_close_on"] is not None
    assert (await act("reopen")).json()["status"] == "in_progress"
    await act("resolve")
    assert (await act("close")).json()["status"] == "closed"
    assert (await act("reopen")).status_code == 409
    idea = await _open(client, a["headers"](), kind="idea", impact=None)
    nope = await client.post(
        f"/console/support/tickets/{idea}/transitions",
        headers=a["headers"](),
        json={"action": "resolve"},
    )
    assert nope.status_code == 409


async def test_an_image_is_served_with_its_session_and_a_purged_one_is_gone(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a = console_world["a"]
    up = (await upload(client, a["headers"]())).json()["id"]
    ref = await _open(client, a["headers"](), upload_ids=[up])
    detail = (await client.get(f"/console/support/tickets/{ref}", headers=a["headers"]())).json()
    [att] = detail["attachments"]
    resp = await client.get(f"/console/support/attachments/{att['id']}", headers=a["headers"]())
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in resp.headers["cache-control"]

    await admin_rows(
        "UPDATE tickets SET attachments_purged_at = now() WHERE ticket_ref = :r RETURNING 1", r=ref
    )
    assert (
        await client.get(f"/console/support/attachments/{att['id']}", headers=a["headers"]())
    ).status_code == 404
    again = (await client.get(f"/console/support/tickets/{ref}", headers=a["headers"]())).json()
    assert again["attachments"][0]["available"] is False


async def test_replies_have_a_pace(
    client: Any, console_world: dict[str, Any], monkeypatch: Any
) -> None:
    """Auditoría de la 087: responder y mover un ticket también tienen ritmo."""
    from nexus_api.config import get_settings

    monkeypatch.setattr(get_settings(), "console_support_replies_per_minute", 2)
    a = console_world["a"]
    ref = await _open(client, a["headers"]())
    codes = [
        (
            await client.post(
                f"/console/support/tickets/{ref}/messages",
                headers=a["headers"](),
                json={"body": f"r{i}", "upload_ids": []},
            )
        ).status_code
        for i in range(3)
    ]
    assert codes == [201, 201, 429]


async def test_unread_holds_for_someone_who_has_read_several_tickets(
    client: Any, console_world: dict[str, Any], laura: dict[str, str]
) -> None:
    """A person who has read two or more tickets still gets a list and a count,
    and each ticket's unread mark follows its own read, not another's
    (found in the 2026-12-01 walkthrough: the list failed once Marta had read two)."""
    a = console_world["a"]
    first = await _open(client, a["headers"]())
    second = await _open(client, a["headers"]())
    for ref in (first, second):
        reply = await client.post(
            f"/admin/tickets/{ref}/messages",
            headers=laura,
            json={"body": "Lo miramos", "upload_ids": []},
        )
        assert reply.status_code == 201, reply.text
        read = await client.post(f"/console/support/tickets/{ref}/read", headers=a["headers"]())
        assert read.status_code == 204

    await client.post(
        f"/admin/tickets/{second}/messages",
        headers=laura,
        json={"body": "Ya está", "upload_ids": []},
    )

    listed = await client.get("/console/support/tickets?state=open", headers=a["headers"]())
    assert listed.status_code == 200, listed.text
    unread = {i["ticket_ref"]: i["unread"] for i in listed.json()["items"]}
    assert unread[first] is False and unread[second] is True
    count = await client.get("/console/support/unread", headers=a["headers"]())
    assert count.status_code == 200 and count.json() == {"tickets": 1}

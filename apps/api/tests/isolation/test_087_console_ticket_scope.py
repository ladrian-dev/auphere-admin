"""Spec 087 (garantía 1; 12.1, 12.2, 12.5, 12.7) — prueba (c) del plan.

Un ticket de otro partner, uno interno, uno oculto y uno que no existe dan,
byte a byte, la misma respuesta en todas las rutas de un ticket. Una persona de
un cliente no llega a Soporte (D3).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.conftest import add_client_member, make_client_access
from tests.integration.console._support_world import admin_rows, console_ticket, seed_ticket, upload

pytestmark = [pytest.mark.asyncio]


async def _attempts(client: Any, headers: Any, ref: str) -> list[tuple[int, str]]:
    """``headers`` is a factory: console tokens are single-use (replay cache)."""
    calls = [
        client.get(f"/console/support/tickets/{ref}", headers=headers()),
        client.post(
            f"/console/support/tickets/{ref}/messages",
            headers=headers(),
            json={"body": "x", "upload_ids": []},
        ),
        client.post(
            f"/console/support/tickets/{ref}/transitions",
            headers=headers(),
            json={"action": "resolve"},
        ),
        client.post(f"/console/support/tickets/{ref}/read", headers=headers()),
    ]
    out = []
    for call in calls:
        resp = await call
        out.append((resp.status_code, resp.text))
    return out


async def test_foreign_internal_hidden_and_missing_look_the_same(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a, b = console_world["a"], console_world["b"]
    up = (await upload(client, b["headers"]())).json()["id"]
    theirs = (
        await client.post(
            "/console/support/tickets", headers=b["headers"](), json=console_ticket(upload_ids=[up])
        )
    ).json()["ticket_ref"]
    internal = await seed_ticket(None, visible=False, kind="task")
    hidden = await seed_ticket(a["partner_id"], visible=False)

    expected = await _attempts(client, a["headers"], "AU-999999")
    assert {code for code, _ in expected} == {404}
    assert {text for _, text in expected} == {'{"detail":"Unknown ticket"}'}
    for ref in (theirs, internal, hidden):
        assert await _attempts(client, a["headers"], ref) == expected, ref

    [(their_attachment,)] = await admin_rows(
        "SELECT a.id FROM ticket_attachments a JOIN tickets t ON t.id = a.ticket_id WHERE t.ticket_ref = :r",
        r=theirs,
    )
    foreign = await client.get(
        f"/console/support/attachments/{their_attachment}", headers=a["headers"]()
    )
    missing = await client.get(
        f"/console/support/attachments/{uuid.uuid4()}", headers=a["headers"]()
    )
    assert (
        (foreign.status_code, foreign.text)
        == (missing.status_code, missing.text)
        == (
            404,
            '{"detail":"Unknown attachment"}',
        )
    )

    listed = (
        await client.get("/console/support/tickets?state=open", headers=a["headers"]())
    ).json()
    refs = {i["ticket_ref"] for i in listed["items"]}
    assert not refs & {theirs, internal, hidden}


async def test_a_clients_person_has_no_soporte(
    client: Any, console_world: dict[str, Any], db_session: Any
) -> None:
    a = console_world["a"]
    await make_client_access(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    person = await add_client_member(
        db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"]
    )
    for method, path, body in (
        ("get", "/console/support/tickets?state=open", None),
        ("get", "/console/support/unread", None),
        ("post", "/console/support/tickets", console_ticket()),
    ):
        resp = await getattr(client, method)(
            path, headers=person["headers"](), **({"json": body} if body else {})
        )
        assert resp.status_code in (401, 403), (path, resp.status_code, resp.text)

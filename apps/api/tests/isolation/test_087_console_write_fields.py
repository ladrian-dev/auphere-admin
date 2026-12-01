"""Spec 087 (garantía 1; 1.8, 12.6): la consola no decide lo que es del equipo.

Pruebas (d) y (e) del plan. Un partner no puede fijar desde su cuerpo la
prioridad, la asignación, la visibilidad, las etiquetas, la fecha límite, su
rol, su persona ni su partner; el contexto tiene claves cerradas; y una imagen
en espera de otro partner no se puede usar ni se revela si existe.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.console._support_world import console_ticket, upload

pytestmark = [pytest.mark.asyncio]

TEAM_ONLY = {
    "priority": "urgent",
    "assignee_operator_id": "00000000-0000-0000-0000-000000000001",
    "labels": ["vip"],
    "due_on": "2026-12-24",
    "partner_visible": False,
    "partner_id": "00000000-0000-0000-0000-000000000002",
    "tenant_id": "00000000-0000-0000-0000-000000000003",
    "role": "owner",
    "user": "someone-else",
    "source": "panel",
    "status": "resolved",
}


@pytest.mark.parametrize(("field", "value"), sorted(TEAM_ONLY.items()))
async def test_a_team_only_field_in_the_body_is_refused(
    client: Any, console_world: dict[str, Any], field: str, value: Any
) -> None:
    resp = await client.post(
        "/console/support/tickets",
        headers=console_world["a"]["headers"](),
        json=console_ticket(**{field: value}),
    )
    assert resp.status_code == 422, field


@pytest.mark.parametrize("key", ["role", "partner", "user", "email", "html"])
async def test_the_context_has_closed_keys(
    client: Any, console_world: dict[str, Any], key: str
) -> None:
    body = console_ticket()
    body["context"][key] = "admin"
    resp = await client.post(
        "/console/support/tickets", headers=console_world["a"]["headers"](), json=body
    )
    assert resp.status_code == 422, key


async def test_another_partners_upload_is_not_available(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a, b = console_world["a"], console_world["b"]
    theirs = (await upload(client, b["headers"]())).json()["id"]
    resp = await client.post(
        "/console/support/tickets",
        headers=a["headers"](),
        json=console_ticket(upload_ids=[theirs]),
    )
    assert resp.status_code == 409
    assert resp.json() == {"detail": "upload_not_available"}
    nope = await client.delete(f"/console/support/uploads/{theirs}", headers=a["headers"]())
    assert nope.status_code == 404

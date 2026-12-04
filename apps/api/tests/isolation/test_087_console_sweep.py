"""Spec 087 (garantía 1; 12.3, 12.5) — prueba (b) del plan: el barrido.

No se prueba una lista de rutas: se barre. Un operador escribe con la cadena
``ZZ-087-SOLO-EQUIPO`` lo que el partner no puede ver por ninguna vía —una
nota interna, el título de un ticket interno y el de uno oculto, etiquetas,
cambios de estado, prioridad y asignación sobre lo oculto— **por el servicio**,
para que también existan los avisos y las filas de auditoría que producen las
escrituras de verdad. Después se pide **cada** ruta GET de la consola con la
sesión del partner dueño, y la cadena no puede aparecer en ninguna respuesta.

Y se comprueba a sí misma: una ruta falsa que devuelve la cadena hace fallar
el barrido, o un barrido que no mira nada pasaría en verde.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.console._support_world import console_ticket, make_operator, seed_ticket
from tests.isolation.test_console_scope import _console_routes, _fill

pytestmark = [pytest.mark.asyncio]

MARK = "ZZ-087-SOLO-EQUIPO"


def _reads() -> list[str]:
    return sorted(
        r.path for r in _console_routes() if "GET" in r.methods and not r.path.endswith("/stream")
    )


async def _seed(
    client: Any, db_session: Any, console_world: dict[str, Any], admin_headers: dict[str, str]
) -> dict[str, Any]:
    a = console_world["a"]
    op = await make_operator(db_session, role="admin", name=f"Laura {MARK}")
    h = {**admin_headers, "X-Operator-Id": str(op.id)}
    visible = (
        await client.post("/console/support/tickets", headers=a["headers"](), json=console_ticket())
    ).json()["ticket_ref"]
    await client.post(f"/admin/tickets/{visible}/notes", headers=h, json={"body": f"nota {MARK}"})
    await client.patch(
        f"/admin/tickets/{visible}",
        headers=h,
        json={"labels": [MARK.lower()[:32]], "assignee_operator_id": str(op.id)},
    )
    hidden = await seed_ticket(a["partner_id"], visible=False, title=f"oculto {MARK}")
    created = await client.post(
        "/admin/tickets",
        headers=h,
        json={"kind": "task", "title": f"interno {MARK}", "body": MARK, "partner_visible": False},
    )
    internal = created.json()["ticket_ref"]
    about_a = await client.post(
        "/admin/tickets",
        headers=h,
        json={
            "kind": "bug",
            "title": f"sobre A {MARK}",
            "body": MARK,
            "partner_id": str(a["partner_id"]),
            "partner_visible": False,
        },
    )
    for ref in (hidden, internal, about_a.json()["ticket_ref"]):
        for body in (
            {"status": "waiting_on_partner"},
            {"priority": "urgent"},
            {"labels": ["oculto"]},
        ):
            resp = await client.patch(f"/admin/tickets/{ref}", headers=h, json=body)
            assert resp.status_code == 200, (ref, body, resp.text)
    return {"ref": a["ref"], "headers": a["headers"], "ids": {"ticket_ref": visible}}


@pytest.mark.parametrize("path", _reads())
async def test_no_console_read_says_what_is_only_the_teams(
    path: str,
    client: Any,
    db_session: Any,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
) -> None:
    world = await _seed(client, db_session, console_world, admin_headers)
    resp = await client.get(
        _fill(path, ref=world["ref"], ids=world["ids"]), headers=world["headers"]()
    )
    assert MARK not in resp.text, f"GET {path} ({resp.status_code}) dice lo que es solo del equipo"
    assert MARK.lower()[:32] not in resp.text


async def test_the_sweep_reaches_the_visible_ticket(
    client: Any, db_session: Any, console_world: dict[str, Any], admin_headers: dict[str, str]
) -> None:
    """Control del control: con el mismo mundo, el detalle del ticket visible
    responde 200 y el barrido sí pasa por él."""
    world = await _seed(client, db_session, console_world, admin_headers)
    assert "/console/support/tickets/{ticket_ref}" in _reads()
    resp = await client.get(
        f"/console/support/tickets/{world['ids']['ticket_ref']}", headers=world["headers"]()
    )
    assert resp.status_code == 200, resp.text


async def test_the_sweep_would_catch_a_leak(client: Any, console_world: dict[str, Any]) -> None:
    """Una ruta que filtrase la cadena se vería: la prueba se prueba a sí misma."""
    from fastapi import APIRouter

    from nexus_api.main import app

    leaky = APIRouter()

    @leaky.get("/console/zz-087-leak")
    async def _leak() -> dict[str, str]:
        return {"title": MARK}

    app.include_router(leaky)
    try:
        assert "/console/zz-087-leak" in _reads()
        resp = await client.get("/console/zz-087-leak", headers=console_world["a"]["headers"]())
        assert MARK in resp.text
    finally:
        app.router.routes[:] = [
            r for r in app.router.routes if getattr(r, "path", "") != "/console/zz-087-leak"
        ]

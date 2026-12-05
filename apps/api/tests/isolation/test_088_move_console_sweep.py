"""Spec 088 T020 — el barrido de la consola tras un traslado (D14, CE-004).

El mundo de ``tests/_move_088.py`` se traslada de A a B y se recorren **todas**
las rutas de la consola, sacadas del router en el momento de la prueba (no una
lista): una ruta montada mañana entra el día que se monta.

- Con ``{ref}``: en A, todos los métodos con la referencia del cliente dan el
  404 opaco de una referencia que no existe; en B, las GET responden.
- Sin ``{ref}``: ninguna GET de A devuelve el ``tenant_id`` del cliente ni sus
  marcas (mensaje, contacto, agente). Las que aceptan la referencia en la query
  la reciben; las que la aceptan en el cuerpo, también, y no dejan nada atado al
  cliente.
- Lo que la spec deja al origen (el apunte, el ticket, el hilo del Companion, el
  aviso de audiencia partner) sigue en A y no cuenta: el oráculo son las marcas
  y el ``tenant_id``, que esos restos no llevan.
- ``/console/lite/*`` con las personas que el cliente tenía: **ninguna ruta las
  deja entrar** tras el traslado, ni con el token web (con el partner de origen o
  con el de destino) ni con el teléfono, y ninguna respuesta lleva una marca
  («Todas fuera, se reinvitan», Luis 2026-12-03; I23). Cuando el destino vuelve a
  invitar a una, entra y ve sus marcas.
- El barrido se comprueba a sí mismo: una ruta falsa que devuelve una marca
  tiene que salir entre los culpables.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import CompanionThread, DeviceClientLink
from nexus_api.main import app
from tests._move_088 import (
    PASSWORD,
    MoveWorld,
    RealPerson,
    add_real_person,
    money_operator,
    move,
    move_world,
    session_alive,
)
from tests.conftest import console_headers, phone_headers
from tests.isolation.test_console_scope import _fill, _minimal_body, _sample

# Rutinas está apagada en main (hotfix 082): sin esto el barrido leería 403 en
# sus rutas antes de llegar a mirar de quién es el cliente.
pytestmark = [
    pytest.mark.isolation,
    pytest.mark.asyncio,
    pytest.mark.usefixtures("routines_reachable"),
]

OPAQUE = {"detail": "Unknown client reference"}
#: Los parámetros de query que llevan la referencia de un cliente.
_REF_PARAMS = {"client", "ref", "client_ref", "external_client_ref"}
#: Las escrituras sin ``{ref}`` que aceptan la referencia en el cuerpo, con un
#: cuerpo válido. El alta (``POST /console/clients``) no está: crear un cliente
#: nuevo con una referencia libre en A es lo que debe hacer.
_BODY_REF_ROUTES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/console/companion/threads"): {"title": "Sobre el cliente"},
    ("POST", "/console/support/tickets"): {
        "kind": "question",
        "title": "Una duda",
        "body": "Sobre un cliente",
    },
    ("POST", "/console/workstation/devices/{device_id}/clients"): {},
}

#: Las GET con ``{ref}`` que en B responden el 404 opaco por diseño, y por qué.
_B_MAY_404 = {
    # La asignación antigua: B cobra de bolsas y no tiene fila en
    # ``partner_allocations`` para el cliente (4.2); sin fila, la ruta da ese 404.
    "/console/clients/{ref}/allocation",
}


def _routes() -> list[APIRoute]:
    """Las de la consola, leídas del router ahora (la ruta falsa incluida)."""
    return [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/console")]


def _secrets(world: MoveWorld) -> dict[str, str]:
    return {
        "message": world.marks.message,
        "contact": world.marks.contact,
        "agent": world.marks.agent,
        "tenant_id": str(world.tenant_id),
    }


def _query(route: APIRoute, ref: str, spec: dict[str, Any]) -> dict[str, str]:
    """Los obligatorios con un valor válido; los de referencia, con la del cliente."""
    op = spec["paths"].get(route.path, {}).get("get") or {}
    components = spec["components"]["schemas"]
    params: dict[str, str] = {}
    for p in op.get("parameters", []):
        if p.get("in") != "query":
            continue
        if p["name"] in _REF_PARAMS:
            params[p["name"]] = ref
        elif p.get("required"):
            params[p["name"]] = _sample(p.get("schema") or {}, components)
    return params


async def _sweep(client: Any, world: MoveWorld) -> tuple[list[str], list[str]]:
    """Los culpables, y lo que B ve con la referencia (el control del oráculo)."""
    spec = app.openapi()
    a, b = world.origin.headers, world.dest.headers  # un token por petición
    secrets = _secrets(world)
    ids = {"device_id": str(world.device_id), "thread_id": str(world.thread_id)}
    offenders: list[str] = []
    seen_in_b: list[str] = []

    for route in _routes():
        for method in sorted(route.methods):
            if route.path.endswith("/stream"):
                continue  # SSE: no termina; lo que emite lo cubren sus suites
            if "{ref}" in route.path:
                body = _minimal_body(route)
                there = await client.request(
                    method, _fill(route.path, ref=world.ref, ids=ids), headers=a(), json=body
                )
                if there.status_code != 404 or there.json() != OPAQUE:
                    offenders.append(f"A {method} {route.path} -> {there.status_code}")
                if method == "GET":
                    here = await client.get(_fill(route.path, ref=world.ref, ids=ids), headers=b())
                    opaque = here.status_code == 404 and here.json() == OPAQUE
                    if opaque and route.path not in _B_MAY_404:
                        offenders.append(f"B {method} {route.path} -> opaque 404")
                    seen_in_b.append(here.text)
                continue
            if method != "GET":
                continue
            resp = await client.get(
                _fill(route.path, ref=world.ref, ids=ids),
                params=_query(route, world.ref, spec),
                headers=a(),
            )
            leaked = sorted(label for label, value in secrets.items() if value in resp.text)
            if leaked:
                offenders.append(f"A GET {route.path} ({resp.status_code}) -> {leaked}")
    return offenders, seen_in_b


async def _moved(client: Any, db_session: AsyncSession, admin_headers: dict[str, str]) -> MoveWorld:
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    return world


async def test_after_the_move_the_origin_reaches_nothing_of_the_client(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await _moved(client, db_session, admin_headers)

    offenders, seen_in_b = await _sweep(client, world)
    assert offenders == []
    # El control del oráculo: las marcas existen y las rutas de B llegan a ellas.
    assert any(world.marks.agent in text for text in seen_in_b)
    listed = await client.get("/console/clients", headers=world.dest.headers())
    assert listed.status_code == 200 and world.ref in listed.text

    # Lo que la spec deja al origen sigue en A (4.3) y no ha contado como fuga.
    tickets = await client.get("/console/support/tickets", headers=world.origin.headers())
    assert tickets.status_code == 200 and world.ref in tickets.text
    threads = await client.get("/console/companion/threads", headers=world.origin.headers())
    assert threads.status_code == 200 and str(world.thread_id) in threads.text


async def test_the_ref_in_a_body_does_not_tie_anything_to_the_client(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await _moved(client, db_session, admin_headers)
    secrets = _secrets(world)
    known = {r.path for r in _routes()}
    for (method, path), body in _BODY_REF_ROUTES.items():
        assert path in known, f"{path} ya no existe: revisa la lista"
        resp = await client.request(
            method,
            path.replace("{device_id}", str(world.device_id)),
            json={**body, "client_ref": world.ref},
            headers=world.origin.headers(),
        )
        leaked = sorted(label for label, value in secrets.items() if value in resp.text)
        assert not leaked, (path, resp.status_code, leaked)

    threads = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(CompanionThread)
        .where(
            CompanionThread.partner_id == world.origin.partner_id,
            CompanionThread.tenant_id == world.tenant_id,
        )
    )
    live_links = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(DeviceClientLink)
        .where(DeviceClientLink.tenant_id == world.tenant_id, DeviceClientLink.removed_at.is_(None))
    )
    await db_session.commit()
    assert threads == 1, "solo el hilo de antes del traslado"
    assert live_links == 0


def _lite_routes() -> list[APIRoute]:
    """Las de la consola lite y la app, leídas del router ahora."""
    return [r for r in _routes() if r.path.startswith("/console/lite")]


async def _people_sweep(client: Any, world: MoveWorld, person: RealPerson) -> list[str]:
    """Cada ruta lite, cada método, con cada credencial que la gente del cliente
    tenía: lo que no responde 401 o 403, o deja ver una marca."""
    secrets = _secrets(world)
    ids = {
        "conversation_id": str(world.conversation_id),
        "contact_id": str(world.customer_id),
        "agent_id": str(world.agent_id),
        "channel_id": str(world.channel_id),
        "phone_id": str(world.phone["phone_id"]),
        "notification_id": str(world.client_notice_id),
    }
    credentials = {
        "web-destino": lambda: world.person_web_headers(world.dest.partner_id),
        "web-origen": lambda: world.person_web_headers(world.origin.partner_id),
        "cuenta-destino": lambda: person.web_headers(world.dest.partner_id),
        "telefono": lambda: phone_headers(world.phone["access_token"]),
        "telefono-cuenta": lambda: phone_headers(person.phone["access_token"]),
    }
    offenders: list[str] = []
    for route in _lite_routes():
        if route.path.endswith("/stream"):
            continue  # SSE: no termina; su puerta es la misma dependencia
        for method in sorted(route.methods):
            for label, headers in credentials.items():
                resp = await client.request(
                    method,
                    _fill(route.path, ref=world.ref, ids=ids),
                    headers=headers(),
                    json=_minimal_body(route) if method != "GET" else None,
                )
                leaked = sorted(k for k, v in secrets.items() if v in resp.text)
                if resp.status_code not in (401, 403) or leaked:
                    offenders.append(
                        f"{label} {method} {route.path} -> {resp.status_code} {leaked}"
                    )
    return offenders


async def test_after_the_move_no_lite_route_lets_the_people_in(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    # El control: antes del traslado, las mismas credenciales entran y ven marcas.
    before = await client.get(
        f"/console/lite/inbox/conversations/{world.conversation_id}/messages",
        headers=person.web_headers(world.origin.partner_id),
    )
    assert before.status_code == 200 and world.marks.message in before.text, before.text

    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    assert await _people_sweep(client, world, person) == []
    assert await session_alive(person.session_token) is False


async def test_invited_again_by_the_destination_the_person_sees_their_things(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200

    invited = await client.post(
        f"/console/clients/{world.ref}/client-members",
        json={"email": person.email},
        headers=world.dest.headers(),
    )
    assert invited.status_code == 201, invited.text
    token = invited.json()["accept_path"].rsplit("/", 1)[-1]
    accepted = await client.post(
        f"/console/invitations/{token}/accept",
        headers=console_headers(user_id="console-bff", partner_id=None, service=True),
        json={"password": PASSWORD},
    )
    assert accepted.status_code == 200, accepted.text

    thread = await client.get(
        f"/console/lite/inbox/conversations/{world.conversation_id}/messages",
        headers=person.web_headers(world.dest.partner_id),
    )
    assert thread.status_code == 200, thread.text
    assert world.marks.message in thread.text
    bell = await client.get(
        "/console/lite/notifications", headers=person.web_headers(world.dest.partner_id)
    )
    assert bell.status_code == 200, bell.text
    assert str(world.client_notice_id) in bell.text


async def test_the_sweep_catches_a_route_that_leaks(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Control del control: una ruta que devuelve una marca sale culpable."""
    world = await _moved(client, db_session, admin_headers)
    path = f"/console/zz088-leak-{uuid.uuid4().hex[:6]}"

    async def leak() -> dict[str, str]:
        return {"note": world.marks.contact}

    app.router.add_api_route(path, leak, methods=["GET"])
    try:
        offenders, _ = await _sweep(client, world)
    finally:
        app.router.routes[:] = [
            r for r in app.router.routes if not (isinstance(r, APIRoute) and r.path == path)
        ]
    assert any(path in line and "contact" in line for line in offenders), offenders

"""Spec 088 T100 — nadie del cliente entra tras el traslado, tampoco por una carrera.

La revisión independiente de T099 (2026-12-03) encontró que ni la invitación ni
la aceptación de una persona del cliente compartían bloqueo con ``move_client``:

- una persona retirada a la que su partner había vuelto a invitar, si aceptaba
  con el traslado en vuelo, quedaba activa con el **destino** sin que el destino
  la invitara (su ``UPDATE`` esperaba a la fila y se aplicaba encima);
- una invitación del origen hecha en la misma ventana se escribía al confirmar
  el traslado, y su correo salía después.

Aquí el traslado se detiene justo después de cerrar a las personas
(``close_everyone``), con todos sus bloqueos tomados, y la otra petición corre
entonces. Al soltarlo, el traslado tiene que ganar: la otra petición ve el
cliente ya trasladado y no deja a nadie dentro. Datos sintéticos.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import ClientInvitation, ClientMembership
from nexus_api.services import client_access
from tests._move_088 import (
    PASSWORD,
    MoveWorld,
    add_real_person,
    money_operator,
    move,
    move_world,
)
from tests.conftest import console_headers

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]

#: Lo que la otra petición tiene para colarse mientras el traslado espera.
_WINDOW_S = 0.5


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


async def _paused_move(
    client: Any,
    headers: dict[str, str],
    world: MoveWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[asyncio.Task[Any], asyncio.Event]:
    """Arranca el traslado y lo deja parado tras ``close_everyone``, dentro de
    su transacción. Devuelve la tarea y el evento que lo suelta."""
    paused, release = asyncio.Event(), asyncio.Event()
    original = client_access.close_everyone

    async def held(session: AsyncSession, tenant_id: uuid.UUID, *, actor: str) -> Any:
        closed = await original(session, tenant_id, actor=actor)
        paused.set()
        await release.wait()
        return closed

    monkeypatch.setattr(client_access, "close_everyone", held)
    task = asyncio.create_task(move(client, headers, world))
    try:
        await asyncio.wait_for(paused.wait(), timeout=30)
    except BaseException:
        release.set()
        task.cancel()
        raise
    return task, release


async def test_a_person_who_accepts_during_the_move_stays_out(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = await move_world(db_session, origin_bags=False)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id, label="carrera"
    )
    # El origen la retira y la vuelve a invitar (criterio 3.7): tiene una fila
    # retirada y una invitación pendiente, como tras un primer traslado.
    revoked = await client.post(
        f"/console/clients/{world.ref}/client-members/{person.membership_id}/revoke",
        headers=world.origin.headers(),
    )
    assert revoked.status_code == 200, revoked.text
    invited = await client.post(
        f"/console/clients/{world.ref}/client-members",
        json={"email": person.email, "name": "Persona 088"},
        headers=world.origin.headers(),
    )
    assert invited.status_code == 201, invited.text
    token = invited.json()["accept_path"].rsplit("/", 1)[-1]
    headers = await money_operator(db_session, admin_headers)
    await db_session.commit()

    moving, release = await _paused_move(client, headers, world, monkeypatch)
    accepting = asyncio.create_task(
        client.post(
            f"/console/invitations/{token}/accept", headers=_svc(), json={"password": PASSWORD}
        )
    )
    await asyncio.sleep(_WINDOW_S)
    release.set()
    moved, accepted = await asyncio.gather(moving, accepting)

    assert moved.status_code == 200, moved.text
    # El traslado anuló la invitación: aceptarla después ya no sirve.
    assert accepted.status_code == 404, accepted.text
    rows = (
        await db_session.execute(
            sa.select(ClientMembership.status, ClientMembership.partner_id).where(
                ClientMembership.user_id == person.user_id
            )
        )
    ).all()
    await db_session.commit()
    assert [(r.status, r.partner_id) for r in rows] == [("revoked", world.dest.partner_id)]
    me = await client.get("/console/lite/me", headers=person.web_headers(world.dest.partner_id))
    assert me.status_code == 403, me.text


async def test_the_origin_cannot_invite_during_the_move(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.commit()
    email = f"tarde-{uuid.uuid4().hex[:6]}@cliente.test"

    moving, release = await _paused_move(client, headers, world, monkeypatch)
    inviting = asyncio.create_task(
        client.post(
            f"/console/clients/{world.ref}/client-members",
            json={"email": email, "name": "Tarde 088"},
            headers=world.origin.headers(),
        )
    )
    await asyncio.sleep(_WINDOW_S)
    release.set()
    moved, invited = await asyncio.gather(moving, inviting)

    assert moved.status_code == 200, moved.text
    # El cliente ya no es del origen: no lo encuentra, y no queda invitación
    # que se pueda aceptar ni correo que salga.
    assert invited.status_code == 404, invited.text
    left = (
        await db_session.scalars(
            sa.select(ClientInvitation.status).where(
                ClientInvitation.tenant_id == world.tenant_id, ClientInvitation.email == email
            )
        )
    ).all()
    await db_session.commit()
    assert left == []


async def test_close_everyone_refuses_an_undeclared_client(db_session: AsyncSession) -> None:
    """``client_phones`` tiene la RLS forzada por tenant: sin el cliente
    declarado, en Aurora cerraría cero teléfonos sin error. Falla en alto."""
    await db_session.commit()
    async with db_session.begin():
        with pytest.raises(RuntimeError, match="declared"):
            await client_access.close_everyone(db_session, uuid.uuid4(), actor="system:test")

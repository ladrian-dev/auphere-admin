"""Lo compartido por las pruebas de rutinas — spec 082.

Un cliente con su agente publicado, y un segundo cliente al lado para que cada
prueba de ámbito tenga a dónde intentar colarse. La fixture vive aquí y no en
un fichero de pruebas porque importarla de otro la dejaba redefinida en cada
sitio que la usa.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.console_auth import PERMISSIONS
from nexus_api.core.tenant_context import tenant_scoped_session


async def make_agent(
    db_session: AsyncSession, tenant_id: uuid.UUID, *, name: str = "Soporte"
) -> str:
    agent_id = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO agents (id, tenant_id, name, lifecycle) VALUES (:a, :t, :n, 'published')"
        ),
        {"a": str(agent_id), "t": str(tenant_id), "n": name},
    )
    await db_session.commit()
    return str(agent_id)


def body(agent_id: str, **over: Any) -> dict[str, Any]:
    return {
        "agent_id": agent_id,
        "name": "Altas de ayer en Notion",
        "instruction": "Revisa la vista «Usuarios» y dime quién se dio de alta ayer.",
        "cadence": "daily",
        "local_time": "09:00",
        "email": False,
        **over,
    }


def url(world: dict[str, Any], tail: str = "") -> str:
    return f"/console/clients/{world['ref']}/schedules{tail}"


async def fund_bag(db_session: AsyncSession, tenant_id: uuid.UUID, partner_id: uuid.UUID) -> None:
    """Una bolsa con dinero dentro.

    Hace falta porque el estado que enseña la consola cruza la rutina con el
    saldo (requisito 8.4): sin bolsa no hay nada que ejecutar, y la lista lo
    dice. Las pruebas de la lista hablan de otra cosa, así que parten de un
    cliente que sí puede ejecutar; la bolsa vacía tiene su prueba aparte.
    """
    async with tenant_scoped_session(db_session, tenant_id):
        await db_session.execute(
            sa.text(
                "INSERT INTO client_wallets (tenant_id, partner_id, currency, balance_micros, "
                "month) VALUES (:t, :p, 'USD', 10000000, date_trunc('month', now())::date) "
                "ON CONFLICT (tenant_id) DO NOTHING"
            ),
            {"t": str(tenant_id), "p": str(partner_id)},
        )
    await db_session.commit()


@pytest.fixture(autouse=True)
def _reachable() -> Iterator[None]:
    """Devuelve el permiso de rutinas mientras dura cada prueba de esta carpeta.

    Rutinas se apagó en main el 2026-12-04 vaciando de roles ``schedules:read``
    y ``schedules:write``, así que en producción ni el dueño alcanza las rutas.
    Estas pruebas entran por ahí, y sin esto leerían 403 en todas partes.

    Se les devuelve el permiso —los mismos roles que ``agents:*``, que es lo que
    tenían— en vez de saltarlas: lo que comprueban sigue siendo cierto y es lo
    que hará falta el día que se encienda. Lo que se apaga es la puerta, no el
    código que hay detrás, y esta carpeta es la que vigila ese código.

    Se cae sola cuando la feature vuelva: entonces la tabla ya tendrá los roles
    y esta fixture no cambiará nada.
    """
    restore = {name: PERMISSIONS[name] for name in ("schedules:read", "schedules:write")}
    PERMISSIONS["schedules:read"] = PERMISSIONS["agents:read"]
    PERMISSIONS["schedules:write"] = PERMISSIONS["agents:write"]
    try:
        yield
    finally:
        PERMISSIONS.update(restore)


@pytest.fixture
async def world(db_session: AsyncSession, console_world: dict[str, Any]) -> dict[str, Any]:
    a = console_world["a"]
    await fund_bag(db_session, a["tenant_id"], a["partner_id"])
    return {
        "ref": a["ref"],
        "tenant_id": a["tenant_id"],
        "partner_id": a["partner_id"],
        "headers": a["headers"],
        "agent_id": await make_agent(db_session, a["tenant_id"]),
        "other_ref": console_world["b"]["ref"],
    }

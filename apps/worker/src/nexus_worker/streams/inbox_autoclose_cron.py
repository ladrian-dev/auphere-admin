"""``inbox-autoclose-cron`` — el cierre por inactividad de la Bandeja (spec 064, requisito 5).

Cada 5 minutos, por cada cliente activo y en su ``tenant_scoped_session``:
resuelve las conversaciones que lleva el agente y que pasaron el plazo que el
cliente eligió sin un mensaje en ningún sentido. La regla —qué se cierra, qué
no, y que sin plazo o sin Bandeja no se hace nada— vive en
``nexus_api.services.inbox_lifecycle`` (``autoclose_tick``); aquí, el bucle, a
quién se recorre y el aviso de tiempo real.

**A quién se recorre.** ``client_access`` lleva RLS FORCE: una consulta sin
acotar no devuelve ninguna fila, sin error. Así que la lista sale de ``tenants``
(sin RLS) y cada cliente se mira en su propia sesión, como en los crons de
Reservas.

**El aviso, después del commit.** La Bandeja abierta vuelve a pedir la
conversación al oír el evento: tiene que leerla ya resuelta. Si la transacción
de un cliente falla, no se avisa de nada suyo, y los demás siguen.

Una conversación resuelta así se comporta como cualquier otra: si el contacto
vuelve a escribir, se reabre y el agente empieza de cero (requisito 4).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
import structlog
from nexus_api.core.periodic import each_tenant, run_periodic
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Tenant, TenantStatus
from nexus_api.services import inbox_lifecycle
from nexus_api.services.inbox_stream import publish_inbox_event
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = structlog.get_logger(__name__)

DEFAULT_TICK_SECONDS = 5 * 60.0


async def active_tenant_ids(sm: async_sessionmaker[AsyncSession]) -> list[uuid.UUID]:
    """Los clientes activos. Si tienen plazo y Bandeja lo dice cada uno en su
    sesión acotada (``autoclose_tick``)."""
    async with sm() as session:
        return list(
            (
                await session.execute(
                    sa.select(Tenant.id)
                    .where(Tenant.status == TenantStatus.ACTIVE)
                    .order_by(Tenant.id)
                )
            ).scalars()
        )


async def _pass(
    sm: Any,
    *,
    redis: Redis | None,
    now: datetime | None = None,
    stop: asyncio.Event | None = None,
) -> dict[str, int]:
    """Una pasada sobre todos los clientes, cada uno con el suyo en los logs. Un
    cliente que falla no para a los demás (``inbox_autoclose_cron.tenant_failed``)."""

    async def one(tenant_id: uuid.UUID) -> dict[str, int]:
        at = now or datetime.now(UTC)
        async with sm() as session, tenant_scoped_session(session, tenant_id):
            closed = await inbox_lifecycle.autoclose_tick(session, tenant_id, at)
        if not closed:
            return {"closed": 0}
        # Ya está confirmado: quien lo oiga leerá la conversación resuelta.
        log.info("inbox_autoclose_cron.tenant", tenant_id=str(tenant_id), closed=len(closed))
        for conversation_id in closed:
            await publish_inbox_event(
                redis,
                tenant_id=tenant_id,
                event="conversation.updated",
                conversation_id=conversation_id,
            )
        return {"closed": len(closed)}

    out: dict[str, int] = await each_tenant(
        "inbox-autoclose-cron", await active_tenant_ids(sm), one, stop=stop
    )
    return out


async def cron_pass(sm: Any, *, redis: Redis | None, now: datetime | None = None) -> int:
    """Una pasada sobre todos los clientes. Devuelve cuántas conversaciones
    cerró. Un cliente que falla no para a los demás."""
    return (await _pass(sm, redis=redis, now=now)).get("closed", 0)


async def run_inbox_autoclose_cron(
    *, stop: asyncio.Event, redis: Redis | None = None, tick_seconds: float = DEFAULT_TICK_SECONDS
) -> None:
    sm = get_sessionmaker()
    await run_periodic(
        "inbox-autoclose-cron", tick_seconds, stop, lambda: _pass(sm, redis=redis, stop=stop)
    )


__all__ = ["DEFAULT_TICK_SECONDS", "active_tenant_ids", "cron_pass", "run_inbox_autoclose_cron"]

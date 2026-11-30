"""La rutina sigue a su agente y a la bolsa — spec 082, T034 (requisitos 8.1 a
8.4 y 15.3).

Una rutina no se para «sola»: se para porque algo de lo que depende dejó de
estar. Y por eso tampoco hay que reanudarla a mano cuando eso vuelve. Lo que la
fila guarda es la **intención del partner**; lo que la pantalla enseña es esa
intención cruzada con el agente y con el saldo.

La distinción que más cuesta y más importa: una pausa que puso una persona no
la deshace el sistema (15.3). Si el agente vuelve, una rutina que el partner
había pausado sigue pausada, porque nadie le dijo que la quisiera de vuelta.
"""

from __future__ import annotations

import uuid
from datetime import time
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Schedule, ScheduleRun
from nexus_api.services.schedules import service
from nexus_api.services.schedules.service import ScheduleInput

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _seed(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id, agent_id = uuid.uuid4(), uuid.uuid4()
    await session.execute(
        sa.text(
            "INSERT INTO tenants (id, name, slug, plan, status, timezone) "
            "VALUES (:t, 'Muna', :s, 'essential', 'active', 'Europe/Madrid')"
        ),
        {"t": str(tenant_id), "s": f"state-{tenant_id.hex[:10]}"},
    )
    await session.execute(
        sa.text(
            "INSERT INTO agents (id, tenant_id, name, lifecycle) "
            "VALUES (:a, :t, 'Soporte', 'published')"
        ),
        {"a": str(agent_id), "t": str(tenant_id)},
    )
    await session.commit()
    return tenant_id, agent_id


async def _make(tenant_id: uuid.UUID, agent_id: uuid.UUID) -> Schedule:
    data = ScheduleInput(
        agent_id=agent_id,
        name="Altas de ayer",
        instruction="Dime cuántos pedidos entraron ayer.",
        cadence="daily",
        local_time=time(9, 0),
    )
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        return await service.create(
            session, tenant_id=tenant_id, data=data, created_by="pedro@auphere.com"
        )


async def _lifecycle(db_session: AsyncSession, agent_id: uuid.UUID, life: str) -> None:
    """Pausa y reanuda el agente **por el camino de verdad**.

    Con un ``UPDATE`` a pelo la prueba pasaría por encima de lo que se quiere
    probar: que al volver el agente vuelven sus rutinas lo hace la reanudación,
    no la fila.
    """
    from nexus_api.db.models import Agent
    from nexus_api.services import agent_states

    tenant_id = await db_session.scalar(sa.select(Agent.tenant_id).where(Agent.id == agent_id))
    assert tenant_id is not None
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        agent = await session.get(Agent, agent_id)
        assert agent is not None
        who = {"by_kind": "person", "by_id": None, "origin": "console", "actor": "pedro"}
        if life == "paused":
            await agent_states.pause(session, agent, reason="manual", **who)  # type: ignore[arg-type]
        else:
            await agent_states.resume(session, agent, **who)  # type: ignore[arg-type]
        await session.commit()


async def _due(db_session: AsyncSession, schedule_id: uuid.UUID) -> None:
    await db_session.execute(
        sa.text("UPDATE schedules SET next_run_at = now() - interval '1 minute' WHERE id = :i"),
        {"i": str(schedule_id)},
    )
    await db_session.commit()


async def _state(
    tenant_id: uuid.UUID, schedule_id: uuid.UUID, **over: Any
) -> tuple[str, str | None]:
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        schedule = await session.get(Schedule, schedule_id)
        assert schedule is not None
        return await service.effective_state(session, schedule, **over)


async def _sweep() -> int:
    from nexus_worker.streams.schedule_dispatch_cron import dispatch_due

    return await dispatch_due()


async def test_an_agent_that_stops_attending_stops_its_routines_and_they_come_back(
    db_session: AsyncSession,
) -> None:
    """Requisitos 8.1 y 8.2: se paran con el motivo escrito, y **vuelven solas**
    cuando el agente vuelve. Nadie tiene que acordarse de reanudarlas."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)

    await _lifecycle(db_session, agent_id, "paused")
    await _due(db_session, made.id)
    assert await _sweep() == 0
    assert await _state(tenant_id, made.id) == ("paused", "agent_unavailable")

    await _lifecycle(db_session, agent_id, "published")
    assert await _state(tenant_id, made.id) == ("active", None)
    await _due(db_session, made.id)
    assert await _sweep() == 1, "vuelve sola, sin que nadie la reanude"
    assert await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(ScheduleRun)
        .where(ScheduleRun.schedule_id == made.id)
    )


async def test_a_manual_pause_survives_the_agent_coming_back(db_session: AsyncSession) -> None:
    """Requisito 15.3: lo que decidió una persona no lo deshace el sistema."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        schedule = await session.get(Schedule, made.id)
        assert schedule is not None
        await service.pause(session, schedule, reason="manual", actor="pedro@auphere.com")
        await session.commit()

    await _lifecycle(db_session, agent_id, "paused")
    await _lifecycle(db_session, agent_id, "published")
    assert await _state(tenant_id, made.id) == ("paused", "manual")

    await _due(db_session, made.id)
    assert await _sweep() == 0, "sigue parada porque la paró una persona"


async def test_an_empty_bag_stops_them_and_the_balance_brings_them_back(
    db_session: AsyncSession,
) -> None:
    """Requisito 8.4: sin saldo no hay rutina, y el motivo lo dice. Al volver el
    saldo vuelven ellas, sin tocarlas: la fila nunca dejó de querer correr."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)

    assert await _state(tenant_id, made.id, bag_empty=True) == ("paused", "no_balance")
    assert await _state(tenant_id, made.id, bag_empty=False) == ("active", None)

    # Y lo guardado sigue siendo lo que el partner quiere, no lo que pasa hoy.
    row = await db_session.scalar(sa.select(Schedule).where(Schedule.id == made.id))
    assert row is not None
    assert (row.state, row.pause_reason) == ("active", None)


async def test_an_archived_routine_ignores_the_agent_entirely(db_session: AsyncSession) -> None:
    """Archivada es archivada: que su agente vuelva no la resucita."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        schedule = await session.get(Schedule, made.id)
        assert schedule is not None
        await service.archive(session, schedule, actor="pedro@auphere.com")
        await session.commit()

    await _lifecycle(db_session, agent_id, "paused")
    assert await _state(tenant_id, made.id) == ("archived", None)
    await _lifecycle(db_session, agent_id, "published")
    assert await _state(tenant_id, made.id, bag_empty=True) == ("archived", None)


async def test_the_pause_of_a_system_stop_is_written_once_and_not_every_tick(
    db_session: AsyncSession,
) -> None:
    """El barrido la pausa la primera vez que se la encuentra sin agente, y
    después ya no tiene nada que hacer con ella: sin próxima, no vence."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)
    await _lifecycle(db_session, agent_id, "paused")
    await _due(db_session, made.id)

    assert await _sweep() == 0
    row = await db_session.scalar(sa.select(Schedule).where(Schedule.id == made.id))
    assert row is not None
    assert (row.state, row.pause_reason, row.next_run_at) == ("paused", "agent_unavailable", None)
    assert await _sweep() == 0

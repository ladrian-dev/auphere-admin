"""La huella de una rutina — spec 082, T038 (requisitos 13.1, 13.2 y 13.3).

Una rutina escribe con las mismas herramientas y el mismo agente que una
conversación. Lo que la distingue no es lo que hizo, sino **quién lo pidió**, y
eso es justo lo que hay que poder leer un mes después.

El alta, la pausa, la reanudación y el archivo dejan su propia fila con la
persona que las hizo: ahí el actor es evidente. Lo que no lo es —y por eso se
estampa desde un solo sitio— es lo que el agente escribe durante la ejecución.
"""

from __future__ import annotations

import uuid
from datetime import time

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.routine_context import RoutineOrigin, routine_context
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog, Schedule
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
        {"t": str(tenant_id), "s": f"audit-{tenant_id.hex[:10]}"},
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


async def _rows(db_session: AsyncSession, tenant_id: uuid.UUID) -> list[AuditLog]:
    return list(
        (
            await db_session.scalars(
                sa.select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id)
                .order_by(AuditLog.created_at)
            )
        ).all()
    )


async def test_the_lifecycle_of_a_routine_is_audited_with_its_person(
    db_session: AsyncSession,
) -> None:
    """Requisito 13.3: el alta, la pausa, la reanudación y el archivo."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)
    # Un paso por transacción: ``created_at`` es ``now()``, la hora de la
    # transacción, así que tres filas de una sola empatan y el orden por
    # ``created_at`` sale al azar.
    steps = (
        lambda session, schedule: service.pause(
            session, schedule, reason="manual", actor="pedro@auphere.com"
        ),
        lambda session, schedule: service.resume(session, schedule, actor="pedro@auphere.com"),
        lambda session, schedule: service.archive(session, schedule, actor="pedro@auphere.com"),
    )
    for step in steps:
        async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
            schedule = await session.get(Schedule, made.id)
            assert schedule is not None
            await step(session, schedule)
            await session.commit()

    rows = await _rows(db_session, tenant_id)
    assert [r.action for r in rows] == [
        "schedule.create",
        "schedule.pause",
        "schedule.resume",
        "schedule.archive",
    ]
    assert {r.actor for r in rows} == {"pedro@auphere.com"}
    assert {r.target for r in rows} == {f"schedule:{made.id}"}


async def test_a_write_made_by_a_routine_says_so(db_session: AsyncSession) -> None:
    """Requisitos 13.1 y 13.2: la misma acción, hecha por una rutina, se
    distingue de la hecha en una conversación, y dice quién la dejó puesta."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)
    run_id = uuid.uuid4()

    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        # Lo que escribiría una herramienta cualquiera dentro del turno.
        with routine_context(
            RoutineOrigin(schedule_id=made.id, created_by=made.created_by, run_id=run_id)
        ):
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor=f"agent:{agent_id}",
                    action="reservation.create",
                    target="connector:quedate",
                    after_json={"reservation_id": "r-1"},
                )
            )
            await session.flush()
        # Y fuera del contexto, la misma acción por el canal.
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor=f"agent:{agent_id}",
                action="reservation.create",
                target="connector:quedate",
                after_json={"reservation_id": "r-2"},
            )
        )
        await session.commit()

    rows = [r for r in await _rows(db_session, tenant_id) if r.action == "reservation.create"]
    by_ref = {str((r.after_json or {}).get("reservation_id")): r for r in rows}
    origin = (by_ref["r-1"].after_json or {}).get("origin")
    assert origin == {
        "kind": "schedule",
        "schedule_id": str(made.id),
        "created_by": "pedro@auphere.com",
        "run_id": str(run_id),
    }
    assert "origin" not in (by_ref["r-2"].after_json or {}), "la conversación no inventa origen"


async def test_the_writer_keeps_its_own_origin_if_it_had_one(db_session: AsyncSession) -> None:
    """Lo que un escritor sabe de sí mismo es más preciso que lo que se deduce
    del contexto, así que no se le pisa."""
    tenant_id, agent_id = await _seed(db_session)
    made = await _make(tenant_id, agent_id)

    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        with routine_context(RoutineOrigin(schedule_id=made.id, created_by=made.created_by)):
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor="system:importer",
                    action="contact.merge",
                    target="contact:1",
                    after_json={"origin": {"kind": "import"}},
                )
            )
        await session.commit()

    row = next(r for r in await _rows(db_session, tenant_id) if r.action == "contact.merge")
    assert (row.after_json or {})["origin"] == {"kind": "import"}

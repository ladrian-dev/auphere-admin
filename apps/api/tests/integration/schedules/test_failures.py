"""Cuando una ejecución falla — spec 082, T032 (requisitos 7.1 a 7.6).

Cuatro reglas, y las cuatro existen porque la alternativa se paga en dinero o
en confianza:

1. un intento que falla lanza otro, hasta tres, y los tres cuelgan de **una
   sola** ejecución: tres filas serían tres respuestas donde hubo una pregunta;
2. no se lanza ningún intento pasada la hora de gracia, queden o no: nadie
   quiere a las dos de la tarde el informe de las nueve;
3. tres **ejecuciones** seguidas fallidas pausan la rutina, y el contador cuenta
   ejecuciones y no intentos: si contara intentos, una sola mañana mala la
   pararía;
4. la que no llegó a empezar a su hora queda ``skipped`` con su motivo, nunca
   tarde y nunca en silencio.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Schedule, ScheduleRun
from nexus_api.db.models.schedule import FAILURES_BEFORE_PAUSE, GRACE, MAX_ATTEMPTS
from nexus_api.services.schedules import runs as runs_service
from nexus_api.services.schedules.service import ScheduleInput, create

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MADRID = "Europe/Madrid"


async def _seed(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id, agent_id = uuid.uuid4(), uuid.uuid4()
    await session.execute(
        sa.text(
            "INSERT INTO tenants (id, name, slug, plan, status, timezone) "
            "VALUES (:t, 'Muna', :s, 'essential', 'active', :tz)"
        ),
        {"t": str(tenant_id), "s": f"fail-{tenant_id.hex[:10]}", "tz": MADRID},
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


async def _schedule(tenant_id: uuid.UUID, agent_id: uuid.UUID) -> Schedule:
    data = ScheduleInput(
        agent_id=agent_id,
        name="Altas de ayer",
        instruction="Dime cuántos pedidos entraron ayer.",
        cadence="daily",
        local_time=time(9, 0),
    )
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        return await create(session, tenant_id=tenant_id, data=data, created_by="pedro@auphere.com")


async def _open(tenant_id: uuid.UUID, schedule_id: uuid.UUID, *, late: timedelta) -> uuid.UUID:
    """Una ejecución abierta para una hora que ya pasó hace ``late``."""
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        schedule = await session.get(Schedule, schedule_id)
        assert schedule is not None
        run = await runs_service.open_run(
            session, schedule=schedule, scheduled_for=datetime.now(UTC) - late
        )
        await session.commit()
        return run.id


async def _attempt_failed(
    tenant_id: uuid.UUID, run_id: uuid.UUID, code: str = "model_failed"
) -> bool:
    """Lo que hace el manejador cuando un intento se le cae: devuelve si queda
    otro por delante."""
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        run = await session.get(ScheduleRun, run_id)
        assert run is not None
        again = await runs_service.retry_or_fail(session, run, error_code=code)
        await session.commit()
        return again


async def _row(db_session: AsyncSession, run_id: uuid.UUID) -> ScheduleRun:
    row = await db_session.scalar(sa.select(ScheduleRun).where(ScheduleRun.id == run_id))
    assert row is not None
    await db_session.refresh(row)
    return row


async def test_a_failed_attempt_launches_another_up_to_three(db_session: AsyncSession) -> None:
    tenant_id, agent_id = await _seed(db_session)
    schedule = await _schedule(tenant_id, agent_id)
    run_id = await _open(tenant_id, schedule.id, late=timedelta(minutes=1))

    assert await _attempt_failed(tenant_id, run_id) is True
    assert (await _row(db_session, run_id)).attempts == 2
    assert await _attempt_failed(tenant_id, run_id) is True
    assert (await _row(db_session, run_id)).attempts == MAX_ATTEMPTS
    # El tercero es el último: no hay un cuarto.
    assert await _attempt_failed(tenant_id, run_id) is False

    row = await _row(db_session, run_id)
    assert (row.status, row.error_code, row.attempts) == ("failed", "model_failed", MAX_ATTEMPTS)
    assert row.finished_at is not None
    # Y los tres intentos colgaron de una sola ejecución.
    assert (
        await db_session.scalar(
            sa.select(sa.func.count())
            .select_from(ScheduleRun)
            .where(ScheduleRun.schedule_id == schedule.id)
        )
        == 1
    )


async def test_no_attempt_is_launched_past_the_grace_window(db_session: AsyncSession) -> None:
    """Requisito 7.6: aunque queden intentos, la hora manda."""
    tenant_id, agent_id = await _seed(db_session)
    schedule = await _schedule(tenant_id, agent_id)
    run_id = await _open(tenant_id, schedule.id, late=GRACE + timedelta(minutes=5))

    assert await _attempt_failed(tenant_id, run_id) is False
    row = await _row(db_session, run_id)
    assert (row.status, row.attempts) == ("failed", 1), "no se gastó un intento de más"
    assert row.error_code == "model_failed"


async def test_three_failed_runs_pause_the_routine_and_attempts_do_not_count(
    db_session: AsyncSession,
) -> None:
    """Requisitos 7.3 y 7.4: el contador cuenta ejecuciones. Si contara
    intentos, una sola mañana mala pararía la rutina."""
    tenant_id, agent_id = await _seed(db_session)
    schedule = await _schedule(tenant_id, agent_id)

    for nth in range(FAILURES_BEFORE_PAUSE):
        run_id = await _open(tenant_id, schedule.id, late=timedelta(minutes=nth + 1))
        while await _attempt_failed(tenant_id, run_id):
            pass
        row = await db_session.scalar(sa.select(Schedule).where(Schedule.id == schedule.id))
        assert row is not None
        await db_session.refresh(row)
        assert row.consecutive_failures == nth + 1, "tres intentos de una ejecución cuentan uno"

    row = await db_session.scalar(sa.select(Schedule).where(Schedule.id == schedule.id))
    assert row is not None
    await db_session.refresh(row)
    assert (row.state, row.pause_reason, row.next_run_at) == ("paused", "failures", None)


async def test_one_good_run_clears_the_counter(db_session: AsyncSession) -> None:
    tenant_id, agent_id = await _seed(db_session)
    schedule = await _schedule(tenant_id, agent_id)
    failed = await _open(tenant_id, schedule.id, late=timedelta(minutes=1))
    while await _attempt_failed(tenant_id, failed):
        pass

    good = await _open(tenant_id, schedule.id, late=timedelta(minutes=2))
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        run = await session.get(ScheduleRun, good)
        assert run is not None
        await runs_service.close(session, run, answer="catorce")
        await session.commit()

    row = await db_session.scalar(sa.select(Schedule).where(Schedule.id == schedule.id))
    assert row is not None
    await db_session.refresh(row)
    assert row.consecutive_failures == 0


async def test_a_run_that_never_started_is_left_skipped(db_session: AsyncSession) -> None:
    """Requisito 7.5: queda dicho que se saltó, y por qué. Sin la fila, el
    partner ve un hueco en el hilo y no sabe si esperar."""
    tenant_id, agent_id = await _seed(db_session)
    schedule = await _schedule(tenant_id, agent_id)
    await db_session.execute(
        sa.text(
            "UPDATE schedules SET next_run_at = now() - :late WHERE id = :i",
        ).bindparams(sa.bindparam("late", type_=sa.Interval)),
        {"i": str(schedule.id), "late": GRACE + timedelta(minutes=30)},
    )
    await db_session.commit()

    from nexus_worker.streams.schedule_dispatch_cron import dispatch_due

    assert await dispatch_due() == 0, "no se ejecuta tarde"

    row = await db_session.scalar(
        sa.select(ScheduleRun).where(ScheduleRun.schedule_id == schedule.id)
    )
    assert row is not None
    assert (row.status, row.error_code) == ("skipped", "too_late")
    assert row.job_id is None, "no se encoló ningún trabajo"
    assert row.finished_at is not None


async def test_a_skipped_run_does_not_pause_the_routine(db_session: AsyncSession) -> None:
    """Saltarse una hora no es fallar: la rutina sigue, con su próxima puesta.
    Si contara como fallo, tres cortes de luz la pararían."""
    tenant_id, agent_id = await _seed(db_session)
    schedule = await _schedule(tenant_id, agent_id)
    run_id = await _open(tenant_id, schedule.id, late=GRACE + timedelta(minutes=30))

    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        run = await session.get(ScheduleRun, run_id)
        assert run is not None
        await runs_service.skip(session, run, reason="too_late")
        await session.commit()

    row = await db_session.scalar(sa.select(Schedule).where(Schedule.id == schedule.id))
    assert row is not None
    await db_session.refresh(row)
    assert (row.consecutive_failures, row.state) == (0, "active")

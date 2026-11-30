"""El aviso del último intento — spec 082, T036 (requisito 10.1).

La campana es lo que hace que una rutina sirva sin entrar a mirarla. Lo que se
prueba aquí es el momento exacto: **el último intento avisa, los anteriores
no**. Avisar en cada intento convertiría una mañana mala en tres avisos del
mismo problema, y no avisar nunca deja al partner creyendo que su informe sigue
en camino.

Esta prueba existe porque el aviso del fallo se quedó una vez sin conectar —el
manejador reintentaba y cerraba bien, y la campana no decía nada— y nada falló:
el catálogo tenía su texto, el enlace estaba puesto, y la pantalla simplemente
no recibía ninguna fila.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ConsoleNotification, Schedule, ScheduleRun
from nexus_api.db.models.schedule import MAX_ATTEMPTS
from nexus_api.services.schedules import runs as runs_service

from .conftest import body as _body
from .conftest import url as _url

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@dataclass
class _Sink:
    async def progress(self, *_a: Any, **_k: Any) -> None:
        return None


def _ctx(tenant_id: uuid.UUID) -> Any:
    """Lo mínimo que el manejador mira: el cliente y el trabajo."""
    from nexus_worker.jobs.registry import JobContext, StartedJob

    return JobContext(
        job=StartedJob(job_id=uuid.uuid4(), tenant_id=tenant_id, kind="schedule_run"),
        _sink=_Sink(),
    )


async def _notices(db_session: AsyncSession) -> list[tuple[str, str, Any]]:
    rows = (
        await db_session.execute(
            sa.select(
                ConsoleNotification.kind,
                ConsoleNotification.severity,
                ConsoleNotification.payload,
            )
            .where(ConsoleNotification.kind.like("schedule.%"))
            .order_by(ConsoleNotification.created_at)
        )
    ).all()
    return [(str(k), str(s), p) for k, s, p in rows]


async def _open(tenant_id: uuid.UUID, schedule_id: uuid.UUID) -> uuid.UUID:
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        schedule = await session.get(Schedule, schedule_id)
        assert schedule is not None
        run = await runs_service.open_run(session, schedule=schedule)
        await session.commit()
        return run.id


async def test_only_the_last_attempt_rings_the_bell(
    client: Any, db_session: AsyncSession, world: dict[str, Any]
) -> None:
    from nexus_worker.jobs.handlers.schedule_run import _fail

    made = (
        await client.post(_url(world), json=_body(world["agent_id"]), headers=world["headers"]())
    ).json()
    run_id = await _open(world["tenant_id"], uuid.UUID(made["id"]))
    ctx = _ctx(world["tenant_id"])

    for _ in range(MAX_ATTEMPTS - 1):
        await _fail(ctx, run_id, "model_failed")
    assert await _notices(db_session) == [], "un intento que reintenta no avisa"

    await _fail(ctx, run_id, "model_failed")

    notices = await _notices(db_session)
    assert [k for k, _s, _p in notices] == ["schedule.run.failed"]
    _kind, severity, payload = notices[0]
    assert severity == "warning"
    assert payload["schedule"] == made["name"]
    assert payload["schedule_id"] == made["id"]
    assert payload["error_code"] == "model_failed"
    # C8: el aviso dice qué pasó, nunca lo que el agente contestó.
    assert "answer" not in payload and "instruction" not in payload

    row = await db_session.scalar(sa.select(ScheduleRun).where(ScheduleRun.id == run_id))
    assert row is not None
    await db_session.refresh(row)
    assert (row.status, row.attempts) == ("failed", MAX_ATTEMPTS)

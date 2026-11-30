"""El historial caduca, lo cobrado no — spec 082, T039 (requisitos 12.2 y 12.3).

Una respuesta de una rutina es contenido del negocio, igual que una
conversación, y se guarda lo mismo que ellas. Lo que se cobró es otra cosa: es
la base de una factura, y una factura no se recorta porque haya pasado un año.

Lo que más caro sale si falla no es que borre de menos, sino que **no borre
nada y no lo diga**: ``schedule_runs`` lleva ``FORCE ROW LEVEL SECURITY``, así
que un barrido sin cliente puesto se iría tan contento sin tocar una fila.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ClientWalletEntry, Schedule, ScheduleRun
from nexus_api.services.schedules import runs as runs_service
from nexus_api.services.schedules.service import ScheduleInput, create
from nexus_api.services.wallet.schedules import ENTRY_KIND, usage_ref_for

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MONTHS = 24


async def _seed(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id, agent_id = uuid.uuid4(), uuid.uuid4()
    await session.execute(
        sa.text(
            "INSERT INTO tenants (id, name, slug, plan, status, timezone) "
            "VALUES (:t, 'Muna', :s, 'essential', 'active', 'Europe/Madrid')"
        ),
        {"t": str(tenant_id), "s": f"keep-{tenant_id.hex[:10]}"},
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


async def _run(tenant_id: uuid.UUID, schedule: Schedule, *, days_ago: int) -> uuid.UUID:
    when = datetime.now(UTC) - timedelta(days=days_ago)
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        row = await session.get(Schedule, schedule.id)
        assert row is not None
        run = await runs_service.open_run(session, schedule=row, scheduled_for=when)
        await runs_service.close(session, run, answer="catorce")
        await session.commit()
        return run.id


async def _world(db_session: AsyncSession) -> tuple[uuid.UUID, Schedule]:
    tenant_id, agent_id = await _seed(db_session)
    data = ScheduleInput(
        agent_id=agent_id,
        name="Altas de ayer",
        instruction="Dime cuántos pedidos entraron ayer.",
        cadence="daily",
        local_time=time(9, 0),
    )
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        schedule = await create(
            session, tenant_id=tenant_id, data=data, created_by="pedro@auphere.com"
        )
    return tenant_id, schedule


async def test_old_runs_go_and_recent_ones_stay(db_session: AsyncSession) -> None:
    from nexus_worker.streams.data_retention_cron import delete_expired_runs

    tenant_id, schedule = await _world(db_session)
    old = await _run(tenant_id, schedule, days_ago=30 * MONTHS + 60)
    recent = await _run(tenant_id, schedule, days_ago=10)

    assert await delete_expired_runs(months=MONTHS) >= 1

    left = set(
        (
            await db_session.scalars(
                sa.select(ScheduleRun.id).where(ScheduleRun.schedule_id == schedule.id)
            )
        ).all()
    )
    assert recent in left
    assert old not in left


async def test_what_was_charged_survives_its_run(db_session: AsyncSession) -> None:
    """Requisito 12.3: el hilo caduca, el asiento no."""
    from nexus_worker.streams.data_retention_cron import delete_expired_runs

    tenant_id, schedule = await _world(db_session)
    old = await _run(tenant_id, schedule, days_ago=30 * MONTHS + 60)
    partner_id = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO partners (id, name, slug, console_enabled, max_clients) "
            "VALUES (:p, 'Agencia', :s, true, 10)"
        ),
        {"p": str(partner_id), "s": f"ret-{partner_id.hex[:8]}"},
    )
    await db_session.commit()
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        await session.execute(
            sa.text(
                "INSERT INTO client_wallets (tenant_id, partner_id, currency, balance_micros, "
                "month) VALUES (:t, :p, 'USD', 1000000, date_trunc('month', now())::date) "
                "ON CONFLICT (tenant_id) DO NOTHING"
            ),
            {"t": str(tenant_id), "p": str(partner_id)},
        )
        await session.execute(
            sa.text(
                "INSERT INTO client_wallet_entries (tenant_id, partner_id, kind, amount_micros, "
                "balance_after_micros, currency, usage_ref) "
                "VALUES (:t, :p, :k, -2000, 998000, 'USD', :ref)"
            ),
            {
                "t": str(tenant_id),
                "p": str(partner_id),
                "k": ENTRY_KIND,
                "ref": usage_ref_for(old),
            },
        )
        await session.commit()

    await delete_expired_runs(months=MONTHS)

    async with tenant_scoped_session(db_session, tenant_id):
        kept = await db_session.scalar(
            sa.select(sa.func.count())
            .select_from(ClientWalletEntry)
            .where(ClientWalletEntry.usage_ref == usage_ref_for(old))
        )
    assert kept == 1, "lo cobrado no se borra con el hilo"


async def test_a_window_of_zero_deletes_nothing(db_session: AsyncSession) -> None:
    """Una perilla mal puesta tiene que producir «no se borró nada»."""
    from nexus_worker.streams.data_retention_cron import delete_expired_runs

    tenant_id, schedule = await _world(db_session)
    old = await _run(tenant_id, schedule, days_ago=30 * MONTHS + 60)

    assert await delete_expired_runs(months=0) == 0
    assert await db_session.scalar(sa.select(ScheduleRun.id).where(ScheduleRun.id == old)) == old

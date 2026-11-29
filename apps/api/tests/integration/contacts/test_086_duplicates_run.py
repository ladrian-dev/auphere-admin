"""Spec 086 (5.6, T050; /cso final) — el recuento de duplicados solo lee.

``duplicates.run`` recorre todos los clientes con la conexión directa. Cada lectura
de un cliente va en una transacción de solo lectura (``SET TRANSACTION READ
ONLY``): si algún día una de ellas escribiera, Postgres la rechaza, el cliente se
registra como fallido y se salta, y no queda nada escrito.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Customer, Tenant, TenantPlan, TenantStatus
from nexus_api.services.contacts import duplicates

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def _tenant_with_duplicates(db_session: AsyncSession) -> uuid.UUID:
    tid = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tid,
            name="Duplicados",
            slug=f"duplicados-{tid.hex[:6]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db_session.commit()
    async with tenant_scoped_session(db_session, tid):
        db_session.add_all(
            [
                Customer(tenant_id=tid, identifier="5215512345678", preferences={}),
                Customer(
                    tenant_id=tid,
                    identifier="17841400000000861",
                    phone="525512345678",
                    preferences={},
                ),
            ]
        )
    await db_session.commit()
    return tid


async def test_run_counts_the_duplicates(db_session: AsyncSession) -> None:
    tid = await _tenant_with_duplicates(db_session)

    counts = await duplicates.run(get_sessionmaker())

    [mine] = [c for c in counts if c.tenant_id == tid]
    assert (mine.groups, mine.contacts) == (1, 2)


async def test_each_tenant_read_cannot_write(db_session: AsyncSession, monkeypatch: Any) -> None:
    tid = await _tenant_with_duplicates(db_session)

    async def _writes(session: AsyncSession) -> tuple[int, int]:
        # Solo las filas de esta prueba: si la guarda fallara, no renombra la base.
        await session.execute(
            sa.update(Customer).where(Customer.tenant_id == tid).values(name="escrito")
        )
        return 1, 2

    monkeypatch.setattr(duplicates, "count_for_tenant", _writes)

    counts = await duplicates.run(get_sessionmaker())

    assert tid not in [c.tenant_id for c in counts]
    async with tenant_scoped_session(db_session, tid):
        names = (await db_session.scalars(sa.select(Customer.name))).all()
    await db_session.commit()
    assert names == [None, None]

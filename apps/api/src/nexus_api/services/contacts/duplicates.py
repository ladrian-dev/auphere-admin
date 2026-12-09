"""Spec 086 (5.6, R11) — cuántos contactos duplicados tiene cada cliente.

BE-2 dejó contactos repetidos: una cita creada a mano con el teléfono de alguien que
ya escribía acababa en un contacto nuevo. Luis decidió (2026-11-29) **contarlos y
dejarlos**: no se unen ni se ocultan, y el resultado no se enseña a los partners.

Un grupo son dos o más contactos de un mismo cliente con el mismo teléfono, también
en sus formas (``identity.phone_forms``: México, ``52``/``521``). El teléfono de una
fila es su ``phone`` o, si no lo tiene, su identificador cuando tiene forma de
teléfono (cifras, con o sin ``+``); un BSUID (con punto) no lo es. Un id de Meta de
Instagram o Messenger son también cifras, pero es único por cliente y no coincide
con un teléfono en la práctica: si alguna vez lo hiciera, el grupo saldría de más,
nunca se uniría nada.

Solo lee: ``count_for_tenant`` corre en una sesión acotada al cliente y ``run``
recorre los clientes de uno en uno.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

import sqlalchemy as sa
import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_api.core.tenant_context import require_current_tenant, tenant_scoped_session
from nexus_api.db.models import Customer, Tenant

from .identity import phone_forms, phone_key

log = structlog.get_logger(__name__)

Row = tuple[uuid.UUID, str | None, str]


def phone_of_row(*, phone: str | None, identifier: str) -> str | None:
    """El teléfono de un contacto para agruparlo: el guardado o, si no hay, el
    identificador con forma de teléfono. Nunca un BSUID."""
    if phone:
        return phone_key(phone)
    candidate = identifier[1:] if identifier.startswith("+") else identifier
    if not candidate.isdigit():
        return None
    return phone_key(candidate)


def _group_key(digits: str) -> str:
    """La misma clave para todas las formas de un número."""
    return min(phone_forms(digits))


def duplicate_groups(rows: Iterable[Row]) -> dict[str, list[uuid.UUID]]:
    """Los grupos de más de un contacto por teléfono, en el orden en que llegan las
    filas. Pura: no lee ni escribe."""
    groups: dict[str, list[uuid.UUID]] = {}
    for customer_id, phone, identifier in rows:
        digits = phone_of_row(phone=phone, identifier=identifier)
        if digits is None:
            continue
        groups.setdefault(_group_key(digits), []).append(customer_id)
    return {key: ids for key, ids in groups.items() if len(ids) > 1}


@dataclass(frozen=True)
class TenantCount:
    tenant_id: uuid.UUID
    slug: str
    groups: int
    contacts: int


async def count_for_tenant(session: AsyncSession) -> tuple[int, int]:
    """Los grupos y los contactos en grupos del cliente del contexto."""
    tenant_id = require_current_tenant()
    rows = (
        await session.execute(
            sa.select(Customer.id, Customer.phone, Customer.identifier)
            .where(Customer.tenant_id == tenant_id)
            .order_by(Customer.created_at, Customer.id)
        )
    ).all()
    groups = duplicate_groups((r[0], r[1], r[2]) for r in rows)
    return len(groups), sum(len(ids) for ids in groups.values())


_READ_ONLY = sa.text("SET TRANSACTION READ ONLY")


async def run(factory: async_sessionmaker[AsyncSession]) -> list[TenantCount]:
    """Todos los clientes, de uno en uno, sin escribir nada: cada transacción es de
    solo lectura y Postgres rechaza lo que escriba (/cso final). Un cliente que
    falla se registra y se salta."""
    async with factory() as session, session.begin():
        await session.execute(_READ_ONLY)
        tenants = (
            await session.execute(
                sa.select(Tenant.id, Tenant.slug).order_by(Tenant.created_at, Tenant.id)
            )
        ).all()
    out: list[TenantCount] = []
    for tenant_id, slug in tenants:
        try:
            async with factory() as session, tenant_scoped_session(session, tenant_id):
                await session.execute(_READ_ONLY)
                groups, contacts = await count_for_tenant(session)
        except Exception as exc:
            log.error(
                "contacts.duplicates.tenant_failed",
                tenant_id=str(tenant_id),
                error_kind=type(exc).__name__,
            )
            continue
        if groups:
            out.append(TenantCount(tenant_id, slug, groups, contacts))
    return out


__all__ = ["TenantCount", "count_for_tenant", "duplicate_groups", "phone_of_row", "run"]

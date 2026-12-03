"""Spec 091, T032 — el paso de despliegue único: recompilar los negocios en 12 h (research D13).

Al desplegar la 091, ``business_profiles.time_format`` es ``NULL`` en todos los
negocios, así que los de los 23 países de 12 h (research D1) pasan a decir sus
horas en 12 h. El agente lo recibe en cada turno (``now_note``), pero el horario
de su prompt compilado sigue en 24 h hasta que algo lo recompile. Esto lo hace una
vez, como cualquier cambio de la ficha (``services/business/writes.py``):

- por cada negocio cuyo formato efectivo es «12h»
  (``business_clock(country, chosen=time_format)``), bajo su contexto y su RLS;
- ``bump_content_rev`` + ``recompile_active_versions``: reescribe la versión
  activa en su sitio, **sin versión nueva y sin pasada de pruebas**, y avisa al
  worker después de confirmar;
- cada negocio en su transacción: uno que falla se deshace solo y se cuenta; los
  demás siguen.

``--dry-run`` no escribe nada: lista negocio, país, partner y agentes, y marca los
agentes cuyas instrucciones piden otro formato de hora (la regla de la revisión,
``compiler.format_asked``). Es la lista con la que Luis avisa a esos partners
(T078). Corre también **antes** de la migración 0249 (contra prod, antes de
fusionar): sin la columna ``time_format`` nadie ha elegido formato y cuenta solo
el país. El paso de verdad se niega a correr sin la migración.

Va a la base DIRECTA, como Alembic y ``pass_booking_to_reservas.py``. Uso::

    uv run --directory apps/api python scripts/recompile_12h.py --dry-run
    uv run --directory apps/api python scripts/recompile_12h.py

Se puede repetir: un negocio ya recompilado sube su ``content_rev`` y su prompt no
cambia, así que el worker no recibe aviso.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
import structlog
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import (
    Agent,
    AgentConfig,
    AgentConfigStatus,
    AgentStatus,
    Partner,
    PartnerTenant,
    Tenant,
)
from nexus_api.db.models.business import BusinessProfile
from nexus_api.services.agent_spec.compiler import format_asked, format_requests
from nexus_api.services.agent_spec.schema import AgentSpec
from nexus_api.services.business import compilation
from nexus_api.services.business.profile import ClockFormat, business_clock
from nexus_api.services.business.sections import bump_content_rev

log = structlog.get_logger(__name__)

#: El formato al que pasan los negocios que recompila este paso.
TWELVE: ClockFormat = "12h"


class MigrationMissing(RuntimeError):
    """El paso de verdad necesita ``business_profiles.time_format`` (migración 0249)."""


@dataclass(frozen=True)
class AgentLine:
    agent_id: uuid.UUID
    name: str
    version: int
    #: Las frases de sus instrucciones que piden otro formato de hora (vacío: ninguna).
    marks: tuple[str, ...] = ()


@dataclass
class BusinessLine:
    tenant_id: uuid.UUID
    name: str
    country: str | None
    partner: str | None
    agents: list[AgentLine] = field(default_factory=list)


@dataclass
class Report:
    dry_run: bool
    businesses: list[BusinessLine] = field(default_factory=list)
    failed: list[uuid.UUID] = field(default_factory=list)


async def has_time_format(session: AsyncSession) -> bool:
    """¿Existe ya ``business_profiles.time_format``? (la migración 0249)."""
    found = await session.scalar(
        sa.text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'business_profiles' "
            "AND column_name = 'time_format'"
        )
    )
    return found is not None


async def _tenants(session: AsyncSession) -> list[tuple[uuid.UUID, str, str | None]]:
    """Todos los negocios, con el nombre de su partner (``tenants.partner_id`` o
    ``partner_tenants``). ``tenants``, ``partner_tenants`` y ``partners`` no son
    tablas de un cliente: se leen sin contexto, como ``auto_pass.run``."""
    partner_id = sa.func.coalesce(Tenant.partner_id, PartnerTenant.partner_id)
    rows = await session.execute(
        sa.select(Tenant.id, Tenant.name, Partner.name)
        .outerjoin(PartnerTenant, PartnerTenant.tenant_id == Tenant.id)
        .outerjoin(Partner, Partner.id == partner_id)
        .order_by(Tenant.created_at, Tenant.id)
    )
    seen: dict[uuid.UUID, tuple[uuid.UUID, str, str | None]] = {}
    for tenant_id, name, partner in rows.tuples().all():
        if tenant_id not in seen or seen[tenant_id][2] is None:
            seen[tenant_id] = (tenant_id, name, partner)
    return list(seen.values())


async def _clock_of(
    session: AsyncSession, tenant_id: uuid.UUID, *, with_choice: bool
) -> tuple[str | None, ClockFormat]:
    """El país y el formato efectivo del negocio del contexto. Sin la columna, solo
    el país (nadie ha elegido aún)."""
    if with_choice:
        row = (
            await session.execute(
                sa.select(BusinessProfile.country, BusinessProfile.time_format).where(
                    BusinessProfile.tenant_id == tenant_id
                )
            )
        ).first()
        country, chosen = (row[0], row[1]) if row is not None else (None, None)
    else:
        country = await session.scalar(
            sa.select(BusinessProfile.country).where(BusinessProfile.tenant_id == tenant_id)
        )
        chosen = None
    return country, business_clock(country, chosen=chosen)


def _marks(spec: dict[str, Any] | None, prompt: str, clock: ClockFormat) -> tuple[str, ...]:
    """Lo que piden otro formato en las instrucciones del agente: por su AgentSpec si
    lo tiene; si no (versiones de antes de la 047), en su prompt sin el bloque de la
    ficha."""
    if spec:
        try:
            parsed = AgentSpec.model_validate(spec)
        except ValidationError:
            parsed = None
        if parsed is not None:
            return tuple(cited for _pointer, cited in format_requests(parsed, clock))
    cited = format_asked(compilation.instructions_of(prompt), clock)
    return (cited,) if cited is not None else ()


async def _agents(
    session: AsyncSession, tenant_id: uuid.UUID, clock: ClockFormat
) -> list[AgentLine]:
    """Los agentes con versión activa del negocio del contexto, como los recompila
    ``recompile_active_versions``."""
    rows = await session.execute(
        sa.select(
            Agent.id,
            Agent.name,
            AgentConfig.version,
            AgentConfig.spec,
            AgentConfig.system_prompt_rendered,
        )
        .join(
            Agent,
            sa.and_(Agent.tenant_id == AgentConfig.tenant_id, Agent.id == AgentConfig.agent_id),
        )
        .where(
            AgentConfig.tenant_id == tenant_id,
            AgentConfig.status == AgentConfigStatus.ACTIVE,
            Agent.status == AgentStatus.ACTIVE.value,
        )
        .order_by(Agent.created_at)
    )
    return [
        AgentLine(agent_id, name, int(version), _marks(spec, prompt or "", clock))
        for agent_id, name, version, spec, prompt in rows.tuples().all()
    ]


async def _one(
    factory: async_sessionmaker[AsyncSession],
    tenant: tuple[uuid.UUID, str, str | None],
    *,
    dry_run: bool,
    with_choice: bool,
) -> BusinessLine | None:
    tenant_id, name, partner = tenant
    async with factory() as session, tenant_scoped_session(session, tenant_id):
        country, clock = await _clock_of(session, tenant_id, with_choice=with_choice)
        if clock != TWELVE:
            return None
        line = BusinessLine(
            tenant_id, name, country, partner, await _agents(session, tenant_id, clock)
        )
        if not dry_run:
            content_rev = await bump_content_rev(session)
            await compilation.recompile_active_versions(session, content_rev=content_rev)
    return line


async def run(factory: async_sessionmaker[AsyncSession], *, dry_run: bool) -> Report:
    """Cada negocio, uno a uno. Nunca se cae por un negocio."""
    async with factory() as session, session.begin():
        with_choice = await has_time_format(session)
        tenants = await _tenants(session)
    if not dry_run and not with_choice:
        raise MigrationMissing("business_profiles.time_format is missing: run migration 0249")
    report = Report(dry_run=dry_run)
    for tenant in tenants:
        try:
            line = await _one(factory, tenant, dry_run=dry_run, with_choice=with_choice)
        except Exception as exc:
            report.failed.append(tenant[0])
            log.error("recompile_12h.failed", tenant_id=str(tenant[0]), error=repr(exc))
            continue
        if line is None:
            continue
        report.businesses.append(line)
        log.info(
            "recompile_12h.business",
            tenant_id=str(line.tenant_id),
            dry_run=dry_run,
            agents=len(line.agents),
            marked=sum(1 for a in line.agents if a.marks),
        )
    # Los avisos al worker salen en segundo plano al confirmar: que salgan antes de irse.
    await compilation.drain_invalidations()
    log.info(
        "recompile_12h.done",
        dry_run=dry_run,
        businesses=len(report.businesses),
        failed=len(report.failed),
        with_choice=with_choice,
    )
    return report


def render(report: Report) -> str:
    """La lista para leer (y para T078): negocio, país, partner, agentes y marcas."""
    verb = "would recompile" if report.dry_run else "recompiled"
    lines: list[str] = []
    for b in report.businesses:
        lines.append(f"{b.tenant_id}  {b.name}  {b.country or '-'}  partner: {b.partner or '-'}")
        if not b.agents:
            lines.append("    (no active agents)")
        for a in b.agents:
            lines.append(f"    - {a.name} (v{a.version})")
            lines.extend(f"        MARKED, asks for another format: «{m}»" for m in a.marks)
    marked = sum(1 for b in report.businesses for a in b.agents if a.marks)
    lines.append(
        f"recompile 12h: {verb} {len(report.businesses)} businesses, "
        f"{marked} marked agents, failed={len(report.failed)}"
    )
    return "\n".join(lines)


async def main(argv: list[str] | None = None) -> int:
    from nexus_api.db.base import dispose_engine, get_direct_engine

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--dry-run", action="store_true", help="list, write nothing")
    args = parser.parse_args(argv)
    factory = async_sessionmaker(get_direct_engine(), expire_on_commit=False)
    try:
        report = await run(factory, dry_run=args.dry_run)
    except MigrationMissing as exc:
        print(f"recompile 12h: {exc}")
        return 1
    finally:
        await dispose_engine()
    print(render(report))
    return 0


if __name__ == "__main__":
    from nexus_api.logging import configure_logging

    configure_logging()
    sys.exit(asyncio.run(main()))

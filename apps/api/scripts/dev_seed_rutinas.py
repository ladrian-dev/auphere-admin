"""Dos rutinas de ejemplo en la base local — spec 082 (quickstart).

Las crea por el **mismo servicio** que la consola (``services/schedules``), así
que la próxima ejecución, el límite, la auditoría y la pausa heredada del
agente son las de verdad. Una rutina sembrada a mano con un ``INSERT`` se vería
igual en la lista y mentiría en todo lo demás.

Uso (lee ``NEXUS_DATABASE_URL`` del entorno):

    uv run python scripts/dev_seed_rutinas.py --client flor-y-encanto

``--client`` es el ``external_client_ref`` (el ``{ref}`` de la consola). Toma el
primer agente del cliente; con ``--agent`` se elige otro. Imprime lo que creó y
cuándo le toca, en la hora del negocio.

Solo para desarrollo: se niega a correr con ``NEXUS_ENVIRONMENT`` de producción.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import time

import sqlalchemy as sa

from nexus_api.config import get_settings
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Agent, PartnerTenant
from nexus_api.services.schedules.service import ScheduleError, ScheduleInput, create

ACTOR = "operator:dev-seed@auphere.local"

#: Dos rutinas que se leen distinto en la lista: una diaria y una semanal.
#: Los días van con lunes 0, como la API.
SEEDS = (
    ScheduleInput(
        agent_id=uuid.UUID(int=0),
        name="Altas de ayer",
        instruction="Dime cuántos pedidos entraron ayer y cuáles siguen sin pagar.",
        cadence="daily",
        local_time=time(9, 0),
        email=False,
    ),
    ScheduleInput(
        agent_id=uuid.UUID(int=0),
        name="Resumen de la semana",
        instruction="Resume lo que pasó esta semana: pedidos, incidencias y lo que quedó abierto.",
        cadence="weekly",
        local_time=time(18, 30),
        weekdays=[4],
        email=True,
    ),
)


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Rutinas de ejemplo en la base local (spec 082).")
    p.add_argument("--client", required=True, help="external_client_ref del cliente")
    p.add_argument("--agent", default=None, help="id del agente; por defecto, el primero")
    return p.parse_args()


async def main() -> int:
    args = _args()
    if get_settings().is_prod:
        print("dev_seed_rutinas: se niega a correr en producción.", file=sys.stderr)
        return 2

    sm = get_sessionmaker()
    async with sm() as session:
        tenant_id = await session.scalar(
            sa.select(PartnerTenant.tenant_id).where(
                PartnerTenant.external_client_ref == args.client
            )
        )
    if tenant_id is None:
        print(f"dev_seed_rutinas: no hay cliente «{args.client}».", file=sys.stderr)
        return 1

    async with sm() as session, tenant_scoped_session(session, tenant_id):
        agent_id = (
            uuid.UUID(args.agent)
            if args.agent
            else await session.scalar(
                sa.select(Agent.id).where(Agent.tenant_id == tenant_id).order_by(Agent.created_at)
            )
        )
        if agent_id is None:
            print("dev_seed_rutinas: el cliente no tiene ningún agente.", file=sys.stderr)
            return 1
        for seed in SEEDS:
            data = ScheduleInput(**{**seed.__dict__, "agent_id": agent_id})
            try:
                made = await create(
                    session, tenant_id=tenant_id, data=data, created_by=ACTOR
                )
            except ScheduleError as exc:
                print(f"  «{seed.name}»: {exc.code}")
                continue
            when = made.next_run_at.isoformat() if made.next_run_at else "sin próxima"
            print(f"  «{made.name}» · {made.state} · próxima {when}")
        await session.commit()
    print(f"Listas en /schedules?client={args.client}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

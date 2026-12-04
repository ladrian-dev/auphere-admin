"""Spec 088 T044 — los avisos de saldo tras un traslado (8.2, D7).

A avisó hoy de que la bolsa del cliente quedaba baja y de que se agotó. El
cliente se traslada a B, que le asigna saldo y lo gasta el mismo día: B recibe
los dos avisos en su campana y la copia del cliente queda escrita para B. La
persona del cliente ya no entra tras el traslado (3.2, I23): su copia la verá
cuando B la vuelva a invitar (eso lo prueba ``test_088_move.py``); aquí se mira
la copia en la base, con el mismo filtro que su campana.

Sin el traslado de la clave de deduplicación (D7), el «Queda poco» de B chocaba
con el de A (``client.wallet.low:{cliente}:{día}`` es única) y no salía. El
rearme de ``hand_over`` lo comprueba ``test_088_move.py``: aquí la asignación de
B ya rearma la bolsa.

Los avisos salen por el cron de verdad (``alerts_tick``), solo para el partner de
la prueba; el gasto, por ``charge_turn``, el cobro de un turno.

Revisión del 2026-12-04 (punto 8a): de los avisos que se deduplican por cliente
y mes, los de la bolsa los rearma ``hand_over`` (y cualquier asignación). El aviso
del tope del agente al 80 % se marca por cliente, agente y mes
(``agent_monthly_spend.warned_at``) y el traslado no lo rearmaba: el primer aviso
del destino no salía.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.streams import wallet_crons
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import declare_tenant, tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Agent, AgentMonthlySpend, ConsoleNotification
from nexus_api.services import channel_config
from nexus_api.services.wallet.turns import charge_turn
from tests._move_088 import BAG, UNIT, MoveWorld, give_bag, money_operator, move, move_world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

LOW, EMPTY = "client.wallet.low", "client.wallet.empty"


async def _spend(
    partner_id: uuid.UUID, world: MoveWorld, amount: int, agent_id: uuid.UUID | None = None
) -> None:
    await charge_turn(
        partner_id=partner_id,
        tenant_id=world.tenant_id,
        agent_id=agent_id,
        amount_usd=amount,
        usage_ref=f"t088-alerts:{uuid.uuid4().hex}",
        expected_partner=partner_id,
    )


async def _tick(monkeypatch: pytest.MonkeyPatch, partner_id: uuid.UUID) -> int:
    """El cron de los avisos de la bolsa, solo con ``partner_id``."""

    async def only() -> list[uuid.UUID]:
        return [partner_id]

    monkeypatch.setattr(wallet_crons, "_bag_partners", only)
    return await wallet_crons.alerts_tick()


async def _partner_bell(db_session: AsyncSession, partner_id: uuid.UUID, ref: str) -> list[str]:
    kinds = await db_session.scalars(
        sa.select(ConsoleNotification.kind)
        .where(
            ConsoleNotification.partner_id == partner_id,
            ConsoleNotification.external_client_ref == ref,
            ConsoleNotification.audience == "partner",
            ConsoleNotification.kind.in_((LOW, EMPTY)),
        )
        .order_by(ConsoleNotification.created_at)
    )
    out = list(kinds.all())
    await db_session.commit()
    return out


async def _person_bell(client: Any, world: MoveWorld, partner_id: uuid.UUID) -> list[str]:
    resp = await client.get(
        "/console/lite/notifications",
        params={"limit": 100},
        headers=world.person_web_headers(partner_id),
    )
    assert resp.status_code == 200, resp.text
    return sorted(i["kind"] for i in resp.json()["items"] if i["kind"] in (LOW, EMPTY))


async def _client_copies(db_session: AsyncSession, partner_id: uuid.UUID, ref: str) -> list[str]:
    """Lo que la campana de la persona mostraría con ``partner_id``: los avisos
    ``audience = client`` de su cliente (el filtro de ``client_viewer``)."""
    kinds = await db_session.scalars(
        sa.select(ConsoleNotification.kind).where(
            ConsoleNotification.partner_id == partner_id,
            ConsoleNotification.external_client_ref == ref,
            ConsoleNotification.audience == "client",
            ConsoleNotification.kind.in_((LOW, EMPTY)),
        )
    )
    out = sorted(kinds.all())
    await db_session.commit()
    return out


async def test_the_destination_hears_low_and_empty_the_same_day(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = await move_world(db_session, origin_bags=True)
    origin, dest = world.origin.partner_id, world.dest.partner_id

    # En A: «Queda poco» (por debajo del 20 % de la base) y, después, «Agotada».
    await _spend(origin, world, BAG - 2 * UNIT)
    assert await _tick(monkeypatch, origin) == 1
    await _spend(origin, world, 2 * UNIT)
    assert await _tick(monkeypatch, origin) == 1
    assert await _partner_bell(db_session, origin, world.ref) == [LOW, EMPTY]
    assert await _person_bell(client, world, origin) == [EMPTY, LOW]

    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    # En B, el mismo día: saldo asignado, gastado por debajo del 20 % y agotado.
    await give_bag(dest, world.tenant_id, 10 * UNIT)
    await _spend(dest, world, 9 * UNIT)
    assert await _tick(monkeypatch, dest) == 1
    await _spend(dest, world, 1 * UNIT)
    assert await _tick(monkeypatch, dest) == 1

    assert await _partner_bell(db_session, dest, world.ref) == [LOW, EMPTY]
    # Los de A se quedan con A (4.3): su campana no cambia.
    assert await _partner_bell(db_session, origin, world.ref) == [LOW, EMPTY]
    # La persona ya no entra (3.2): hasta que B la vuelva a invitar.
    out = await client.get("/console/lite/notifications", headers=world.person_web_headers(dest))
    assert out.status_code == 403, out.text
    # Su copia de los de B queda escrita, además de los de A que viajaron con el cliente.
    assert await _client_copies(db_session, dest, world.ref) == [EMPTY, EMPTY, LOW, LOW]


CAP_WARNING = "agent.cap.warning"


async def test_the_destination_hears_the_agent_cap_warning_the_origin_already_had(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El agente tiene un tope de 10 al mes. Con el origen gasta 8,5 y el origen
    recibe «al 80 %». Se traslada; el destino asigna y el agente gasta 0,1 más:
    el primer aviso del tope que le toca al destino sale para él.

    Lo que sale se mira en ``announce`` (lo que ``alerts.py`` decide avisar); la
    campana, en :func:`test_the_destination_bell_gets_the_agent_cap_warning_the_same_day`."""
    told: list[dict[str, Any]] = []

    async def _announce(**kw: Any) -> None:
        told.append(kw)

    monkeypatch.setattr(channel_config, "announce", _announce)
    world = await move_world(db_session, origin_bags=True)
    origin, dest = world.origin.partner_id, world.dest.partner_id
    async with tenant_scoped_session(db_session, world.tenant_id):
        await db_session.execute(
            sa.update(Agent).where(Agent.id == world.agent_id).values(monthly_cap_micros=10 * UNIT)
        )
    await db_session.commit()

    await _spend(origin, world, 85 * UNIT // 10, world.agent_id)
    assert [t["kind"] for t in told] == [CAP_WARNING]

    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    await give_bag(dest, world.tenant_id, 5 * UNIT)
    await _spend(dest, world, UNIT // 10, world.agent_id)
    assert [t["kind"] for t in told] == [CAP_WARNING, CAP_WARNING]
    assert told[-1]["tenant_id"] == world.tenant_id


async def test_the_destination_bell_gets_the_agent_cap_warning_the_same_day(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Lo mismo, en la campana: la clave del día
    (``agent.cap.warning:{cliente}:{día}``) es única. El traslado la libera
    (``_BALANCE_KINDS`` de ``client_ownership.py``), como las de la bolsa, y el
    aviso del destino queda escrito para él el mismo día."""
    world = await move_world(db_session, origin_bags=True)
    origin, dest = world.origin.partner_id, world.dest.partner_id
    async with tenant_scoped_session(db_session, world.tenant_id):
        await db_session.execute(
            sa.update(Agent).where(Agent.id == world.agent_id).values(monthly_cap_micros=10 * UNIT)
        )
    await db_session.commit()
    await _spend(origin, world, 85 * UNIT // 10, world.agent_id)
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200

    await give_bag(dest, world.tenant_id, 5 * UNIT)
    await _spend(dest, world, UNIT // 10, world.agent_id)

    rows = (
        await db_session.execute(
            sa.select(ConsoleNotification.partner_id, ConsoleNotification.audience).where(
                ConsoleNotification.kind == CAP_WARNING,
                ConsoleNotification.external_client_ref == world.ref,
            )
        )
    ).all()
    await db_session.commit()
    partner_bells = sorted(
        "origin" if p == origin else "dest" for p, audience in rows if audience == "partner"
    )
    assert partner_bells == ["dest", "origin"]


CAP_REACHED = "agent.cap.reached"


async def test_the_destination_bell_gets_the_agent_cap_reached_the_same_day(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Igual con «tope alcanzado»: con el origen el agente llega al tope de 10 y
    el origen recibe el aviso. Se traslada; el destino sube el tope a 12 (lo que
    hace ``PUT .../cap``, 44.3: borra ``reached_at``) y el agente vuelve a
    llegar el mismo día. La clave (``agent.cap.reached:{cliente}:{día}``) la
    libera el traslado y el aviso del destino queda escrito para él."""
    world = await move_world(db_session, origin_bags=True)
    origin, dest = world.origin.partner_id, world.dest.partner_id
    async with tenant_scoped_session(db_session, world.tenant_id):
        await db_session.execute(
            sa.update(Agent).where(Agent.id == world.agent_id).values(monthly_cap_micros=10 * UNIT)
        )
    await db_session.commit()
    await _spend(origin, world, 105 * UNIT // 10, world.agent_id)
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200

    async with tenant_scoped_session(db_session, world.tenant_id):
        await db_session.execute(
            sa.update(Agent).where(Agent.id == world.agent_id).values(monthly_cap_micros=12 * UNIT)
        )
        await db_session.execute(
            sa.update(AgentMonthlySpend)
            .where(AgentMonthlySpend.agent_id == world.agent_id)
            .values(reached_at=None)
        )
    await db_session.commit()
    await give_bag(dest, world.tenant_id, 5 * UNIT)
    await _spend(dest, world, 2 * UNIT, world.agent_id)

    rows = (
        await db_session.execute(
            sa.select(ConsoleNotification.partner_id, ConsoleNotification.audience).where(
                ConsoleNotification.kind == CAP_REACHED,
                ConsoleNotification.external_client_ref == world.ref,
            )
        )
    ).all()
    await db_session.commit()
    partner_bells = sorted(
        "origin" if p == origin else "dest" for p, audience in rows if audience == "partner"
    )
    assert partner_bells == ["dest", "origin"]


async def test_the_move_does_not_wait_for_an_agent_spend_being_charged(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El gasto de un turno tiene bloqueada la fila del mes del agente mientras se
    confirma el traslado. Si ese turno pausa al agente, su auditoría espera a
    ``tenants``, que el traslado tiene bloqueado: si el rearme esperase a esa
    fila, el ciclo se cerraría. El traslado no la espera y esa fila no se
    rearma."""

    async def _announce(**_: Any) -> None:
        return None

    monkeypatch.setattr(channel_config, "announce", _announce)
    world = await move_world(db_session, origin_bags=True)
    async with tenant_scoped_session(db_session, world.tenant_id):
        await db_session.execute(
            sa.update(Agent).where(Agent.id == world.agent_id).values(monthly_cap_micros=10 * UNIT)
        )
    await db_session.commit()
    await _spend(world.origin.partner_id, world, 85 * UNIT // 10, world.agent_id)
    headers = await money_operator(db_session, admin_headers)
    month = datetime.now(UTC).date().replace(day=1)
    row = (
        AgentMonthlySpend.tenant_id == world.tenant_id,
        AgentMonthlySpend.agent_id == world.agent_id,
        AgentMonthlySpend.month == month,
    )

    holder = get_sessionmaker()()
    await holder.begin()
    try:
        await declare_tenant(holder, world.tenant_id)
        await holder.execute(sa.select(AgentMonthlySpend.agent_id).where(*row).with_for_update())
        moved = await asyncio.wait_for(move(client, headers, world), timeout=15)
        assert moved.status_code == 200, moved.text
    finally:
        await holder.rollback()
        await holder.close()

    async with tenant_scoped_session(db_session, world.tenant_id):
        warned = await db_session.scalar(sa.select(AgentMonthlySpend.warned_at).where(*row))
    await db_session.commit()
    assert warned is not None

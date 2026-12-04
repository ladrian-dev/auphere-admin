"""Spec 088 T043 — lo que el partner lee de la bolsa es lo suyo (4.3, D9).

La bolsa es una fila por cliente y viaja con él: tras el traslado pasa al
destino (``hand_over``) con el ``partner_id`` del destino. Sus asientos
(``client_wallet_entries``) se quedan todos, y cada uno lleva el partner de la
bolsa de cuando se escribió. Lo que lee el partner —``bag_spend``, la parte de
la bolsa de ``usage_lines`` y el ritmo de los avisos— filtra por el partner de
la bolsa: el destino no ve lo que gastó el cliente con el origen. La consola
lite del cliente sí lo ve todo: es su historial (3.1).

Aquí no se llama al traslado (``move_client`` y ``hand_over``, T031 y T032): se
cambian a mano los dos registros de la pertenencia, las personas del cliente y
la bolsa, como los deja el traslado.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services.wallet import alerts, usage_lines
from nexus_api.services.wallet.bags import as_client, bag_spend
from nexus_api.services.wallet.turns import charge_turn
from tests.conftest import add_client_member, make_client_access
from tests.integration.wallet._wallet_world import UNIT, MoneyWorld, bag_of, money, money_world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

#: Cobros de turno, en cien milésimas de USD (la bolsa es en USD: sin cambio).
A_TODAY = 100_000
A_DAILY = 50_000
A_DAYS = (2, 3, 4, 5, 6)
B_TODAY = 20_000
B_DAILY = 10_000
B_DAYS = (1, 2, 3)
A_TOTAL = A_TODAY + A_DAILY * len(A_DAYS)
B_TOTAL = B_TODAY + B_DAILY * len(B_DAYS)


async def _move(test_engine: Any, tenant_id: uuid.UUID, to: uuid.UUID) -> None:
    """Lo que deja el traslado y lee esta prueba: los dos registros, las personas
    del cliente y la bolsa del destino, vacía y con el mes a cero."""
    async with test_engine.begin() as conn:
        await conn.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtextextended('partner_tenants:' || :t, 0))"),
            {"t": str(tenant_id)},
        )
        await conn.execute(
            sa.text(
                "UPDATE partner_tenants SET partner_id = :p, created_at = now() "
                "WHERE tenant_id = :t"
            ),
            {"p": to, "t": tenant_id},
        )
        for table in ("client_access", "client_memberships"):
            await conn.execute(
                sa.text(f"UPDATE {table} SET partner_id = :p WHERE tenant_id = :t"),
                {"p": to, "t": tenant_id},
            )
        await conn.execute(
            sa.text("UPDATE tenants SET partner_id = :p WHERE id = :t"), {"p": to, "t": tenant_id}
        )
        await conn.execute(
            sa.text(
                "UPDATE client_wallets SET partner_id = :p, balance_micros = 0, "
                "month_base_micros = 0, month_spent_micros = 0, refill_up_to_micros = NULL "
                "WHERE tenant_id = :t"
            ),
            {"p": to, "t": tenant_id},
        )


async def _turns_on_past_days(
    test_engine: Any,
    tenant_id: uuid.UUID,
    partner_id: uuid.UUID,
    amount: int,
    days: tuple[int, ...],
) -> None:
    """Cobros de turno de días pasados, con el partner que tenía la bolsa entonces."""
    today = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    async with test_engine.begin() as conn:
        for back in days:
            await conn.execute(
                sa.text(
                    "INSERT INTO client_wallet_entries (id, tenant_id, partner_id, kind, "
                    "amount_micros, balance_after_micros, currency, usage_ref, created_at) "
                    "VALUES (gen_random_uuid(), :t, :p, 'debit_turn', :a, 0, 'USD', :r, :at)"
                ),
                {
                    "t": tenant_id,
                    "p": partner_id,
                    "a": -amount,
                    "r": f"channel:{uuid.uuid4().hex}",
                    "at": today - timedelta(days=back),
                },
            )


async def _assign(client: Any, world: MoneyWorld, ref: str, amount: int) -> None:
    resp = await client.post(
        f"/console/clients/{ref}/bag/assign",
        json={"amount": money(amount, "USD")},
        headers=world.headers(),
    )
    assert resp.status_code == 200, resp.text


async def _turn(partner_id: uuid.UUID, tenant_id: uuid.UUID, amount: int) -> None:
    await charge_turn(
        partner_id=partner_id,
        tenant_id=tenant_id,
        agent_id=None,
        amount_usd=amount,
        usage_ref=f"channel:{uuid.uuid4().hex}",
    )


@pytest.fixture
async def moved(client: Any, db_session: Any, test_engine: Any) -> tuple[MoneyWorld, MoneyWorld]:
    """El cliente ``us`` de A gastó con A, se trasladó a B y gastó con B."""
    a = await money_world(db_session, roles=())
    b = await money_world(db_session, roles=())
    t = a.us.tenant_id
    await _assign(client, a, a.us.ref, 10 * UNIT)
    await _turn(a.partner_id, t, A_TODAY)
    await _turns_on_past_days(test_engine, t, a.partner_id, A_DAILY, A_DAYS)

    await _move(test_engine, t, b.partner_id)

    await _assign(client, b, a.us.ref, 5 * UNIT)
    await _turn(b.partner_id, t, B_TODAY)
    await _turns_on_past_days(test_engine, t, b.partner_id, B_DAILY, B_DAYS)
    return a, b


def _since() -> datetime:
    return datetime.now(UTC) - timedelta(days=10)


async def test_bag_spend_for_the_partner_counts_only_its_own_time(
    moved: tuple[MoneyWorld, MoneyWorld],
) -> None:
    a, b = moved
    spend = await bag_spend(b.partner_id, a.us.tenant_id, since=_since())
    assert spend is not None
    assert sum(spend.cells.values()) == B_TOTAL
    assert sum(spend.last_7d.values()) == B_TOTAL
    assert spend.month == B_TODAY, "el mes de la bolsa empieza de cero en el destino"


async def test_bag_spend_for_the_client_counts_its_whole_history(
    moved: tuple[MoneyWorld, MoneyWorld],
) -> None:
    a, b = moved
    spend = await bag_spend(b.partner_id, a.us.tenant_id, since=_since(), whole_history=True)
    assert spend is not None
    assert sum(spend.cells.values()) == A_TOTAL + B_TOTAL


async def test_usage_lines_of_the_destination_leave_out_the_origin_time(
    moved: tuple[MoneyWorld, MoneyWorld],
) -> None:
    a, b = moved
    async with get_sessionmaker()() as reporting:
        found = await usage_lines.spend(
            reporting,
            partner_id=b.partner_id,
            tenant_ids=[a.us.tenant_id],
            since=_since(),
            until=datetime.now(UTC) + timedelta(minutes=1),
            with_outside=False,
            lines=("conversations",),
        )
    assert found.total(lines=("conversations",), tenant=a.us.tenant_id) == B_TOTAL


async def test_the_alert_pace_of_the_destination_leaves_out_the_origin_time(
    db_session: Any, moved: tuple[MoneyWorld, MoneyWorld]
) -> None:
    a, b = moved
    bag = await bag_of(db_session, b, a.us.tenant_id)
    assert bag.partner_id == b.partner_id
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, b.partner_id)
        await as_client(session, a.us.tenant_id)
        pace = await alerts.pace_per_day(session, bag, datetime.now(UTC).date())
    assert pace == B_DAILY * len(B_DAYS) / alerts.PACE_DAYS


async def test_the_lite_console_of_the_client_still_sees_everything(
    client: Any, db_session: Any, moved: tuple[MoneyWorld, MoneyWorld]
) -> None:
    a, b = moved
    t = a.us.tenant_id
    await make_client_access(db_session, partner_id=b.partner_id, tenant_id=t, modules=("usage",))
    member = await add_client_member(db_session, partner_id=b.partner_id, tenant_id=t)

    chart = await client.get("/console/lite/usage/spend?days=30", headers=member["headers"]())
    assert chart.status_code == 200, chart.text
    assert chart.json()["currency"] == "USD"
    # Cien milésimas → céntimos: todas las cifras son múltiplos de mil.
    assert sum(chart.json()["series_cents"]) == (A_TOTAL + B_TOTAL) // 1000

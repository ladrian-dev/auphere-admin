"""Spec 088 T041 — la medición cobra al dueño de ahora (5.1, 5.2, 5.3; CE-002).

Las cinco escrituras del consumidor de medición (``debit_wallet``,
``record_absorbed``, ``charge_turn``, ``charge_tests``, ``charge_schedule``)
aceptan ``expected_partner``: con él, leen el dueño con ``owner_of`` dentro de
su transacción (``FOR SHARE``, antes de bajar de rol) y, si ya no es ese
partner, lanzan ``OwnerChanged`` sin escribir nada (D4). Sin él, hacen lo de
hoy: el Companion cobra con ``debit_wallet`` el uso propio del partner.

La carrera se prueba con dos conexiones reales: una tiene los bloqueos del
traslado sin confirmar y la otra cobra. Para las cinco escrituras se simulan sus
bloqueos en el orden de D3: el bloqueo consultivo del cliente, ``tenants`` y sus
vínculos ``FOR UPDATE``, y después las escrituras. Las cinco corren también contra
``move_client`` de verdad (T032), sobre el mundo de ``tests/_move_088.py``.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection

from nexus_api.metering import wallet
from nexus_api.services.client_ownership import OwnerChanged
from nexus_api.services.wallet import schedules, turns
from tests.integration.wallet._wallet_world import UNIT, MoneyWorld, bag_of, money, money_world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

#: Lo que cobra cada escritura: cuota para el libro, cien milésimas de USD para la bolsa.
QTY = 2_000
WRITES = ("debit_wallet", "record_absorbed", "charge_turn", "charge_tests", "charge_schedule")
_UNSET: Any = object()


# ── El traslado, simulado ────────────────────────────────────────────────────


async def _hold_move(conn: AsyncConnection, tenant_id: uuid.UUID, to: uuid.UUID) -> None:
    """Los bloqueos y las escrituras del traslado, sin confirmar."""
    await conn.execute(
        sa.text("SELECT pg_advisory_xact_lock(hashtextextended('partner_tenants:' || :t, 0))"),
        {"t": str(tenant_id)},
    )
    await conn.execute(sa.text("SELECT 1 FROM tenants WHERE id = :t FOR UPDATE"), {"t": tenant_id})
    await conn.execute(
        sa.text("SELECT 1 FROM partner_tenants WHERE tenant_id = :t FOR UPDATE"), {"t": tenant_id}
    )
    await conn.execute(
        sa.text(
            "UPDATE partner_tenants SET partner_id = :p, created_at = now() WHERE tenant_id = :t"
        ),
        {"p": to, "t": tenant_id},
    )
    await conn.execute(
        sa.text("UPDATE tenants SET partner_id = :p WHERE id = :t"), {"p": to, "t": tenant_id}
    )
    # La bolsa, si la hay, pasa al destino vacía (``hand_over``, T031).
    await conn.execute(
        sa.text(
            "UPDATE client_wallets SET partner_id = :p, balance_micros = 0, "
            "month_base_micros = 0, month_spent_micros = 0, refill_up_to_micros = NULL "
            "WHERE tenant_id = :t"
        ),
        {"p": to, "t": tenant_id},
    )


async def _move(test_engine: Any, tenant_id: uuid.UUID, to: uuid.UUID) -> None:
    async with test_engine.begin() as conn:
        await _hold_move(conn, tenant_id, to)


async def _waiting_locks(test_engine: Any) -> int:
    """Las conexiones de esta base que esperan un bloqueo. Por ``pg_stat_activity``
    y no por ``pg_locks``: quien espera una fila espera la transacción que la
    tiene, y ese bloqueo no lleva base."""
    async with test_engine.connect() as conn:
        found = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
        )
    return int(found or 0)


# ── Las cinco escrituras ─────────────────────────────────────────────────────


async def _write(
    name: str, *, partner_id: uuid.UUID, tenant_id: uuid.UUID, key: str, expected: Any = _UNSET
) -> Any:
    kw: dict[str, Any] = {} if expected is _UNSET else {"expected_partner": expected}
    if name == "debit_wallet":
        return await wallet.debit_wallet(
            partner_id=partner_id,
            tenant_id=tenant_id,
            qty=QTY,
            idempotency_key=key,
            allow_included=False,
            **kw,
        )
    if name == "record_absorbed":
        return await wallet.record_absorbed(
            partner_id=partner_id, tenant_id=tenant_id, qty=QTY, idempotency_key=key, **kw
        )
    charge = {
        "charge_turn": turns.charge_turn,
        "charge_tests": turns.charge_tests,
        "charge_schedule": schedules.charge_schedule,
    }[name]
    return await charge(
        partner_id=partner_id,
        tenant_id=tenant_id,
        agent_id=None,
        amount_usd=QTY,
        usage_ref=key,
        **kw,
    )


async def _written(test_engine: Any, name: str, key: str) -> list[uuid.UUID]:
    """El partner de cada asiento que dejó la escritura ``key``, en el libro de la
    cuenta o en la bolsa. Con el rol de la conexión: se ve todo, sin RLS."""
    async with test_engine.connect() as conn:
        if name in ("debit_wallet", "record_absorbed"):
            rows = await conn.execute(
                sa.text("SELECT partner_id FROM usage_ledger WHERE idempotency_key LIKE :k"),
                {"k": f"{key}:%"},
            )
        else:
            rows = await conn.execute(
                sa.text("SELECT partner_id FROM client_wallet_entries WHERE usage_ref = :k"),
                {"k": key},
            )
        return [r[0] for r in rows.all()]


@pytest.fixture
async def worlds(client: Any, db_session: Any) -> tuple[MoneyWorld, MoneyWorld]:
    """A y B cobran de bolsas. El cliente de A (``us``) tiene 10 USD en su bolsa."""
    a = await money_world(db_session, roles=())
    b = await money_world(db_session, roles=())
    resp = await client.post(
        f"/console/clients/{a.us.ref}/bag/assign",
        json={"amount": money(10 * UNIT, "USD")},
        headers=a.headers(),
    )
    assert resp.status_code == 200, resp.text
    return a, b


# ── La carrera: el cobro espera al traslado y no cobra al origen (CE-002) ────


@pytest.mark.parametrize("name", WRITES)
async def test_a_charge_waits_for_the_move_and_never_reaches_the_origin(
    name: str, worlds: tuple[MoneyWorld, MoneyWorld], test_engine: Any
) -> None:
    a, b = worlds
    tenant = a.us.tenant_id
    key = f"channel:race-{uuid.uuid4().hex[:10]}"

    mover = await test_engine.connect()
    charging: asyncio.Task[Any] | None = None
    try:
        await mover.begin()
        await _hold_move(mover, tenant, b.partner_id)
        charging = asyncio.create_task(
            _write(name, partner_id=a.partner_id, tenant_id=tenant, key=key, expected=a.partner_id)
        )
        waiting = 0
        for _ in range(50):
            if charging.done():
                break
            waiting = await _waiting_locks(test_engine)
            if waiting:
                break
            await asyncio.sleep(0.1)
        assert not charging.done(), "el cobro no esperó a los bloqueos del traslado"
        assert waiting >= 1

        await mover.commit()
        with pytest.raises(OwnerChanged) as caught:
            await charging
    finally:
        if charging is not None:
            if not charging.done():
                charging.cancel()
            await asyncio.gather(charging, return_exceptions=True)
        await mover.close()

    assert (caught.value.tenant_id, caught.value.expected, caught.value.actual) == (
        tenant,
        a.partner_id,
        b.partner_id,
    )
    assert await _written(test_engine, name, key) == []


@pytest.mark.parametrize(
    ("origin_bags", "name"),
    [(True, n) for n in ("charge_turn", "charge_tests", "charge_schedule", "record_absorbed")]
    + [(False, "debit_wallet")],
)
async def test_against_the_real_move_a_charge_in_flight_waits_and_never_reaches_the_origin(
    origin_bags: bool, name: str, db_session: Any, test_engine: Any
) -> None:
    """La misma carrera contra ``move_client`` de verdad, sin confirmar: las cinco
    escrituras, ``debit_wallet`` desde un origen con las asignaciones antiguas (el
    partner de Mouna) y las demás desde uno con bolsas."""
    from nexus_api.db.base import get_sessionmaker
    from nexus_api.services.client_ownership import move_client, preview_move
    from tests._move_088 import move_world

    world = await move_world(db_session, origin_bags=origin_bags)
    origin, dest = world.origin.partner_id, world.dest.partner_id
    tenant = world.tenant_id
    key = f"channel:real-race-{uuid.uuid4().hex[:10]}"

    async with get_sessionmaker()() as session, session.begin():
        seen = await preview_move(session, tenant_id=tenant, to_partner_id=dest)
    assert not seen.blockers, seen.blockers

    mover = get_sessionmaker()()
    charging: asyncio.Task[Any] | None = None
    try:
        await mover.begin()
        await move_client(
            mover,
            tenant_id=tenant,
            to_partner_id=dest,
            ref=seen.ref,
            preview_hash=seen.preview_hash,
            actor="op:metering-race",
        )
        charging = asyncio.create_task(
            _write(name, partner_id=origin, tenant_id=tenant, key=key, expected=origin)
        )
        waiting = 0
        for _ in range(50):
            if charging.done():
                break
            waiting = await _waiting_locks(test_engine)
            if waiting:
                break
            await asyncio.sleep(0.1)
        assert not charging.done(), "el cobro no esperó a los bloqueos del traslado"
        assert waiting >= 1

        await mover.commit()
        with pytest.raises(OwnerChanged) as caught:
            await charging
    finally:
        if charging is not None:
            if not charging.done():
                charging.cancel()
            await asyncio.gather(charging, return_exceptions=True)
        await mover.close()

    assert (caught.value.expected, caught.value.actual) == (origin, dest)
    assert await _written(test_engine, name, key) == []


# ── Cada escritura, sin carrera ──────────────────────────────────────────────


@pytest.mark.parametrize("name", WRITES)
async def test_each_write_refuses_an_owner_that_is_gone_and_writes_nothing(
    name: str, worlds: tuple[MoneyWorld, MoneyWorld], test_engine: Any
) -> None:
    a, b = worlds
    tenant = a.us.tenant_id
    await _move(test_engine, tenant, b.partner_id)
    key = f"channel:stale-{uuid.uuid4().hex[:10]}"

    with pytest.raises(OwnerChanged) as caught:
        await _write(
            name, partner_id=a.partner_id, tenant_id=tenant, key=key, expected=a.partner_id
        )
    assert caught.value.actual == b.partner_id
    assert await _written(test_engine, name, key) == []


@pytest.mark.parametrize("name", WRITES)
async def test_each_write_with_the_owner_of_now_writes_as_today(
    name: str, worlds: tuple[MoneyWorld, MoneyWorld], test_engine: Any
) -> None:
    a, _b = worlds
    key = f"channel:owner-{uuid.uuid4().hex[:10]}"

    await _write(
        name, partner_id=a.partner_id, tenant_id=a.us.tenant_id, key=key, expected=a.partner_id
    )
    assert set(await _written(test_engine, name, key)) == {a.partner_id}


@pytest.mark.parametrize("name", WRITES)
async def test_without_expected_partner_each_write_checks_nothing(
    name: str, worlds: tuple[MoneyWorld, MoneyWorld], test_engine: Any
) -> None:
    """El Companion cobra al partner su propio uso con ``debit_wallet`` y no pasa
    ``expected_partner``: lo de hoy, sin mirar de quién es el cliente."""
    a, b = worlds
    tenant = a.us.tenant_id
    await _move(test_engine, tenant, b.partner_id)
    key = f"channel:plain-{uuid.uuid4().hex[:10]}"

    await _write(name, partner_id=a.partner_id, tenant_id=tenant, key=key)
    assert await _written(test_engine, name, key) != []


async def test_debit_wallet_without_a_client_needs_no_owner(
    worlds: tuple[MoneyWorld, MoneyWorld], test_engine: Any
) -> None:
    """Un cargo sin cliente (el Companion) no tiene dueño que comprobar."""
    a, _b = worlds
    key = f"companion:{uuid.uuid4().hex[:10]}"
    with pytest.raises(ValueError, match="tenant_id"):
        await wallet.debit_wallet(
            partner_id=a.partner_id, qty=QTY, idempotency_key=key, expected_partner=a.partner_id
        )
    assert await _written(test_engine, "debit_wallet", key) == []


# ── El consumidor, de punta a punta (5.1, 5.2, 5.3) ──────────────────────────


def _rows(turn: str) -> list[dict[str, Any]]:
    return [{"meter": "llm.input_tokens", "source": "channel", "agent_id": None, "turn": turn}]


@pytest.fixture
def consumer(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """El consumidor de verdad, con el precio fijo: cada turno cuesta ``QTY``."""
    from nexus_worker.metering import consumer as module

    async def _no_catalog() -> list[Any]:
        return []

    monkeypatch.setattr(module, "_turn_quota", lambda rows, weights: {rows[0]["turn"]: QTY})
    monkeypatch.setattr(module, "get_catalog", _no_catalog)
    monkeypatch.setattr(module, "lane_weights_from", lambda catalog: {})
    return module


async def _set_unlimited(test_engine: Any, tenant_id: uuid.UUID, on: bool) -> None:
    async with test_engine.begin() as conn:
        await conn.execute(
            sa.text("UPDATE tenants SET unlimited_consumption = :on WHERE id = :t"),
            {"on": on, "t": tenant_id},
        )


async def test_after_the_move_unlimited_use_is_absorbed_by_the_destination(
    db_session: Any, test_engine: Any, consumer: Any
) -> None:
    """5.2: el cliente de Mouna. Lo de antes del traslado se queda en el origen;
    lo de después, absorbido en el destino, aunque el medidor ya hubiera resuelto
    el partner en la misma pasada."""
    a = await money_world(db_session, roles=())
    b = await money_world(db_session, roles=())
    tenant = a.us.tenant_id
    await _set_unlimited(test_engine, tenant, True)

    await consumer._debit_channel_wallet(tenant, _rows("before"))
    with consumer._one_pass():
        # El medidor ya sabía de quién era el cliente cuando llegó el traslado.
        assert await consumer._partner_for(tenant) == a.partner_id
        await _move(test_engine, tenant, b.partner_id)
        await consumer._debit_channel_wallet(tenant, _rows("after"))
    await consumer._debit_channel_wallet(tenant, _rows("later"))

    assert await _written(test_engine, "record_absorbed", "channel:before") == [a.partner_id]
    assert await _written(test_engine, "record_absorbed", "channel:after") == [b.partner_id]
    assert await _written(test_engine, "record_absorbed", "channel:later") == [b.partner_id]


async def test_after_the_move_the_turn_is_paid_from_the_bag_the_destination_filled(
    client: Any, db_session: Any, test_engine: Any, consumer: Any
) -> None:
    """5.3: el destino asigna saldo y el operador apaga el ilimitado. La puerta lee
    la bolsa del destino y el turno la baja; el libro del origen no se entera."""
    a = await money_world(db_session, roles=())
    b = await money_world(db_session, roles=())
    tenant = a.us.tenant_id
    await _set_unlimited(test_engine, tenant, True)
    await _move(test_engine, tenant, b.partner_id)
    await _set_unlimited(test_engine, tenant, False)
    assert await wallet.allow_channel_turn(tenant) is False, "sin saldo en el destino, no abre"

    resp = await client.post(
        f"/console/clients/{a.us.ref}/bag/assign",
        json={"amount": money(10 * UNIT, "USD")},
        headers=b.headers(),
    )
    assert resp.status_code == 200, resp.text
    assert await wallet.allow_channel_turn(tenant) is True

    await consumer._debit_channel_wallet(tenant, _rows("paid"))

    assert await _written(test_engine, "charge_turn", "channel:paid") == [b.partner_id]
    bag = await bag_of(db_session, b, tenant)
    assert bag.partner_id == b.partner_id
    assert bag.balance_micros == 10 * UNIT - QTY
    async with test_engine.connect() as conn:
        origin = await conn.scalar(
            sa.text("SELECT count(*) FROM usage_ledger WHERE partner_id = :p AND tenant_id = :t"),
            {"p": a.partner_id, "t": tenant},
        )
    assert origin == 0, "el libro del origen no recibe nada del cliente"

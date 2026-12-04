"""Spec 088 — la bolsa es del partner que tiene hoy al cliente (revisión del
2026-12-04, fallo HIGH).

Tras el traslado, la bolsa pasa al destino y la asignación del origen
(``partner_allocations``) se queda con el origen («se quedan en DEMO», Luis).
Sin mirar quién tiene hoy al cliente:

- **orden A**: el origen confirma «Repartir tu saldo en bolsas» después del
  traslado; le crea al cliente una bolsa suya con su dinero, y el destino la
  baja a su cuenta: el destino retira dinero del origen;
- **orden B**: el destino asigna primero y el origen confirma después; el
  dinero del origen acaba en la bolsa del destino.

El criterio (sesión madre, 2026-12-04):

- ``assign``, ``lower``, el relleno y ``bag_for_update`` rechazan con 409
  ``not_owner`` una bolsa de otro partner (``client_wallets.partner_id`` no es
  el partner que actúa) y no crean una bolsa para un cliente que el partner no
  tiene hoy;
- «Repartir tu saldo en bolsas» y la reserva de la consola (``_sum_caps``) solo
  cuentan las asignaciones de los clientes que el partner tiene hoy
  (``ownership_state(...).owner``);
- la fila de la asignación se queda donde está.

Los oráculos leen por ``db_session`` (otro motor, superusuario). Las funciones
sin prefijo ``test_`` son los escenarios: ``tests/isolation/
test_088_bags_cross_partner.py`` los repite con el usuario de Aurora.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ClientWallet, PartnerAllocation
from nexus_api.services.wallet import bags
from tests._move_088 import UNIT, MoveWorld, Side, make_client, money_operator, move, move_world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

#: Lo que le queda este mes al cliente que el origen sigue teniendo.
KEPT: Final = 300_000
#: Lo que el destino asigna al cliente trasladado.
DEST_ASSIGNS: Final = 5 * UNIT


# ── oráculos ────────────────────────────────────────────────────────────────


async def bag_of(db: AsyncSession, tenant_id: uuid.UUID) -> tuple[uuid.UUID, int] | None:
    """``(partner de la bolsa, saldo)`` o ``None`` si el cliente no tiene bolsa."""
    row = (
        await db.execute(
            sa.select(ClientWallet.partner_id, ClientWallet.balance_micros).where(
                ClientWallet.tenant_id == tenant_id
            )
        )
    ).first()
    await db.commit()
    return None if row is None else (row[0], int(row[1]))


async def account_of(db: AsyncSession, partner_id: uuid.UUID) -> int:
    """Lo comprado que le queda a la cuenta del partner."""
    value = await db.scalar(
        sa.text("SELECT purchased_remaining FROM partner_wallets WHERE partner_id = :p"),
        {"p": str(partner_id)},
    )
    await db.commit()
    return int(value or 0)


async def allocation_of(
    db: AsyncSession, partner_id: uuid.UUID, tenant_id: uuid.UUID
) -> tuple[int, int] | None:
    row = (
        await db.execute(
            sa.select(PartnerAllocation.cap, PartnerAllocation.remaining).where(
                PartnerAllocation.partner_id == partner_id,
                PartnerAllocation.tenant_id == tenant_id,
            )
        )
    ).first()
    await db.commit()
    return None if row is None else (int(row[0]), int(row[1]))


# ── el mundo ────────────────────────────────────────────────────────────────


async def kept_client(db: AsyncSession, origin: Side) -> tuple[uuid.UUID, str]:
    """Otro cliente del origen con su asignación: el que no se traslada. Que siga
    contando prueba que el filtro no deja fuera a todos."""
    tenant_id, ref, _name = await make_client(db, origin)
    db.add(
        PartnerAllocation(
            partner_id=origin.partner_id, tenant_id=tenant_id, cap=KEPT, remaining=KEPT
        )
    )
    await db.commit()
    return tenant_id, ref


async def moved_legacy_world(
    client: Any, db: AsyncSession, admin_headers: dict[str, str]
) -> tuple[MoveWorld, uuid.UUID, str]:
    """El caso de Mouna: el origen sigue con ``partner_allocations`` (una fila
    para el cliente que se traslada y otra para el que se queda) y el cliente ya
    está en el destino, sin bolsa."""
    world = await move_world(db, origin_bags=False)
    kept_id, kept_ref = await kept_client(db, world.origin)
    headers = await money_operator(db, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    return world, kept_id, kept_ref


async def assign(client: Any, side: Side, ref: str, amount: int) -> Any:
    return await client.post(
        f"/console/clients/{ref}/bag/assign",
        json={"amount": {"amount_micros": amount, "currency": "USD"}},
        headers=side.headers(),
    )


async def lower(client: Any, side: Side, ref: str, amount: int) -> Any:
    return await client.post(
        f"/console/clients/{ref}/bag/lower",
        json={"amount": {"amount_micros": amount, "currency": "USD"}},
        headers=side.headers(),
    )


async def confirm(client: Any, side: Side) -> Any:
    return await client.post("/console/wallet/migration/confirm", json={}, headers=side.headers())


# ── los escenarios ──────────────────────────────────────────────────────────


async def origin_confirms_after_the_move(
    client: Any, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Orden A: el origen confirma tras el traslado; el destino asigna y baja."""
    world, kept_id, kept_ref = await moved_legacy_world(client, db, admin_headers)
    origin, dest = world.origin, world.dest
    origin_before = await account_of(db, origin.partner_id)
    dest_before = await account_of(db, dest.partner_id)

    proposal = await client.get("/console/wallet/migration", headers=origin.headers())
    assert proposal.status_code == 200, proposal.text
    assert [c["ref"] for c in proposal.json()["clients"]] == [kept_ref]

    confirmed = await confirm(client, origin)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json() == {"status": "confirmed", "clients": 1}
    # Ni bolsa para el cliente que ya no es suyo, ni dinero que salga por él.
    assert await bag_of(db, world.tenant_id) is None
    assert await bag_of(db, kept_id) == (origin.partner_id, KEPT)
    assert await account_of(db, origin.partner_id) == origin_before - KEPT
    # La fila de la asignación se queda con el origen.
    assert await allocation_of(db, origin.partner_id, world.tenant_id) is not None

    # El destino asigna y baja: solo su dinero, nada del origen.
    assigned = await assign(client, dest, world.ref, DEST_ASSIGNS)
    assert assigned.status_code == 200, assigned.text
    assert await bag_of(db, world.tenant_id) == (dest.partner_id, DEST_ASSIGNS)
    lowered = await lower(client, dest, world.ref, DEST_ASSIGNS)
    assert lowered.status_code == 200, lowered.text
    assert await account_of(db, dest.partner_id) == dest_before
    assert await account_of(db, origin.partner_id) == origin_before - KEPT


async def origin_confirms_after_the_destination_assigned(
    client: Any, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Orden B: el destino asigna; después el origen confirma."""
    world, kept_id, _kept_ref = await moved_legacy_world(client, db, admin_headers)
    origin, dest = world.origin, world.dest
    assigned = await assign(client, dest, world.ref, DEST_ASSIGNS)
    assert assigned.status_code == 200, assigned.text
    origin_before = await account_of(db, origin.partner_id)
    dest_before = await account_of(db, dest.partner_id)

    confirmed = await confirm(client, origin)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json() == {"status": "confirmed", "clients": 1}
    assert await bag_of(db, world.tenant_id) == (dest.partner_id, DEST_ASSIGNS)
    assert await bag_of(db, kept_id) == (origin.partner_id, KEPT)
    assert await account_of(db, origin.partner_id) == origin_before - KEPT
    assert await account_of(db, dest.partner_id) == dest_before

    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, dest.partner_id)
        facts = await bags.gate_facts(session, dest.partner_id, world.tenant_id)
    assert facts == (True, DEST_ASSIGNS)


async def a_bag_left_by_the_origin_refuses_the_destination(
    client: Any, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """La bolsa que el orden A dejaba antes de este arreglo: del origen, con su
    dinero, en un cliente que ya es del destino. Las rutas del dinero del destino
    la rechazan con 409 ``not_owner``, sin tocar la bolsa ni las cuentas."""
    world, _kept_id, _kept_ref = await moved_legacy_world(client, db, admin_headers)
    origin, dest = world.origin, world.dest
    left = bags.empty_bag(world.tenant_id, origin.partner_id, "USD")
    left.balance_micros = left.month_base_micros = DEST_ASSIGNS
    db.add(left)
    await db.commit()
    origin_before = await account_of(db, origin.partner_id)
    dest_before = await account_of(db, dest.partner_id)

    refusals = {
        "assign": await assign(client, dest, world.ref, UNIT),
        "lower": await lower(client, dest, world.ref, UNIT),
        "refill": await client.put(
            f"/console/clients/{world.ref}/bag/refill",
            json={"up_to": {"amount_micros": UNIT, "currency": "USD"}},
            headers=dest.headers(),
        ),
        "currency": await client.put(
            f"/console/clients/{world.ref}/bag/currency",
            json={"currency": "EUR", "confirm": True},
            headers=dest.headers(),
        ),
    }
    for name, resp in refusals.items():
        assert resp.status_code == 409, (name, resp.text)
        assert resp.json()["detail"]["code"] == "not_owner", (name, resp.text)
    assert await bag_of(db, world.tenant_id) == (origin.partner_id, DEST_ASSIGNS)
    assert await account_of(db, origin.partner_id) == origin_before
    assert await account_of(db, dest.partner_id) == dest_before


# ── las pruebas ─────────────────────────────────────────────────────────────


async def test_the_origin_confirming_after_the_move_leaves_the_moved_client_out(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    await origin_confirms_after_the_move(client, db_session, admin_headers)


async def test_the_origin_confirming_after_the_destination_assigned_leaves_its_bag_alone(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    await origin_confirms_after_the_destination_assigned(client, db_session, admin_headers)


async def test_the_destinations_money_routes_refuse_a_bag_of_another_partner(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    await a_bag_left_by_the_origin_refuses_the_destination(client, db_session, admin_headers)


async def test_the_wallet_refuses_the_origin_on_the_destinations_bag(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """El servicio, sin la ruta: con la bolsa ya del destino, el origen no asigna,
    no baja, no la bloquea para escribir, no cambia su moneda y no mueve desde
    ella. Y no crea una bolsa para un cliente que ya no tiene."""
    world = await move_world(db_session, origin_bags=True)
    other_id, _other_ref, _ = await make_client(db_session, world.origin)
    of_the_dest, _dest_ref, _ = await make_client(db_session, world.dest)
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200
    assert (await assign(client, world.dest, world.ref, DEST_ASSIGNS)).status_code == 200
    origin = world.origin.partner_id
    origin_before = await account_of(db_session, origin)

    calls = {
        "assign": lambda s: bags.assign(
            s,
            partner_id=origin,
            tenant_id=world.tenant_id,
            amount=UNIT,
            idempotency_key=f"t088-owner:{uuid.uuid4().hex}",
            actor="tests:088",
        ),
        "lower": lambda s: bags.lower(
            s,
            partner_id=origin,
            tenant_id=world.tenant_id,
            amount=UNIT,
            idempotency_key=f"t088-owner:{uuid.uuid4().hex}",
            actor="tests:088",
        ),
        "bag_for_update": lambda s: bags.bag_for_update(s, world.tenant_id, partner_id=origin),
        "change_currency": lambda s: bags.change_currency(
            s, partner_id=origin, tenant_id=world.tenant_id, currency="EUR", actor="tests:088"
        ),
        "move": lambda s: bags.move(
            s,
            partner_id=origin,
            from_tenant_id=world.tenant_id,
            to_tenant_id=other_id,
            amount=UNIT,
            idempotency_key=f"t088-owner:{uuid.uuid4().hex}",
            actor="tests:088",
        ),
    }
    for name, call in calls.items():
        with pytest.raises(bags.WalletError) as refused:
            async with get_sessionmaker()() as session, session.begin():
                await apply_partner_to_session(session, origin)
                await call(session)
        assert (refused.value.code, refused.value.status) == ("not_owner", 409), name

    assert await bag_of(db_session, world.tenant_id) == (world.dest.partner_id, DEST_ASSIGNS)
    assert await account_of(db_session, origin) == origin_before

    # Sin bolsa: el origen tampoco la crea para un cliente que no tiene.
    with pytest.raises(bags.WalletError) as refused:
        async with get_sessionmaker()() as session, session.begin():
            await apply_partner_to_session(session, origin)
            await bags.bag_for_update(session, of_the_dest, partner_id=origin)
    assert (refused.value.code, refused.value.status) == ("not_owner", 409)
    assert await bag_of(db_session, of_the_dest) is None


async def test_the_monthly_refill_skips_a_bag_of_another_partner(
    db_session: AsyncSession,
) -> None:
    """El relleno del día 1 recorre los vínculos del partner. Una bolsa de otro
    partner bajo uno de ellos (un cliente incoherente) no se rellena con el
    dinero de este, y el relleno de las suyas sigue."""
    from tests._move_088 import give_bag, make_side

    ours = await make_side(db_session, "rf", bags=True)
    other = await make_side(db_session, "rg", bags=True)
    mine_id, _mine_ref, _ = await make_client(db_session, ours)
    foreign_id, _foreign_ref, _ = await make_client(db_session, ours)
    await give_bag(ours.partner_id, mine_id, UNIT)
    await give_bag(ours.partner_id, foreign_id, UNIT)
    await db_session.execute(
        sa.update(ClientWallet)
        .where(ClientWallet.tenant_id.in_((mine_id, foreign_id)))
        .values(refill_up_to_micros=3 * UNIT)
    )
    await db_session.execute(
        sa.update(ClientWallet)
        .where(ClientWallet.tenant_id == foreign_id)
        .values(partner_id=other.partner_id)
    )
    await db_session.commit()
    before = await account_of(db_session, ours.partner_id)

    first = datetime.now(UTC).date().replace(day=1)
    next_month = datetime.combine(
        (first + timedelta(days=32)).replace(day=1), datetime.min.time(), UTC
    )
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, ours.partner_id)
        shortfalls = await bags.refill_all(session, partner_id=ours.partner_id, now=next_month)
    assert shortfalls == []
    assert await bag_of(db_session, mine_id) == (ours.partner_id, 3 * UNIT)
    assert await bag_of(db_session, foreign_id) == (other.partner_id, UNIT)
    assert await account_of(db_session, ours.partner_id) == before - 2 * UNIT


async def test_the_reserve_counts_only_the_clients_the_partner_has_today(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """``_sum_caps`` (la reserva de ``GET /console/wallet``): antes del traslado,
    las dos asignaciones; después, solo la del cliente que el origen sigue
    teniendo. La fila del trasladado se queda."""
    from nexus_api.api.console.wallet import _sum_caps

    world = await move_world(db_session, origin_bags=False)
    await kept_client(db_session, world.origin)
    moved_cap = await allocation_of(db_session, world.origin.partner_id, world.tenant_id)
    assert moved_cap is not None
    assert await _sum_caps(world.origin.partner_id) == moved_cap[0] + KEPT

    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200
    assert await _sum_caps(world.origin.partner_id) == KEPT
    assert await allocation_of(db_session, world.origin.partner_id, world.tenant_id) == moved_cap


async def test_the_renewal_cron_moves_no_money_for_the_moved_client(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """El cron de renovación tras el traslado: no siembra asignación en el
    destino, no crea bolsa, no mueve dinero de ninguna cuenta y la fila del
    origen sigue en su sitio. Después, el origen confirma y el trasladado sigue
    fuera.

    ``replenish_allocations`` solo rellena las filas de los clientes que el
    partner tiene hoy: la del trasladado se queda como estaba (sin rellenar y
    sin borrar), la del cliente que el origen sigue teniendo se rellena."""
    from nexus_worker.streams.wallet_renewal_cron import sweep_once

    world, kept_id, _kept_ref = await moved_legacy_world(client, db_session, admin_headers)
    origin, dest = world.origin.partner_id, world.dest.partner_id
    last_month = (datetime.now(UTC).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    await db_session.execute(
        sa.update(PartnerAllocation)
        .where(PartnerAllocation.partner_id == origin)
        .values(remaining=0, period_month=last_month)
    )
    await db_session.commit()
    origin_before, dest_before = (
        await account_of(db_session, origin),
        await account_of(db_session, dest),
    )

    await sweep_once(get_sessionmaker())

    moved_cap = await allocation_of(db_session, origin, world.tenant_id)
    assert moved_cap is not None and moved_cap[1] == 0  # ni rellenada ni borrada
    assert await allocation_of(db_session, origin, kept_id) == (KEPT, KEPT)
    months = dict(
        (
            await db_session.execute(
                sa.select(PartnerAllocation.tenant_id, PartnerAllocation.period_month).where(
                    PartnerAllocation.partner_id == origin
                )
            )
        ).all()
    )
    await db_session.commit()
    assert months[world.tenant_id] == last_month
    assert months[kept_id] == datetime.now(UTC).date().replace(day=1)
    assert await allocation_of(db_session, dest, world.tenant_id) is None
    assert await bag_of(db_session, world.tenant_id) is None
    assert await account_of(db_session, origin) == origin_before
    assert await account_of(db_session, dest) == dest_before

    confirmed = await confirm(client, world.origin)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json() == {"status": "confirmed", "clients": 1}
    assert await bag_of(db_session, world.tenant_id) is None
    assert await bag_of(db_session, kept_id) == (origin, KEPT)


async def test_what_is_left_to_allocate_counts_only_the_clients_the_partner_has_today(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """``allocatable_for`` (``metering/wallet.py``): lo comprado menos los topes
    de los otros clientes del partner. El tope del trasladado ya no cuenta; el
    del cliente que se queda, sí."""
    from nexus_api.metering.wallet import allocatable_for

    world, kept_id, _kept_ref = await moved_legacy_world(client, db_session, admin_headers)
    origin = world.origin.partner_id
    new_id, _ref, _name = await make_client(db_session, world.origin)
    purchased = await account_of(db_session, origin)
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, origin)
        left = await allocatable_for(session, origin, new_id)
        left_for_kept = await allocatable_for(session, origin, kept_id)
    assert left == purchased - KEPT
    assert left_for_kept == purchased

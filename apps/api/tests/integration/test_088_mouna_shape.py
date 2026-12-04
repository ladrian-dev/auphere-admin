"""Spec 088 — el traslado de un cliente con la forma del que se moverá en
producción.

El cliente, con datos inventados:

- sin bolsa (ninguna fila en ``client_wallets``);
- con la asignación heredada del origen (``partner_allocations``): 12,00
  restantes del mes en curso, y el origen sin confirmar «Repartir tu saldo en
  bolsas»;
- con el consumo ilimitado encendido;
- con un agente en un modelo que eligió el partner y que el destino permite;
- sin personas, claves, máquinas ni enlaces de alta: el traslado no cierra nada.

El destino cobra de bolsas. Se comprueba que el traslado sale sin bolsa; que un
turno después responde, lo absorbe el destino y no toca nada del origen; que el
destino asigna saldo por su consola y la puerta lo lee; y que el origen ya no
alcanza ni esa bolsa ni la asignación por el reparto.

El turno pasa por el consumidor de medición de verdad, con el precio fijo de
``test_088_metering_owner.py``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    PartnerAllocation,
    PartnerModelAllowlist,
    Tenant,
    WalletMigrationProposal,
)
from nexus_api.db.models.model_profile import ModelProfile
from nexus_api.metering import wallet
from nexus_api.services.wallet import bags
from tests._move_088 import UNIT, Side, make_client, make_side, money_operator
from tests.integration.test_088_bags_owner import account_of, assign, bag_of
from tests.integration.test_088_metering_owner import (  # noqa: F401  (la fixture)
    _rows,
    _written,
    consumer,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

#: Lo que le queda este mes en la asignación del origen: 12,00.
LEFT: Final = 12 * UNIT
#: El modelo que eligió el partner para el agente; el destino lo permite.
MODEL: Final = "openai/gpt-5.6-sol"
#: Lo que el destino asigna después del traslado.
DEST_ASSIGNS: Final = 5 * UNIT


@dataclass
class Shape:
    origin: Side
    dest: Side
    tenant_id: uuid.UUID
    ref: str
    month: date


async def mouna_shape(db: AsyncSession) -> Shape:
    origin = await make_side(db, "mo", bags=False)
    dest = await make_side(db, "md", bags=True)
    tenant_id, ref, _name = await make_client(db, origin, name="Cliente Forma 088")
    month = datetime.now(UTC).date().replace(day=1)
    db.add(
        PartnerAllocation(
            partner_id=origin.partner_id,
            tenant_id=tenant_id,
            cap=LEFT,
            remaining=LEFT,
            period_month=month,
        )
    )
    model = await db.scalar(sa.select(ModelProfile.id).where(ModelProfile.model_id == MODEL))
    assert model is not None, MODEL
    db.add(
        Agent(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            name="Agente Forma 088",
            status="active",
            respond_model_profile_id=model,
            respond_model_set_by="partner",
        )
    )
    allowed = await db.scalar(
        sa.select(PartnerModelAllowlist.model_id).where(
            PartnerModelAllowlist.partner_id == dest.partner_id,
            PartnerModelAllowlist.model_id == MODEL,
        )
    )
    if allowed is None:
        db.add(PartnerModelAllowlist(partner_id=dest.partner_id, model_id=MODEL))
    await db.execute(
        sa.update(Tenant).where(Tenant.id == tenant_id).values(unlimited_consumption=True)
    )
    await db.commit()
    return Shape(origin=origin, dest=dest, tenant_id=tenant_id, ref=ref, month=month)


async def allocation(db: AsyncSession, shape: Shape) -> tuple[int, int, date] | None:
    row = (
        await db.execute(
            sa.select(
                PartnerAllocation.cap, PartnerAllocation.remaining, PartnerAllocation.period_month
            ).where(
                PartnerAllocation.partner_id == shape.origin.partner_id,
                PartnerAllocation.tenant_id == shape.tenant_id,
            )
        )
    ).first()
    await db.commit()
    return None if row is None else (int(row[0]), int(row[1]), row[2])


async def origin_ledger_rows(test_engine: Any, shape: Shape) -> int:
    async with test_engine.connect() as conn:
        found = await conn.scalar(
            sa.text("SELECT count(*) FROM usage_ledger WHERE partner_id = :p AND tenant_id = :t"),
            {"p": shape.origin.partner_id, "t": shape.tenant_id},
        )
    return int(found or 0)


async def test_the_client_shaped_like_production_moves_and_keeps_answering(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    test_engine: Any,
    consumer: Any,  # noqa: F811
) -> None:
    shape = await mouna_shape(db_session)
    origin, dest = shape.origin.partner_id, shape.dest.partner_id
    headers = await money_operator(db_session, admin_headers)
    left = (LEFT, LEFT, shape.month)

    # La forma, antes de nada.
    assert await bag_of(db_session, shape.tenant_id) is None
    assert await allocation(db_session, shape) == left
    confirmed = await db_session.scalar(
        sa.select(sa.func.count()).where(
            WalletMigrationProposal.partner_id == origin,
            WalletMigrationProposal.confirmed_at.is_not(None),
        )
    )
    await db_session.commit()
    assert confirmed == 0

    # 1. La vista previa no cierra nada, no tiene motivos en contra y el traslado
    #    sale sin bolsa.
    seen = await client.get(
        f"/admin/tenants/{shape.tenant_id}/partner-move",
        params={"to": str(dest)},
        headers=headers,
    )
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["closes"] == {
        "api_keys": 0,
        "machines": 0,
        "signup_links": 0,
        "people": 0,
        "invitations": 0,
        "phones": 0,
        "bag_balance_micros": 0,
        "bag_currency": "USD",
    }
    assert body["blockers"] == []
    assert body["can_confirm"] is True
    assert body["keeps_answering"] == {"answers": True, "reason": "unlimited"}
    assert body["not_allowed"] == {"connectors": [], "models": [], "channel_betas": []}
    moved = await client.post(
        f"/admin/tenants/{shape.tenant_id}/partner-move",
        json={
            "to_partner_id": str(dest),
            "external_client_ref": body["ref"],
            "preview_hash": body["preview_hash"],
        },
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    dest_ref = body["ref"]
    assert await bag_of(db_session, shape.tenant_id) is None, "el traslado no crea bolsa"
    origin_account = await account_of(db_session, origin)
    dest_account = await account_of(db_session, dest)

    # 2. Un turno después: responde por el consumo ilimitado, lo absorbe el
    #    destino y no toca ni la asignación ni el libro del origen.
    assert await wallet.allow_channel_turn(shape.tenant_id) is True
    await consumer._debit_channel_wallet(shape.tenant_id, _rows("forma088-after"))
    assert await _written(test_engine, "record_absorbed", "channel:forma088-after") == [dest]
    assert await origin_ledger_rows(test_engine, shape) == 0
    assert await allocation(db_session, shape) == left
    assert await account_of(db_session, origin) == origin_account

    # 3. El destino asigna saldo por su consola y la puerta lo lee (sin contar
    #    con el ilimitado: antes de asignar no abriría).
    assert await wallet.channel_turn_opens(shape.tenant_id, honor_unlimited=False) is False
    assigned = await assign(client, shape.dest, dest_ref, DEST_ASSIGNS)
    assert assigned.status_code == 200, assigned.text
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, dest)
        facts = await bags.gate_facts(session, dest, shape.tenant_id)
    assert facts == (True, DEST_ASSIGNS)
    assert await wallet.channel_turn_opens(shape.tenant_id, honor_unlimited=False) is True
    assert await account_of(db_session, dest) == dest_account - DEST_ASSIGNS

    # 4. El origen ya no alcanza ni esa bolsa ni la asignación por el reparto.
    #    Por la consola su referencia ya no existe: el 404 opaco de siempre.
    by_console = await assign(client, shape.origin, shape.ref, UNIT)
    assert by_console.status_code == 404, by_console.text
    #    Por el servicio, la bolsa es de otro partner.
    for name, call in {
        "assign": lambda s: bags.assign(
            s,
            partner_id=origin,
            tenant_id=shape.tenant_id,
            amount=UNIT,
            idempotency_key=f"forma088:{uuid.uuid4().hex}",
            actor="tests:088",
        ),
        "lower": lambda s: bags.lower(
            s,
            partner_id=origin,
            tenant_id=shape.tenant_id,
            amount=UNIT,
            idempotency_key=f"forma088:{uuid.uuid4().hex}",
            actor="tests:088",
        ),
    }.items():
        with pytest.raises(bags.WalletError) as refused:
            async with get_sessionmaker()() as session, session.begin():
                await apply_partner_to_session(session, origin)
                await call(session)
        assert (refused.value.code, refused.value.status) == ("not_owner", 409), name
    #    El reparto: ajustar al cliente que se fue es 422; confirmar no lo cuenta.
    adjusted = await client.post(
        "/console/wallet/migration/confirm",
        json={"adjust": {shape.ref: LEFT}},
        headers=shape.origin.headers(),
    )
    assert adjusted.status_code == 422, adjusted.text
    assert adjusted.json()["detail"]["code"] == "invalid_adjust"
    proposal = await client.get("/console/wallet/migration", headers=shape.origin.headers())
    assert proposal.status_code == 200, proposal.text
    assert proposal.json()["clients"] == []
    confirmed_now = await client.post(
        "/console/wallet/migration/confirm", json={}, headers=shape.origin.headers()
    )
    assert confirmed_now.status_code == 200, confirmed_now.text
    assert confirmed_now.json() == {"status": "confirmed", "clients": 0}

    assert await bag_of(db_session, shape.tenant_id) == (dest, DEST_ASSIGNS)
    assert await allocation(db_session, shape) == left
    assert await account_of(db_session, origin) == origin_account
    assert await account_of(db_session, dest) == dest_account - DEST_ASSIGNS
    assert await origin_ledger_rows(test_engine, shape) == 0

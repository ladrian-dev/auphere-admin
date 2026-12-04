"""Spec 088 T045 — avisar antes de apagar el consumo ilimitado (8.1, D8).

``GET`` y ``PUT /admin/tenants/{id}/consumption`` dicen ``would_stop``: si se
apagara ahora el consumo ilimitado, ¿dejaría de abrir la puerta del turno? Es la
misma regla que ``allow_channel_turn``, sin el ilimitado. ``None`` si no se pudo
leer: el panel avisa también entonces (así se calló Mouna en septiembre).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.db.models import Tenant, TenantPlan, TenantStatus
from nexus_api.metering import wallet
from nexus_api.services import operator_identity
from tests.conftest import give_recharged_balance
from tests.integration.wallet._wallet_world import UNIT, money, money_world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _op(db_session: Any, admin_headers: dict[str, str]) -> dict[str, str]:
    account = await operator_identity.create_account(
        db_session, email=f"op-{uuid.uuid4().hex[:6]}@auphere.test", password="x" * 16, role="admin"
    )
    await db_session.commit()
    return {**admin_headers, "X-Operator-Id": str(account.id)}


async def _unlimited(test_engine: Any, tenant_id: uuid.UUID, on: bool) -> None:
    async with test_engine.begin() as conn:
        await conn.execute(
            sa.text("UPDATE tenants SET unlimited_consumption = :on WHERE id = :t"),
            {"on": on, "t": tenant_id},
        )


async def _would_stop(client: Any, tenant_id: uuid.UUID, headers: dict[str, str]) -> Any:
    resp = await client.get(f"/admin/tenants/{tenant_id}/consumption", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["would_stop"]


async def test_with_bags_it_follows_the_balance_of_the_bag(
    client: Any, db_session: Any, admin_headers: dict[str, str], test_engine: Any
) -> None:
    world = await money_world(db_session, roles=())
    t = world.us.tenant_id
    await _unlimited(test_engine, t, True)
    assert await wallet.allow_channel_turn(t) is True, "con el ilimitado, la puerta abre"

    assert await _would_stop(client, t, admin_headers) is True, "la bolsa está a cero"

    resp = await client.post(
        f"/console/clients/{world.us.ref}/bag/assign",
        json={"amount": money(10 * UNIT, "USD")},
        headers=world.headers(),
    )
    assert resp.status_code == 200, resp.text
    assert await _would_stop(client, t, admin_headers) is False


async def test_the_put_answers_it_too(
    client: Any, db_session: Any, admin_headers: dict[str, str], test_engine: Any
) -> None:
    world = await money_world(db_session, roles=())
    t = world.us.tenant_id
    headers = await _op(db_session, admin_headers)

    on = await client.put(
        f"/admin/tenants/{t}/consumption", headers=headers, json={"unlimited": True}
    )
    assert on.status_code == 200, on.text
    assert on.json()["unlimited"] is True
    assert on.json()["would_stop"] is True

    off = await client.put(
        f"/admin/tenants/{t}/consumption", headers=headers, json={"unlimited": False}
    )
    assert off.status_code == 200, off.text
    assert off.json()["would_stop"] is True
    assert await wallet.allow_channel_turn(t) is False, "would_stop dice lo mismo que la puerta"


async def test_with_the_old_allocations_it_follows_the_recharged_balance(
    client: Any, console_world: dict[str, Any], admin_headers: dict[str, str], test_engine: Any
) -> None:
    """El cliente de Mouna: su partner cobra con las asignaciones antiguas."""
    a = console_world["a"]
    await _unlimited(test_engine, a["tenant_id"], True)
    assert await _would_stop(client, a["tenant_id"], admin_headers) is True, "sin saldo recargado"

    await give_recharged_balance(a["partner_id"])
    assert await _would_stop(client, a["tenant_id"], admin_headers) is False


async def test_a_direct_client_never_stops_for_balance(
    client: Any, db_session: Any, admin_headers: dict[str, str]
) -> None:
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name="Cliente directo",
            slug=f"directo-{tenant_id.hex[:8]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db_session.commit()
    assert await _would_stop(client, tenant_id, admin_headers) is False


async def test_an_unreadable_answer_is_null_not_a_guess(
    client: Any,
    db_session: Any,
    admin_headers: dict[str, str],
    test_engine: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = await money_world(db_session, roles=())
    t = world.us.tenant_id
    await _unlimited(test_engine, t, True)

    async def unreadable(*_: Any, **__: Any) -> Any:
        raise RuntimeError("bag unreadable")

    monkeypatch.setattr("nexus_api.services.wallet.bags.gate_facts", unreadable)
    assert await _would_stop(client, t, admin_headers) is None
    # La puerta, en cambio, sigue cerrándose sola si no puede leer.
    await _unlimited(test_engine, t, False)
    assert await wallet.allow_channel_turn(t) is False

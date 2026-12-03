"""Spec 089, T041 — un abono global se registra una vez por turno (requisitos 6.3 y 6.4).

El abono de Amigable no tiene clave de idempotencia: si el modelo lo pide dos
veces en el mismo turno, o si el turno se reintenta, Amigable lo aplicaría dos
veces. Además de ``tool_once`` (que cubre el reintento del turno con
``turno:acción:n``), la herramienta toma una clave propia por contenido —
``turno:billing.register_global_payment:{hash}``— con ``claim_key``:

- dos abonos iguales en el mismo turno: uno solo llega a Amigable y el segundo
  recibe la respuesta del primero;
- un abono que Amigable rechazó (no hizo nada) suelta la clave y se puede repetir;
- un abono que nadie sabe si se aplicó (la respuesta se perdió) no se repite;
- fuera de un turno de canal (Playground, crons) corre sin clave.

Contra la base de verdad (``turn_effects``) con el conector falso del paquete.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_mcp.http import HTTPConnectorUnavailable
from nexus_mcp.servers.amigable_cobro.client import AmigableCobroClient
from nexus_mcp.servers.amigable_cobro.errors import AmigableCobroValidationError
from nexus_mcp.servers.amigable_cobro.schemas import RegisterGlobalPaymentInput
from nexus_mcp.servers.amigable_cobro.tools import (
    RegisterGlobalPayment,
    set_test_client,
    set_test_once,
)
from nexus_worker.runtime.turn_effects import claim_key, effect_for_tool
from nexus_worker.runtime.turns import TurnRef, turn_scope

from nexus_api.core.tenant_context import tenant_context, tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Tenant, TenantPlan, TenantStatus, TurnEffect

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

TOOL = "billing.register_global_payment"

#: Una deudora inventada, como la devuelve el resumen de Amigable.
_ANA = {
    "rank": 1,
    "client_name": "Ana Gómez",
    "client_phone": "+584141110000",
    "client_document": "V-111",
    "total_pending_debt": 100.0,
    "total_emitted": 100.0,
    "total_paid": 0.0,
    "pending_accounts_count": 1,
}


class FakeAmigable(AmigableCobroClient):
    """Sin red: el resumen con una deudora y un abono que se cuenta."""

    def __init__(self, abono: Exception | None = None) -> None:
        self.abono = abono
        self.abono_calls: list[dict[str, Any]] = []

    async def get_resumen(  # type: ignore[override]
        self,
        *,
        client_name: str | None = None,
        client_phone: str | None = None,
        search: str | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        return {"pending_accounts_count": 1}, [dict(_ANA)]

    async def abono_global(self, **fields: Any) -> dict[str, Any]:  # type: ignore[override]
        self.abono_calls.append(fields)
        if self.abono is not None:
            raise self.abono
        amount = float(fields["amount"])
        return {
            "client_name": "Ana Gómez",
            "total_requested": amount,
            "total_applied": amount,
            "leftover_unapplied": 0.0,
            "remaining_global_debt": round(100.0 - amount, 2),
            "affected_accounts_count": 1,
            "affected_accounts": [
                {
                    "transaction_id": 11,
                    "amount_paid": amount,
                    "remaining_debt": round(100.0 - amount, 2),
                    "new_status": "PAID" if amount >= 100.0 else "PARTIAL",
                }
            ],
        }


@pytest.fixture(autouse=True)
def _real_store() -> Iterator[None]:
    # The tools use ``claim_key`` unless a test swaps it: these tests never do.
    set_test_once(None)
    yield
    set_test_client(None)
    set_test_once(None)


async def _tenant(db_session: Any) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name="Cobranza de prueba",
            slug=f"cobranza-{tenant_id.hex[:8]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db_session.commit()
    return tenant_id


def _turn(tenant_id: uuid.UUID) -> TurnRef:
    return TurnRef(tenant_id=tenant_id, conversation_id=uuid.uuid4(), turn_id=uuid.uuid4())


async def _rows(tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        result = await s.execute(
            sa.select(TurnEffect.effect, TurnEffect.idempotency_key, TurnEffect.result)
        )
        return [dict(r) for r in result.mappings().all()]


def _pay(**kw: Any) -> RegisterGlobalPaymentInput:
    return RegisterGlobalPaymentInput(
        **{"name": "Ana Gómez", "amount": 100.0, "payment_method": "CASH", **kw}
    )


async def test_the_global_payment_is_a_charge() -> None:
    assert effect_for_tool(TOOL) == "charge"
    assert effect_for_tool("billing.register_payment") == "charge"


async def test_two_equal_payments_in_a_turn_reach_amigable_once(db_session) -> None:
    tenant_id = await _tenant(db_session)
    fake = FakeAmigable()
    set_test_client(fake)
    ref = _turn(tenant_id)
    with tenant_context(tenant_id), turn_scope(ref):
        first = await RegisterGlobalPayment().run(_pay())
        again = await RegisterGlobalPayment().run(_pay())
        other = await RegisterGlobalPayment().run(_pay(amount=60.0))
    assert len(fake.abono_calls) == 2, "el repetido no llega a Amigable; el distinto sí"
    assert (first.ok, first.replayed) == (True, False)
    assert (again.ok, again.replayed) == (True, True)
    assert again.affected_accounts == first.affected_accounts
    assert other.replayed is False

    rows = await _rows(tenant_id)
    assert len(rows) == 2
    for row in rows:
        assert row["effect"] == "charge"
        assert row["idempotency_key"].startswith(f"{ref.turn_id}:{TOOL}:")
        text = row["idempotency_key"] + json.dumps(row["result"])
        assert "Ana" not in text and "V-111" not in text and "1110000" not in text


async def test_a_rejected_payment_frees_its_key(db_session) -> None:
    tenant_id = await _tenant(db_session)
    fake = FakeAmigable(abono=AmigableCobroValidationError("bad amount"))
    set_test_client(fake)
    with tenant_context(tenant_id), turn_scope(_turn(tenant_id)):
        out = await RegisterGlobalPayment().run(_pay())
        assert out.ok is False
        await RegisterGlobalPayment().run(_pay())
    assert len(fake.abono_calls) == 2
    assert await _rows(tenant_id) == []


async def test_a_lost_answer_is_not_paid_again_in_the_turn(db_session) -> None:
    tenant_id = await _tenant(db_session)
    fake = FakeAmigable(abono=HTTPConnectorUnavailable("timeout"))
    set_test_client(fake)
    with tenant_context(tenant_id), turn_scope(_turn(tenant_id)):
        out = await RegisterGlobalPayment().run(_pay())
        again = await RegisterGlobalPayment().run(_pay())
    assert "puede que se haya registrado" in out.message
    assert again.replayed is True and again.ok is False
    assert len(fake.abono_calls) == 1


async def test_a_key_claimed_by_a_dead_attempt_is_not_run(db_session) -> None:
    tenant_id = await _tenant(db_session)
    ref = _turn(tenant_id)
    runs = 0

    async def boom() -> dict[str, Any]:
        raise RuntimeError("el worker murió a mitad")

    async def pay() -> dict[str, Any]:
        nonlocal runs
        runs += 1
        return {"ok": True}

    with tenant_context(tenant_id), turn_scope(ref):
        with pytest.raises(RuntimeError):
            await claim_key(f"{TOOL}:k", boom)
        # La excepción suelta la clave: el siguiente intento puede correr.
        result, replayed = await claim_key(f"{TOOL}:k", pay)
        assert (result, replayed, runs) == ({"ok": True}, False, 1)

        # Una fila sin resultado es un intento que murió sin anotar: no se repite.
        async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
            await s.execute(
                sa.text(
                    "INSERT INTO turn_effects (tenant_id, turn_id, effect, idempotency_key)"
                    " VALUES (:tenant, :t, 'charge', :key)"
                ),
                {"tenant": tenant_id, "t": ref.turn_id, "key": f"{ref.turn_id}:{TOOL}:dead"},
            )
        result, replayed = await claim_key(f"{TOOL}:dead", pay)
    assert (result, replayed, runs) == (None, True, 1)


async def test_outside_a_turn_it_just_runs(db_session) -> None:
    tenant_id = await _tenant(db_session)
    fake = FakeAmigable()
    set_test_client(fake)
    with tenant_context(tenant_id):
        await RegisterGlobalPayment().run(_pay())
        await RegisterGlobalPayment().run(_pay())
    assert len(fake.abono_calls) == 2
    assert await _rows(tenant_id) == []

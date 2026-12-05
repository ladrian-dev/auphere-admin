"""Spec 088 T042 — un pago manual se queda con el partner que lo recibió (5.4, D5).

Registrar un pago abona el saldo del partner del cliente y, desde la 0248,
guarda ese partner en ``tenant_payments.partner_id``. Después de un traslado,
ese pago ya no se puede anular ni reintentar su abono: el saldo que movería es
del origen y el cliente ya es del destino (``409 payment_partner_changed``). La
lista de pagos de un partner es la de los que se registraron con él, más los de
antes de la 0248 sin partner (clientes directos entonces) de sus clientes de hoy.

Aquí no se llama al traslado (``move_client``, T032): se cambian a mano los dos
registros de la pertenencia, que es lo único que leen los pagos.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.billing.pricing import CREDITS_PER_CENT
from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import PartnerWallet, Tenant, TenantPlan, TenantStatus
from nexus_api.services import operator_identity

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CHANGED = {"code": "payment_partner_changed"}


async def _op(db_session: Any, admin_headers: dict[str, str]) -> dict[str, str]:
    account = await operator_identity.create_account(
        db_session, email=f"op-{uuid.uuid4().hex[:6]}@auphere.test", password="x" * 16, role="admin"
    )
    await db_session.commit()
    return {**admin_headers, "X-Operator-Id": str(account.id)}


def _body(tenant_id: uuid.UUID | None = None, *, month: int = 10) -> dict[str, object]:
    body: dict[str, object] = {
        "period_year": 2026,
        "period_month": month,
        "amount_cents": 7500,
        "method": "transfer",
        "paid_on": f"2026-{month:02d}-10",
    }
    if tenant_id is not None:
        body["tenant_id"] = str(tenant_id)
    return body


async def _move(test_engine: Any, tenant_id: uuid.UUID, to: uuid.UUID) -> None:
    """Los dos registros de la pertenencia pasan al destino."""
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
        await conn.execute(
            sa.text("UPDATE tenants SET partner_id = :p WHERE id = :t"), {"p": to, "t": tenant_id}
        )


async def _purchased(partner_id: uuid.UUID) -> int:
    async with get_sessionmaker()() as s, s.begin():
        await apply_partner_to_session(s, partner_id)
        w = await s.get(PartnerWallet, partner_id)
        return int(w.purchased_remaining) if w else 0


async def _books(test_engine: Any, *partners: uuid.UUID) -> dict[uuid.UUID, tuple[int, int]]:
    """Cada libro: su saldo comprado y cuántos asientos tiene."""
    out: dict[uuid.UUID, tuple[int, int]] = {}
    async with test_engine.connect() as conn:
        for pid in partners:
            entries = await conn.scalar(
                sa.text("SELECT count(*) FROM usage_ledger WHERE partner_id = :p"), {"p": pid}
            )
            out[pid] = (await _purchased(pid), int(entries or 0))
    return out


async def _row_partner(test_engine: Any, payment_id: str) -> uuid.UUID | None:
    async with test_engine.connect() as conn:
        found: uuid.UUID | None = await conn.scalar(
            sa.text("SELECT partner_id FROM tenant_payments WHERE id = :i"), {"i": payment_id}
        )
    return found


async def test_recording_keeps_the_partner_that_received_the_payment(
    client: Any,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
    db_session: Any,
    test_engine: Any,
) -> None:
    a = console_world["a"]
    headers = await _op(db_session, admin_headers)

    by_partner = await client.post(
        f"/admin/partners/{a['partner_id']}/payments", headers=headers, json=_body(a["tenant_id"])
    )
    assert by_partner.status_code == 201, by_partner.text
    assert by_partner.json()["partner_id"] == str(a["partner_id"])
    assert await _row_partner(test_engine, by_partner.json()["id"]) == a["partner_id"]

    by_client = await client.post(
        f"/admin/tenants/{a['tenant_id']}/payments", headers=headers, json=_body(month=11)
    )
    assert by_client.status_code == 201, by_client.text
    assert by_client.json()["partner_id"] == str(a["partner_id"])

    listed = await client.get(f"/admin/tenants/{a['tenant_id']}/payments", headers=admin_headers)
    assert {p["partner_id"] for p in listed.json()} == {str(a["partner_id"])}


async def test_a_direct_client_payment_has_no_partner(
    client: Any, admin_headers: dict[str, str], db_session: Any, test_engine: Any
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
    headers = await _op(db_session, admin_headers)

    made = await client.post(f"/admin/tenants/{tenant_id}/payments", headers=headers, json=_body())
    assert made.status_code == 201, made.text
    assert made.json()["partner_id"] is None
    assert made.json()["credited_cents"] is None
    assert await _row_partner(test_engine, made.json()["id"]) is None


async def test_after_the_move_voiding_by_either_route_is_refused_and_moves_no_money(
    client: Any,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
    db_session: Any,
    test_engine: Any,
) -> None:
    a, b = console_world["a"], console_world["b"]
    headers = await _op(db_session, admin_headers)
    made = await client.post(
        f"/admin/partners/{a['partner_id']}/payments", headers=headers, json=_body(a["tenant_id"])
    )
    assert made.status_code == 201, made.text
    payment = made.json()
    assert payment["credited_cents"] == 7500

    await _move(test_engine, a["tenant_id"], b["partner_id"])
    books = await _books(test_engine, a["partner_id"], b["partner_id"])

    by_client = await client.post(
        f"/admin/tenants/{a['tenant_id']}/payments/{payment['id']}/void", headers=headers
    )
    assert by_client.status_code == 409, by_client.text
    assert by_client.json()["detail"] == CHANGED

    by_origin = await client.post(
        f"/admin/partners/{a['partner_id']}/payments/{payment['id']}/void", headers=headers
    )
    assert by_origin.status_code == 409, by_origin.text
    assert by_origin.json()["detail"] == CHANGED

    # El destino no lo tiene en su lista: no es suyo.
    by_destination = await client.post(
        f"/admin/partners/{b['partner_id']}/payments/{payment['id']}/void", headers=headers
    )
    assert by_destination.status_code == 404

    assert await _books(test_engine, a["partner_id"], b["partner_id"]) == books
    listed = await client.get(f"/admin/tenants/{a['tenant_id']}/payments", headers=admin_headers)
    (row,) = listed.json()
    assert row["voided_at"] is None


async def test_after_the_move_retrying_the_credit_is_refused_and_moves_no_money(
    client: Any,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
    db_session: Any,
    test_engine: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = console_world["a"], console_world["b"]
    headers = await _op(db_session, admin_headers)

    async def credit_fails(**_: Any) -> int:
        raise RuntimeError("ledger down")

    with monkeypatch.context() as m:
        m.setattr("nexus_api.services.manual_payments.credit_payment", credit_fails)
        made = await client.post(
            f"/admin/partners/{a['partner_id']}/payments",
            headers=headers,
            json=_body(a["tenant_id"]),
        )
    assert made.status_code == 201, made.text
    payment = made.json()
    assert payment["credited_cents"] is None, "el abono falló: queda para reintentarlo"

    await _move(test_engine, a["tenant_id"], b["partner_id"])
    books = await _books(test_engine, a["partner_id"], b["partner_id"])

    retried = await client.post(
        f"/admin/partners/{a['partner_id']}/payments/{payment['id']}/credit", headers=headers
    )
    assert retried.status_code == 409, retried.text
    assert retried.json()["detail"] == CHANGED
    assert await _books(test_engine, a["partner_id"], b["partner_id"]) == books


async def test_retrying_the_credit_still_works_for_the_owner_of_now(
    client: Any,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
    db_session: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = console_world["a"]
    headers = await _op(db_session, admin_headers)
    start = await _purchased(a["partner_id"])

    async def credit_fails(**_: Any) -> int:
        raise RuntimeError("ledger down")

    with monkeypatch.context() as m:
        m.setattr("nexus_api.services.manual_payments.credit_payment", credit_fails)
        payment = (
            await client.post(
                f"/admin/partners/{a['partner_id']}/payments",
                headers=headers,
                json=_body(a["tenant_id"]),
            )
        ).json()

    retried = await client.post(
        f"/admin/partners/{a['partner_id']}/payments/{payment['id']}/credit", headers=headers
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["credited_cents"] == 7500
    assert retried.json()["partner_id"] == str(a["partner_id"])
    assert await _purchased(a["partner_id"]) == start + 7500 * CREDITS_PER_CENT


async def test_each_partner_lists_the_payments_recorded_with_it(
    client: Any,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
    db_session: Any,
    test_engine: Any,
) -> None:
    a, b = console_world["a"], console_world["b"]
    headers = await _op(db_session, admin_headers)
    t = a["tenant_id"]

    with_a = (
        await client.post(
            f"/admin/partners/{a['partner_id']}/payments", headers=headers, json=_body(t)
        )
    ).json()
    await _move(test_engine, t, b["partner_id"])
    with_b = await client.post(
        f"/admin/partners/{b['partner_id']}/payments", headers=headers, json=_body(t, month=11)
    )
    assert with_b.status_code == 201, with_b.text
    assert with_b.json()["partner_id"] == str(b["partner_id"])
    # Un pago de antes de la 0248, de cuando el cliente era directo: sin partner.
    legacy = uuid.uuid4()
    async with test_engine.begin() as conn:
        await conn.execute(
            sa.text(
                "INSERT INTO tenant_payments (id, tenant_id, period_year, period_month, "
                "amount_cents, currency, method, paid_on, recorded_by) "
                "VALUES (:i, :t, 2026, 9, 5000, 'USD', 'cash', '2026-09-05', 'op@auphere.test')"
            ),
            {"i": legacy, "t": t},
        )

    of_a = await client.get(f"/admin/partners/{a['partner_id']}/payments", headers=admin_headers)
    assert of_a.status_code == 200, of_a.text
    assert [(p["id"], p["partner_id"]) for p in of_a.json()] == [
        (with_a["id"], str(a["partner_id"]))
    ]
    assert of_a.json()[0]["client_name"] == "Client A One"

    of_b = await client.get(f"/admin/partners/{b['partner_id']}/payments", headers=admin_headers)
    assert of_b.status_code == 200, of_b.text
    assert {p["id"] for p in of_b.json()} == {with_b.json()["id"], str(legacy)}
    assert {p["client_name"] for p in of_b.json() if p["tenant_id"] == str(t)} == {"Client A One"}

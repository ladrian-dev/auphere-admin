"""``/console/wallet`` — lectura del libro Fase 3.

El partner sale del principal. El cliente nunca envía ``partner_id``.
Un cliente ajeno (``/clients/{ref}/allocation``) es el mismo 404 opaco
que un ref que no existe. La lista nunca incluye filas de otro partner.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.deps import get_db_session
from nexus_api.billing.pricing import CURRENCY, cents_to_credits, credits_to_cents
from nexus_api.core.console_auth import ConsolePrincipal, require_console_principal
from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog, PartnerTenant
from nexus_api.db.models.partner_wallet import PartnerAllocation
from nexus_api.metering.wallet import (
    InsufficientCap,
    OverAllocation,
    SameClient,
    move_allocation,
    read_wallet,
    set_allocation,
)

from .deps import ClientRef, resolve_mapping, unknown_client
from .schemas_wallet import (
    AllocationIn,
    AllocationOut,
    MoveAllocationIn,
    MoveAllocationOut,
    WalletOut,
)

router = APIRouter()
log = structlog.get_logger(__name__)


def _empty() -> WalletOut:
    return WalletOut(
        included_remaining_cents=0,
        purchased_remaining_cents=0,
        available_cents=0,
        reserve_cents=0,
        included_expires_at=None,
        exhausted=True,
    )


async def _sum_caps(partner_id: uuid.UUID) -> int:
    """Suma de caps del partner bajo RLS. Ilegible → 0 (fail-closed).

    Spec 088 (revisión del 2026-12-04): solo las de los clientes que el partner
    tiene hoy. La de un cliente trasladado se queda con el origen, pero ya no
    reserva nada de su saldo."""
    from nexus_api.services.wallet.bags import owned_today

    try:
        sm = get_sessionmaker()
        async with sm() as session, session.begin():
            await apply_partner_to_session(session, partner_id)
            caps = (
                await session.execute(
                    sa.select(PartnerAllocation.tenant_id, PartnerAllocation.cap).where(
                        PartnerAllocation.partner_id == partner_id,
                    )
                )
            ).all()
            mine = await owned_today(session, partner_id, [tenant_id for tenant_id, _cap in caps])
        return sum(int(cap or 0) for tenant_id, cap in caps if tenant_id in mine)
    except Exception as exc:
        log.warning("wallet.caps_unreadable", partner_id=str(partner_id), error=str(exc))
        return 0


async def _list_allocations(partner_id: uuid.UUID) -> list[AllocationOut]:
    """Asignaciones del partner. ``client_ref``; nunca ``tenant_id``."""
    sm = get_sessionmaker()
    async with sm() as session, session.begin():
        await apply_partner_to_session(session, partner_id)
        rows = (
            await session.execute(
                sa.select(
                    PartnerTenant.external_client_ref,
                    PartnerAllocation.cap,
                    PartnerAllocation.remaining,
                )
                .join(
                    PartnerTenant,
                    sa.and_(
                        PartnerTenant.partner_id == PartnerAllocation.partner_id,
                        PartnerTenant.tenant_id == PartnerAllocation.tenant_id,
                    ),
                )
                .where(PartnerAllocation.partner_id == partner_id)
                .order_by(PartnerTenant.external_client_ref)
            )
        ).all()
    return [_allocation_out(ref, int(cap), int(remaining)) for ref, cap, remaining in rows]


def _allocation_out(ref: str, cap: int, remaining: int) -> AllocationOut:
    """A cap as the partner reads it: money, rounded down to the cent."""
    return AllocationOut(
        client_ref=ref,
        cap_cents=credits_to_cents(cap),
        remaining_cents=credits_to_cents(remaining),
    )


def _signed_cents(credits: int) -> int:
    return credits_to_cents(credits) if credits >= 0 else -credits_to_cents(-credits)


@router.get("/wallet", response_model=WalletOut)
async def get_wallet(
    principal: ConsolePrincipal = Depends(require_console_principal("usage:read")),
) -> WalletOut:
    """Saldo del partner que llama. Libro ilegible → 0 (fail-closed).

    ``reserve`` = ``available`` - suma de caps.
    """
    snap = await read_wallet(principal.partner.id)
    if snap is None:
        return _empty()
    caps = await _sum_caps(principal.partner.id)
    # R7.1: el porcentaje usado se calcula aquí con el tamaño del pool;
    # derivarlo en el cliente de restas daría un número que no significa nada.
    pool_size = int(principal.partner.weekly_pool_tokens or 0)
    used = max(0, pool_size - snap.included_remaining)
    # Spec 027 (D5): the partner reads what is left, in money; the pool size
    # itself does not travel.
    # Spec 047 (46.1): con bolsas, las cifras de arriba de Consumo en la moneda
    # de la cuenta (lo asignable sin el pool y lo que hay en bolsas).
    from nexus_api.services.wallet.turns import bags_on
    from nexus_api.services.wallet.usage_lines import balances

    figures = await balances(principal.partner.id) if await bags_on(principal.partner.id) else None
    return WalletOut(
        bags_active=figures is not None,
        account_currency=figures.currency if figures else None,
        assignable_micros=figures.available if figures else None,
        in_bags_micros=figures.in_bags if figures else None,
        in_bags_approx=figures.approx if figures else None,
        included_remaining_cents=credits_to_cents(snap.included_remaining),
        purchased_remaining_cents=credits_to_cents(snap.purchased_remaining),
        available_cents=credits_to_cents(snap.available),
        reserve_cents=_signed_cents(snap.available - caps),
        included_expires_at=snap.included_expires_at,
        exhausted=snap.empty,
        included_percent_used=100.0
        if pool_size <= 0
        else min(100.0, round(used * 100.0 / pool_size, 2)),
        currency=CURRENCY,
    )


@router.get("/wallet/allocations", response_model=list[AllocationOut])
async def list_wallet_allocations(
    principal: ConsolePrincipal = Depends(require_console_principal("usage:read")),
) -> list[AllocationOut]:
    """Asignaciones del partner que llama. Libro o lista ilegible → []."""
    try:
        if await read_wallet(principal.partner.id) is None:
            return []
        return await _list_allocations(principal.partner.id)
    except Exception as exc:
        log.warning(
            "wallet.allocations_unreadable",
            partner_id=str(principal.partner.id),
            error=str(exc),
        )
        return []


@router.get(
    "/clients/{ref}/allocation",
    response_model=AllocationOut,
    responses={404: {"description": "Unknown client reference."}},
)
async def get_client_allocation(
    ref: str = ClientRef,
    principal: ConsolePrincipal = Depends(require_console_principal("usage:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AllocationOut:
    """Asignación de un cliente propio. El de otro partner es 404 opaco."""
    mapping = await resolve_mapping(session, principal, ref)
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        row = await session.scalar(
            sa.select(PartnerAllocation).where(
                PartnerAllocation.partner_id == principal.partner.id,
                PartnerAllocation.tenant_id == mapping.tenant_id,
            )
        )
    if row is None:
        raise unknown_client()
    return _allocation_out(ref, int(row.cap), int(row.remaining))


@router.put(
    "/clients/{ref}/allocation",
    response_model=AllocationOut,
    responses={
        404: {"description": "Unknown client reference."},
        409: {"description": "Sum of caps would exceed wallet available."},
    },
)
async def put_client_allocation(
    body: AllocationIn,
    ref: str = ClientRef,
    principal: ConsolePrincipal = Depends(require_console_principal("usage:write")),
    session: AsyncSession = Depends(get_db_session),
) -> AllocationOut:
    """Fija el cap de un cliente propio. El de otro partner es 404 opaco.

    Para mover tope entre dos clientes está ``POST /wallet/allocations/move``
    (spec 016): una transacción, no dos PUT.
    """
    mapping = await resolve_mapping(session, principal, ref)
    try:
        row = await set_allocation(
            principal.partner.id, mapping.tenant_id, cents_to_credits(body.cap_cents)
        )
    except OverAllocation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "over_allocated"},
        ) from None
    # Spec 033 (R7.3): setting a client's monthly cap is a decision about
    # money, and the audit names the person — like moving cap already did.
    async with session.begin():
        session.add(
            AuditLog(
                tenant_id=None,
                actor=principal.actor,
                action="console.allocation.set",
                target=f"partner:{principal.partner.id}",
                after_json={"to": ref, "amount_cents": body.cap_cents},
            )
        )
    return _allocation_out(ref, int(row.cap), int(row.remaining))


@router.post(
    "/wallet/allocations/move",
    response_model=MoveAllocationOut,
    responses={
        404: {"description": "Unknown client reference."},
        422: {"description": "same_client · insufficient_cap {cap_cents, amount_cents}."},
    },
)
async def move_wallet_allocation(
    body: MoveAllocationIn,
    principal: ConsolePrincipal = Depends(require_console_principal("usage:write")),
    session: AsyncSession = Depends(get_db_session),
) -> MoveAllocationOut:
    """Mueve ``amount_cents`` de tope de un cliente propio a otro, de una vez.

    Spec 016 (R3.1-R3.3). Los dos refs se resuelven ANTES de la transacción:
    un ref ajeno o inexistente es el mismo 404 opaco de siempre y no toca
    nada. En cualquier error ningún tope cambia. Deja ``console.allocation.move``
    en la auditoría del partner.
    """
    source = await resolve_mapping(session, principal, body.from_ref)
    target = await resolve_mapping(session, principal, body.to_ref)
    if source.tenant_id == target.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "same_client"},
        )
    qty = cents_to_credits(body.amount_cents)
    try:
        from_row, to_row = await move_allocation(
            principal.partner.id, source.tenant_id, target.tenant_id, qty
        )
    except SameClient:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "same_client"},
        ) from None
    except InsufficientCap as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "insufficient_cap",
                "cap_cents": credits_to_cents(exc.cap),
                "amount_cents": body.amount_cents,
            },
        ) from None
    except OverAllocation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "over_allocated"},
        ) from None
    async with session.begin():
        session.add(
            AuditLog(
                tenant_id=None,
                actor=principal.actor,
                action="console.allocation.move",
                target=f"partner:{principal.partner.id}",
                after_json={
                    "from": body.from_ref,
                    "to": body.to_ref,
                    "amount_cents": body.amount_cents,
                    "qty": qty,
                },
            )
        )
    return MoveAllocationOut.model_validate(
        {
            "from": _allocation_out(body.from_ref, int(from_row.cap), int(from_row.remaining)),
            "to": _allocation_out(body.to_ref, int(to_row.cap), int(to_row.remaining)),
        }
    )


# ``POST /wallet/purchased`` vivía aquí y **se borró con la spec 005**.
#
# Su propia docstring anunciaba el final: «cuando exista Stripe, el crédito
# entrará por el webhook del pago confirmado y no por esta llamada, que
# entonces sobra». Ya existe.
#
# Se borra en vez de apagarse por entorno. Estaba viva en dev y respondía 404
# opaco en producción, que es una forma de decir «esto existe pero aquí no»;
# una puerta que añade saldo sin cobro no debe existir ni apagada, porque el
# día que alguien cambie una condición de entorno por error, vuelve.
#
# La recarga de operador —``POST /admin/partners/{id}/wallet/purchased``, con
# token de admin y auditoría— sigue donde estaba: eso es la decisión de una
# persona con rastro, que es otra cosa.
#
# Vigilado por ``tests/integration/test_wallet_purchased_is_gone.py``.

"""``/admin/tenants/{tenant_id}/partner-move`` — mover un cliente a otro
partner (spec 088, historia 1; contracts/admin-api.md §1 y §2).

- ``GET`` es la vista previa: no escribe nada y dice lo que viaja, lo que se
  cierra, si el agente seguirá respondiendo, lo que el destino no permite, lo
  que se repara, los rechazos y la huella (D6).
- ``POST`` confirma con esa huella: recalcula la vista previa bajo los bloqueos
  del traslado y lo aplica todo o nada (D3).

Las dos exigen un operador habilitado con el permiso ``money`` (D17). Todo lo
que hacen vive en ``services/client_ownership.py``; aquí solo está el HTTP.
Los errores llevan ``detail.code``, que es lo que el panel traduce.

También el permiso imperativo que comparten Facturación y la ficha del partner
(:func:`money_operator_or_refuse`): esas rutas aceptan el token de
administración solo para lo que no cambia la pertenencia, y los errores
pasajeros (:func:`transient`), que esas rutas y las de aquí devuelven como
``503`` con su código en vez de un 500.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Final

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.admin.operator import operator_actor, require_money
from nexus_api.api.deps import get_db_session
from nexus_api.core.operator_permissions import has_permission
from nexus_api.core.security import require_admin_token
from nexus_api.db.models import OperatorAccount
from nexus_api.services import client_ownership
from nexus_api.services.client_ownership import OwnershipError
from nexus_api.services.wallet import fx
from nexus_api.services.wallet.bags import WalletError

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/tenants", dependencies=[Depends(require_admin_token)])


# ── esquemas (contracts/admin-api.md §1 y §2) ──────────────────────────────


class PartnerRefOut(BaseModel):
    id: uuid.UUID
    name: str


class MoveTravelsOut(BaseModel):
    conversations: int
    contacts: int
    agents: int
    channels: int
    connectors: int


class MoveClosesOut(BaseModel):
    api_keys: int
    machines: int
    signup_links: int
    #: I23 (Luis, 2026-12-03): las personas del cliente pierden el acceso y el
    #: destino las vuelve a invitar. Personas activas, invitaciones pendientes y
    #: teléfonos de la app vivos.
    people: int
    invitations: int
    phones: int
    bag_balance_micros: int
    bag_currency: str


class KeepsAnsweringOut(BaseModel):
    answers: bool
    #: ``unlimited`` o ``needs_balance`` (6.1).
    reason: str


class NotAllowedModelOut(BaseModel):
    agent_name: str
    model_id: str


class NotAllowedOut(BaseModel):
    connectors: list[str]
    models: list[NotAllowedModelOut]
    channel_betas: list[str]


class BlockerOut(BaseModel):
    code: str


class PartnerMovePreviewOut(BaseModel):
    tenant_id: uuid.UUID
    tenant_name: str
    from_partner: PartnerRefOut
    to_partner: PartnerRefOut
    ref: str
    ref_proposed: str
    travels: MoveTravelsOut
    closes: MoveClosesOut
    keeps_answering: KeepsAnsweringOut
    not_allowed: NotAllowedOut
    repairs: list[str]
    receipt_by_destination: bool
    blockers: list[BlockerOut]
    can_confirm: bool
    preview_hash: str


class PartnerMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_partner_id: uuid.UUID
    #: La referencia en el destino; sin ella, la que propone la vista previa.
    #: La regla del alta se comprueba en el servicio, para responder ``invalid_ref``.
    external_client_ref: str | None = None
    preview_hash: str = Field(min_length=1, max_length=128)


class MoveClosedOut(BaseModel):
    api_keys: int
    machines: int
    signup_links: int
    people: int
    invitations: int
    phones: int
    bag_returned_micros: int
    bag_currency: str


class PartnerMoveOut(BaseModel):
    tenant_id: uuid.UUID
    from_partner_id: uuid.UUID
    to_partner_id: uuid.UUID
    ref: str
    closed: MoveClosedOut
    repaired: list[str]
    moved_at: datetime


# ── lo que comparten las rutas de la pertenencia ───────────────────────────


def refusal(err: OwnershipError | WalletError) -> HTTPException:
    """Un rechazo del servicio (o de la bolsa, al final del traslado) con su
    ``detail.code``."""
    if isinstance(err, OwnershipError):
        return HTTPException(status_code=err.status, detail=err.detail())
    return HTTPException(status_code=err.status, detail={"code": err.code})


#: Lo pasajero de Postgres: un interbloqueo (``40P01``) o un fallo de
#: serialización (``40001``). El cliente cambiaba a la vez por otro lado (un cobro,
#: otro traslado); nada quedó escrito y repetir la petición basta.
_TRANSIENT_SQLSTATES: Final = frozenset({"40P01", "40001"})


def transient(err: Exception) -> HTTPException | None:
    """``503`` con ``detail.code`` para lo que se arregla repitiendo, o ``None``
    para cualquier otra cosa, que quien llama vuelve a lanzar tal cual:

    - ``client_busy``: un interbloqueo o un fallo de serialización;
    - ``fx_unavailable``: sin cambio del BCE para hoy (al devolver la bolsa en
      su moneda, ``lower()``), el código de siempre de la cartera."""
    if isinstance(err, fx.FxUnavailable):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={"code": "fx_unavailable"}
        )
    if isinstance(err, DBAPIError):
        sqlstate = getattr(err.orig, "sqlstate", None)
        if sqlstate in _TRANSIENT_SQLSTATES:
            log.warning("ownership.transient", sqlstate=sqlstate)
            return HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "client_busy"},
                headers={"Retry-After": "1"},
            )
    return None


def money_operator_or_refuse(operator: OperatorAccount | None) -> OperatorAccount:
    """D17 para las ramas de Facturación y de la ficha del partner que cambian la
    pertenencia. Las mismas respuestas que :func:`require_money`: 400 sin
    operador, 403 ``forbidden`` sin el permiso. Es imperativo porque esas rutas
    aceptan el token solo para lo demás, y una dependencia respondería antes que
    la validación del cuerpo."""
    if operator is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Missing X-Operator-Id header"
        )
    if not has_permission(operator.role, "money"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")
    return operator


# ── §1 y §2 ────────────────────────────────────────────────────────────────


@router.get("/{tenant_id}/partner-move", response_model=PartnerMovePreviewOut)
async def preview_partner_move(
    tenant_id: uuid.UUID,
    to: uuid.UUID = Query(..., description="El partner de destino"),
    ref: str | None = Query(default=None, description="La referencia que escribe el operador"),
    _operator: OperatorAccount = Depends(require_money),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """La vista previa del traslado (1.1): no escribe nada."""
    try:
        async with session.begin():
            seen = await client_ownership.preview_move(
                session, tenant_id=tenant_id, to_partner_id=to, ref=ref
            )
    except OwnershipError as err:
        raise refusal(err) from None
    except DBAPIError as err:
        busy = transient(err)
        if busy is None:
            raise
        raise busy from None
    return seen.body()


@router.post("/{tenant_id}/partner-move", response_model=PartnerMoveOut)
async def confirm_partner_move(
    tenant_id: uuid.UUID,
    body: PartnerMoveIn,
    operator: OperatorAccount = Depends(require_money),
    session: AsyncSession = Depends(get_db_session),
) -> PartnerMoveOut:
    """Confirmar el traslado con la huella de la vista previa (2.1, 2.2)."""
    try:
        async with session.begin():
            moved = await client_ownership.move_client(
                session,
                tenant_id=tenant_id,
                to_partner_id=body.to_partner_id,
                ref=body.external_client_ref,
                preview_hash=body.preview_hash,
                actor=operator_actor(operator),
            )
    except (OwnershipError, WalletError) as err:
        raise refusal(err) from None
    except (DBAPIError, fx.FxUnavailable) as err:
        busy = transient(err)
        if busy is None:
            raise
        raise busy from None
    log.info(
        "tenant.partner_moved",
        tenant_id=str(tenant_id),
        from_partner_id=str(moved.from_partner_id),
        to_partner_id=str(moved.to_partner_id),
        repaired=list(moved.repaired),
    )
    return PartnerMoveOut(
        tenant_id=moved.tenant_id,
        from_partner_id=moved.from_partner_id,
        to_partner_id=moved.to_partner_id,
        ref=moved.ref,
        closed=MoveClosedOut(**moved.closed),
        repaired=list(moved.repaired),
        moved_at=moved.moved_at,
    )

"""Admin CRUD for the partner platform (ADR-028) — operator panel only.

Everything here runs under ``require_admin_token`` and as the table
owner (no tenant scope): these are platform tables. The one-time
plaintext key is returned exactly once from create/rotate; only the
SHA-256 lands in the DB.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.admin.operator import (
    operator_actor,
    operator_from_header,
    require_enabled_operator,
)
from nexus_api.api.admin.partner_invitations import invitation_error, result_out
from nexus_api.api.admin.partner_move import money_operator_or_refuse, refusal, transient
from nexus_api.api.deps import get_db_session
from nexus_api.core.partner_keys import generate_api_key
from nexus_api.core.security import require_admin_token
from nexus_api.db.models import (
    AuditLog,
    OperatorAccount,
    Partner,
    PartnerApiKey,
    PartnerTenant,
    Tenant,
)
from nexus_api.repositories import AuditRepository
from nexus_api.repositories.partner import (
    EmbedAuditRepository,
    PartnerApiKeyRepository,
    PartnerRepository,
    PartnerTenantRepository,
)
from nexus_api.schemas.partner import (
    ApiKeyCreatedOut,
    ApiKeyCreateIn,
    ApiKeyOut,
    ApiKeyRotateIn,
    EmbedAuditEntryOut,
    OwnerStateOut,
    PartnerAuditLineOut,
    PartnerCreatedOut,
    PartnerCreateIn,
    PartnerInvitationOut,
    PartnerMemberOut,
    PartnerMembersOut,
    PartnerOut,
    PartnerTenantLinkIn,
    PartnerTenantOut,
    PartnerUpdateIn,
    PartnerUsageOut,
)
from nexus_api.services import client_ownership, owner_invitation
from nexus_api.services.client_ownership import OwnershipError
from nexus_api.services.console_v2 import born_on_new_console
from nexus_api.services.owner_invitation import OwnerInvitationError
from nexus_api.services.wallet import fx

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/partners", dependencies=[Depends(require_admin_token)])


async def _get_partner_or_404(session: AsyncSession, partner_id: uuid.UUID) -> Partner:
    partner = await PartnerRepository(session).get(partner_id)
    if partner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"partner {partner_id} not found",
        )
    return partner


def _admin_actor(token: str) -> str:
    """Platform audit actor. First 8 of the bearer only — never the secret."""
    return f"admin:{token[:8]}"


def _partner_snapshot(partner: Partner) -> dict[str, Any]:
    # Only the partner's own columns: the counts and the balance are reads of
    # other tables and would make every audit diff look like a change.
    return PartnerOut.model_validate(partner).model_dump(
        mode="json",
        exclude={
            "clients_count",
            "members_count",
            "available_cents",
            "billing_mode",
            "card_brand",
            "card_last4",
            "card_saved_at",
            "charges_paused",
        },
    )


async def _with_facts(session: AsyncSession, partners: list[Partner]) -> list[PartnerOut]:
    """Spec 031 (R4.1): each partner with its clients, people and balance.

    Two grouped counts for the whole list, then one balance read per partner
    under **that partner's** GUC (``read_wallet``) — ``partner_wallets`` is
    FORCE RLS and there is no cross-partner read of it on purpose.
    """
    import sqlalchemy as sa

    from nexus_api.billing.pricing import credits_to_cents
    from nexus_api.db.models.partner_membership import MembershipStatus, PartnerMembership
    from nexus_api.metering.wallet import read_wallet
    from nexus_api.services.partner_billing import billing_summary

    ids = [p.id for p in partners]
    if not ids:
        return []
    clients: dict[uuid.UUID, int] = {
        pid: int(n)
        for pid, n in (
            await session.execute(
                sa.select(PartnerTenant.partner_id, sa.func.count())
                .where(PartnerTenant.partner_id.in_(ids))
                .group_by(PartnerTenant.partner_id)
            )
        ).all()
    }
    members: dict[uuid.UUID, int] = {
        pid: int(n)
        for pid, n in (
            await session.execute(
                sa.select(PartnerMembership.partner_id, sa.func.count())
                .where(PartnerMembership.partner_id.in_(ids))
                .where(PartnerMembership.status == MembershipStatus.ACTIVE.value)
                .group_by(PartnerMembership.partner_id)
            )
        ).all()
    }
    out: list[PartnerOut] = []
    for p in partners:
        row = PartnerOut.model_validate(p)
        row.clients_count = int(clients.get(p.id, 0))
        row.members_count = int(members.get(p.id, 0))
        snap = await read_wallet(p.id)
        row.available_cents = None if snap is None else credits_to_cents(snap.purchased_remaining)
        # Spec 041: the card and how it is charged, read under the same GUC.
        try:
            billing = await billing_summary(p.id)
        except Exception:  # pragma: no cover - a list never dies for one partner
            billing = None
        if billing is not None:
            row.billing_mode = billing.mode
            row.card_brand = billing.card_brand
            row.card_last4 = billing.card_last4
            row.card_saved_at = billing.card_saved_at
            row.charges_paused = billing.paused_reason is not None
        out.append(row)
    return out


def _key_snapshot(key: PartnerApiKey) -> dict[str, Any]:
    """Public key metadata only. No plaintext, hash, or raw secret."""
    return ApiKeyOut.model_validate(key).model_dump(mode="json")


@router.get("", response_model=list[PartnerOut])
async def list_partners(session: AsyncSession = Depends(get_db_session)) -> list[PartnerOut]:
    partners = await PartnerRepository(session).list_all()
    return await _with_facts(session, list(partners))


@router.post("", response_model=PartnerCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_partner(
    body: PartnerCreateIn,
    session: AsyncSession = Depends(get_db_session),
    operator: OperatorAccount = Depends(require_enabled_operator),
) -> PartnerCreatedOut:
    """Spec 052: en una transacción, el partner con la consola encendida, la
    invitación de su propietario y la auditoría de ambos. El correo sale después,
    fuera de ella: si no sale, el partner y la invitación siguen en pie y el
    operador lo ve en la respuesta, con el enlace."""
    actor = operator_actor(operator)
    try:
        async with session.begin():
            partner = await PartnerRepository(session).create(
                # Nace con la consola nueva, la de todos los partners, y encendida:
                # el correo llevaría, si no, a una pantalla de «sin acceso» (D4).
                born_on_new_console(
                    Partner(
                        id=uuid.uuid4(),
                        name=body.name,
                        slug=body.slug,
                        console_enabled=True,
                    )
                )
            )
            await EmbedAuditRepository(session).record(
                event="partner.created",
                partner_id=partner.id,
                payload={"slug": body.slug},
            )
            issued = await owner_invitation.issue_for_new_partner(
                session, partner, email=body.owner_email, actor=actor
            )
            await session.refresh(partner)
            await AuditRepository(session).record(
                actor=actor,
                action="partner.create",
                target=f"partner:{partner.id}",
                before=None,
                after=_partner_snapshot(partner),
                platform=True,
            )
    except OwnerInvitationError as exc:
        raise invitation_error(exc) from None
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"code": "slug_taken"}
        ) from exc
    delivered = await owner_invitation.deliver(issued)
    return PartnerCreatedOut(
        **PartnerOut.model_validate(partner).model_dump(), invitation=result_out(delivered)
    )


@router.get("/{partner_id}", response_model=PartnerOut)
async def get_partner(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> PartnerOut:
    partner = await _get_partner_or_404(session, partner_id)
    return (await _with_facts(session, [partner]))[0]


@router.get("/{partner_id}/members", response_model=PartnerMembersOut)
async def list_partner_members(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> PartnerMembersOut:
    """Spec 031 (R4.6): who works in this partner's console, and who is invited.
    Spec 052: only live invitations, and what can be done about its owner.

    ``partner_memberships`` and ``partner_invitations`` are platform tables
    (no RLS: the console gate reads them before any scope exists); the
    partner comes from the path and filters every query.
    """
    import sqlalchemy as sa

    from nexus_api.db.models.console_identity import ConsoleAccount
    from nexus_api.db.models.partner_membership import PartnerMembership

    partner = await _get_partner_or_404(session, partner_id)
    rows = (
        await session.execute(
            sa.select(PartnerMembership, ConsoleAccount.last_login_at)
            .outerjoin(
                ConsoleAccount,
                sa.cast(ConsoleAccount.id, sa.String) == PartnerMembership.user_id,
            )
            .where(PartnerMembership.partner_id == partner_id)
            .order_by(PartnerMembership.created_at)
        )
    ).all()
    state = await owner_invitation.read_state(session, partner)
    return PartnerMembersOut(
        members=[
            PartnerMemberOut(
                id=m.id,
                email=m.email,
                display_name=m.display_name,
                role=m.role,
                status=m.status,
                accepted_at=m.accepted_at,
                last_login_at=last_login,
                created_at=m.created_at,
            )
            for m, last_login in rows
        ],
        invitations=[
            PartnerInvitationOut(
                id=i.id,
                email=i.email,
                role=i.role,
                expires_at=i.expires_at,
                created_at=i.created_at,
                last_sent_at=i.last_sent_at,
                from_auphere=owner_invitation.is_from_auphere(i),
            )
            for i in state.invitations
        ],
        owner=OwnerStateOut(
            has_active_owner=state.has_active_owner,
            can_invite=state.can_invite,
            can_resend=state.can_resend,
            block=state.block,
            expired_email=state.expired_email,
            expired_at=state.expired_at,
            suggested_email=state.suggested_email,
        ),
    )


@router.patch("/{partner_id}", response_model=PartnerOut)
async def update_partner(
    partner_id: uuid.UUID,
    body: PartnerUpdateIn,
    session: AsyncSession = Depends(get_db_session),
    actor: str = Depends(require_admin_token),
) -> PartnerOut:
    async with session.begin():
        partner = await _get_partner_or_404(session, partner_id)
        before = _partner_snapshot(partner)
        changes = body.model_dump(exclude_unset=True, exclude_none=True)
        # Blueprint refs (Fase 2b): empty string clears; a non-empty value
        # must exist so a typo doesn't surface later as a broken provision.
        if "default_seed_template" in changes:
            if changes["default_seed_template"] == "":
                changes["default_seed_template"] = None
            else:
                from nexus_api.services.templating.seed_templates import list_seed_templates

                if changes["default_seed_template"] not in list_seed_templates():
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=f"seed template {changes['default_seed_template']!r} not found",
                    )
        if "default_connector_slug" in changes:
            if changes["default_connector_slug"] == "":
                changes["default_connector_slug"] = None
            else:
                import sqlalchemy as sa

                from nexus_api.db.models import Connector

                connector = await session.scalar(
                    sa.select(Connector).where(Connector.slug == changes["default_connector_slug"])
                )
                if connector is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=f"connector {changes['default_connector_slug']!r} not found",
                    )
                # Spec 060 (4.3): el conector por defecto de un partner tiene que estar
                # disponible para él, o el alta de sus clientes fallaría.
                from nexus_api.services.connectors.availability import (
                    unavailable_slugs_for_partner,
                )

                if connector.slug in await unavailable_slugs_for_partner(session, partner.id):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail={"code": "default_connector_unavailable"},
                    )
        for field, value in changes.items():
            setattr(partner, field, value)
        # ``updated_at`` is server-side ``onupdate``: the flush expires it,
        # and reading it after the block (outside the async context) raises
        # MissingGreenlet — a 500 on a request that already committed. Load
        # it here, while there is still a greenlet to do the IO.
        await session.flush()
        await session.refresh(partner)
        if changes:
            await EmbedAuditRepository(session).record(
                event="partner.updated",
                partner_id=partner.id,
                payload={"fields": sorted(changes)},
            )
            await AuditRepository(session).record(
                actor=_admin_actor(actor),
                action="partner.update",
                target=f"partner:{partner.id}",
                before=before,
                after=_partner_snapshot(partner),
                platform=True,
            )
    return (await _with_facts(session, [partner]))[0]


# ── API keys ─────────────────────────────────────────────────────────────────


@router.get("/{partner_id}/keys", response_model=list[ApiKeyOut])
async def list_keys(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> list[ApiKeyOut]:
    await _get_partner_or_404(session, partner_id)
    keys = await PartnerApiKeyRepository(session).list_for_partner(partner_id)
    return [ApiKeyOut.model_validate(k) for k in keys]


@router.post(
    "/{partner_id}/keys",
    response_model=ApiKeyCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_key(
    partner_id: uuid.UUID,
    body: ApiKeyCreateIn,
    session: AsyncSession = Depends(get_db_session),
) -> ApiKeyCreatedOut:
    generated = generate_api_key(body.type)
    async with session.begin():
        await _get_partner_or_404(session, partner_id)
        key = await PartnerApiKeyRepository(session).create(
            PartnerApiKey(
                id=uuid.uuid4(),
                partner_id=partner_id,
                type=body.type,
                prefix_snippet=generated.prefix_snippet,
                key_hash=generated.key_hash,
                scopes=body.scopes,
                allowed_origins=body.allowed_origins,
                expires_at=body.expires_at,
            )
        )
        await EmbedAuditRepository(session).record(
            event="key.created",
            partner_id=partner_id,
            api_key_id=key.id,
            payload={"type": body.type, "scopes": body.scopes},
        )
    return ApiKeyCreatedOut(
        plaintext=generated.plaintext, **ApiKeyOut.model_validate(key).model_dump()
    )


@router.post(
    "/{partner_id}/keys/{key_id}/rotate",
    response_model=ApiKeyCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def rotate_key(
    partner_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyRotateIn,
    session: AsyncSession = Depends(get_db_session),
    actor: str = Depends(require_admin_token),
) -> ApiKeyCreatedOut:
    """Create a replacement key and put the old one on a grace timer.
    The old key keeps authenticating until ``grace_expires_at`` so the
    partner can deploy the new secret without downtime."""
    async with session.begin():
        keys = PartnerApiKeyRepository(session)
        old = await keys.get(key_id)
        if old is None or old.partner_id != partner_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="key not found")
        if old.revoked_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="key is already revoked",
            )
        before = _key_snapshot(old)
        now = datetime.now(UTC)
        old.revoked_at = now
        old.grace_expires_at = now + timedelta(hours=body.grace_hours)

        generated = generate_api_key(old.type)
        new = await keys.create(
            PartnerApiKey(
                id=uuid.uuid4(),
                partner_id=partner_id,
                # Spec 077 (R5.3): a client's send key stays that client's.
                # Without this the new key lost its tenant and every send got
                # 403 once the old one's grace ran out.
                tenant_id=old.tenant_id,
                type=old.type,
                prefix_snippet=generated.prefix_snippet,
                key_hash=generated.key_hash,
                scopes=list(old.scopes or []),
                allowed_origins=list(old.allowed_origins or []),
                expires_at=old.expires_at,
            )
        )
        await EmbedAuditRepository(session).record(
            event="key.rotated",
            partner_id=partner_id,
            api_key_id=new.id,
            payload={"replaces": str(key_id), "grace_hours": body.grace_hours},
        )
        await AuditRepository(session).record(
            actor=_admin_actor(actor),
            action="key.rotate",
            target=f"key:{key_id}",
            before=before,
            after={
                **_key_snapshot(new),
                "replaces": str(key_id),
                "grace_hours": body.grace_hours,
            },
            platform=True,
        )
    return ApiKeyCreatedOut(
        plaintext=generated.plaintext, **ApiKeyOut.model_validate(new).model_dump()
    )


@router.post("/{partner_id}/keys/{key_id}/revoke", response_model=ApiKeyOut)
async def revoke_key(
    partner_id: uuid.UUID,
    key_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    actor: str = Depends(require_admin_token),
) -> ApiKeyOut:
    """Immediate, no grace: the key (and every live session token minted
    with it — the embed verifier re-checks per request) dies now."""
    async with session.begin():
        key = await PartnerApiKeyRepository(session).get(key_id)
        if key is None or key.partner_id != partner_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="key not found")
        before = _key_snapshot(key)
        key.revoked_at = datetime.now(UTC)
        key.grace_expires_at = None
        await EmbedAuditRepository(session).record(
            event="key.revoked",
            partner_id=partner_id,
            api_key_id=key.id,
        )
        await AuditRepository(session).record(
            actor=_admin_actor(actor),
            action="key.revoke",
            target=f"key:{key.id}",
            before=before,
            after=_key_snapshot(key),
            platform=True,
        )
    return ApiKeyOut.model_validate(key)


# ── Tenant mappings ──────────────────────────────────────────────────────────


@router.get("/{partner_id}/tenants", response_model=list[PartnerTenantOut])
async def list_tenant_mappings(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> list[PartnerTenantOut]:
    await _get_partner_or_404(session, partner_id)
    mappings = await PartnerTenantRepository(session).list_for_partner(partner_id)
    return [PartnerTenantOut.model_validate(m) for m in mappings]


@router.post(
    "/{partner_id}/tenants",
    response_model=PartnerTenantOut,
    status_code=status.HTTP_201_CREATED,
)
async def link_tenant(
    partner_id: uuid.UUID,
    body: PartnerTenantLinkIn,
    session: AsyncSession = Depends(get_db_session),
    x_operator_id: str | None = Header(default=None, alias="X-Operator-Id"),
) -> PartnerTenantOut:
    """Link an existing client to this partner with a client ref.

    Spec 088 (1.4, D12): through ``services/client_ownership.py``. A client
    without a partner is assigned (both records); a client of another partner
    is ``409 use_move`` (the move goes through its Facturación, with a
    preview); one this partner already has is ``409 same_partner``. It changes
    who owns a client, so it needs an operator with ``money`` (D17).

    One it has only by ``tenants.partner_id`` gets its link through
    ``repair()``, with the same answers as Facturación: ``409
    repair_requires_move`` (with its blockers) if something of another partner
    hangs from the client, and ``503 client_busy`` or ``fx_unavailable``
    (``transient``) instead of a 500."""
    operator = money_operator_or_refuse(await operator_from_header(x_operator_id))
    actor = operator_actor(operator)
    try:
        async with session.begin():
            await _get_partner_or_404(session, partner_id)
            if await session.get(Tenant, body.tenant_id) is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"tenant {body.tenant_id} not found",
                )
            state = await client_ownership.ownership_state(session, body.tenant_id)
            assert state is not None
            if state.owner is None:
                await client_ownership.assign_partner(
                    session,
                    tenant_id=body.tenant_id,
                    partner_id=partner_id,
                    ref=body.external_client_ref,
                    actor=actor,
                    client_name=body.client_name,
                )
            elif state.owner != partner_id:
                raise HTTPException(status.HTTP_409_CONFLICT, {"code": "use_move"})
            elif any(link.partner_id == partner_id for link in state.links):
                raise HTTPException(status.HTTP_409_CONFLICT, {"code": "same_partner"})
            else:
                # The partner owns it by ``tenants.partner_id`` alone: the link
                # completes it (2.5).
                await client_ownership.repair(
                    session,
                    tenant_id=body.tenant_id,
                    partner_id=partner_id,
                    ref=body.external_client_ref,
                    actor=actor,
                )
            mapping = await session.scalar(
                sa.select(PartnerTenant).where(
                    PartnerTenant.partner_id == partner_id,
                    PartnerTenant.tenant_id == body.tenant_id,
                )
            )
            assert mapping is not None
    except OwnershipError as err:
        if err.code in ("has_partner", "not_owner"):
            raise HTTPException(status.HTTP_409_CONFLICT, {"code": "use_move"}) from None
        raise refusal(err) from None
    except (DBAPIError, fx.FxUnavailable) as err:
        busy = transient(err)
        if busy is None:
            raise
        raise busy from None
    return PartnerTenantOut.model_validate(mapping)


# ── Usage (metrics / billing) ───────────────────────────────────────────────


@router.get("/{partner_id}/usage", response_model=PartnerUsageOut)
async def partner_usage(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    window_days: int = Query(default=30, ge=1, le=365),
) -> PartnerUsageOut:
    """Aggregated usage across every tenant mapped to the partner —
    the billing/metrics view. Tenant-scoped tables (channels,
    agent_configs, broadcasts, messages) are RLS-protected, so each
    tenant is read in its own short scoped transaction (same pattern as
    ``_whatsapp_status`` on the provision surface); N is the partner's
    client count, small by construction.
    """
    import sqlalchemy as sa

    from nexus_api.core.tenant_context import _current_tenant, apply_tenant_to_session
    from nexus_api.db.models import (
        AgentConfig,
        AgentConfigStatus,
        Broadcast,
        BroadcastRecipient,
        Channel,
        ChannelStatus,
        ChannelType,
        Message,
        MessageDirection,
    )
    from nexus_api.db.models.usage_record import UsageRecord
    from nexus_api.schemas.partner import PartnerClientUsageOut, PartnerUsageOut

    # Reads run in their own transaction block — autobegin would collide
    # with the explicit per-tenant ``begin()`` below.
    async with session.begin():
        await _get_partner_or_404(session, partner_id)
        mappings = await PartnerTenantRepository(session).list_for_partner(partner_id)
    since = datetime.now(UTC) - timedelta(days=window_days)

    clients: list[PartnerClientUsageOut] = []
    # Spec 033 (R7.2): the sale price comes from the book, read under the
    # partner's GUC — one read for every client, plus what the Companion
    # spent outside clients (key ``None``).
    from nexus_api.billing.pricing import credits_to_cents
    from nexus_api.metering.wallet import credit_burn

    burn = await credit_burn(partner_id, [m.tenant_id for m in mappings], since)
    outside_cents = credits_to_cents(burn.get(None, 0), nearest=True)

    for mapping in mappings:
        ctx_token = _current_tenant.set(mapping.tenant_id)
        try:
            async with session.begin():
                await apply_tenant_to_session(session, mapping.tenant_id)
                tenant = await session.get(Tenant, mapping.tenant_id)
                phone = await session.scalar(
                    sa.select(Channel.provider_identifier)
                    .where(
                        Channel.type == ChannelType.WHATSAPP,
                        Channel.status == ChannelStatus.ACTIVE,
                    )
                    .limit(1)
                )
                agent = await session.scalar(
                    sa.select(AgentConfig)
                    .where(AgentConfig.status == AgentConfigStatus.ACTIVE)
                    .limit(1)
                )
                broadcasts, recipients = (
                    await session.execute(
                        sa.select(
                            sa.func.count(sa.distinct(Broadcast.id)),
                            sa.func.count(BroadcastRecipient.id),
                        )
                        .select_from(Broadcast)
                        .outerjoin(
                            BroadcastRecipient,
                            BroadcastRecipient.broadcast_id == Broadcast.id,
                        )
                        .where(Broadcast.created_at >= since)
                    )
                ).one()
                inbound, outbound = (
                    await session.execute(
                        sa.select(
                            sa.func.count(Message.id).filter(
                                Message.direction == MessageDirection.INBOUND
                            ),
                            sa.func.count(Message.id).filter(
                                Message.direction == MessageDirection.OUTBOUND
                            ),
                        ).where(Message.created_at >= since)
                    )
                ).one()
                # Spec 039: our cost is what the model charged for the turns
                # that are sold (``usage_records``), not Meta's price on the
                # message. Summed as a decimal (spec 033 R7.2).
                cost: Decimal = await session.scalar(
                    sa.select(
                        sa.func.coalesce(
                            sa.func.sum(sa.cast(UsageRecord.cost_usd, sa.Numeric(20, 8))), 0
                        )
                    ).where(
                        UsageRecord.occurred_at >= since,
                        UsageRecord.source.in_(("channel", "companion", "tests_client")),
                    )
                ) or Decimal(0)
        finally:
            _current_tenant.reset(ctx_token)

        clients.append(
            PartnerClientUsageOut(
                external_client_ref=mapping.external_client_ref,
                client_name=mapping.client_name,
                tenant_id=mapping.tenant_id,
                tenant_status=tenant.status.value if tenant else "unknown",
                whatsapp_connected=phone is not None,
                agent_version=agent.version if agent else None,
                agent_seed_template=agent.seed_template_ref if agent else None,
                broadcasts=broadcasts,
                broadcast_recipients=recipients,
                messages_inbound=inbound,
                messages_outbound=outbound,
                cost_usd=float(cost),
                internal_cost_usd=str(Decimal(cost).normalize() if cost else Decimal(0)),
                spend_cents=credits_to_cents(burn.get(mapping.tenant_id, 0), nearest=True),
            )
        )

    return PartnerUsageOut(
        partner_id=partner_id,
        window_days=window_days,
        clients_total=len(clients),
        clients_active=sum(1 for c in clients if c.tenant_status == "active"),
        clients_whatsapp_connected=sum(1 for c in clients if c.whatsapp_connected),
        clients_with_agent=sum(1 for c in clients if c.agent_version is not None),
        broadcasts=sum(c.broadcasts for c in clients),
        broadcast_recipients=sum(c.broadcast_recipients for c in clients),
        messages_inbound=sum(c.messages_inbound for c in clients),
        messages_outbound=sum(c.messages_outbound for c in clients),
        cost_usd=round(sum(c.cost_usd for c in clients), 6),
        internal_cost_usd=str(sum((Decimal(c.internal_cost_usd) for c in clients), Decimal(0))),
        spend_cents=sum(c.spend_cents for c in clients) + outside_cents,
        spend_outside_clients_cents=outside_cents,
        clients=clients,
    )


# ── Audit ────────────────────────────────────────────────────────────────────


@router.get("/{partner_id}/audit", response_model=list[EmbedAuditEntryOut])
async def list_audit(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    limit: int = 100,
) -> list[EmbedAuditEntryOut]:
    await _get_partner_or_404(session, partner_id)
    entries = await EmbedAuditRepository(session).list_for_partner(
        partner_id, limit=min(limit, 500)
    )
    return [EmbedAuditEntryOut.model_validate(e) for e in entries]


def _panel_actor(actor: str, emails: dict[str, str]) -> str:
    """El panel es de Auphere: aquí un operador se nombra, donde la consola dice
    «Auphere». Los demás, como en la consola: una persona del partner por su correo."""
    from nexus_api.api.console.audit import _human_actor

    if actor.startswith("operator:"):
        return actor.removeprefix("operator:")
    return _human_actor(actor, emails)


@router.get("/{partner_id}/audit-log", response_model=list[PartnerAuditLineOut])
async def list_platform_audit(
    partner_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[PartnerAuditLineOut]:
    """Spec 052 (R6.4): las acciones de plataforma sobre este partner, en una frase.

    ``/audit``, arriba, es solo el *embed*: lo que hace un operador no sale ahí.
    Solo se entrega la frase, nunca ``before_json`` ni ``after_json``.
    """
    import sqlalchemy as sa

    from nexus_api.api.console.audit import load_vocabulary, partner_member_emails, summarise

    # Primero: abren su propia transacción y chocarían con la que abre leer el partner.
    vocab = await load_vocabulary(session)
    emails = await partner_member_emails(session, partner_id)
    partner = await _get_partner_or_404(session, partner_id)
    rows = await session.scalars(
        sa.select(AuditLog)
        .where(AuditLog.tenant_id.is_(None), AuditLog.target == f"partner:{partner_id}")
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )
    return [
        PartnerAuditLineOut(
            id=row.id,
            action=row.action,
            actor=_panel_actor(row.actor, emails),
            summary=summarise(
                row,
                None,
                vocab,
                "es",
                emails,
                partner_name=partner.name,
                actor_label=_panel_actor(row.actor, emails),
            ),
            created_at=row.created_at,
        )
        for row in rows
    ]

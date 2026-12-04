"""Who owns a client: which partner, and with which reference (spec 088).

**This is the only module that writes a client's ownership.** Ownership lives
in two records: ``tenants.partner_id`` and the client's links in
``partner_tenants`` (``(partner_id, external_client_ref) -> tenant_id``). The
move, the assignment and the repair (Facturación, the partner's page and the
panel's sign-up) go through here; nothing else writes ``partner_tenants`` or
``tenants.partner_id`` of an existing client (research D1).

The answer to "whose client is this?" is the same everywhere:

- **owner**: the partner of the oldest link (``ORDER BY created_at,
  partner_id``) or, without links, ``tenants.partner_id``;
- **issues** (2.4): ``links_disagree`` when the records name more than one
  partner; ``no_link`` when the client has a partner but no link. A client with
  only the link is billed and shown correctly, so it has no issue.

Since 0248 a trigger refuses a link to a second partner
(``uq_partner_tenants_one_partner``) after taking
``pg_advisory_xact_lock(hashtextextended('partner_tenants:' || tenant_id, 0))``.
A writer here that also locks the client must take that advisory lock first and
``tenants ... FOR UPDATE`` after it, the order a concurrent link insert follows,
or the two can deadlock. A reader that holds the owner (:func:`owner_of`, for a
charge or the client's people) takes the client's row before its link, as
:func:`_lock_client` does, for the same reason.

Everything that writes the records runs with the connection's own role and the
client declared (``declare_tenant``), before anything drops the transaction to
the application role: ``partner_tenants`` and ``tenants`` have no RLS, and the
platform writes them. The move's bag goes last because ``lower()`` drops to the
application role (research D3).

That role is a superuser only locally. In Aurora it owns the tables without
BYPASSRLS, so the tables with ``FORCE ROW LEVEL SECURITY`` apply their policies
to it: the client's (``app.tenant_id``) are open by ``declare_tenant``; a
partner's (``workflow_packs``, ``partner_allocations``, ``partner_devices``,
``partner_model_allowlist``…) are read one partner at a time inside
``partner_declared``, which names it without leaving the role. Unnamed, those
reads see zero rows and no error (``tests/isolation/
test_088_move_as_production_role.py``).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, NamedTuple

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import partner_declared
from nexus_api.db.models import (
    Agent,
    AgentStatus,
    AuditLog,
    Channel,
    ChannelType,
    ClientAccess,
    ClientInvitation,
    ClientInvitationStatus,
    ClientMembership,
    ClientMemberStatus,
    ClientPhone,
    ClientWallet,
    Connector,
    ConsoleNotification,
    DeviceClientLink,
    Partner,
    PartnerApiKey,
    PartnerDevice,
    PartnerTenant,
    Tenant,
    TenantConnector,
    TenantStatus,
)
from nexus_api.db.models.channel_signup_link import ChannelSignupLink
from nexus_api.db.models.model_profile import ModelProfile
from nexus_api.db.models.workflow import WorkflowPack
from nexus_api.services import client_access
from nexus_api.services.wallet.bags import bags_active, currency_for, hand_over, lower

__all__ = [
    "CLIENT_ARCHIVED",
    "DESTINATION_FULL",
    "DESTINATION_INACTIVE",
    "DESTINATION_LEGACY_BILLING",
    "LINKS_DISAGREE",
    "MEMBERSHIP_FROM_PARTNER_WALLET",
    "NO_LINK",
    "OTHER_PARTNER_BAG",
    "OTHER_PARTNER_CLIENT_ACCESS",
    "OTHER_PARTNER_PEOPLE",
    "REF_TAKEN",
    "REPAIR_REQUIRES_MOVE",
    "WORKFLOW_PACKS",
    "MovePreview",
    "MoveResult",
    "OwnerChanged",
    "Ownership",
    "OwnershipError",
    "OwnershipLink",
    "OwnershipState",
    "assign_partner",
    "belongs_to",
    "move_client",
    "owner_of",
    "ownership_state",
    "preview_move",
    "repair",
    "valid_ref",
]

#: The records name more than one partner (two links, or a link and
#: ``tenants.partner_id`` that differ).
LINKS_DISAGREE: Final = "links_disagree"
#: ``tenants.partner_id`` is set and the client has no link.
NO_LINK: Final = "no_link"

#: The repair's refusal (409) when something of the client hangs from a partner
#: that is not its owner: that is a move, not a repair (spec 088 review, F3).
REPAIR_REQUIRES_MOVE: Final = "repair_requires_move"
#: Its blockers, in this order: the client's bag, its ``client_access`` and its
#: people (memberships, invitations or app phones, in any status).
OTHER_PARTNER_BAG: Final = "other_partner_bag"
OTHER_PARTNER_CLIENT_ACCESS: Final = "other_partner_client_access"
OTHER_PARTNER_PEOPLE: Final = "other_partner_people"

#: The order that decides the owner among several links.
_LINK_ORDER = (PartnerTenant.created_at, PartnerTenant.partner_id)


class OwnershipLink(NamedTuple):
    """One row of ``partner_tenants`` for the client."""

    partner_id: uuid.UUID
    ref: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class OwnershipState:
    """Both ownership records of a client and what they add up to."""

    tenant_partner_id: uuid.UUID | None
    #: Ordered by ``created_at, partner_id``: the first one is the owner.
    links: tuple[OwnershipLink, ...]
    owner: uuid.UUID | None
    issues: tuple[str, ...]


class OwnerChanged(Exception):
    """The client's owner is no longer the partner the caller expected.

    Raised by a write that was told which partner to charge and found, under
    the lock of ``owner_of``, that the client belongs to another one (D4). The
    caller resolves the owner again and retries.
    """

    def __init__(
        self, *, tenant_id: uuid.UUID, expected: uuid.UUID, actual: uuid.UUID | None
    ) -> None:
        super().__init__(f"client {tenant_id} is owned by {actual}, not {expected}")
        self.tenant_id = tenant_id
        self.expected = expected
        self.actual = actual


async def ownership_state(session: AsyncSession, tenant_id: uuid.UUID) -> OwnershipState | None:
    """Both records of the client, the owner and the issues; ``None`` if the
    client does not exist. Takes no locks."""
    tenant = (
        await session.execute(sa.select(Tenant.partner_id).where(Tenant.id == tenant_id))
    ).one_or_none()
    if tenant is None:
        return None
    tenant_partner_id: uuid.UUID | None = tenant.partner_id
    rows = await session.execute(
        sa.select(
            PartnerTenant.partner_id, PartnerTenant.external_client_ref, PartnerTenant.created_at
        )
        .where(PartnerTenant.tenant_id == tenant_id)
        .order_by(*_LINK_ORDER)
    )
    links = tuple(OwnershipLink(r.partner_id, r.external_client_ref, r.created_at) for r in rows)

    named = {link.partner_id for link in links}
    if tenant_partner_id is not None:
        named.add(tenant_partner_id)
    issues: list[str] = []
    if len(named) > 1:
        issues.append(LINKS_DISAGREE)
    if tenant_partner_id is not None and not links:
        issues.append(NO_LINK)
    return OwnershipState(
        tenant_partner_id=tenant_partner_id,
        links=links,
        owner=links[0].partner_id if links else tenant_partner_id,
        issues=tuple(issues),
    )


async def belongs_to(session: AsyncSession, *, tenant_id: uuid.UUID, partner_id: uuid.UUID) -> bool:
    """Whether ``partner_id`` has the client today: a link of its own or,
    without any link, ``tenants.partner_id``. For what a partner kept from
    before a move (a Companion thread, research D15): it no longer reaches the
    client. Takes no locks; reads tables without RLS, so any role can ask."""
    state = await ownership_state(session, tenant_id)
    if state is None:
        return False
    if any(link.partner_id == partner_id for link in state.links):
        return True
    return not state.links and state.tenant_partner_id == partner_id


async def owner_of(
    session: AsyncSession, tenant_id: uuid.UUID, *, lock: bool = True
) -> uuid.UUID | None:
    """The client's owner, the same as ``ownership_state(...).owner``. With
    ``lock`` (the default) it holds what it read until the caller's transaction
    ends, in the order of :func:`_lock_client`: the client's row first (``FOR
    KEY SHARE``), then its oldest link (``FOR SHARE``).

    A move or a repair holds the client's row ``FOR UPDATE``, so a charge that
    asks here waits for it at the first statement and then reads the new owner.
    The other order deadlocked (spec 088 review): the charge held the link, the
    move held the row and waited for the link, and the charge's next write
    waited for the row (a foreign key to ``tenants`` takes ``FOR KEY SHARE``).
    ``KEY SHARE`` and not ``SHARE``: it is what that write takes anyway, it
    conflicts with ``FOR UPDATE``, and it does not hold back an ordinary update
    of the client's row (``FOR NO KEY UPDATE``).

    Two statements on purpose: the link is read after the row, with a snapshot
    taken after any wait, so a link the move deleted is not there and the one
    it left is. If no link is left, the answer is ``tenants.partner_id`` as read
    under the lock: nothing changes it while the lock is held (only this module
    writes it, after taking the row ``FOR UPDATE``), and a move that held it
    committed before the read. ``None`` for a direct client or an unknown one.

    ``lock=False`` reads the same without locking (``partner_id_for_tenant``):
    for whoever only needs to know the owner, including code that runs as
    ``nexus_app``, which may read both tables but not lock them.
    """
    row_stmt = sa.select(Tenant.partner_id).where(Tenant.id == tenant_id)
    link_stmt = (
        sa.select(PartnerTenant.partner_id)
        .where(PartnerTenant.tenant_id == tenant_id)
        .order_by(*_LINK_ORDER)
        .limit(1)
    )
    if lock:
        row_stmt = row_stmt.with_for_update(read=True, key_share=True)
        link_stmt = link_stmt.with_for_update(read=True)
    row = (await session.execute(row_stmt)).one_or_none()
    if row is None:
        return None
    linked: uuid.UUID | None = await session.scalar(link_stmt)
    if linked is not None:
        return linked
    tenant_partner: uuid.UUID | None = row.partner_id
    return tenant_partner


# ── the move, the assignment and the repair (spec 088, T030-T033, T061) ─────

#: The alta's rule for a reference (``api/console/schemas.py``): the console
#: and the partner API accept exactly this, so a moved client keeps working in
#: both. Checked here so the refusal carries its ``code``.
_REF_RULE: Final = re.compile(r"[A-Za-z0-9._:-]{1,255}")

#: The refusals, in the order the preview lists them (data-model.md §3).
WORKFLOW_PACKS: Final = "workflow_packs"
DESTINATION_LEGACY_BILLING: Final = "destination_legacy_billing"
REF_TAKEN: Final = "ref_taken"
DESTINATION_FULL: Final = "destination_full"
MEMBERSHIP_FROM_PARTNER_WALLET: Final = "membership_from_partner_wallet"
DESTINATION_INACTIVE: Final = "destination_inactive"
CLIENT_ARCHIVED: Final = "client_archived"

#: The bag and balance notices whose dedupe key the move frees (D7), so the
#: destination can say the same thing the same day. Their client copies carry
#: the same kind. The agent's monthly cap too (spec 088 review): its key is
#: ``agent.cap.warning:{client}:{day}``, and the destination's first warning of
#: the day would clash with the origin's.
_BALANCE_KINDS: Final = (
    "client.wallet.low",
    "client.wallet.not_enough",
    "client.wallet.empty",
    "client.wallet.refill_short",
    "client.balance_low",
    "client.balance_out",
    "client.out_of_quota",
    "agent.cap.warning",
    "agent.cap.reached",
)

#: Instagram and Messenger: the channel betas a destination may not have (6.2).
_BETA_KINDS: Final = (ChannelType.INSTAGRAM, ChannelType.MESSENGER)

#: D2: the same advisory lock the link trigger takes, always first.
_CLIENT_LOCK = sa.text(
    "SELECT pg_advisory_xact_lock(hashtextextended('partner_tenants:' || CAST(:tenant AS text), 0))"
)


def valid_ref(ref: str) -> bool:
    """The alta's rule: letters without accents, digits, ``. _ : -``; 1-255."""
    return _REF_RULE.fullmatch(ref) is not None


class OwnershipError(Exception):
    """A refusal with its ``detail.code`` (contracts/admin-api.md). The
    endpoint answers ``status`` with :meth:`detail`."""

    def __init__(self, code: str, status: int, *, blockers: Sequence[str] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.blockers = tuple(blockers)

    def detail(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code}
        if self.blockers:
            out["blockers"] = [{"code": code} for code in self.blockers]
        return out


def _invalid_ref() -> OwnershipError:
    return OwnershipError("invalid_ref", 422)


def _blocked(blockers: Sequence[str]) -> OwnershipError:
    return OwnershipError("move_blocked", 409, blockers=blockers)


@dataclass(frozen=True, slots=True)
class _Bag:
    """The client's bag as the move reads it, under its lock."""

    partner_id: uuid.UUID
    balance: int
    currency: str


@dataclass(frozen=True, slots=True)
class MovePreview:
    """What a move would do (contracts/admin-api.md §1), and what it acts on."""

    tenant_id: uuid.UUID
    tenant_name: str
    from_partner: tuple[uuid.UUID, str]
    to_partner: tuple[uuid.UUID, str]
    ref: str
    ref_proposed: str
    travels: dict[str, int]
    closes: dict[str, Any]
    keeps_answering: dict[str, Any]
    not_allowed: dict[str, Any]
    repairs: tuple[str, ...]
    blockers: tuple[str, ...]
    preview_hash: str
    # What the confirmation acts on: the links as they were, and the ids it
    # closes (the same ones the hash covers).
    links: tuple[OwnershipLink, ...]
    key_ids: tuple[uuid.UUID, ...]
    device_link_ids: tuple[uuid.UUID, ...]
    signup_link_ids: tuple[uuid.UUID, ...]
    #: I23: the active memberships and pending invitations that close.
    member_ids: tuple[uuid.UUID, ...]
    invitation_ids: tuple[uuid.UUID, ...]
    bag: _Bag | None

    @property
    def can_confirm(self) -> bool:
        return not self.blockers

    @property
    def from_ref(self) -> str | None:
        """The origin's reference, if it had a link."""
        return next((ln.ref for ln in self.links if ln.partner_id == self.from_partner[0]), None)

    def body(self) -> dict[str, Any]:
        """The response of ``GET .../partner-move``."""
        return {
            "tenant_id": self.tenant_id,
            "tenant_name": self.tenant_name,
            "from_partner": {"id": self.from_partner[0], "name": self.from_partner[1]},
            "to_partner": {"id": self.to_partner[0], "name": self.to_partner[1]},
            "ref": self.ref,
            "ref_proposed": self.ref_proposed,
            "travels": self.travels,
            "closes": self.closes,
            "keeps_answering": self.keeps_answering,
            "not_allowed": self.not_allowed,
            "repairs": list(self.repairs),
            # 6.3: from the move on, the destination issues the client's receipt.
            "receipt_by_destination": True,
            "blockers": [{"code": code} for code in self.blockers],
            "can_confirm": self.can_confirm,
            "preview_hash": self.preview_hash,
        }


@dataclass(frozen=True, slots=True)
class MoveResult:
    """What a confirmed move did (contracts/admin-api.md §2)."""

    tenant_id: uuid.UUID
    from_partner_id: uuid.UUID
    to_partner_id: uuid.UUID
    ref: str
    closed: dict[str, Any]
    repaired: tuple[str, ...]
    moved_at: datetime


def _nothing_closed() -> dict[str, int]:
    return {"api_keys": 0, "machines": 0, "signup_links": 0}


@dataclass(frozen=True, slots=True)
class Ownership:
    """Where an assignment or a repair left the client."""

    partner_id: uuid.UUID
    ref: str | None
    repaired: tuple[str, ...]
    #: What a repair closed: the client's API keys of partners that are not its
    #: owner (spec 088 review, F1), and of the partners whose link it dropped,
    #: machine links and channel sign-up links (T097). Zero otherwise.
    closed: dict[str, int] = field(default_factory=_nothing_closed)


# ── locks and reads ─────────────────────────────────────────────────────────


async def _lock_client(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant | None:
    """D2 and D3, in this order: the advisory lock of the link trigger, the
    client's row, its links. ``None`` if the client does not exist."""
    await session.execute(_CLIENT_LOCK, {"tenant": str(tenant_id)})
    tenant: Tenant | None = await session.scalar(
        sa.select(Tenant)
        .where(Tenant.id == tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if tenant is None:
        return None
    await session.execute(
        sa.select(PartnerTenant.partner_id)
        .where(PartnerTenant.tenant_id == tenant_id)
        .with_for_update()
    )
    return tenant


async def _lock_partners(session: AsyncSession, partner_ids: Iterable[uuid.UUID]) -> None:
    """D3 step 3: the partners, ordered by id, so two moves never cross.

    ``FOR NO KEY UPDATE``, not ``FOR UPDATE`` (spec 088 review): it still
    orders two moves or assignments (and the alta, which takes the partner
    ``FOR UPDATE``), but not a charge of another client of the partner. That
    charge holds the partner's wallet and then writes its ledger line, whose
    foreign key takes ``FOR KEY SHARE`` of the partner's row; ``FOR UPDATE``
    made it wait for the move while the move, at ``lower()``, waited for the
    wallet: a deadlock."""
    await session.execute(
        sa.select(Partner.id)
        .where(Partner.id.in_(set(partner_ids)))
        .order_by(Partner.id)
        .with_for_update(key_share=True)
    )


async def _read_bag(session: AsyncSession, tenant_id: uuid.UUID, *, lock: bool) -> _Bag | None:
    """The bag, read like ``return_all`` does: without one, ``None``, and nothing
    in the wallet is called (``bag_for_update`` would create it)."""
    stmt = sa.select(
        ClientWallet.partner_id, ClientWallet.balance_micros, ClientWallet.currency
    ).where(ClientWallet.tenant_id == tenant_id)
    if lock:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).first()
    if row is None:
        return None
    return _Bag(partner_id=row.partner_id, balance=int(row.balance_micros), currency=row.currency)


async def _bag_currency(session: AsyncSession, tenant_id: uuid.UUID) -> str:
    """The currency a bag of this client would be born with (its country's)."""
    from nexus_api.db.models.business import BusinessProfile

    country: str | None = await session.scalar(
        sa.select(BusinessProfile.country).where(BusinessProfile.tenant_id == tenant_id)
    )
    return currency_for(country)


async def _free_ref_for(session: AsyncSession, partner: Partner, name: str) -> str:
    """The reference the alta would give this name in ``partner`` (D1, D10)."""
    from nexus_api.services.tenant_lifecycle import _free_ref, slugify_ref

    return await _free_ref(session, partner.id, slugify_ref(name), partner_slug=partner.slug)


async def _ref_taken(
    session: AsyncSession, partner_id: uuid.UUID, ref: str, tenant_id: uuid.UUID
) -> bool:
    """7.3: another client of ``partner_id`` already has ``ref``."""
    other = await session.scalar(
        sa.select(PartnerTenant.tenant_id).where(
            PartnerTenant.partner_id == partner_id,
            PartnerTenant.external_client_ref == ref,
            PartnerTenant.tenant_id != tenant_id,
        )
    )
    return other is not None


async def _full(session: AsyncSession, partner: Partner, tenant: Tenant, *, linked: bool) -> bool:
    """7.3: the partner is at its ceiling of clients (``count_quota_usage``, the
    alta's count). A client the partner already has does not count twice."""
    from nexus_api.services.partner_clients import count_quota_usage

    if partner.max_clients is None:
        return False
    used = await count_quota_usage(session, partner.id)
    if linked and tenant.status != TenantStatus.ARCHIVED:
        used -= 1
    return used >= int(partner.max_clients)


async def _packs_in_the_way(
    session: AsyncSession, links: Sequence[OwnershipLink], keep: tuple[uuid.UUID, str] | None
) -> bool:
    """7.1: workflow packs hang from a link (``(partner_id, client_ref)``, ON
    DELETE CASCADE, no ON UPDATE). Any link that the change deletes or rewrites,
    every one but ``keep``, would take them with it or fail.

    ``workflow_packs`` is forced by ``app.partner_id``: one read per partner of
    those links, with that partner declared. Without it, Aurora's connection
    role (the owner, no BYPASSRLS) sees no pack and the refusal never comes."""
    doomed: dict[uuid.UUID, list[str]] = {}
    for ln in links:
        if (ln.partner_id, ln.ref) != keep:
            doomed.setdefault(ln.partner_id, []).append(ln.ref)
    for partner_id, refs in sorted(doomed.items()):
        async with partner_declared(session, partner_id):
            found = await session.scalar(
                sa.select(WorkflowPack.id)
                .where(WorkflowPack.partner_id == partner_id, WorkflowPack.client_ref.in_(refs))
                .limit(1)
            )
        if found is not None:
            return True
    return False


async def _legacy_billing(session: AsyncSession, partner_id: uuid.UUID) -> bool:
    """7.2: the partner still bills with allocations. ``bags_active`` reads
    ``partner_allocations`` and ``wallet_migration_proposals``, forced by
    ``app.partner_id``: without the partner declared, Aurora sees neither and
    every partner would look like it bills from bags."""
    async with partner_declared(session, partner_id):
        return not await bags_active(session, partner_id)


async def _membership_from_partner_wallet(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
    """7.4: a live membership paid from the partner's balance would jump to the
    destination halfway through its period."""
    found = await session.scalar(
        sa.text(
            "SELECT 1 FROM service_memberships WHERE tenant_id = :t AND archived_at IS NULL "
            "AND payer = 'partner_wallet' AND status <> 'canceled' LIMIT 1"
        ),
        {"t": str(tenant_id)},
    )
    return found is not None


_TRAVELS = sa.text(
    """
    SELECT (SELECT count(*) FROM conversations WHERE tenant_id = :t) AS conversations,
           (SELECT count(*) FROM customers WHERE tenant_id = :t) AS contacts,
           (SELECT count(*) FROM agents WHERE tenant_id = :t AND status <> 'archived') AS agents,
           (SELECT count(*) FROM channels WHERE tenant_id = :t) AS channels,
           (SELECT count(*) FROM tenant_connectors WHERE tenant_id = :t) AS connectors
    """
)


async def _travels(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, int]:
    """3.1: what goes with the client, counted (the preview's words). Its people
    do not travel since I23: they are counted in what closes (:func:`_people`)."""
    row = (await session.execute(_TRAVELS, {"t": str(tenant_id)})).one()
    return {key: int(value) for key, value in row._mapping.items()}


async def _people(
    session: AsyncSession, tenant_id: uuid.UUID
) -> tuple[tuple[uuid.UUID, ...], tuple[uuid.UUID, ...], int]:
    """I23 (Luis, 2026-12-03: «Todas fuera, se reinvitan»): the client's people
    who lose their access. The active memberships and the pending invitations,
    by status only (an invitation that expires between the preview and the
    confirmation would make it stale otherwise), sorted for the hash; and the
    live app phones, counted. ``client_phones`` is forced by the client: the
    caller has declared it."""
    members = await session.scalars(
        sa.select(ClientMembership.id)
        .where(
            ClientMembership.tenant_id == tenant_id,
            ClientMembership.status == ClientMemberStatus.ACTIVE.value,
        )
        .order_by(ClientMembership.id)
    )
    invitations = await session.scalars(
        sa.select(ClientInvitation.id)
        .where(
            ClientInvitation.tenant_id == tenant_id,
            ClientInvitation.status == ClientInvitationStatus.PENDING.value,
        )
        .order_by(ClientInvitation.id)
    )
    phones = await session.scalar(
        sa.select(sa.func.count())
        .select_from(ClientPhone)
        .where(ClientPhone.tenant_id == tenant_id, ClientPhone.revoked_at.is_(None))
    )
    return tuple(members.all()), tuple(invitations.all()), int(phones or 0)


async def _closing(
    session: AsyncSession, tenant_id: uuid.UUID, dest_id: uuid.UUID, *, lock: bool = False
) -> tuple[tuple[uuid.UUID, ...], tuple[uuid.UUID, ...], tuple[uuid.UUID, ...]]:
    """4.4-4.6: the live keys (a rotated one in its grace too), the live links
    of machines that are not the destination's, and the live channel sign-up
    links. Sorted, for the hash. ``lock`` (the move's confirmation): the
    sign-up links ``FOR UPDATE``, as the repair reads them.

    The machines are ``partner_devices``, forced by ``app.partner_id`` and its
    owner or manager: read as the destination's manager, the client's live
    links that are not to one of its machines. If that read saw nothing, every
    link would close, never fewer."""
    now = datetime.now(UTC)
    keys = await session.scalars(
        sa.select(PartnerApiKey.id)
        .where(
            PartnerApiKey.tenant_id == tenant_id,
            sa.or_(PartnerApiKey.expires_at.is_(None), PartnerApiKey.expires_at > now),
            sa.or_(
                PartnerApiKey.revoked_at.is_(None),
                PartnerApiKey.grace_expires_at > now,
            ),
        )
        .order_by(PartnerApiKey.id)
    )
    async with partner_declared(session, dest_id, workstation_manager=True):
        devices = await session.scalars(
            sa.select(DeviceClientLink.id)
            .where(
                DeviceClientLink.tenant_id == tenant_id,
                DeviceClientLink.removed_at.is_(None),
                DeviceClientLink.device_id.not_in(
                    sa.select(PartnerDevice.id).where(PartnerDevice.partner_id == dest_id)
                ),
            )
            .order_by(DeviceClientLink.id)
        )
        device_ids = tuple(devices.all())
    return tuple(keys.all()), device_ids, await _live_signups(session, tenant_id, now, lock=lock)


async def _live_signups(
    session: AsyncSession, tenant_id: uuid.UUID, now: datetime, *, lock: bool = False
) -> tuple[uuid.UUID, ...]:
    """D13: the client's live channel sign-up links (not consumed, not expired,
    not revoked). The table has no partner and no RLS (0160): all of them.

    ``lock`` (the repair, which revokes what it reads): ``FOR UPDATE``, so a
    link being used meanwhile is read once that ends, and a used one is not
    revoked nor counted. The preview writes nothing and does not lock."""
    stmt = (
        sa.select(ChannelSignupLink.id)
        .where(
            ChannelSignupLink.tenant_id == tenant_id,
            ChannelSignupLink.revoked_at.is_(None),
            ChannelSignupLink.consumed_at.is_(None),
            ChannelSignupLink.expires_at > now,
        )
        .order_by(ChannelSignupLink.id)
    )
    if lock:
        stmt = stmt.with_for_update()
    signups = await session.scalars(stmt)
    return tuple(signups.all())


async def _machine_links_of(
    session: AsyncSession, tenant_id: uuid.UUID, partner_ids: Iterable[uuid.UUID]
) -> tuple[uuid.UUID, ...]:
    """The client's live machine links whose machine is one of ``partner_ids``'.

    ``partner_devices`` is forced by ``app.partner_id`` and its owner or
    manager: each partner is read as its own manager (``partner_declared``).
    Unnamed, Aurora's connection role would see none of its machines and close
    nothing, without an error (``test_088_move_as_production_role.py``)."""
    found: list[uuid.UUID] = []
    for partner_id in sorted(set(partner_ids)):
        async with partner_declared(session, partner_id, workstation_manager=True):
            links = await session.scalars(
                sa.select(DeviceClientLink.id).where(
                    DeviceClientLink.tenant_id == tenant_id,
                    DeviceClientLink.removed_at.is_(None),
                    DeviceClientLink.device_id.in_(
                        sa.select(PartnerDevice.id).where(PartnerDevice.partner_id == partner_id)
                    ),
                )
            )
            found.extend(links.all())
    return tuple(sorted(found))


async def _close_links(
    session: AsyncSession,
    *,
    device_link_ids: Sequence[uuid.UUID],
    signup_link_ids: Sequence[uuid.UUID],
    now: datetime,
) -> None:
    """4.5 and 4.6: the machine links closed, the sign-up links revoked."""
    if device_link_ids:
        await session.execute(
            sa.update(DeviceClientLink)
            .where(DeviceClientLink.id.in_(device_link_ids))
            .values(removed_at=now),
            execution_options={"synchronize_session": False},
        )
    if signup_link_ids:
        await session.execute(
            sa.update(ChannelSignupLink)
            .where(ChannelSignupLink.id.in_(signup_link_ids))
            .values(revoked_at=now),
            execution_options={"synchronize_session": False},
        )


def _revoke_keys(
    session: AsyncSession,
    keys: Sequence[PartnerApiKey],
    *,
    tenant_id: uuid.UUID,
    actor: str,
    now: datetime,
) -> None:
    """4.4: each key revoked at once (no grace) with its ``tenant_key.revoke``,
    the line ``DELETE /admin/tenant-keys`` writes, before and after."""
    from nexus_api.schemas.partner import ApiKeyOut

    for key in keys:
        snapshot = ApiKeyOut.model_validate(key).model_dump(mode="json")
        key.revoked_at = now
        key.grace_expires_at = None
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor=actor,
                action="tenant_key.revoke",
                target=f"key:{key.id}",
                before_json=snapshot,
                after_json=ApiKeyOut.model_validate(key).model_dump(mode="json"),
            )
        )


def _audit_signups(
    session: AsyncSession,
    signup_link_ids: Sequence[uuid.UUID],
    *,
    tenant_id: uuid.UUID,
    actor: str,
    reason: str,
) -> None:
    """The line ``revoke_link()`` writes, one per sign-up link the repair or the
    move revoked, with ``reason`` (``client_repaired``, ``client_moved``).
    Written here because ``AuditRepository`` reads the request's tenant, which
    ``declare_tenant`` does not set."""
    for link_id in signup_link_ids:
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor=actor,
                action="channel.signup_link.revoked",
                target=f"tenant:{tenant_id}",
                before_json=None,
                after_json={"link_id": str(link_id), "reason": reason},
            )
        )


async def _other_partners_keys(
    session: AsyncSession, tenant_id: uuid.UUID, owner: uuid.UUID, now: datetime
) -> list[PartnerApiKey]:
    """F1: the client's live keys (a rotated one in its grace too) of a partner
    that is not ``owner``, locked. A partner's key without a client
    (``tenant_id`` empty) is its own and never here. ``api_keys`` has no RLS."""
    keys = await session.scalars(
        sa.select(PartnerApiKey)
        .where(
            PartnerApiKey.tenant_id == tenant_id,
            PartnerApiKey.partner_id != owner,
            sa.or_(PartnerApiKey.expires_at.is_(None), PartnerApiKey.expires_at > now),
            sa.or_(
                PartnerApiKey.revoked_at.is_(None),
                PartnerApiKey.grace_expires_at > now,
            ),
        )
        .order_by(PartnerApiKey.id)
        .with_for_update()
    )
    return list(keys.all())


async def _hanging_elsewhere(
    session: AsyncSession, tenant_id: uuid.UUID, owner: uuid.UUID
) -> tuple[str, ...]:
    """F3: what of the client still hangs from a partner that is not ``owner``.
    The repair leaves those rows where they are, so with any of them it would
    leave the client half moved: the bag in the other partner, nobody of the
    client let in (``open_client`` asks ``client_access`` for the owner).

    People count in any status: the move rewrites all their rows, and a row
    naming another partner hangs from it. ``client_wallets``, ``client_access``
    and ``client_phones`` are forced by the client: the caller has declared it
    (``_lock_for``). Unnamed, Aurora's connection role would see none of them
    and the repair would go on without a word."""

    async def any_of(model: Any) -> bool:
        found = await session.scalar(
            sa.select(sa.literal(1))
            .select_from(model)
            .where(model.tenant_id == tenant_id, model.partner_id != owner)
            .limit(1)
        )
        return found is not None

    hanging: list[str] = []
    if await any_of(ClientWallet):
        hanging.append(OTHER_PARTNER_BAG)
    if await any_of(ClientAccess):
        hanging.append(OTHER_PARTNER_CLIENT_ACCESS)
    for model in (ClientMembership, ClientInvitation, ClientPhone):
        if await any_of(model):
            hanging.append(OTHER_PARTNER_PEOPLE)
            break
    return tuple(hanging)


async def _not_allowed(
    session: AsyncSession, tenant_id: uuid.UUID, dest: Partner
) -> dict[str, Any]:
    """6.2: what the destination does not allow. Listed, never a refusal."""
    from nexus_api.core.partner_allowlist import read_allowlist
    from nexus_api.services.connectors.availability import (
        normalize,
        unavailable_slugs_for_partner,
    )
    from nexus_api.services.meta_social_service import enabled_kinds

    closed = await unavailable_slugs_for_partner(session, dest.id)
    slugs = await session.scalars(
        sa.select(Connector.slug)
        .join(TenantConnector, TenantConnector.connector_id == Connector.id)
        .where(TenantConnector.tenant_id == tenant_id)
        .distinct()
    )
    connectors = sorted({s for s in slugs.all() if normalize(s) in closed})

    # ``partner_model_allowlist`` is forced by ``app.partner_id``: unread, it
    # would be empty and every model the partner chose would be listed.
    async with partner_declared(session, dest.id):
        allowed = await read_allowlist(session, dest.id)
    chosen = await session.execute(
        sa.select(Agent.name, ModelProfile.model_id)
        .join(ModelProfile, ModelProfile.id == Agent.respond_model_profile_id)
        .where(
            Agent.tenant_id == tenant_id,
            Agent.respond_model_set_by == "partner",
            Agent.status == AgentStatus.ACTIVE.value,
        )
        .order_by(Agent.name, ModelProfile.model_id)
    )
    models = [
        {"agent_name": name, "model_id": model_id}
        for name, model_id in chosen.all()
        if model_id not in allowed
    ]

    enabled = set(enabled_kinds(dest))
    kinds = await session.scalars(
        sa.select(Channel.type)
        .where(Channel.tenant_id == tenant_id, Channel.type.in_(_BETA_KINDS))
        .distinct()
    )
    betas = sorted({k.value for k in kinds.all()} - enabled)
    return {"connectors": connectors, "models": models, "channel_betas": betas}


def _hash(
    *,
    origin: uuid.UUID,
    dest: uuid.UUID,
    ref: str,
    keys: Sequence[uuid.UUID],
    devices: Sequence[uuid.UUID],
    signups: Sequence[uuid.UUID],
    people: Sequence[uuid.UUID],
    invitations: Sequence[uuid.UUID],
    repairs: Sequence[str],
    blockers: Sequence[str],
) -> str:
    """D6: what decides the move, and nothing that changes with every turn
    (counts, balance). Since I23, also who loses the access: the people and the
    invitations, by id. A phone is not here: it closes with its person."""
    decided = {
        "from": str(origin),
        "to": str(dest),
        "ref": ref,
        "api_keys": [str(k) for k in keys],
        "machines": [str(d) for d in devices],
        "signup_links": [str(s) for s in signups],
        "people": [str(m) for m in people],
        "invitations": [str(i) for i in invitations],
        "repairs": list(repairs),
        "blockers": list(blockers),
    }
    raw = json.dumps(decided, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


async def _sides(
    session: AsyncSession, tenant: Tenant, to_partner_id: uuid.UUID
) -> tuple[OwnershipState, Partner, Partner]:
    """The client's records, its owner (the origin) and the destination, or the
    refusal that stops a move before anything else."""
    dest = await session.get(Partner, to_partner_id)
    if dest is None:
        raise OwnershipError("unknown_partner", 404)
    state = await ownership_state(session, tenant.id)
    assert state is not None  # the client exists: the caller read it
    if state.owner is None:
        raise OwnershipError("no_partner", 409)
    if state.owner == dest.id:
        raise OwnershipError("same_partner", 409)
    origin = await session.get(Partner, state.owner)
    assert origin is not None  # FKs: a link and tenants.partner_id name partners
    return state, origin, dest


async def _preview(
    session: AsyncSession,
    *,
    tenant: Tenant,
    state: OwnershipState,
    origin: Partner,
    dest: Partner,
    ref: str | None,
    bag: _Bag | None,
    lock: bool = False,
) -> MovePreview:
    """The preview, the same inside the move's transaction (D3 step 2). There,
    ``lock``: what it reads to close, it reads ``FOR UPDATE``."""
    dest_link = next((ln for ln in state.links if ln.partner_id == dest.id), None)
    origin_link = next((ln for ln in state.links if ln.partner_id == origin.id), None)
    # 3.5: the destination's if it already had one, the origin's, or the alta's.
    if dest_link is not None:
        proposed = dest_link.ref
    elif origin_link is not None:
        proposed = origin_link.ref
    else:
        proposed = await _free_ref_for(session, dest, tenant.name)
    chosen = proposed if ref is None else ref

    blockers: list[str] = []
    if await _packs_in_the_way(session, state.links, keep=(dest.id, chosen)):
        blockers.append(WORKFLOW_PACKS)
    if await _legacy_billing(session, dest.id):
        blockers.append(DESTINATION_LEGACY_BILLING)
    if await _ref_taken(session, dest.id, chosen, tenant.id):
        blockers.append(REF_TAKEN)
    if await _full(session, dest, tenant, linked=dest_link is not None):
        blockers.append(DESTINATION_FULL)
    if await _membership_from_partner_wallet(session, tenant.id):
        blockers.append(MEMBERSHIP_FROM_PARTNER_WALLET)
    if dest.status != "active":
        blockers.append(DESTINATION_INACTIVE)
    if tenant.status == TenantStatus.ARCHIVED:
        blockers.append(CLIENT_ARCHIVED)

    keys, devices, signups = await _closing(session, tenant.id, dest.id, lock=lock)
    people, invitations, phones = await _people(session, tenant.id)
    repairs = state.issues
    return MovePreview(
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        from_partner=(origin.id, origin.name),
        to_partner=(dest.id, dest.name),
        ref=chosen,
        ref_proposed=proposed,
        travels=await _travels(session, tenant.id),
        closes={
            "api_keys": len(keys),
            "machines": len(devices),
            "signup_links": len(signups),
            # I23: who loses the access; the destination invites them again.
            "people": len(people),
            "invitations": len(invitations),
            "phones": phones,
            "bag_balance_micros": bag.balance if bag is not None else 0,
            "bag_currency": bag.currency
            if bag is not None
            else await _bag_currency(session, tenant.id),
        },
        keeps_answering=(
            {"answers": True, "reason": "unlimited"}
            if tenant.unlimited_consumption
            else {"answers": False, "reason": "needs_balance"}
        ),
        not_allowed=await _not_allowed(session, tenant.id, dest),
        repairs=repairs,
        blockers=tuple(blockers),
        preview_hash=_hash(
            origin=origin.id,
            dest=dest.id,
            ref=chosen,
            keys=keys,
            devices=devices,
            signups=signups,
            people=people,
            invitations=invitations,
            repairs=repairs,
            blockers=blockers,
        ),
        links=state.links,
        key_ids=keys,
        device_link_ids=devices,
        signup_link_ids=signups,
        member_ids=people,
        invitation_ids=invitations,
        bag=bag,
    )


# ── the move ────────────────────────────────────────────────────────────────


async def preview_move(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    to_partner_id: uuid.UUID,
    ref: str | None = None,
) -> MovePreview:
    """``GET /admin/tenants/{id}/partner-move`` (1.1, 6): writes nothing.

    Inside the caller's transaction, as the connection's role; declares the
    client for the counts."""
    from nexus_api.core.tenant_context import declare_tenant

    if ref is not None and not valid_ref(ref):
        raise _invalid_ref()
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise OwnershipError("unknown_client", 404)
    await declare_tenant(session, tenant_id)
    state, origin, dest = await _sides(session, tenant, to_partner_id)
    return await _preview(
        session,
        tenant=tenant,
        state=state,
        origin=origin,
        dest=dest,
        ref=ref,
        bag=await _read_bag(session, tenant_id, lock=False),
    )


async def move_client(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    to_partner_id: uuid.UUID,
    ref: str | None,
    preview_hash: str,
    actor: str,
) -> MoveResult:
    """``POST /admin/tenants/{id}/partner-move`` (2.1, 2.2): all or nothing,
    inside the caller's transaction, in the order of research D3.

    1. Locks: the advisory lock (D2), the client, its links, both partners
       (by id) and the bag.
    2. The preview again, under those locks, with the sign-up links it
       closes read ``FOR UPDATE`` (one used meanwhile drops out, and the hash
       with it); a different hash is ``preview_stale``, a refusal
       ``move_blocked``.
    3. The platform's rows, as the connection's role with the client declared.
    4. The bag, last: ``lower()`` drops the transaction to the application role,
       so nothing of the platform is written after it.
    """
    from nexus_api.core.partner_context import apply_partner_to_session
    from nexus_api.core.tenant_context import declare_tenant
    from nexus_api.repositories.partner import EmbedAuditRepository

    if ref is not None and not valid_ref(ref):
        raise _invalid_ref()
    await declare_tenant(session, tenant_id)
    tenant = await _lock_client(session, tenant_id)
    if tenant is None:
        raise OwnershipError("unknown_client", 404)
    state, origin, dest = await _sides(session, tenant, to_partner_id)
    await _lock_partners(session, (origin.id, dest.id))
    bag = await _read_bag(session, tenant_id, lock=True)

    seen = await _preview(
        session, tenant=tenant, state=state, origin=origin, dest=dest, ref=ref, bag=bag, lock=True
    )
    if seen.preview_hash != preview_hash:
        raise OwnershipError("preview_stale", 409)
    if seen.blockers:
        raise _blocked(seen.blockers)

    move_id = uuid.uuid4()
    now = datetime.now(UTC)
    old = [(ln.partner_id, ln.ref) for ln in state.links]
    keep = next((ln for ln in state.links if ln.partner_id == dest.id), None) or next(
        (ln for ln in state.links if ln.partner_id == origin.id), None
    )

    # Links (2.3, 2.4): the extra ones go first, then the one left is the
    # destination's, with its reference and the date of the move.
    extra = sa.delete(PartnerTenant).where(PartnerTenant.tenant_id == tenant_id)
    if keep is not None:
        extra = extra.where(PartnerTenant.partner_id != keep.partner_id)
    await session.execute(extra, execution_options={"synchronize_session": False})
    if keep is not None:
        await session.execute(
            sa.update(PartnerTenant)
            .where(
                PartnerTenant.tenant_id == tenant_id,
                PartnerTenant.partner_id == keep.partner_id,
            )
            .values(partner_id=dest.id, external_client_ref=seen.ref, created_at=now),
            execution_options={"synchronize_session": False},
        )
    else:
        session.add(
            PartnerTenant(
                partner_id=dest.id,
                external_client_ref=seen.ref,
                tenant_id=tenant_id,
                client_name=tenant.name,
            )
        )
    before_partner = tenant.partner_id
    tenant.partner_id = dest.id

    # Its people's rows (3.2): the same rows, now the destination's. A row left
    # naming the origin would name a second partner, and would go with it in
    # cascade if the origin were deleted.
    for model in (ClientAccess, ClientMembership, ClientInvitation, ClientPhone):
        await session.execute(
            sa.update(model).where(model.tenant_id == tenant_id).values(partner_id=dest.id),
            execution_options={"synchronize_session": False},
        )
    # 3.2 and 3.3 as amended (I23, Luis 2026-12-03: «Todas fuera, se reinvitan»):
    # nobody of the client comes in after the move. Every person loses the access
    # as in a removal (memberships and invitations revoked, phones closed, web
    # sessions ended), here, before the bag drops the role: ``console_auth.*`` is
    # not ``nexus_app``'s. ``client_access`` stays as it was: the destination
    # invites them again by the usual route.
    people = await client_access.close_everyone(session, tenant_id, actor=actor)

    notices = ConsoleNotification
    if old:
        old_pairs = sa.tuple_(notices.partner_id, notices.external_client_ref).in_(old)
        # 3.3: the client's bell goes with it, read marks included.
        await session.execute(
            sa.update(notices)
            .where(notices.audience == "client", old_pairs)
            .values(partner_id=dest.id, external_client_ref=seen.ref),
            execution_options={"synchronize_session": False},
        )
        # D16: what the old partners were asked to do about this client is done.
        gone = [pair for pair in old if pair[0] != dest.id]
        if gone:
            await session.execute(
                sa.update(notices)
                .where(
                    notices.audience == "partner",
                    notices.handled_at.is_(None),
                    sa.tuple_(notices.partner_id, notices.external_client_ref).in_(gone),
                )
                .values(handled_at=now),
                execution_options={"synchronize_session": False},
            )
    # D7: the bag and balance notices of this client free their dedupe key.
    mine = notices.dedupe_key.contains(str(tenant_id), autoescape=True)
    if old:
        mine = sa.or_(mine, sa.tuple_(notices.partner_id, notices.external_client_ref).in_(old))
    await session.execute(
        sa.update(notices)
        .where(notices.kind.in_(_BALANCE_KINDS), notices.dedupe_key.is_not(None), mine)
        .values(dedupe_key=None),
        execution_options={"synchronize_session": False},
    )

    # What the origin used to reach the client closes (4.4-4.6).
    keys = (
        await session.scalars(
            sa.select(PartnerApiKey)
            .where(PartnerApiKey.id.in_(seen.key_ids))
            .order_by(PartnerApiKey.id)
        )
    ).all()
    _revoke_keys(session, keys, tenant_id=tenant_id, actor=actor, now=now)
    await _close_links(
        session,
        device_link_ids=seen.device_link_ids,
        signup_link_ids=seen.signup_link_ids,
        now=now,
    )
    _audit_signups(
        session, seen.signup_link_ids, tenant_id=tenant_id, actor=actor, reason="client_moved"
    )

    closed: dict[str, Any] = {
        "api_keys": len(keys),
        "machines": len(seen.device_link_ids),
        "signup_links": len(seen.signup_link_ids),
        "people": people.people,
        "invitations": people.invitations,
        "phones": people.phones,
        # Read under the bag's lock: what ``lower()`` returns below.
        "bag_returned_micros": bag.balance if bag is not None else 0,
        "bag_currency": seen.closes["bag_currency"],
    }
    # 1.6: both partners' audit and the client's.
    embed = EmbedAuditRepository(session)
    await embed.record(
        event="client.moved_out",
        partner_id=origin.id,
        tenant_id=tenant_id,
        payload={"external_client_ref": seen.from_ref, "actor": actor},
    )
    await embed.record(
        event="client.moved_in",
        partner_id=dest.id,
        tenant_id=tenant_id,
        payload={"external_client_ref": seen.ref, "actor": actor},
    )
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor=actor,
            action="tenant.partner_moved",
            target=f"tenant:{tenant_id}",
            before_json={
                "partner_id": str(before_partner) if before_partner else None,
                "links": [[str(p), r] for p, r in old],
            },
            after_json={
                "move_id": str(move_id),
                "from_partner_id": str(origin.id),
                "to_partner_id": str(dest.id),
                "from_ref": seen.from_ref,
                "to_ref": seen.ref,
                "closed": closed,
                "repaired": list(seen.repairs),
            },
        )
    )
    # Everything of the platform is written before the role drops.
    await session.flush()

    # The bag, last (3.4, 4.1). Without one, nothing of the wallet is called.
    if bag is not None:
        await apply_partner_to_session(session, bag.partner_id)
        if bag.balance > 0:
            # The bag's partner, which in an incoherent client may not be the
            # owner, and a key per move: A→B→A→B must return the balance each time.
            await lower(
                session,
                partner_id=bag.partner_id,
                tenant_id=tenant_id,
                amount=bag.balance,
                idempotency_key=f"move:{tenant_id}:{move_id}",
                actor=actor,
            )
        await hand_over(session, tenant_id=tenant_id, to_partner_id=dest.id)

    return MoveResult(
        tenant_id=tenant_id,
        from_partner_id=origin.id,
        to_partner_id=dest.id,
        ref=seen.ref,
        closed=closed,
        repaired=seen.repairs,
        moved_at=now,
    )


# ── the assignment and the repair (1.2, 2.5) ────────────────────────────────


async def _lock_for(
    session: AsyncSession, tenant_id: uuid.UUID, partner_id: uuid.UUID
) -> tuple[Tenant, Partner, OwnershipState]:
    from nexus_api.core.tenant_context import declare_tenant

    await declare_tenant(session, tenant_id)
    tenant = await _lock_client(session, tenant_id)
    if tenant is None:
        raise OwnershipError("unknown_client", 404)
    partner = await session.get(Partner, partner_id)
    if partner is None:
        raise OwnershipError("unknown_partner", 404)
    await _lock_partners(session, (partner_id,))
    state = await ownership_state(session, tenant_id)
    assert state is not None
    return tenant, partner, state


async def _assigned(
    session: AsyncSession,
    *,
    event: str,
    partner_id: uuid.UUID,
    tenant_id: uuid.UUID,
    ref: str | None,
    actor: str,
    repaired: Sequence[str] = (),
    closed: dict[str, int] | None = None,
) -> None:
    from nexus_api.repositories.partner import EmbedAuditRepository

    payload: dict[str, Any] = {"external_client_ref": ref, "actor": actor}
    if repaired:
        payload["repaired"] = list(repaired)
    if closed is not None:
        payload["closed"] = dict(closed)
    await EmbedAuditRepository(session).record(
        event=event, partner_id=partner_id, tenant_id=tenant_id, payload=payload
    )


async def assign_partner(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    partner_id: uuid.UUID,
    ref: str | None,
    actor: str,
    client_name: str | None = None,
) -> Ownership:
    """1.2: a client without a partner gets one, in both records, with the
    reference given or the alta's (``slugify_ref`` of its name and
    ``_free_ref``). Inside the caller's transaction.

    Only four refusals apply (a partner that still bills with allocations may
    receive new clients): ``ref_taken``, ``destination_full``,
    ``destination_inactive`` and ``client_archived``. A client that already has
    a partner is ``has_partner`` (409): the caller decides what that means."""
    if ref is not None and not valid_ref(ref):
        raise _invalid_ref()
    tenant, partner, state = await _lock_for(session, tenant_id, partner_id)
    if state.owner is not None:
        raise OwnershipError("has_partner", 409)
    chosen = ref if ref is not None else await _free_ref_for(session, partner, tenant.name)
    blockers: list[str] = []
    if await _ref_taken(session, partner_id, chosen, tenant_id):
        blockers.append(REF_TAKEN)
    if await _full(session, partner, tenant, linked=False):
        blockers.append(DESTINATION_FULL)
    if partner.status != "active":
        blockers.append(DESTINATION_INACTIVE)
    if tenant.status == TenantStatus.ARCHIVED:
        blockers.append(CLIENT_ARCHIVED)
    if blockers:
        raise _blocked(blockers)

    session.add(
        PartnerTenant(
            partner_id=partner_id,
            external_client_ref=chosen,
            tenant_id=tenant_id,
            client_name=client_name or tenant.name,
        )
    )
    tenant.partner_id = partner_id
    await session.flush()
    await _assigned(
        session,
        event="tenant.linked",
        partner_id=partner_id,
        tenant_id=tenant_id,
        ref=chosen,
        actor=actor,
    )
    return Ownership(partner_id=partner_id, ref=chosen, repaired=())


async def repair(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    partner_id: uuid.UUID,
    ref: str | None,
    actor: str,
) -> Ownership:
    """2.5: the owner stays, and its records end up agreeing: the other
    partners' links go, a missing link is created (with ``ref`` or the alta's)
    and ``tenants.partner_id`` names the owner. Nothing to repair, nothing
    written. Inside the caller's transaction.

    A repair only fixes records with nothing hanging from them (spec 088
    review, F3): if the client's bag, its ``client_access`` or any of its
    people (memberships, invitations, app phones, in any status) belong to a
    partner that is not the owner, it is ``repair_requires_move`` (409) with a
    blocker for each (``other_partner_bag``, ``other_partner_client_access``,
    ``other_partner_people``) and nothing is written: carrying those over is
    the move's job (:func:`move_client`).

    What the other partners could still use closes, as in the move:

    - the client's API keys of any partner that is not the owner, at once and
      with their ``tenant_key.revoke`` (4.4; F1 of the review). The owner's
      keys and a partner's keys without a client stay;
    - if a link goes (T097, LOW 2 of ``/cso``), the client's live channel
      sign-up links, read ``FOR UPDATE`` and each with its
      ``channel.signup_link.revoked`` as ``revoke_link()`` writes it (the table
      has no partner: all of them; the owner mints new ones), and the live
      links of that partner's machines. Without a link to drop (``no_link``,
      or only ``tenants.partner_id`` differs) no partner reached the client
      through the console, and neither closes.

    ``Ownership.closed`` and ``tenant.repaired`` count it.

    ``not_owner`` (409) if ``partner_id`` is not the client's owner."""
    if ref is not None and not valid_ref(ref):
        raise _invalid_ref()
    tenant, partner, state = await _lock_for(session, tenant_id, partner_id)
    if state.owner != partner_id:
        raise OwnershipError("not_owner", 409)
    own = next((ln for ln in state.links if ln.partner_id == partner_id), None)
    if not state.issues:
        return Ownership(partner_id=partner_id, ref=own.ref if own else None, repaired=())

    chosen = own.ref if own is not None else ref
    if chosen is None:
        chosen = await _free_ref_for(session, partner, tenant.name)
    blockers: list[str] = []
    if await _packs_in_the_way(session, state.links, keep=(partner_id, chosen)):
        blockers.append(WORKFLOW_PACKS)
    if own is None and await _ref_taken(session, partner_id, chosen, tenant_id):
        blockers.append(REF_TAKEN)
    if blockers:
        raise _blocked(blockers)
    hanging = await _hanging_elsewhere(session, tenant_id, partner_id)
    if hanging:
        raise OwnershipError(REPAIR_REQUIRES_MOVE, 409, blockers=hanging)

    # Read before the links go: the partners leaving and what they left open.
    leaving = {ln.partner_id for ln in state.links if ln.partner_id != partner_id}
    device_link_ids: tuple[uuid.UUID, ...] = ()
    signup_link_ids: tuple[uuid.UUID, ...] = ()
    now = datetime.now(UTC)
    if leaving:
        device_link_ids = await _machine_links_of(session, tenant_id, leaving)
        signup_link_ids = await _live_signups(session, tenant_id, now, lock=True)
    keys = await _other_partners_keys(session, tenant_id, partner_id, now)

    await session.execute(
        sa.delete(PartnerTenant).where(
            PartnerTenant.tenant_id == tenant_id, PartnerTenant.partner_id != partner_id
        ),
        execution_options={"synchronize_session": False},
    )
    _revoke_keys(session, keys, tenant_id=tenant_id, actor=actor, now=now)
    await _close_links(
        session, device_link_ids=device_link_ids, signup_link_ids=signup_link_ids, now=now
    )
    _audit_signups(
        session, signup_link_ids, tenant_id=tenant_id, actor=actor, reason="client_repaired"
    )
    closed = {
        "api_keys": len(keys),
        "machines": len(device_link_ids),
        "signup_links": len(signup_link_ids),
    }
    if own is None:
        session.add(
            PartnerTenant(
                partner_id=partner_id,
                external_client_ref=chosen,
                tenant_id=tenant_id,
                client_name=tenant.name,
            )
        )
    tenant.partner_id = partner_id
    await session.flush()
    await _assigned(
        session,
        event="tenant.repaired",
        partner_id=partner_id,
        tenant_id=tenant_id,
        ref=chosen,
        actor=actor,
        repaired=state.issues,
        closed=closed,
    )
    return Ownership(partner_id=partner_id, ref=chosen, repaired=state.issues, closed=closed)

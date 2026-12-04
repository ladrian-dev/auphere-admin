"""What Auphere's team does with tickets from the panel (spec 087, historias 2 y 6).

Every function runs under the admin policy (``apply_admin_to_session``), as the
owner role, so it can write ``audit_log`` and emit bell notices. Every write
names the operator (``operator:<email>``) in the audit and its event; nothing
here sends e-mail (D6). A hidden or internal ticket never rings the partner's
bell (``notify.notify_partner`` checks).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, TypeGuard

import sqlalchemy as sa
import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from nexus_api.core.operator_permissions import has_permission
from nexus_api.core.partner_context import apply_admin_to_session
from nexus_api.db.models import AuditLog, OperatorAccount, Partner, Tenant
from nexus_api.db.models.support_ticket import (
    AUTHOR_OPERATOR,
    EVENT_ASSIGN,
    EVENT_DUE,
    EVENT_LABELS,
    EVENT_OPEN,
    EVENT_PRIORITY,
    EVENT_STATUS,
    EVENT_VISIBILITY,
    FINAL_STATUSES,
    KIND_IDEA,
    LABEL_MAX,
    LABELS_MAX,
    PRIORITY_NORMAL,
    SOURCE_PANEL,
    STATUS_NEW,
    STATUS_SHIPPED,
    STATUS_WAITING,
    SupportTicket,
    SupportTicketEvent,
    TicketAttachment,
    TicketInternalNote,
    TicketMessage,
)
from nexus_api.services import operator_identity
from nexus_api.services.support_tickets import notify
from nexus_api.services.support_tickets.common import (
    AUPHERE,
    TicketIsHidden,
    TicketNotFound,
    next_ticket_ref,
    operator_short,
    operator_signature,
    operator_uploader,
)
from nexus_api.services.support_tickets.opening import claim_uploads
from nexus_api.services.support_tickets.sla import sla_state
from nexus_api.services.support_tickets.states import (
    InvalidTransition,
    allowed_statuses,
    clears_response_clock,
    is_final,
    team_transition,
)

log = structlog.get_logger(__name__)

VIEWS = ("open", "unassigned", "mine", "waiting", "internal", "resolved")
_RESOLVED = ("resolved", *sorted(FINAL_STATUSES))
_KINDS = ("bug", "idea", "question", "task")


class InvalidChange(ValueError):
    """A patch that is well formed but cannot apply (422)."""


@dataclass(frozen=True)
class Operator:
    id: uuid.UUID
    email: str
    display_name: str | None

    @property
    def actor(self) -> str:
        return f"operator:{self.email}"

    @property
    def short(self) -> str:
        return operator_short(self.display_name, self.email)

    @classmethod
    def of(cls, account: OperatorAccount) -> Operator:
        return cls(id=account.id, email=account.email, display_name=account.display_name)


def _audit(action: str, ticket: SupportTicket, operator: Operator, **after: Any) -> AuditLog:
    # Research R14: always ``ticket:…``, never ``partner:…`` — a ticket's trail
    # must never reach the partner's Auditoría.
    return AuditLog(
        tenant_id=None,
        actor=operator.actor,
        action=action,
        target=f"ticket:{ticket.ticket_ref}",
        after_json={"ticket_ref": ticket.ticket_ref, **after},
    )


def _open_condition() -> sa.ColumnElement[bool]:
    return SupportTicket.status.not_in(_RESOLVED)


# ── the inbox ───────────────────────────────────────────────────────────────


def _view_filter(view: str, operator_id: uuid.UUID) -> sa.ColumnElement[bool]:
    if view == "unassigned":
        return sa.and_(_open_condition(), SupportTicket.assignee_operator_id.is_(None))
    if view == "mine":
        return sa.and_(_open_condition(), SupportTicket.assignee_operator_id == operator_id)
    if view == "waiting":
        return SupportTicket.status == STATUS_WAITING
    if view == "internal":
        return sa.and_(
            _open_condition(),
            sa.or_(SupportTicket.partner_id.is_(None), sa.not_(SupportTicket.partner_visible)),
        )
    if view == "resolved":
        return SupportTicket.status.in_(_RESOLVED)
    return _open_condition()


async def list_for_admin(
    session: AsyncSession,
    *,
    operator: Operator,
    view: str = "open",
    kind: str | None = None,
    partner_id: uuid.UUID | None = None,
    priority: str | None = None,
    assignee: str | None = None,
    label: str | None = None,
    q: str | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    assigned = aliased(OperatorAccount)
    stmt = (
        sa.select(SupportTicket, Partner, assigned)
        .outerjoin(Partner, Partner.id == SupportTicket.partner_id)
        .outerjoin(assigned, assigned.id == SupportTicket.assignee_operator_id)
        .where(_view_filter(view, operator.id))
    )
    if kind:
        stmt = stmt.where(SupportTicket.kind == kind)
    if partner_id:
        stmt = stmt.where(SupportTicket.partner_id == partner_id)
    if priority:
        stmt = stmt.where(SupportTicket.priority == priority)
    if assignee == "none":
        stmt = stmt.where(SupportTicket.assignee_operator_id.is_(None))
    elif assignee:
        try:
            stmt = stmt.where(SupportTicket.assignee_operator_id == uuid.UUID(assignee))
        except ValueError:
            raise InvalidChange("assignee") from None
    if label:
        stmt = stmt.where(SupportTicket.labels.contains([label]))
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            sa.or_(
                SupportTicket.title.ilike(needle),
                SupportTicket.ticket_ref.ilike(needle),
                Partner.name.ilike(needle),
            )
        )
    clock = sa.case(
        (SupportTicket.status.in_(("waiting_on_partner", *_RESOLVED)), None),
        else_=SupportTicket.response_due_at,
    )
    stmt = stmt.order_by(
        clock.asc().nulls_last(),
        SupportTicket.due_on.asc().nulls_last(),
        SupportTicket.last_activity_at.desc(),
    ).limit(200)
    async with session.begin():
        await apply_admin_to_session(session)
        rows = (await session.execute(stmt)).all()
    return [_row(t, p, a, now) for t, p, a in rows]


def _row(
    ticket: SupportTicket, partner: Partner | None, assignee: OperatorAccount | None, now: datetime
) -> dict[str, Any]:
    state, due = sla_state(ticket, now)
    return {
        "ticket_ref": ticket.ticket_ref,
        "title": ticket.title,
        "kind": ticket.kind,
        "source": ticket.source,
        "partner": None
        if partner is None
        else {"id": partner.id, "name": partner.name, "slug": partner.slug},
        "partner_visible": ticket.partner_visible,
        "priority": ticket.priority,
        "status": ticket.status,
        "assignee": None
        if assignee is None
        else {"id": assignee.id, "name": operator_short(assignee.display_name, assignee.email)},
        "labels": list(ticket.labels or []),
        "sla": {"state": state, "due_at": due},
        "due_on": ticket.due_on,
        "last_activity_at": ticket.last_activity_at,
        "opened_at": ticket.opened_at,
    }


async def counts_for_admin(session: AsyncSession, *, operator: Operator) -> dict[str, Any]:
    t = SupportTicket
    count = sa.func.count()
    stmt = sa.select(
        *(count.filter(_view_filter(view, operator.id)).label(view) for view in VIEWS),
        *(count.filter(sa.and_(_open_condition(), t.kind == k)).label(f"kind_{k}") for k in _KINDS),
        count.filter(sa.and_(t.status == STATUS_NEW, t.assignee_operator_id.is_(None))).label(
            "nav"
        ),
    ).select_from(t)
    async with session.begin():
        await apply_admin_to_session(session)
        row = (await session.execute(stmt)).one()
    data = row._mapping
    return {
        "views": {view: int(data[view]) for view in VIEWS},
        "kinds": {k: int(data[f"kind_{k}"]) for k in _KINDS},
        "nav": int(data["nav"]),
    }


def can_hold_tickets(account: OperatorAccount | None) -> TypeGuard[OperatorAccount]:
    """Who a ticket can be assigned to: an enabled operator who can act on it
    (``operate``: admin and qa_operator). A viewer only looks (spec 087)."""
    return (
        account is not None
        and operator_identity.load_operator_view(account).ok
        and has_permission(account.role, "operate")
    )


async def list_operators(session: AsyncSession) -> list[dict[str, Any]]:
    async with session.begin():
        accounts = (
            await session.scalars(
                sa.select(OperatorAccount).order_by(
                    OperatorAccount.display_name, OperatorAccount.email
                )
            )
        ).all()
    return [
        {"id": a.id, "name": operator_short(a.display_name, a.email), "email": a.email}
        for a in accounts
        if can_hold_tickets(a)
    ]


# ── one ticket ──────────────────────────────────────────────────────────────


async def _load(session: AsyncSession, ref: str, *, lock: bool = False) -> SupportTicket:
    stmt = sa.select(SupportTicket).where(SupportTicket.ticket_ref == ref)
    if lock:
        stmt = stmt.with_for_update()
    ticket = await session.scalar(stmt)
    if ticket is None:
        raise TicketNotFound(ref)
    return ticket


def _attachment_out(a: TicketAttachment, purged: bool) -> dict[str, Any]:
    return {
        "id": a.id,
        "filename": a.filename,
        "content_type": a.content_type,
        "width": a.width,
        "height": a.height,
        "available": not purged,
    }


async def _partner_card(
    session: AsyncSession, partner: Partner, ticket: SupportTicket
) -> dict[str, Any]:
    from nexus_api.billing.pricing import credits_to_cents
    from nexus_api.metering.wallet import read_wallet

    clients = await session.scalar(
        sa.select(sa.func.count()).select_from(Tenant).where(Tenant.partner_id == partner.id)
    )
    open_tickets = await session.scalar(
        sa.select(sa.func.count())
        .select_from(SupportTicket)
        .where(SupportTicket.partner_id == partner.id, _open_condition())
    )
    others = (
        await session.scalars(
            sa.select(SupportTicket)
            .where(SupportTicket.partner_id == partner.id, SupportTicket.id != ticket.id)
            .order_by(SupportTicket.last_activity_at.desc())
            .limit(5)
        )
    ).all()
    base = f"/partners/{partner.id}"
    card: dict[str, Any] = {
        "id": partner.id,
        "name": partner.name,
        "slug": partner.slug,
        "balance_cents": None,
        "clients": int(clients or 0),
        "open_tickets": int(open_tickets or 0),
        "created_at": partner.created_at,
        "links": {
            "consumo": f"{base}/wallet",
            "modelos": f"{base}/models",
            "conocimiento": f"{base}/knowledge",
            "auditoria": f"{base}/audit",
        },
        "other_tickets": [
            {"ticket_ref": o.ticket_ref, "title": o.title, "status": o.status} for o in others
        ],
    }
    snap = await read_wallet(partner.id)
    if snap is not None:
        card["balance_cents"] = credits_to_cents(snap.purchased_remaining)
    return card


async def admin_detail(
    session: AsyncSession, ref: str, *, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    async with session.begin():
        await apply_admin_to_session(session)
        ticket = await _load(session, ref)
        partner = await session.get(Partner, ticket.partner_id) if ticket.partner_id else None
        assignee = (
            await session.get(OperatorAccount, ticket.assignee_operator_id)
            if ticket.assignee_operator_id
            else None
        )
        messages = (
            await session.scalars(
                sa.select(TicketMessage)
                .where(TicketMessage.ticket_id == ticket.id)
                .order_by(TicketMessage.created_at)
            )
        ).all()
        notes = (
            await session.scalars(
                sa.select(TicketInternalNote)
                .where(TicketInternalNote.ticket_id == ticket.id)
                .order_by(TicketInternalNote.created_at)
            )
        ).all()
        events = (
            await session.scalars(
                sa.select(SupportTicketEvent)
                .where(SupportTicketEvent.ticket_id == ticket.id)
                .order_by(SupportTicketEvent.created_at)
            )
        ).all()
        attachments = (
            await session.scalars(
                sa.select(TicketAttachment)
                .where(TicketAttachment.ticket_id == ticket.id)
                .order_by(TicketAttachment.created_at)
            )
        ).all()
        related = (
            await session.get(SupportTicket, ticket.related_ticket_id)
            if ticket.related_ticket_id
            else None
        )
        related_from = (
            await session.scalars(
                sa.select(SupportTicket).where(SupportTicket.related_ticket_id == ticket.id)
            )
        ).all()
        card = await _partner_card(session, partner, ticket) if partner else None

    purged = ticket.attachments_purged_at is not None
    by_message: dict[uuid.UUID | None, list[dict[str, Any]]] = {}
    for a in attachments:
        by_message.setdefault(a.message_id, []).append(_attachment_out(a, purged))
    timeline: list[dict[str, Any]] = [
        {
            "type": "message",
            "id": m.id,
            "author_kind": m.author_kind,
            "author_name": m.author_name,
            "body": m.body,
            "created_at": m.created_at,
            "attachments": by_message.get(m.id, []),
        }
        for m in messages
    ]
    timeline += [
        {
            "type": "note",
            "id": n.id,
            "author_name": n.author_name,
            "body": n.body,
            "created_at": n.created_at,
        }
        for n in notes
    ]
    timeline += [
        {
            "type": "event",
            "id": e.id,
            "kind": e.kind,
            "from_status": e.from_status,
            "to_status": e.to_status,
            "actor_name": e.actor_name,
            "data": e.data or {},
            "created_at": e.created_at,
        }
        for e in events
    ]
    timeline.sort(key=lambda item: item["created_at"])
    state, due = sla_state(ticket, now)
    statuses = [
        s for s in allowed_statuses(ticket.kind) if not (ticket.kind == KIND_IDEA and s == "closed")
    ]
    return {
        **_row(ticket, partner, assignee, now),
        "body": ticket.body,
        "impact": ticket.impact,
        "client_ref": ticket.client_ref,
        "opened_by": ticket.opened_by,
        "opened_by_name": ticket.opened_by_name,
        "context": dict(ticket.context or {}),
        "first_response_at": ticket.first_response_at,
        "shipped_url": ticket.shipped_url,
        "topic": ticket.topic,
        "related": None
        if related is None
        else {"ticket_ref": related.ticket_ref, "title": related.title},
        "related_from": [{"ticket_ref": r.ticket_ref, "title": r.title} for r in related_from],
        "attachments": by_message.get(None, []),
        "timeline": timeline,
        "statuses": statuses,
        "partner_card": card,
        "sla": {"state": state, "due_at": due},
    }


# ── writes ──────────────────────────────────────────────────────────────────


def _clean_labels(labels: list[str]) -> list[str]:
    out: list[str] = []
    for raw in labels:
        label = raw.strip().lower()
        if not label or len(label) > LABEL_MAX:
            raise InvalidChange("labels")
        if label not in out:
            out.append(label)
    if len(out) > LABELS_MAX:
        raise InvalidChange("labels")
    return out


async def update_ticket(
    session: AsyncSession,
    ref: str,
    *,
    operator: Operator,
    changes: dict[str, Any],
    now: datetime | None = None,
) -> None:
    """Apply a ``PATCH``. ``changes`` holds only the fields the body sent.

    Raises :class:`TicketNotFound`, :class:`InvalidTransition` (409) or
    :class:`InvalidChange` (422).
    """
    now = now or datetime.now(UTC)
    async with session.begin():
        await apply_admin_to_session(session)
        ticket = await _load(session, ref, lock=True)
        name = operator.short

        if "status" in changes and changes["status"] != ticket.status:
            before = ticket.status
            to = team_transition(ticket.kind, before, str(changes["status"]))
            ticket.status = to
            ticket.status_changed_at = now
            ticket.last_activity_at = now
            if clears_response_clock(to):
                ticket.response_due_at = None
            if to == STATUS_WAITING:
                ticket.waiting_reminded_at = None
            if is_final(to):
                ticket.closed_at = now
            if to != STATUS_SHIPPED and "shipped_url" not in changes:
                ticket.shipped_url = None
            session.add(
                SupportTicketEvent(
                    ticket_id=ticket.id,
                    partner_id=ticket.partner_id,
                    kind=EVENT_STATUS,
                    from_status=before,
                    to_status=to,
                    actor=operator.actor,
                    actor_name=operator_signature(operator.display_name),
                )
            )
            session.add(_audit("ticket.status", ticket, operator, status=to, from_status=before))
            notice = (
                notify.IDEA_STATUS if ticket.kind == KIND_IDEA else notify.STATUS_NOTICES.get(to)
            )
            if notice:
                await notify.notify_partner(
                    session,
                    ticket,
                    notice,
                    dedupe=f"status:{to}:{now.isoformat()}",
                    data={"status": to},
                )

        if "shipped_url" in changes:
            url = changes["shipped_url"]
            if url is not None and ticket.status != STATUS_SHIPPED:
                raise InvalidChange("shipped_url")
            ticket.shipped_url = url

        if "priority" in changes and changes["priority"] != ticket.priority:
            before_p = ticket.priority
            ticket.priority = str(changes["priority"])
            session.add(
                SupportTicketEvent(
                    ticket_id=ticket.id,
                    partner_id=ticket.partner_id,
                    kind=EVENT_PRIORITY,
                    actor=operator.actor,
                    actor_name=name,
                    data={"from": before_p, "to": ticket.priority},
                )
            )
            session.add(_audit("ticket.priority", ticket, operator, priority=ticket.priority))

        if "assignee_operator_id" in changes:
            target = changes["assignee_operator_id"]
            target_id = uuid.UUID(str(target)) if target else None
            if target_id != ticket.assignee_operator_id:
                assigned_name = None
                if target_id is not None:
                    account = await session.get(OperatorAccount, target_id)
                    if not can_hold_tickets(account):
                        raise InvalidChange("assignee_operator_id")
                    assigned_name = operator_short(account.display_name, account.email)
                ticket.assignee_operator_id = target_id
                session.add(
                    SupportTicketEvent(
                        ticket_id=ticket.id,
                        partner_id=ticket.partner_id,
                        kind=EVENT_ASSIGN,
                        actor=operator.actor,
                        actor_name=name,
                        data={
                            "to": str(target_id) if target_id else None,
                            "to_name": assigned_name,
                        },
                    )
                )
                session.add(_audit("ticket.assign", ticket, operator))

        if "labels" in changes:
            labels = _clean_labels(list(changes["labels"] or []))
            if labels != list(ticket.labels or []):
                ticket.labels = labels
                session.add(
                    SupportTicketEvent(
                        ticket_id=ticket.id,
                        partner_id=ticket.partner_id,
                        kind=EVENT_LABELS,
                        actor=operator.actor,
                        actor_name=name,
                        data={"labels": labels},
                    )
                )
                session.add(_audit("ticket.labels", ticket, operator))

        if "due_on" in changes:
            due: date | None = changes["due_on"]
            if due != ticket.due_on:
                ticket.due_on = due
                session.add(
                    SupportTicketEvent(
                        ticket_id=ticket.id,
                        partner_id=ticket.partner_id,
                        kind=EVENT_DUE,
                        actor=operator.actor,
                        actor_name=name,
                        data={"due_on": due.isoformat() if due else None},
                    )
                )
                session.add(_audit("ticket.due", ticket, operator))

        if "partner_visible" in changes:
            visible = bool(changes["partner_visible"])
            if not visible and ticket.partner_visible:
                raise InvalidTransition("a visible ticket cannot be hidden again")
            if visible and not ticket.partner_visible:
                if ticket.partner_id is None:
                    raise InvalidChange("partner_visible")
                ticket.partner_visible = True
                ticket.last_activity_at = now
                session.add(
                    SupportTicketEvent(
                        ticket_id=ticket.id,
                        partner_id=ticket.partner_id,
                        kind=EVENT_VISIBILITY,
                        actor=operator.actor,
                        actor_name=name,
                        data={"partner_visible": True},
                    )
                )
                session.add(_audit("ticket.visibility", ticket, operator))
                await notify.notify_partner(
                    session, ticket, notify.OPENED_BY_AUPHERE, dedupe="visible"
                )


async def reply_as_operator(
    session: AsyncSession,
    ref: str,
    *,
    operator: Operator,
    body: str,
    upload_ids: list[uuid.UUID],
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    signature = operator_signature(operator.display_name)
    async with session.begin():
        await apply_admin_to_session(session)
        ticket = await _load(session, ref, lock=True)
        if ticket.partner_id is None or not ticket.partner_visible:
            raise TicketIsHidden(ref)
        message = TicketMessage(
            id=uuid.uuid4(),
            ticket_id=ticket.id,
            author_kind=AUTHOR_OPERATOR,
            author_actor=operator.actor,
            author_name=signature,
            operator_id=operator.id,
            body=body,
            created_at=now,
        )
        session.add(message)
        await session.flush()
        attachments = await claim_uploads(
            session,
            upload_ids=upload_ids,
            uploaded_by=operator_uploader(operator.id),
            ticket_id=ticket.id,
            message_id=message.id,
        )
        ticket.first_response_at = ticket.first_response_at or now
        ticket.response_due_at = None
        ticket.last_activity_at = now
        session.add(_audit("ticket.reply", ticket, operator))
        await notify.notify_partner(
            session, ticket, notify.REPLY, dedupe=f"reply:{message.id}", data={"by_name": signature}
        )
        await session.flush()
        out = {
            "type": "message",
            "id": message.id,
            "author_kind": AUTHOR_OPERATOR,
            "author_name": signature,
            "body": body,
            "created_at": now,
            "attachments": [_attachment_out(a, False) for a in attachments],
        }
    return out


async def add_note(
    session: AsyncSession, ref: str, *, operator: Operator, body: str
) -> dict[str, Any]:
    now = datetime.now(UTC)
    async with session.begin():
        await apply_admin_to_session(session)
        ticket = await _load(session, ref)
        note = TicketInternalNote(
            id=uuid.uuid4(),
            ticket_id=ticket.id,
            operator_id=operator.id,
            author_actor=operator.actor,
            author_name=operator.short,
            body=body,
            created_at=now,
        )
        session.add(note)
        session.add(_audit("ticket.note", ticket, operator))
    return {
        "type": "note",
        "id": note.id,
        "author_name": note.author_name,
        "body": body,
        "created_at": now,
    }


async def create_from_panel(
    session: AsyncSession,
    *,
    operator: Operator,
    kind: str,
    title: str,
    body: str,
    partner_id: uuid.UUID | None,
    assignee_operator_id: uuid.UUID | None,
    due_on: date | None,
    partner_visible: bool,
    upload_ids: list[uuid.UUID],
) -> str:
    """An internal ticket, or one opened for a partner (historia 6). No clock:
    nobody is waiting on an answer from Auphere yet."""
    if partner_visible and partner_id is None:
        raise InvalidChange("partner_visible")
    now = datetime.now(UTC)
    async with session.begin():
        await apply_admin_to_session(session)
        if partner_id is not None and await session.get(Partner, partner_id) is None:
            raise InvalidChange("partner_id")
        if assignee_operator_id is not None:
            account = await session.get(OperatorAccount, assignee_operator_id)
            if not can_hold_tickets(account):
                raise InvalidChange("assignee_operator_id")
        ref = await next_ticket_ref(session)
        ticket = SupportTicket(
            id=uuid.uuid4(),
            partner_id=partner_id,
            ticket_ref=ref,
            kind=kind,
            title=title,
            body=body,
            source=SOURCE_PANEL,
            priority=PRIORITY_NORMAL,
            status=STATUS_NEW,
            assignee_operator_id=assignee_operator_id,
            due_on=due_on,
            partner_visible=partner_visible,
            opened_by_name=AUPHERE,
            status_changed_at=now,
            last_activity_at=now,
            topic=f"other.panel_{kind}",
            sla="best_effort",
            opened_by=operator.actor,
            opened_at=now,
        )
        session.add(ticket)
        await session.flush()
        session.add(
            SupportTicketEvent(
                ticket_id=ticket.id,
                partner_id=partner_id,
                kind=EVENT_OPEN,
                to_status=STATUS_NEW,
                actor=operator.actor,
                actor_name=AUPHERE,
            )
        )
        await claim_uploads(
            session,
            upload_ids=upload_ids,
            uploaded_by=operator_uploader(operator.id),
            ticket_id=ticket.id,
            message_id=None,
        )
        session.add(_audit("ticket.open", ticket, operator, kind=kind, source=SOURCE_PANEL))
        await notify.notify_partner(session, ticket, notify.OPENED_BY_AUPHERE, dedupe="opened")
    log.info(
        "admin.support.ticket_opened",
        ticket_ref=ref,
        kind=kind,
        partner_id=str(partner_id) if partner_id else None,
        partner_visible=partner_visible,
    )
    return ref


__all__ = [
    "VIEWS",
    "InvalidChange",
    "Operator",
    "add_note",
    "admin_detail",
    "counts_for_admin",
    "create_from_panel",
    "list_for_admin",
    "list_operators",
    "reply_as_operator",
    "update_ticket",
]

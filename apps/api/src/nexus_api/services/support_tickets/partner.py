"""Soporte as a partner sees it (spec 087, historia 3; requisitos 4 y 5).

Everything runs under the partner's GUC (``apply_partner_to_session``): the
database decides what is reachable (the partner's visible tickets and what
hangs from them). A ticket that is not reachable is :class:`TicketNotFound`,
which the route turns into one opaque 404 for foreign, internal, hidden and
missing alike.

The partner never sees priority, assignee, labels, due date, internal notes,
``blocked`` (read as in progress) or events other than open, status, reminder
and link (4.4). What the partner does never notifies the partner (10.5).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.models import AuditLog, PartnerTenant
from nexus_api.db.models.support_ticket import (
    AUTHOR_OPERATOR,
    AUTHOR_PARTNER,
    AUTHOR_SYSTEM,
    EVENT_STATUS,
    KIND_IDEA,
    PARTNER_EVENT_KINDS,
    SOURCE_COMPANION,
    SOURCE_PANEL,
    STATUS_RESOLVED,
    SupportTicket,
    SupportTicketEvent,
    TicketAttachment,
    TicketMessage,
    TicketRead,
)
from nexus_api.services.support_tickets.common import TicketNotFound, console_reader
from nexus_api.services.support_tickets.opening import claim_uploads
from nexus_api.services.support_tickets.sla import due_for
from nexus_api.services.support_tickets.states import (
    InvalidTransition,
    TicketIsFinal,
    clears_response_clock,
    is_final,
    is_open_for_partner,
    partner_status,
    partner_transition,
    status_after_partner_reply,
)

if TYPE_CHECKING:
    from nexus_api.core.console_auth import ConsolePrincipal

AUTO_CLOSE_AFTER = timedelta(days=7)
_RESOLVED_FOR_PARTNER = ("resolved", "closed", "shipped", "declined")


async def _as_owner(session: AsyncSession) -> None:
    """Back to the owner role inside the transaction, to write ``audit_log``."""
    await session.execute(sa.text("RESET ROLE"))


def _opener(ticket: SupportTicket, principal: ConsolePrincipal) -> dict[str, Any]:
    if ticket.source == SOURCE_PANEL:
        return {"kind": "auphere", "name": None, "is_me": False}
    if ticket.source == SOURCE_COMPANION:
        return {
            "kind": "companion",
            "name": ticket.opened_by_name,
            "is_me": ticket.opened_by == f"companion:{principal.user_id}",
        }
    return {
        "kind": "person",
        "name": ticket.opened_by_name,
        "is_me": ticket.opened_by == principal.actor,
    }


def _attachment(a: TicketAttachment, purged: bool) -> dict[str, Any]:
    return {
        "id": a.id,
        "filename": a.filename,
        "content_type": a.content_type,
        "width": a.width,
        "height": a.height,
        "available": not purged,
    }


async def _client_names(session: AsyncSession, partner_id: uuid.UUID) -> dict[str, str]:
    rows = (
        await session.execute(
            sa.select(PartnerTenant.external_client_ref, PartnerTenant.client_name).where(
                PartnerTenant.partner_id == partner_id
            )
        )
    ).all()
    return {ref: (name or ref) for ref, name in rows}


def _unread_clause(reader: str) -> sa.ColumnElement[bool]:
    # Keyed on the message's ticket, not on ``tickets.id``: this subquery sits
    # inside the EXISTS, whose FROM is ``ticket_messages``, so a reference to
    # ``tickets`` would not correlate and would read every ticket of the person
    # (more than one row as soon as they have read two).
    last_read = (
        sa.select(TicketRead.last_read_at)
        .where(TicketRead.ticket_id == TicketMessage.ticket_id, TicketRead.reader == reader)
        .scalar_subquery()
    )
    return sa.exists(
        sa.select(1).where(
            TicketMessage.ticket_id == SupportTicket.id,
            TicketMessage.author_kind.in_((AUTHOR_OPERATOR, AUTHOR_SYSTEM)),
            TicketMessage.created_at
            > sa.func.coalesce(last_read, sa.literal(datetime(1970, 1, 1, tzinfo=UTC))),
        )
    )


async def list_for_partner(
    session: AsyncSession, principal: ConsolePrincipal, *, state: str, q: str | None
) -> dict[str, Any]:
    reader = console_reader(principal.user_id)
    resolved = SupportTicket.status.in_(_RESOLVED_FOR_PARTNER)
    stmt = sa.select(SupportTicket, _unread_clause(reader).label("unread"))
    stmt = stmt.where(resolved if state == "resolved" else sa.not_(resolved))
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            sa.or_(SupportTicket.title.ilike(needle), SupportTicket.ticket_ref.ilike(needle))
        )
    stmt = stmt.order_by(SupportTicket.last_activity_at.desc()).limit(200)
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        rows = (await session.execute(stmt)).all()
        counts_row = (
            await session.execute(
                sa.select(
                    sa.func.count().filter(sa.not_(resolved)),
                    sa.func.count().filter(resolved),
                ).select_from(SupportTicket)
            )
        ).one()
        ids = [t.id for t, _ in rows]
        latest: dict[uuid.UUID, TicketMessage] = {}
        if ids:
            for m in (
                await session.scalars(
                    sa.select(TicketMessage)
                    .where(TicketMessage.ticket_id.in_(ids))
                    .order_by(TicketMessage.ticket_id, TicketMessage.created_at.desc())
                    .distinct(TicketMessage.ticket_id)
                )
            ).all():
                latest[m.ticket_id] = m
        names = await _client_names(session, principal.partner.id)
    items = []
    for ticket, unread in rows:
        message = latest.get(ticket.id)
        activity: dict[str, str | bool | None]
        if message is not None and message.created_at >= ticket.status_changed_at:
            activity = {
                "kind": "reply",
                "by_name": message.author_name,
                "is_me": message.author_actor == principal.actor,
            }
        elif ticket.status_changed_at > ticket.opened_at:
            activity = {"kind": "status", "by_name": None, "is_me": False}
        else:
            activity = {
                "kind": "open",
                "by_name": ticket.opened_by_name,
                "is_me": _opener(ticket, principal)["is_me"],
            }
        items.append(
            {
                "ticket_ref": ticket.ticket_ref,
                "title": ticket.title,
                "kind": ticket.kind,
                "status": partner_status(ticket.kind, ticket.status),
                "client_ref": ticket.client_ref,
                "client_name": names.get(ticket.client_ref) if ticket.client_ref else None,
                "opened_by": _opener(ticket, principal),
                "last_activity_at": ticket.last_activity_at,
                "last_activity": activity,
                "unread": bool(unread),
            }
        )
    return {"items": items, "counts": {"open": int(counts_row[0]), "resolved": int(counts_row[1])}}


async def _reachable(session: AsyncSession, ref: str, *, lock: bool = False) -> SupportTicket:
    stmt = sa.select(SupportTicket).where(SupportTicket.ticket_ref == ref)
    if lock:
        stmt = stmt.with_for_update()
    ticket = await session.scalar(stmt)
    if ticket is None:
        raise TicketNotFound(ref)
    return ticket


async def partner_detail(
    session: AsyncSession, principal: ConsolePrincipal, ref: str
) -> dict[str, Any]:
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        ticket = await _reachable(session, ref)
        out = await _detail(session, principal, ticket)
    return out


async def _detail(
    session: AsyncSession, principal: ConsolePrincipal, ticket: SupportTicket
) -> dict[str, Any]:
    messages = (
        await session.scalars(
            sa.select(TicketMessage)
            .where(TicketMessage.ticket_id == ticket.id)
            .order_by(TicketMessage.created_at)
        )
    ).all()
    events = (
        await session.scalars(
            sa.select(SupportTicketEvent)
            .where(
                SupportTicketEvent.ticket_id == ticket.id,
                SupportTicketEvent.kind.in_(PARTNER_EVENT_KINDS),
            )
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
        await session.scalar(
            sa.select(SupportTicket).where(SupportTicket.id == ticket.related_ticket_id)
        )
        if ticket.related_ticket_id
        else None
    )
    related_from = (
        await session.scalars(
            sa.select(SupportTicket).where(SupportTicket.related_ticket_id == ticket.id)
        )
    ).all()
    names = await _client_names(session, principal.partner.id)

    purged = ticket.attachments_purged_at is not None
    by_message: dict[uuid.UUID | None, list[dict[str, Any]]] = {}
    for a in attachments:
        by_message.setdefault(a.message_id, []).append(_attachment(a, purged))
    timeline: list[dict[str, Any]] = [
        {
            "type": "message",
            "id": m.id,
            "author_kind": m.author_kind,
            "author_name": m.author_name,
            "is_me": m.author_actor == principal.actor,
            "body": m.body,
            "created_at": m.created_at,
            "attachments": by_message.get(m.id, []),
        }
        for m in messages
    ]
    for e in events:
        before = partner_status(ticket.kind, e.from_status) if e.from_status else None
        after = partner_status(ticket.kind, e.to_status) if e.to_status else None
        if e.kind == EVENT_STATUS and before == after:
            continue  # in progress ↔ blocked: nothing changed for the partner
        timeline.append(
            {
                "type": "event",
                "kind": e.kind,
                "from_status": before,
                "to_status": after,
                "actor_name": e.actor_name,
                "created_at": e.created_at,
            }
        )
    timeline.sort(key=lambda item: item["created_at"])
    status = partner_status(ticket.kind, ticket.status)
    is_idea = ticket.kind == KIND_IDEA
    return {
        "ticket_ref": ticket.ticket_ref,
        "title": ticket.title,
        "body": ticket.body,
        "kind": ticket.kind,
        "impact": ticket.impact,
        "status": status,
        "client_ref": ticket.client_ref,
        "client_name": names.get(ticket.client_ref) if ticket.client_ref else None,
        "opened_by": _opener(ticket, principal),
        "opened_at": ticket.opened_at,
        "context": dict(ticket.context or {}),
        "related": None
        if related is None
        else {"ticket_ref": related.ticket_ref, "title": related.title},
        "related_from": [{"ticket_ref": r.ticket_ref, "title": r.title} for r in related_from],
        "shipped_url": ticket.shipped_url,
        "auto_close_on": (
            (ticket.status_changed_at + AUTO_CLOSE_AFTER).date()
            if ticket.status == STATUS_RESOLVED and not is_idea
            else None
        ),
        "attachments": by_message.get(None, []),
        "timeline": timeline,
        "can_reply": not is_final(ticket.status),
        "can_resolve": not is_idea and is_open_for_partner(ticket.status),
        "can_close": not is_idea and ticket.status == STATUS_RESOLVED,
        "can_reopen": not is_idea and ticket.status == STATUS_RESOLVED,
    }


def _audit(
    action: str, ticket: SupportTicket, principal: ConsolePrincipal, **after: Any
) -> AuditLog:
    return AuditLog(
        tenant_id=None,
        actor=principal.actor,
        action=action,
        target=f"ticket:{ticket.ticket_ref}",
        after_json={"ticket_ref": ticket.ticket_ref, **after},
    )


def _status_event(
    ticket: SupportTicket, principal: ConsolePrincipal, before: str, after: str
) -> SupportTicketEvent:
    membership = principal.membership
    return SupportTicketEvent(
        ticket_id=ticket.id,
        partner_id=ticket.partner_id,
        kind=EVENT_STATUS,
        from_status=before,
        to_status=after,
        actor=principal.actor,
        actor_name=(membership.display_name or membership.email or None),
    )


async def reply_as_partner(
    session: AsyncSession,
    principal: ConsolePrincipal,
    ref: str,
    *,
    body: str,
    upload_ids: list[uuid.UUID],
) -> dict[str, Any]:
    """Raises :class:`TicketNotFound` or :class:`TicketIsFinal`."""
    now = datetime.now(UTC)
    reader = console_reader(principal.user_id)
    membership = principal.membership
    name = (membership.display_name or membership.email or "").strip() or principal.actor
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        ticket = await _reachable(session, ref, lock=True)
        before = ticket.status
        after = status_after_partner_reply(ticket.kind, before)
        message = TicketMessage(
            id=uuid.uuid4(),
            ticket_id=ticket.id,
            author_kind=AUTHOR_PARTNER,
            author_actor=principal.actor,
            author_name=name,
            body=body,
            created_at=now,
        )
        session.add(message)
        await session.flush()
        attachments = await claim_uploads(
            session,
            upload_ids=upload_ids,
            uploaded_by=reader,
            ticket_id=ticket.id,
            message_id=message.id,
        )
        if after != before:
            ticket.status = after
            ticket.status_changed_at = now
            session.add(_status_event(ticket, principal, before, after))
        if ticket.response_due_at is None and not clears_response_clock(ticket.status):
            ticket.response_due_at = due_for(ticket.kind, ticket.impact, now, legacy_sla=ticket.sla)
        ticket.last_activity_at = now
        await _mark_read(session, ticket.id, reader, now)
        await session.flush()
        await _as_owner(session)
        session.add(_audit("ticket.reply", ticket, principal))
        out = {
            "type": "message",
            "id": message.id,
            "author_kind": AUTHOR_PARTNER,
            "author_name": name,
            "is_me": True,
            "body": body,
            "created_at": now,
            "attachments": [_attachment(a, False) for a in attachments],
        }
    return out


async def transition(
    session: AsyncSession, principal: ConsolePrincipal, ref: str, action: str
) -> dict[str, Any]:
    """Raises :class:`TicketNotFound` or :class:`InvalidTransition`."""
    now = datetime.now(UTC)
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        ticket = await _reachable(session, ref, lock=True)
        before = ticket.status
        after = partner_transition(ticket.kind, before, action)
        ticket.status = after
        ticket.status_changed_at = now
        ticket.last_activity_at = now
        if clears_response_clock(after):
            ticket.response_due_at = None
        if is_final(after):
            ticket.closed_at = now
        session.add(_status_event(ticket, principal, before, after))
        await session.flush()
        await _as_owner(session)
        session.add(_audit("ticket.status", ticket, principal, status=after, from_status=before))
        await session.flush()
        await apply_partner_to_session(session, principal.partner.id)
        out = await _detail(session, principal, ticket)
    return out


async def _mark_read(
    session: AsyncSession, ticket_id: uuid.UUID, reader: str, now: datetime
) -> None:
    from sqlalchemy.dialects.postgresql import insert

    await session.execute(
        insert(TicketRead)
        .values(ticket_id=ticket_id, reader=reader, last_read_at=now)
        .on_conflict_do_update(index_elements=["ticket_id", "reader"], set_={"last_read_at": now})
    )


async def mark_read(session: AsyncSession, principal: ConsolePrincipal, ref: str) -> None:
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        ticket = await _reachable(session, ref)
        await _mark_read(session, ticket.id, console_reader(principal.user_id), datetime.now(UTC))


async def unread_count(session: AsyncSession, principal: ConsolePrincipal) -> int:
    reader = console_reader(principal.user_id)
    async with session.begin():
        await apply_partner_to_session(session, principal.partner.id)
        count = await session.scalar(
            sa.select(sa.func.count()).select_from(SupportTicket).where(_unread_clause(reader))
        )
    return int(count or 0)


__all__ = [
    "InvalidTransition",
    "TicketIsFinal",
    "list_for_partner",
    "mark_read",
    "partner_detail",
    "reply_as_partner",
    "transition",
    "unread_count",
]

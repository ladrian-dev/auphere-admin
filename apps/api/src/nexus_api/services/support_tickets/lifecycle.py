"""The lifecycle of a ticket: reminders, automatic closes and retention (spec 087).

Run by the worker's ``support-ticket-lifecycle`` job every 15 minutes (research
R12). One pass:

1. **Reminder**: a visible bug, question or task waiting on the partner for 3
   days gets one reminder in the bell, once per wait (5.3).
2. **Auto-resolve**: waiting for 7 days → resolved, with its notice (5.4).
3. **Auto-close**: resolved for 7 days → closed, with its notice (5.4).
4. **Retention**: 90 days after a ticket reaches a final state its images are
   deleted from storage and from the database; the text stays (D7, 13.1). A
   failed storage delete keeps its row for the next pass (13.3).
5. Images waiting to be attached for more than 24 h are deleted (R2).

Ideas, hidden and internal tickets never get reminders or automatic closes
(5.5). Every step is an ``UPDATE … WHERE <condition> RETURNING``, so two passes
at once (or twice in a row) change each ticket once (5.7). Nothing here sends
e-mail (D6).

Runs as the owner role under the admin policy, which is what ``audit_log`` and
``console_notifications`` need. Does not import ``images``: the worker has no
need for Pillow.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
import structlog

from nexus_api.core.partner_context import apply_admin_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog
from nexus_api.db.models.support_ticket import (
    EVENT_PURGE,
    EVENT_REMINDER,
    EVENT_STATUS,
    FINAL_STATUSES,
    KIND_IDEA,
    STATUS_CLOSED,
    STATUS_RESOLVED,
    STATUS_WAITING,
    SupportTicket,
    SupportTicketEvent,
    TicketAttachment,
    TicketUpload,
)
from nexus_api.services.media_storage import MediaStorageError, get_media_storage
from nexus_api.services.support_tickets import notify
from nexus_api.services.support_tickets.common import AUPHERE

log = structlog.get_logger(__name__)

REMIND_AFTER = timedelta(days=3)
RESOLVE_AFTER = timedelta(days=7)
CLOSE_AFTER = timedelta(days=7)
PURGE_AFTER = timedelta(days=90)
UPLOAD_TTL = timedelta(hours=24)
SYSTEM_ACTOR = "system"


def _automatic() -> sa.ColumnElement[bool]:
    """What the partner sees and is not an idea: the only tickets that move alone."""
    t = SupportTicket
    return sa.and_(t.partner_visible, t.partner_id.is_not(None), t.kind != KIND_IDEA)


def _audit(action: str, ticket: SupportTicket, **after: Any) -> AuditLog:
    return AuditLog(
        tenant_id=None,
        actor=SYSTEM_ACTOR,
        action=action,
        target=f"ticket:{ticket.ticket_ref}",
        after_json={"ticket_ref": ticket.ticket_ref, **after},
    )


async def _remind(now: datetime) -> int:
    sm = get_sessionmaker()
    async with sm() as session, session.begin():
        await apply_admin_to_session(session)
        tickets = (
            await session.scalars(
                sa.update(SupportTicket)
                .where(
                    _automatic(),
                    SupportTicket.status == STATUS_WAITING,
                    SupportTicket.waiting_reminded_at.is_(None),
                    SupportTicket.status_changed_at <= now - REMIND_AFTER,
                )
                .values(waiting_reminded_at=now)
                .returning(SupportTicket)
            )
        ).all()
        for ticket in tickets:
            session.add(
                SupportTicketEvent(
                    ticket_id=ticket.id,
                    partner_id=ticket.partner_id,
                    kind=EVENT_REMINDER,
                    actor=SYSTEM_ACTOR,
                    actor_name=AUPHERE,
                )
            )
            session.add(_audit("ticket.reminder", ticket))
            await notify.notify_partner(
                session,
                ticket,
                notify.REMINDER,
                dedupe=f"reminder:{ticket.status_changed_at.isoformat()}",
            )
    return len(tickets)


async def _advance(
    now: datetime, *, frm: str, to: str, after: timedelta, action: str, notice: str
) -> int:
    sm = get_sessionmaker()
    values: dict[str, Any] = {
        "status": to,
        "status_changed_at": now,
        "last_activity_at": now,
        "response_due_at": None,
    }
    if to in FINAL_STATUSES:
        values["closed_at"] = now
    async with sm() as session, session.begin():
        await apply_admin_to_session(session)
        tickets = (
            await session.scalars(
                sa.update(SupportTicket)
                .where(
                    _automatic(),
                    SupportTicket.status == frm,
                    SupportTicket.status_changed_at <= now - after,
                )
                .values(**values)
                .returning(SupportTicket)
            )
        ).all()
        for ticket in tickets:
            session.add(
                SupportTicketEvent(
                    ticket_id=ticket.id,
                    partner_id=ticket.partner_id,
                    kind=EVENT_STATUS,
                    from_status=frm,
                    to_status=to,
                    actor=SYSTEM_ACTOR,
                    actor_name=AUPHERE,
                )
            )
            session.add(_audit(action, ticket, status=to, from_status=frm))
            await notify.notify_partner(
                session, ticket, notice, dedupe=f"{action}:{now.isoformat()}"
            )
    return len(tickets)


async def _purge(now: datetime) -> int:
    """Retention (D7). Storage first, then rows: a row is never gone while its
    object is still there."""
    sm = get_sessionmaker()
    storage = get_media_storage()
    async with sm() as session, session.begin():
        await apply_admin_to_session(session)
        due = (
            await session.execute(
                sa.select(SupportTicket.id, SupportTicket.ticket_ref)
                .where(
                    SupportTicket.closed_at.is_not(None),
                    SupportTicket.closed_at <= now - PURGE_AFTER,
                    SupportTicket.status.in_(FINAL_STATUSES),
                    SupportTicket.attachments_purged_at.is_(None),
                )
                .limit(200)
            )
        ).all()
    purged = 0
    for ticket_id, ref in due:
        async with sm() as session, session.begin():
            await apply_admin_to_session(session)
            keys = list(
                (
                    await session.execute(
                        sa.select(TicketAttachment.id, TicketAttachment.storage_key).where(
                            TicketAttachment.ticket_id == ticket_id
                        )
                    )
                ).all()
            )
        gone: list[uuid.UUID] = []
        for attachment_id, key in keys:
            try:
                await storage.delete_object(key)
                gone.append(attachment_id)
            except MediaStorageError as exc:
                log.warning("support.retention.delete_failed", ticket_ref=ref, error=str(exc)[:200])
        async with sm() as session, session.begin():
            await apply_admin_to_session(session)
            if gone:
                await session.execute(
                    sa.delete(TicketAttachment).where(TicketAttachment.id.in_(gone))
                )
            if len(gone) == len(keys):
                ticket = await session.get(SupportTicket, ticket_id, with_for_update=True)
                if ticket is not None and ticket.attachments_purged_at is None:
                    ticket.attachments_purged_at = now
                    if keys:
                        session.add(
                            SupportTicketEvent(
                                ticket_id=ticket.id,
                                partner_id=ticket.partner_id,
                                kind=EVENT_PURGE,
                                actor=SYSTEM_ACTOR,
                                actor_name=AUPHERE,
                                data={"count": len(keys)},
                            )
                        )
                        session.add(_audit("ticket.attachments_purged", ticket, count=len(keys)))
                        purged += 1
    return purged


async def _expire_uploads(now: datetime) -> int:
    sm = get_sessionmaker()
    storage = get_media_storage()
    async with sm() as session, session.begin():
        await apply_admin_to_session(session)
        stale = (
            await session.execute(
                sa.select(TicketUpload.id, TicketUpload.storage_key)
                .where(TicketUpload.created_at <= now - UPLOAD_TTL)
                .limit(500)
            )
        ).all()
    removed: list[uuid.UUID] = []
    for upload_id, key in stale:
        try:
            await storage.delete_object(key)
            removed.append(upload_id)
        except MediaStorageError as exc:
            log.warning("support.uploads.delete_failed", error=str(exc)[:200])
    if removed:
        async with sm() as session, session.begin():
            await apply_admin_to_session(session)
            await session.execute(sa.delete(TicketUpload).where(TicketUpload.id.in_(removed)))
    return len(removed)


async def run_lifecycle_once(*, now: datetime | None = None) -> dict[str, int]:
    """One pass. Idempotent: safe to run twice, or twice at once."""
    now = now or datetime.now(UTC)
    out = {
        "reminded": await _remind(now),
        "resolved": await _advance(
            now,
            frm=STATUS_WAITING,
            to=STATUS_RESOLVED,
            after=RESOLVE_AFTER,
            action="ticket.auto_resolve",
            notice=notify.RESOLVED,
        ),
        "closed": await _advance(
            now,
            frm=STATUS_RESOLVED,
            to=STATUS_CLOSED,
            after=CLOSE_AFTER,
            action="ticket.auto_close",
            notice=notify.CLOSED,
        ),
        "purged": await _purge(now),
        "uploads_expired": await _expire_uploads(now),
    }
    if any(out.values()):
        log.info("support.lifecycle.pass", **out)
    return out


__all__ = [
    "CLOSE_AFTER",
    "PURGE_AFTER",
    "REMIND_AFTER",
    "RESOLVE_AFTER",
    "UPLOAD_TTL",
    "run_lifecycle_once",
]

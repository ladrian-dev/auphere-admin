"""Open a ticket and stage its images (spec 087, historia 1; research R2, R8, R9).

``open_ticket`` is the only function that creates a ticket from the console or
the Companion. It sends **no e-mail** (D6) and no bell notice to whoever opened
it (10.5); it keeps the log line ``console.support.ticket_opened`` (10.4).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_admin_to_session, apply_partner_to_session
from nexus_api.db.models import AuditLog
from nexus_api.db.models.support_ticket import (
    BODY_MAX,
    EVENT_OPEN,
    IMPACT_BLOCKING,
    KIND_BUG,
    KIND_IDEA,
    KIND_QUESTION,
    PRIORITY_HIGH,
    PRIORITY_NORMAL,
    SOURCE_COMPANION,
    SOURCE_CONSOLE,
    STATUS_NEW,
    TITLE_MAX,
    SupportTicket,
    SupportTicketEvent,
    TicketAttachment,
    TicketUpload,
)
from nexus_api.services.media_storage import get_media_storage
from nexus_api.services.support_tickets.common import (
    TicketNotFound,
    UploadNotAvailable,
    console_reader,
    next_ticket_ref,
)
from nexus_api.services.support_tickets.sla import (
    LEGACY_BUSINESS_HOURS,
    due_for,
    legacy_sla_for,
)

if TYPE_CHECKING:
    from nexus_api.api.console.schemas_capabilities import SupportTicketIn
    from nexus_api.api.console.schemas_support import ConsoleTicketIn
    from nexus_api.core.console_auth import ConsolePrincipal

log = structlog.get_logger(__name__)

#: F4 ``category`` → (kind, audit action). The Companion keeps its two actions.
_COMPANION: dict[str, tuple[str, str]] = {
    "help": (KIND_QUESTION, "console.support.ticket_opened"),
    "capability": (KIND_IDEA, "console.support.capability_requested"),
}
_CONSOLE_AUDIT = "console.support.ticket_opened"


class TooManyPending(RuntimeError):
    """Too many images waiting to be attached for one person (24 h each)."""


@dataclass(frozen=True)
class Opened:
    ticket_ref: str
    kind: str
    status: str
    category: str | None
    topic: str
    sla: str
    opened_at: datetime


# ── images waiting to be attached (R2) ──────────────────────────────────────


async def stage_upload(
    session: AsyncSession,
    *,
    partner_id: uuid.UUID | None,
    uploaded_by: str,
    filename: str,
    data: bytes,
) -> TicketUpload:
    """Validate, re-encode and store one image; it waits 24 h to be attached.

    Raises :class:`~nexus_api.services.support_tickets.images.ImageRejected`.
    """
    # Pillow lives only in ``images``; the worker imports this package without it.
    from nexus_api.config import get_settings
    from nexus_api.services.support_tickets.images import process_image

    image = process_image(data, filename)
    async with session.begin():
        if partner_id is None:
            await apply_admin_to_session(session)
        else:
            await apply_partner_to_session(session, partner_id)
        pending = await session.scalar(
            sa.select(sa.func.count())
            .select_from(TicketUpload)
            .where(TicketUpload.uploaded_by == uploaded_by)
        )
    if int(pending or 0) >= get_settings().support_pending_uploads_max:
        raise TooManyPending()
    upload_id = uuid.uuid4()
    extension = image.filename.rsplit(".", 1)[-1]
    key = f"support/{partner_id or 'internal'}/{upload_id}.{extension}"
    storage = get_media_storage()
    await storage.put_object(key=key, content=image.content, content_type=image.content_type)
    row = TicketUpload(
        id=upload_id,
        partner_id=partner_id,
        uploaded_by=uploaded_by,
        storage_key=key,
        content_type=image.content_type,
        size_bytes=len(image.content),
        width=image.width,
        height=image.height,
        filename=image.filename,
    )
    try:
        async with session.begin():
            if partner_id is None:
                await apply_admin_to_session(session)
            else:
                await apply_partner_to_session(session, partner_id)
            session.add(row)
    except Exception:
        await storage.delete_object(key)
        raise
    return row


async def discard_upload(
    session: AsyncSession,
    *,
    partner_id: uuid.UUID | None,
    upload_id: uuid.UUID,
    uploaded_by: str,
) -> bool:
    """Delete one's own waiting image. ``False`` if it is not one's own."""
    async with session.begin():
        if partner_id is None:
            await apply_admin_to_session(session)
        else:
            await apply_partner_to_session(session, partner_id)
        row = await session.scalar(
            sa.select(TicketUpload).where(
                TicketUpload.id == upload_id, TicketUpload.uploaded_by == uploaded_by
            )
        )
        if row is None:
            return False
        key = row.storage_key
        await session.delete(row)
    await get_media_storage().delete_object(key)
    return True


async def claim_uploads(
    session: AsyncSession,
    *,
    upload_ids: list[uuid.UUID],
    uploaded_by: str,
    ticket_id: uuid.UUID,
    message_id: uuid.UUID | None,
) -> list[TicketAttachment]:
    """Turn waiting images into attachments, inside the caller's transaction.

    The caller has already set the GUC: under a partner's, RLS hides the other
    partners' uploads; ``uploaded_by`` hides the colleagues'. Anything missing
    is :class:`UploadNotAvailable`, with no hint of whether it exists.
    """
    if not upload_ids:
        return []
    rows = list(
        (
            await session.scalars(
                sa.select(TicketUpload)
                .where(TicketUpload.id.in_(upload_ids), TicketUpload.uploaded_by == uploaded_by)
                .with_for_update()
            )
        ).all()
    )
    if len(rows) != len(set(upload_ids)):
        raise UploadNotAvailable()
    order = {uid: i for i, uid in enumerate(upload_ids)}
    attachments: list[TicketAttachment] = []
    for row in sorted(rows, key=lambda r: order[r.id]):
        attachment = TicketAttachment(
            ticket_id=ticket_id,
            message_id=message_id,
            storage_key=row.storage_key,
            content_type=row.content_type,
            size_bytes=row.size_bytes,
            width=row.width,
            height=row.height,
            filename=row.filename,
        )
        session.add(attachment)
        attachments.append(attachment)
        await session.delete(row)
    return attachments


# ── opening ──────────────────────────────────────────────────────────────────


def _first_line(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:TITLE_MAX]
    return fallback[:TITLE_MAX]


def _companion_body(body: SupportTicketIn) -> str:
    lines = [body.need.strip()]
    if body.checked:
        lines.append("")
        lines.append("Ya comprobado:")
        lines.extend(f"· {item}" for item in body.checked)
    if body.alternative:
        lines.append("")
        bridge = " (puente)" if body.bridge else ""
        lines.append(f"Alternativa propuesta{bridge}: {body.alternative}")
    return "\n".join(lines)[:BODY_MAX]


async def open_ticket(
    session: AsyncSession,
    *,
    principal: ConsolePrincipal,
    body: ConsoleTicketIn | SupportTicketIn,
) -> Opened:
    """Create a ticket for the principal's partner. One transaction.

    Raises :class:`TicketNotFound` for a ``related_ref`` the partner does not
    reach and :class:`UploadNotAvailable` for an image that is not its own.
    The ``client_ref`` is checked by the route (``resolve_mapping``), as in F4.
    """
    from nexus_api.api.console.schemas_support import ConsoleTicketIn
    from nexus_api.companion.tools.support import normalise_topic, sla_for

    partner = principal.partner
    opened_at = datetime.now(UTC)
    opened_by = principal.actor
    membership = principal.membership
    opened_by_name = (membership.display_name or membership.email or "").strip() or None

    upload_ids: list[uuid.UUID] = []
    related_ref: str | None = None
    kind: str
    impact: str | None
    if isinstance(body, ConsoleTicketIn):
        kind, impact = body.kind, body.impact
        title, text = body.title, body.body
        topic = normalise_topic(f"console_{kind}")
        sla = legacy_sla_for(kind, impact)
        due = due_for(kind, impact, opened_at)
        priority = (
            PRIORITY_HIGH if kind == KIND_BUG and impact == IMPACT_BLOCKING else (PRIORITY_NORMAL)
        )
        source, category, audit_action = SOURCE_CONSOLE, None, _CONSOLE_AUDIT
        context = {**body.context.model_dump(exclude_none=True), "role": principal.role}
        upload_ids, related_ref = list(body.upload_ids), body.related_ref
        need, checked, alternative, bridge = None, [], None, False
    else:
        kind, audit_action = _COMPANION[body.category]
        impact = None
        topic = normalise_topic(body.topic)
        sla = sla_for(body.category, topic)
        due = due_for(kind, None, opened_at, legacy_sla=sla)
        priority = PRIORITY_HIGH if sla == LEGACY_BUSINESS_HOURS else PRIORITY_NORMAL
        title = _first_line(body.need, f"Consulta del Companion ({topic})")
        text = _companion_body(body)
        source, category = SOURCE_COMPANION, body.category
        context = {"role": principal.role}
        need, checked, alternative, bridge = (
            body.need,
            list(body.checked),
            body.alternative,
            body.bridge,
        )
    client_ref = body.client_ref

    async with session.begin():
        ticket_ref = await next_ticket_ref(session)
        audit_after = {
            "ticket_ref": ticket_ref,
            "kind": kind,
            "topic": topic,
            "category": category,
            "sla": sla,
            "client_ref": client_ref,
            "source": source,
        }
        # Platform rows first, as the owner role: ``audit_log`` is FORCE RLS by
        # tenant and these rows carry none. Then down to ``nexus_app``.
        session.add(
            AuditLog(
                tenant_id=None,
                actor=opened_by,
                action=audit_action,
                target=f"partner:{partner.id}",
                after_json={**audit_after, "checked_items": len(checked), "bridge": bridge},
            )
        )
        # Research R14: every other ticket audit row targets the ticket, never
        # ``partner:…``, so it can never surface in the partner's Auditoría.
        session.add(
            AuditLog(
                tenant_id=None,
                actor=opened_by,
                action="ticket.open",
                target=f"ticket:{ticket_ref}",
                after_json=audit_after,
            )
        )
        await session.flush()
        await apply_partner_to_session(session, partner.id)

        related_id: uuid.UUID | None = None
        if related_ref is not None:
            related_id = await session.scalar(
                sa.select(SupportTicket.id).where(SupportTicket.ticket_ref == related_ref)
            )
            if related_id is None:
                raise TicketNotFound(related_ref)

        ticket_id = uuid.uuid4()
        session.add(
            SupportTicket(
                id=ticket_id,
                partner_id=partner.id,
                ticket_ref=ticket_ref,
                kind=kind,
                title=title,
                body=text,
                source=source,
                impact=impact,
                priority=priority,
                status=STATUS_NEW,
                context=context,
                partner_visible=True,
                related_ticket_id=related_id,
                opened_by_name=opened_by_name,
                response_due_at=due,
                status_changed_at=opened_at,
                last_activity_at=opened_at,
                category=category,
                topic=topic,
                client_ref=client_ref,
                need=need,
                checked=checked,
                alternative=alternative,
                bridge=bridge,
                sla=sla,
                opened_by=opened_by,
                opened_at=opened_at,
            )
        )
        await session.flush()
        session.add(
            SupportTicketEvent(
                ticket_id=ticket_id,
                partner_id=partner.id,
                kind=EVENT_OPEN,
                from_status=None,
                to_status=STATUS_NEW,
                actor=opened_by,
                actor_name=opened_by_name,
                data={"related_ref": related_ref} if related_ref else {},
            )
        )
        await claim_uploads(
            session,
            upload_ids=upload_ids,
            uploaded_by=console_reader(principal.user_id),
            ticket_id=ticket_id,
            message_id=None,
        )

    # 10.4 + guarantee 6: the line that counts requests by topic, with its partner.
    log.info(
        "console.support.ticket_opened",
        ticket_ref=ticket_ref,
        kind=kind,
        category=category,
        topic=topic,
        sla=sla,
        source=source,
        partner=partner.slug,
        partner_id=str(partner.id),
        client_ref=client_ref,
        opened_by=opened_by,
    )
    return Opened(
        ticket_ref=ticket_ref,
        kind=kind,
        status=STATUS_NEW,
        category=category,
        topic=topic,
        sla=sla,
        opened_at=opened_at,
    )


__all__ = [
    "Opened",
    "TooManyPending",
    "claim_uploads",
    "discard_upload",
    "open_ticket",
    "stage_upload",
]

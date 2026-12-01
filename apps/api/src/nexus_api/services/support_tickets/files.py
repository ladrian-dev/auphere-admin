"""Serve a ticket's image (spec 087, 2.4).

Only to whoever reaches its ticket: under a partner's GUC the RLS of
``ticket_attachments`` (through its ticket) decides, so a foreign, internal or
hidden ticket's image is simply not found. The bytes go through the API: no
storage URL ever reaches the partner's browser.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_admin_to_session, apply_partner_to_session
from nexus_api.db.models.support_ticket import SupportTicket, TicketAttachment
from nexus_api.services.media_storage import MediaStorageError, get_media_storage


@dataclass(frozen=True)
class AttachmentBytes:
    content: bytes
    content_type: str
    filename: str


async def read_attachment(
    session: AsyncSession, attachment_id: uuid.UUID, *, partner_id: uuid.UUID | None
) -> AttachmentBytes | None:
    """The image, or ``None`` if not reachable, purged or gone from storage.

    ``partner_id`` is the session's partner; ``None`` means the panel.
    """
    async with session.begin():
        if partner_id is None:
            await apply_admin_to_session(session)
        else:
            await apply_partner_to_session(session, partner_id)
        attachment = await session.get(TicketAttachment, attachment_id)
        if attachment is None:
            return None
        ticket = await session.get(SupportTicket, attachment.ticket_id)
        if ticket is None or ticket.attachments_purged_at is not None:
            return None
        key, content_type, filename = (
            attachment.storage_key,
            attachment.content_type,
            attachment.filename,
        )
    try:
        content, _stored_type = await get_media_storage().get_object(key)
    except MediaStorageError:
        return None
    return AttachmentBytes(content=content, content_type=content_type, filename=filename)


__all__ = ["AttachmentBytes", "read_attachment"]

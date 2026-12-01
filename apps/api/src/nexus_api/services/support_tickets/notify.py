"""The bell notices of a ticket (spec 087, requisito 10; research R7).

Only the bell: **never e-mail** (D6), so every ``emit`` here passes
``email=False`` explicitly. Each notice carries ``ticket_ref`` and links to
``/soporte/{ticket}`` (``LINKS`` in ``api/console/notifications.py``).

What the partner did itself (open, reply, close) never notifies them (10.5);
a hidden or internal ticket never notifies anybody.
"""

from __future__ import annotations

from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models.console_notification import NotificationSeverity
from nexus_api.db.models.support_ticket import SupportTicket
from nexus_api.services import console_notifications

REPLY: Final = "support.reply"
WAITING: Final = "support.waiting"
RESOLVED: Final = "support.resolved"
CLOSED: Final = "support.closed"
IDEA_STATUS: Final = "support.idea_status"
REMINDER: Final = "support.reminder"
OPENED_BY_AUPHERE: Final = "support.opened_by_auphere"

#: F4's kinds: their rows are still in today's bells and need their words.
F4_OPENED: Final = "support.ticket_opened"
F4_CAPABILITY: Final = "support.capability_requested"

SUPPORT_NOTIFICATION_KINDS: Final = frozenset(
    {
        REPLY,
        WAITING,
        RESOLVED,
        CLOSED,
        IDEA_STATUS,
        REMINDER,
        OPENED_BY_AUPHERE,
        F4_OPENED,
        F4_CAPABILITY,
    }
)

#: Team status changes the partner hears about (the rest stay quiet).
STATUS_NOTICES: Final[dict[str, str]] = {
    "waiting_on_partner": WAITING,
    "resolved": RESOLVED,
    "closed": CLOSED,
}


async def notify_partner(
    session: AsyncSession,
    ticket: SupportTicket,
    kind: str,
    *,
    dedupe: str,
    data: dict[str, Any] | None = None,
) -> None:
    """One bell notice for the ticket's partner, if the partner sees the ticket.

    Must run as the owner role (``console_notifications.emit`` writes a
    platform table): call it before ``apply_partner_to_session`` or under the
    admin session.
    """
    if ticket.partner_id is None or not ticket.partner_visible:
        return
    await console_notifications.emit(
        session,
        partner_id=ticket.partner_id,
        kind=kind,
        severity=NotificationSeverity.INFO,
        data={"ticket_ref": ticket.ticket_ref, "title": ticket.title, **(data or {})},
        external_client_ref=ticket.client_ref,
        dedupe_key=f"ticket:{ticket.ticket_ref}:{dedupe}",
        email=False,
    )


__all__ = [
    "CLOSED",
    "F4_CAPABILITY",
    "F4_OPENED",
    "IDEA_STATUS",
    "OPENED_BY_AUPHERE",
    "REMINDER",
    "REPLY",
    "RESOLVED",
    "STATUS_NOTICES",
    "SUPPORT_NOTIFICATION_KINDS",
    "WAITING",
    "notify_partner",
]

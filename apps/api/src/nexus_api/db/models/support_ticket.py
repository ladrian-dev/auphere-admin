"""Partner support tickets (F4, grown by spec 087).

A ticket belongs to a partner or to nobody (an internal one). The partner
policy is ``partner_id = GUC AND partner_visible`` on ``tickets``; messages,
attachments, events and reads reach the partner only through their ticket
(``EXISTS`` over ``tickets``); internal notes only have the admin policy; and
uploads waiting to be attached are scoped by ``partner_id`` (migration 0246).

Only ``services/support_tickets`` writes these tables.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexus_api.db.base import Base
from nexus_api.db.models._mixins import UUIDPrimaryKey

# ── vocabularies (spec 087, research R5) ───────────────────────────────────

KIND_BUG = "bug"
KIND_IDEA = "idea"
KIND_QUESTION = "question"
KIND_TASK = "task"
TICKET_KINDS: tuple[str, ...] = (KIND_BUG, KIND_IDEA, KIND_QUESTION, KIND_TASK)

STATUS_NEW = "new"
STATUS_IN_PROGRESS = "in_progress"
STATUS_BLOCKED = "blocked"
STATUS_WAITING = "waiting_on_partner"
STATUS_RESOLVED = "resolved"
STATUS_CLOSED = "closed"
STATUS_UNDER_REVIEW = "under_review"
STATUS_PLANNED = "planned"
STATUS_SHIPPED = "shipped"
STATUS_DECLINED = "declined"

#: Bugs, questions and tasks.
TICKET_STATUSES: tuple[str, ...] = (
    STATUS_NEW,
    STATUS_IN_PROGRESS,
    STATUS_BLOCKED,
    STATUS_WAITING,
    STATUS_RESOLVED,
    STATUS_CLOSED,
)
#: Ideas. ``closed`` is only for ideas F4 closed without a verdict.
IDEA_STATUSES: tuple[str, ...] = (
    STATUS_NEW,
    STATUS_UNDER_REVIEW,
    STATUS_PLANNED,
    STATUS_SHIPPED,
    STATUS_DECLINED,
    STATUS_CLOSED,
)
ALL_STATUSES: tuple[str, ...] = tuple(dict.fromkeys(TICKET_STATUSES + IDEA_STATUSES))
FINAL_STATUSES: frozenset[str] = frozenset({STATUS_CLOSED, STATUS_SHIPPED, STATUS_DECLINED})

SOURCE_CONSOLE = "console"
SOURCE_COMPANION = "companion"
SOURCE_PANEL = "panel"
TICKET_SOURCES: tuple[str, ...] = (SOURCE_CONSOLE, SOURCE_COMPANION, SOURCE_PANEL)

IMPACT_BLOCKING = "blocking"
IMPACT_NOT_BLOCKING = "not_blocking"
TICKET_IMPACTS: tuple[str, ...] = (IMPACT_BLOCKING, IMPACT_NOT_BLOCKING)

PRIORITY_LOW = "low"
PRIORITY_NORMAL = "normal"
PRIORITY_HIGH = "high"
PRIORITY_URGENT = "urgent"
TICKET_PRIORITIES: tuple[str, ...] = (PRIORITY_LOW, PRIORITY_NORMAL, PRIORITY_HIGH, PRIORITY_URGENT)

AUTHOR_PARTNER = "partner"
AUTHOR_OPERATOR = "operator"
AUTHOR_SYSTEM = "system"
AUTHOR_KINDS: tuple[str, ...] = (AUTHOR_PARTNER, AUTHOR_OPERATOR, AUTHOR_SYSTEM)

EVENT_OPEN = "open"
EVENT_STATUS = "status"
EVENT_PRIORITY = "priority"
EVENT_ASSIGN = "assign"
EVENT_LABELS = "labels"
EVENT_DUE = "due"
EVENT_VISIBILITY = "visibility"
EVENT_REMINDER = "reminder"
EVENT_LINK = "link"
EVENT_PURGE = "purge"
EVENT_KINDS: tuple[str, ...] = (
    EVENT_OPEN,
    EVENT_STATUS,
    EVENT_PRIORITY,
    EVENT_ASSIGN,
    EVENT_LABELS,
    EVENT_DUE,
    EVENT_VISIBILITY,
    EVENT_REMINDER,
    EVENT_LINK,
    EVENT_PURGE,
)
#: The events a partner sees in its timeline (spec 087, 4.4).
PARTNER_EVENT_KINDS: frozenset[str] = frozenset(
    {EVENT_OPEN, EVENT_STATUS, EVENT_REMINDER, EVENT_LINK}
)

IMAGE_TYPES: tuple[str, ...] = ("image/png", "image/jpeg", "image/webp")
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES_PER_MESSAGE = 5
TITLE_MAX = 120
BODY_MAX = 5000
LABEL_MAX = 32
LABELS_MAX = 10
FILENAME_MAX = 120


class SupportTicket(UUIDPrimaryKey, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint("kind IN ('bug','idea','question','task')", name="ck_tickets_kind"),
        CheckConstraint("source IN ('console','companion','panel')", name="ck_tickets_source"),
        CheckConstraint("priority IN ('low','normal','high','urgent')", name="ck_tickets_priority"),
        CheckConstraint(
            "partner_id IS NOT NULL OR NOT partner_visible",
            name="ck_tickets_visible_needs_partner",
        ),
    )

    partner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="CASCADE", name="fk_tickets_partner"),
        nullable=True,
        index=True,
    )
    ticket_ref: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(TITLE_MAX), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    impact: Mapped[str | None] = mapped_column(String(16), nullable=True)
    priority: Mapped[str] = mapped_column(
        String(16), nullable=False, default=PRIORITY_NORMAL, server_default="normal"
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=STATUS_NEW, server_default="new"
    )
    assignee_operator_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("operator_auth.principals.id", ondelete="SET NULL"),
        nullable=True,
    )
    labels: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'")
    )
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    partner_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    related_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    shipped_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_by_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_response_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    waiting_reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attachments_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # F4 columns, kept for the Companion's dossier and for aggregation by topic.
    category: Mapped[str | None] = mapped_column(String(16), nullable=True)
    topic: Mapped[str] = mapped_column(String(60), nullable=False)
    client_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    need: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    alternative: Mapped[str | None] = mapped_column(Text, nullable=True)
    bridge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sla: Mapped[str] = mapped_column(String(32), nullable=False)
    opened_by: Mapped[str] = mapped_column(String(255), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )


class SupportTicketEvent(UUIDPrimaryKey, Base):
    __tablename__ = "ticket_events"

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tickets.id", ondelete="CASCADE", name="fk_ticket_events_ticket"),
        nullable=False,
        index=True,
    )
    partner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="CASCADE", name="fk_ticket_events_partner"),
        nullable=True,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class TicketMessage(UUIDPrimaryKey, Base):
    """What the partner sees: a reply from the partner, an operator or the system."""

    __tablename__ = "ticket_messages"
    __table_args__ = (UniqueConstraint("id", "ticket_id", name="uq_ticket_messages_id_ticket"),)

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    author_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    author_actor: Mapped[str] = mapped_column(Text, nullable=False)
    author_name: Mapped[str] = mapped_column(Text, nullable=False)
    operator_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class TicketInternalNote(UUIDPrimaryKey, Base):
    """Only the team. Admin policy only: no partner GUC ever reaches a row."""

    __tablename__ = "ticket_internal_notes"

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    operator_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    author_actor: Mapped[str] = mapped_column(Text, nullable=False)
    author_name: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class TicketAttachment(UUIDPrimaryKey, Base):
    """An image of the description (``message_id`` NULL) or of a reply."""

    __tablename__ = "ticket_attachments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["message_id", "ticket_id"],
            ["ticket_messages.id", "ticket_messages.ticket_id"],
            ondelete="CASCADE",
            name="fk_ticket_attachments_message",
        ),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(FILENAME_MAX), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class TicketUpload(UUIDPrimaryKey, Base):
    """An image waiting to be attached; expires after 24 h (research R2)."""

    __tablename__ = "ticket_uploads"

    partner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("partners.id", ondelete="CASCADE"), nullable=True
    )
    uploaded_by: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(FILENAME_MAX), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class TicketRead(Base):
    """How far each console person has read each ticket."""

    __tablename__ = "ticket_reads"

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )
    reader: Mapped[str] = mapped_column(Text, primary_key=True)
    last_read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


__all__ = [
    "ALL_STATUSES",
    "AUTHOR_KINDS",
    "AUTHOR_OPERATOR",
    "AUTHOR_PARTNER",
    "AUTHOR_SYSTEM",
    "BODY_MAX",
    "EVENT_ASSIGN",
    "EVENT_DUE",
    "EVENT_KINDS",
    "EVENT_LABELS",
    "EVENT_LINK",
    "EVENT_OPEN",
    "EVENT_PRIORITY",
    "EVENT_PURGE",
    "EVENT_REMINDER",
    "EVENT_STATUS",
    "EVENT_VISIBILITY",
    "FILENAME_MAX",
    "FINAL_STATUSES",
    "IDEA_STATUSES",
    "IMAGE_TYPES",
    "IMPACT_BLOCKING",
    "IMPACT_NOT_BLOCKING",
    "KIND_BUG",
    "KIND_IDEA",
    "KIND_QUESTION",
    "KIND_TASK",
    "LABELS_MAX",
    "LABEL_MAX",
    "MAX_IMAGES_PER_MESSAGE",
    "MAX_IMAGE_BYTES",
    "PARTNER_EVENT_KINDS",
    "PRIORITY_HIGH",
    "PRIORITY_LOW",
    "PRIORITY_NORMAL",
    "PRIORITY_URGENT",
    "SOURCE_COMPANION",
    "SOURCE_CONSOLE",
    "SOURCE_PANEL",
    "STATUS_BLOCKED",
    "STATUS_CLOSED",
    "STATUS_DECLINED",
    "STATUS_IN_PROGRESS",
    "STATUS_NEW",
    "STATUS_PLANNED",
    "STATUS_RESOLVED",
    "STATUS_SHIPPED",
    "STATUS_UNDER_REVIEW",
    "STATUS_WAITING",
    "TICKET_IMPACTS",
    "TICKET_KINDS",
    "TICKET_PRIORITIES",
    "TICKET_SOURCES",
    "TICKET_STATUSES",
    "TITLE_MAX",
    "SupportTicket",
    "SupportTicketEvent",
    "TicketAttachment",
    "TicketInternalNote",
    "TicketMessage",
    "TicketRead",
    "TicketUpload",
]

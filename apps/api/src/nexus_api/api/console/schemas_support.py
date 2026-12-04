"""Schemas of ``/console/support/*`` (spec 087, contracts/support-api.md).

Every body forbids extra fields: what a partner could otherwise slip in
(priority, assignee, visibility, labels, due date, its own role) is a 422, not
something a filter forgets (12.6). The context the browser sends has closed
keys; the role, the person and the partner come from the session.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from nexus_api.db.models.support_ticket import BODY_MAX, MAX_IMAGES_PER_MESSAGE, TITLE_MAX

RequestId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class TicketContextIn(BaseModel):
    """What the console attaches about where the partner was (1.8, research R10)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str | None = Field(default=None, max_length=300)
    shell: Literal["v1", "v2"] | None = None
    build: str | None = Field(default=None, max_length=40)
    browser: str | None = Field(default=None, max_length=120)
    viewport: str | None = Field(default=None, max_length=20)
    language: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)
    client_ref: str | None = Field(default=None, max_length=255)
    failed_request_ids: list[RequestId] = Field(default_factory=list, max_length=5)


class ConsoleTicketIn(BaseModel):
    """A ticket opened from the console's «Nuevo ticket» dialog."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["bug", "idea", "question"]
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    body: str = Field(min_length=1, max_length=BODY_MAX)
    impact: Literal["blocking", "not_blocking"] | None = None
    client_ref: str | None = Field(default=None, max_length=255)
    upload_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_IMAGES_PER_MESSAGE)
    related_ref: str | None = Field(default=None, max_length=32)
    context: TicketContextIn = Field(default_factory=TicketContextIn)

    @model_validator(mode="after")
    def _impact_only_for_bugs(self) -> ConsoleTicketIn:
        if self.impact is not None and self.kind != "bug":
            raise ValueError("impact is only for bugs")
        return self


class SupportUploadOut(BaseModel):
    """An image waiting to be attached (research R2)."""

    id: uuid.UUID
    content_type: str
    size_bytes: int
    width: int
    height: int
    filename: str


class SupportOpenedOut(BaseModel):
    """What opening a ticket returns, for both the console and the Companion.

    Keeps F4's ``ticket_ref``, ``category``, ``topic``, ``sla`` and
    ``opened_at`` (the Companion's ``support.ticket`` event reads them) and adds
    ``kind`` and ``status``. ``category`` is ``null`` for a console ticket.
    """

    ticket_ref: str
    kind: str
    status: str
    category: str | None
    topic: str
    sla: str
    opened_at: datetime


# ── Soporte: what the partner reads (contracts/support-api.md) ─────────────


class TicketOpenerOut(BaseModel):
    kind: Literal["person", "companion", "auphere"]
    name: str | None
    is_me: bool


class TicketActivityOut(BaseModel):
    kind: Literal["reply", "status", "open"]
    by_name: str | None
    #: The last reply is the caller's own: the list says «Tú respondiste».
    is_me: bool = False


class TicketListItemOut(BaseModel):
    ticket_ref: str
    title: str
    kind: str
    status: str
    client_ref: str | None
    client_name: str | None
    opened_by: TicketOpenerOut
    last_activity_at: datetime
    last_activity: TicketActivityOut
    unread: bool


class TicketCountsOut(BaseModel):
    open: int
    resolved: int


class TicketListOut(BaseModel):
    items: list[TicketListItemOut]
    counts: TicketCountsOut


class TicketAttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    width: int
    height: int
    #: ``false`` once deleted by retention (D7): the ticket says so (4.8).
    available: bool


class TicketTimelineItemOut(BaseModel):
    """A message (Auphere's or the partner's) or an event the partner may see.

    No internal notes, no priority, assignee or label events: those never reach
    this schema (4.4). ``body`` is what the partner or Auphere wrote *for the
    partner*, never an end customer's words.
    """

    type: Literal["message", "event"]
    created_at: datetime
    id: uuid.UUID | None = None
    author_kind: Literal["partner", "operator", "system"] | None = None
    author_name: str | None = None
    is_me: bool = False
    body: str | None = None
    attachments: list[TicketAttachmentOut] = Field(default_factory=list)
    kind: Literal["open", "status", "reminder", "link"] | None = None
    from_status: str | None = None
    to_status: str | None = None
    actor_name: str | None = None


class TicketRelatedOut(BaseModel):
    ticket_ref: str
    title: str


class TicketDetailOut(BaseModel):
    ticket_ref: str
    title: str
    body: str
    kind: str
    impact: str | None
    status: str
    client_ref: str | None
    client_name: str | None
    opened_by: TicketOpenerOut
    opened_at: datetime
    #: What the console attached when opening, shown back to the partner.
    context: dict[str, Any]
    related: TicketRelatedOut | None
    related_from: list[TicketRelatedOut]
    shipped_url: str | None
    auto_close_on: date | None
    attachments: list[TicketAttachmentOut]
    timeline: list[TicketTimelineItemOut]
    can_reply: bool
    can_resolve: bool
    can_close: bool
    can_reopen: bool


class PartnerReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    body: str = Field(min_length=1, max_length=BODY_MAX)
    upload_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_IMAGES_PER_MESSAGE)


class TicketTransitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["resolve", "close", "reopen"]


class SupportUnreadOut(BaseModel):
    tickets: int


__all__ = [
    "ConsoleTicketIn",
    "PartnerReplyIn",
    "SupportOpenedOut",
    "SupportUnreadOut",
    "SupportUploadOut",
    "TicketContextIn",
    "TicketDetailOut",
    "TicketListOut",
    "TicketTimelineItemOut",
    "TicketTransitionIn",
]

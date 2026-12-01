"""Schemas of ``/admin/tickets/*`` (spec 087, contracts/support-api.md § Panel).

Bodies forbid extra fields. ``partner_id`` is a filter or the partner a new
ticket is about, never a GUC: the admin policy decides what the panel sees.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator

from nexus_api.db.models.support_ticket import BODY_MAX, MAX_IMAGES_PER_MESSAGE, TITLE_MAX

Kind = Literal["bug", "idea", "question", "task"]
Priority = Literal["low", "normal", "high", "urgent"]
Status = Literal[
    "new",
    "in_progress",
    "blocked",
    "waiting_on_partner",
    "resolved",
    "closed",
    "under_review",
    "planned",
    "shipped",
    "declined",
]


class AdminTicketPartnerOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class AdminTicketAssigneeOut(BaseModel):
    id: uuid.UUID
    name: str


class AdminTicketSlaOut(BaseModel):
    state: Literal["running", "overdue", "paused", "none"]
    due_at: datetime | None


class AdminTicketRowOut(BaseModel):
    ticket_ref: str
    title: str
    kind: str
    source: str
    partner: AdminTicketPartnerOut | None
    partner_visible: bool
    priority: str
    status: str
    assignee: AdminTicketAssigneeOut | None
    labels: list[str]
    sla: AdminTicketSlaOut
    due_on: date | None
    last_activity_at: datetime
    opened_at: datetime


class AdminTicketListOut(BaseModel):
    items: list[AdminTicketRowOut]


class AdminTicketCountsOut(BaseModel):
    views: dict[str, int]
    kinds: dict[str, int]
    #: New and unassigned: the panel's sidebar counter (6.5). With no internal
    #: e-mail (D6), it is how the team hears about a ticket.
    nav: int


class AdminAttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    width: int
    height: int
    available: bool


class AdminTimelineItemOut(BaseModel):
    """A message the partner sees, an internal note, or an event."""

    type: Literal["message", "note", "event"]
    id: uuid.UUID
    created_at: datetime
    author_kind: str | None = None
    author_name: str | None = None
    body: str | None = None
    attachments: list[AdminAttachmentOut] = Field(default_factory=list)
    kind: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    actor_name: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class AdminRelatedOut(BaseModel):
    ticket_ref: str
    title: str


class AdminOtherTicketOut(BaseModel):
    ticket_ref: str
    title: str
    status: str


class AdminPartnerCardOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    balance_cents: int | None
    clients: int
    open_tickets: int
    created_at: datetime
    links: dict[str, str]
    other_tickets: list[AdminOtherTicketOut]


class AdminTicketDetailOut(AdminTicketRowOut):
    body: str
    impact: str | None
    client_ref: str | None
    opened_by: str
    opened_by_name: str | None
    #: Written by the partner's browser: the panel paints it as text (8.9).
    context: dict[str, Any]
    first_response_at: datetime | None
    shipped_url: str | None
    topic: str
    related: AdminRelatedOut | None
    related_from: list[AdminRelatedOut]
    attachments: list[AdminAttachmentOut]
    timeline: list[AdminTimelineItemOut]
    #: The statuses the team may pick for this kind.
    statuses: list[str]
    partner_card: AdminPartnerCardOut | None


class AdminTicketPatchIn(BaseModel):
    """Only the fields sent change (``model_fields_set``)."""

    model_config = ConfigDict(extra="forbid")

    status: Status | None = None
    priority: Priority | None = None
    assignee_operator_id: uuid.UUID | None = None
    labels: list[str] | None = Field(default=None, max_length=10)
    due_on: date | None = None
    shipped_url: AnyHttpUrl | None = None
    partner_visible: bool | None = None

    @field_validator("shipped_url")
    @classmethod
    def _https(cls, value: AnyHttpUrl | None) -> AnyHttpUrl | None:
        if value is not None and value.scheme != "https":
            raise ValueError("https only")
        return value


class AdminReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    body: str = Field(min_length=1, max_length=BODY_MAX)
    upload_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_IMAGES_PER_MESSAGE)


class AdminNoteIn(BaseModel):
    """Text only: no image can be internal and reachable at once (spec 087)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    body: str = Field(min_length=1, max_length=BODY_MAX)


class AdminTicketCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Kind
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    body: str = Field(min_length=1, max_length=BODY_MAX)
    partner_id: uuid.UUID | None = None
    assignee_operator_id: uuid.UUID | None = None
    due_on: date | None = None
    partner_visible: bool = False
    upload_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_IMAGES_PER_MESSAGE)


class AdminTicketCreatedOut(BaseModel):
    ticket_ref: str


class AdminOperatorOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str


class AdminUploadOut(BaseModel):
    id: uuid.UUID
    content_type: str
    size_bytes: int
    width: int
    height: int
    filename: str

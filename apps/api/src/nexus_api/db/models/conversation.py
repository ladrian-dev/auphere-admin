from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexus_api.db.base import Base
from nexus_api.db.models._enum import pg_enum
from nexus_api.db.models._mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKey


class ConversationStatus(str, enum.Enum):
    OPEN = "open"
    CLOSED = "closed"
    ESCALATED = "escalated"


class MessageDirection(str, enum.Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageStatus(str, enum.Enum):
    PENDING = "pending"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class MediaKind(str, enum.Enum):
    """WhatsApp native message media types. Mirrors Meta Cloud API ``type``
    field on inbound messages (``audio``, ``image``, ``document``, ``video``,
    ``sticker``) plus the structured non-media types we now persist
    (``location``, ``contacts``). Stored as a plain ``String(20)`` with a
    CHECK constraint rather than a PG enum so adding values in the future
    doesn't need an ALTER TYPE dance."""

    AUDIO = "audio"
    IMAGE = "image"
    DOCUMENT = "document"
    VIDEO = "video"
    STICKER = "sticker"
    LOCATION = "location"
    CONTACTS = "contacts"


#: Spec 047 (migración 0176, ``contracts/events.md`` §2): por qué una
#: conversación espera a una persona. Lista cerrada; salvo ``out_of_audience``,
#: la conversación va a la Bandeja «Espera a una persona».
#: Spec 056 (0223): ``booking_unbacked``, el freno de citas la pasó a una persona.
#: No es de puerta (``inbox_lifecycle.GATE_REASONS``): no lo libera la siguiente
#: respuesta del agente.
WAITING_REASONS: tuple[str, ...] = (
    "no_balance",
    "agent_cap",
    "paused_agent",
    "paused_channel",
    "paused_client",
    "archived_client",
    "channel_problem",
    "agent_unpublished",
    "out_of_audience",
    "no_model",
    "provider_failure",
    "turn_limit",
    "escalated",
    "human_takeover",
    "reception_loop",
    "booking_unbacked",
    # Spec 057 (0229, requisito 4.2): la agenda sin terminar y un agente sin
    # herramienta de derivar: el runtime pasó la cita a una persona.
    "agenda_not_ready",
)
#: Spec 047 (0176): quién escribió un mensaje.
MESSAGE_ORIGINS: tuple[str, ...] = (
    "customer",
    "agent",
    "business_person",
    "business_app_echo",
    "history_import",
    "system",
)
#: Spec 102 (0254, ``ck_messages_kind``): el tipo de un entrante. Es la lista
#: de ``nexus_channels.message_kinds.STORED_KINDS``; una prueba compara las dos
#: con la restricción.
MESSAGE_KINDS: tuple[str, ...] = (
    "text",
    "image",
    "sticker",
    "audio",
    "video",
    "document",
    "location",
    "contacts",
    "reaction",
    "interactive_reply",
    "edit",
    "delete",
    "order",
    "shared",
    "story",
    "unsupported",
)
#: Spec 102 (0254, ``ck_messages_no_reply_reason``, requisito 9.1): por qué un
#: entrante no tuvo respuesta del agente. ``skipped_reason`` no cambia.
NO_REPLY_REASONS: tuple[str, ...] = (
    "reaction",
    "edit",
    "delete",
    "closing",
    "unreadable_repeat",
    "human_takeover",
    "paused",
)


class Customer(UUIDPrimaryKey, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "identifier", name="uq_customers_tenant_identifier"),
    )

    # The phone (digits) when the person had one at creation, the BSUID
    # otherwise. Never rewritten: it keys the agent's thread and everything
    # that already points at the person (spec 050, D2).
    identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Migration 0206 — spec 050: Meta's business-scoped user id (``CC.…``),
    # the phone when known and the WhatsApp username. Meta assigns them; the
    # model never passes them.
    bsuid: Mapped[str | None] = mapped_column(String(160), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Migration 0212 — Instagram / Messenger: where the worker stored the
    # person's profile picture (Meta's CDN link expires). None on WhatsApp.
    avatar_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    kg_node_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("kg_nodes.id", ondelete="SET NULL"),
        nullable=True,
    )


class Conversation(UUIDPrimaryKey, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "conversations"

    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[ConversationStatus] = mapped_column(
        pg_enum(ConversationStatus, name="conversation_status"),
        nullable=False,
        default=ConversationStatus.OPEN,
        index=True,
    )
    # Block M.3 — per-thread human takeover. When false, the dispatcher
    # persists the inbound message but does NOT invoke the pipeline; the
    # operator answers manually until they reactivate the agent. Defaults
    # to true so existing flows are unchanged.
    agent_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )
    # Migration 0018 — owner backchannel. ``awaiting_owner_response`` is a
    # persistent flag so that the pipeline knows a customer turn is paused
    # on an owner reply even after a worker restart between the
    # ``operator.consult_owner`` call and the owner's WhatsApp response.
    awaiting_owner_response: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    awaiting_owner_correlation_id: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )
    # Migration 0019 — last inbound timestamp so notification.send_text can
    # enforce the 24h customer-service window server-side. Backfilled from
    # MAX(messages.created_at WHERE direction='inbound') by 0019.
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Migration 0041 (Bloque C) — operator-takeover context. Populated by
    # PATCH .../agent when an operator pauses the agent (reason, notes,
    # started_at, operator_id). The dispatcher consumes it on the first
    # turn after reactivation to brief the LLM about the human
    # intervention, then sets it back to NULL.
    takeover_context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # Migration 0041 (Bloque C) — optimistic-locking counter for the
    # ``agent_active`` toggle. Every PATCH .../agent that actually flips
    # the bit increments this; clients send the previous value via
    # ``If-Match`` so two operators racing on the same conversation
    # don't silently clobber each other's intent.
    agent_active_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    # Spec 030 (migración 0149): la Bandeja.
    #: La persona del cliente que responde con el agente en pausa (cuenta de
    #: consola, por valor).
    assigned_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: ``CLOSED`` = resuelta. Se reabre sola si el contacto vuelve a escribir.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Última actividad en cualquier sentido: el orden de la Bandeja.
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Spec 045 (migración 0171): la Bandeja solo enseña lo que el agente
    # atiende o atendió. Un entrante «atendido» es uno que la puerta de
    # números permitidos (spec 024) no silenció, en un número con agente.
    #: Primer entrante atendido. ``NULL`` = la conversación no existe para la
    #: Bandeja (un número silenciado, un envío del sistema sin respuesta).
    attended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Último entrante atendido: contra lo que se mide el «sin leer». No es
    #: ``last_inbound_at``, que sigue siendo la ventana de 24 h de WhatsApp.
    last_attended_inbound_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Spec 064 (migración 0236): una conversación resuelta empieza de cero.
    #: Desde cuándo lee el agente el hilo. ``NULL`` = desde ``attended_at``. La
    #: Bandeja no lo usa: sigue enseñando el hilo entero.
    context_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Lo pone ``inbox_lifecycle.resolve``: la próxima reapertura por el
    #: contacto o por un aviso del sistema corta. Una persona que reabre no.
    cut_on_reopen: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Spec 047 (migración 0176). Todo entrante se guarda antes de las puertas;
    # la puerta que no deja contestar escribe aquí su código (``WAITING_REASONS``)
    # y la conversación pasa a la Bandeja con él.
    waiting_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: El último turno que tomó sus mensajes (agrupación de 3 s, requisito 1.1).
    last_turn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Coexistencia (ola 4): un eco del negocio deja la conversación a una
    #: persona hasta esta hora.
    takeover_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Spec 047 (0191, P3): the agent Recepción handed the conversation to —
    #: who answers from then on (``services.reception.agent_for_conversation``).
    #: ``NULL`` = the number's agent. Composite FK to ``agents`` (same client).
    handled_by_agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    #: Handoffs so far (CHECK ≥ 0, 0200): the fifth goes to a person
    #: (``reception_loop``). Back to 0 when the conversation returns to Recepción.
    reception_hops: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    #: Spec 102 (0254, requisito 5.3): borradores descartados seguidos. Vuelve
    #: a 0 al guardar una respuesta o al callar (CHECK ≥ 0).
    discard_streak: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )


class Message(UUIDPrimaryKey, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    direction: Mapped[MessageDirection] = mapped_column(
        pg_enum(MessageDirection, name="message_direction"),
        nullable=False,
    )
    status: Mapped[MessageStatus] = mapped_column(
        pg_enum(MessageStatus, name="message_status"),
        nullable=False,
        default=MessageStatus.SENT,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    # Block F: outbound retry bookkeeping. Populated only by the outbound
    # dispatcher; inbound rows leave them untouched.
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Spec 024 (migration 0136): why the agent did not answer this inbound.
    # ``not_admin`` when the admin-only gate suppressed the reply; NULL for
    # every other message. Lets Conversaciones say «sin responder · número
    # no permitido» instead of showing a silence.
    skipped_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Migration 0053 — caller-supplied replay guard for direct sends
    # (``POST /v1/messages/template``). UNIQUE per tenant where not null;
    # see the migration for why it is tenant-scoped and not global.
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)

    # ── Migration 0019 — WhatsApp native fields ─────────────────────────────
    # Durable Meta wamid. UNIQUE index (partial: where not null) so
    # the webhook can ``ON CONFLICT DO NOTHING`` the dedupe. Populated for
    # both inbound (parsed from webhook) and outbound (recorded once the provider
    # accepts the send).
    provider_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Status callback lifecycle. ``status`` advances through SENT →
    # DELIVERED → READ on the receiver side; ``failed_at`` + ``failure_code``
    # capture a terminal failure from Meta (e.g. 131026 recipient unable,
    # 131047 outside 24h window, 132xxx template paused).
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # WhatsApp pricing.category (MARKETING / UTILITY / AUTHENTICATION /
    # SERVICE) returned in the ``conversation`` block of the delivered/read
    # callback, and ``conversation.id`` which uniquely identifies the
    # 24h-conversation window Meta opens for billing.
    pricing_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    conversation_provider_id: Mapped[str | None] = mapped_column(String(120), nullable=True)

    # Media (audio/image/document/video/sticker) stored in S3 + metadata.
    # ``media_transcript`` is filled by the LLM multimodal pipeline (Whisper
    # for audio, Claude vision for images, OCR/PDF text for documents).
    media_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    media_s3_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    media_mime: Mapped[str | None] = mapped_column(String(120), nullable=True)
    media_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    media_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    media_transcript: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Reactions: ``reaction_emoji`` is the emoji the customer (or the agent)
    # placed, ``reaction_target_wamid`` is the wamid of the message being
    # reacted to. For outbound reactions we set both before sending; for
    # inbound the webhook fills them when ``type=reaction``.
    reaction_emoji: Mapped[str | None] = mapped_column(String(20), nullable=True)
    reaction_target_wamid: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Quoted reply: when the customer (or the agent) cites a previous
    # message, this column holds the cited wamid. The pipeline uses it to
    # surface context that would otherwise be lost.
    context_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Interactive component payload — populated by the checkpoint node
    # when the agent's turn included a ``response.send_interactive``
    # tool call. Shape mirrors the UCM ``quick_replies`` / ``list`` /
    # ``cta_url`` content schemas. The outbound dispatcher routes any
    # row with non-NULL ``interactive_payload`` through
    # ``adapter.send_interactive``; rows without it follow the
    # historical text / media paths unchanged.
    interactive_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # HSM template payload — populated by the broadcast fan-out service
    # (migration 0049, ADR-028). Shape: ``{"name": str, "language": str,
    # "params": {"body": {<named var>: <value>}, "header": [...],
    # "buttons": [...]}}``. The outbound dispatcher routes any row with
    # non-NULL ``template_payload`` through ``adapter.send_template``
    # (named parameters); ``content`` carries a human-readable preview
    # for the operator panel only.
    template_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # Outcome grader verdict per turn (migration 0037, ADR-023 Fase C).
    # Populated by the checkpoint node from ``AgentState.outcome_*``;
    # NULL on rows that pre-date the migration or were written via
    # tools (e.g. ``notification.send_image``) that don't go through
    # the grader. The operator panel renders these as a badge —
    # ``pass`` green, ``fail`` red, ``skipped`` muted, ``error`` amber.
    outcome_overall: Mapped[str | None] = mapped_column(String(20), nullable=True)
    outcome_retries: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── Migration 0041 (Bloque C) — actor identity for outbound rows ───
    # ``actor_kind`` is NULL on inbound rows (customer is implied) and on
    # every row written before this migration. Outbound rows set it
    # explicitly: ``agent`` for pipeline-generated, ``operator`` for the
    # ``POST .../conversations/:id/send`` endpoint, ``owner`` for
    # backchannel replies (Phase 2), ``system`` for templates and
    # opt-out confirmations. A CHECK constraint at the DB level enforces
    # the enum without locking us into a Postgres enum type (easier to
    # extend later).
    actor_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Admin user uuid for ``operator`` rows; NULL otherwise. No FK — the
    # admin user table is owned upstream (auth provider) and we just
    # store the resolved uuid for audit/UX.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Spec 030: which agent wrote an agent message (several per client).
    agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Spec 047 (migración 0176): who wrote it (``MESSAGE_ORIGINS``), and the turn
    # that took it. An inbound message has no turn until one takes it.
    origin: Mapped[str | None] = mapped_column(String(24), nullable=True)
    turn_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # ── Spec 102 (migración 0254) ─────────────────────────────────────────
    #: El tipo del entrante (``MESSAGE_KINDS``). NULL en las filas antiguas y en
    #: las salientes, que se describen por sus payloads y ``media_kind``.
    kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    #: Sus datos estructurados (``specs/102-cuando-responder/data-model.md``).
    #: Son del cliente final: nunca van a los registros.
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    #: La última edición aplicada y el texto que había antes.
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    previous_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: El cliente lo borró: contenido, datos y archivo vaciados.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Por qué no tuvo respuesta del agente (``NO_REPLY_REASONS``).
    no_reply_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WhatsAppOptOut(UUIDPrimaryKey, TimestampMixin, TenantScopedMixin, Base):
    """Per-tenant per-recipient opt-out registry.

    Created when the inbound webhook detects a stop keyword (STOP, BAJA,
    UNSUBSCRIBE, CANCELAR), when the operator manually opts a number out,
    or when Meta returns a 131026 (recipient unable to receive). The
    outbound dispatcher consults this table BEFORE every send; an active
    opt-out blocks the send and parks the row as ``failed`` with
    ``failure_code='opted_out'``.

    ``opted_in_at`` is set if the user later re-engages or the operator
    manually re-opts them in — the row is preserved for audit.
    """

    __tablename__ = "whatsapp_opt_outs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "channel_id", "recipient_phone", name="uq_optout_tenant_channel_phone"
        ),
        # Garantía 1: (tenant_id, customer_id) → customers (tenant_id, id). A
        # deleted customer lets go of the column; the opt-out stays by phone.
        ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_optout_customer",
            ondelete="SET NULL (customer_id)",
        ),
    )

    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Nullable since 0206: a person known only by BSUID has no phone.
    recipient_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Migration 0206 — spec 050: who opted out, of what, and through which path.
    # ``marketing`` blocks marketing templates and broadcasts only; ``all``
    # (every row before 0206) blocks every send but the opt-out confirmation.
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    scope: Mapped[str] = mapped_column(String(12), nullable=False, default="marketing")
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="keyword")
    lifted_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str] = mapped_column(String(40), nullable=False)
    trigger_keyword: Mapped[str | None] = mapped_column(String(80), nullable=True)
    source_wamid: Mapped[str | None] = mapped_column(String(512), nullable=True)
    opted_out_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opted_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WhatsAppTemplateStatus(UUIDPrimaryKey, TimestampMixin, Base):
    """WhatsApp template approval state mirror (NOT tenant-scoped).

    The ``message_template_status_update`` webhook from Meta
    advances rows here through APPROVED → PAUSED → DISABLED or
    REJECTED → APPROVED. The ``notification.send_template`` tool reads
    the row before queueing; non-APPROVED templates are refused with a
    descriptive ToolError so the agent can fall back to free-form text.

    ``tenant_id`` is nullable because Auphere also maintains internal
    templates (owner backchannel) that belong to the BSP-level WABA, not
    a specific tenant. The lookup is by ``(waba_id, template_name,
    language)`` which is what Meta keys templates on.
    """

    __tablename__ = "whatsapp_template_status"
    __table_args__ = (
        UniqueConstraint(
            "waba_id", "template_name", "language", name="uq_tplstatus_waba_name_lang"
        ),
    )

    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="SET NULL"),
        nullable=True,
    )
    waba_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    template_name: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(String(20), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Migration 0206 — spec 050: recategorisation (announced and applied) and
    # Meta's quality score. ``status`` is Meta's value as sent (uppercase).
    previous_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    pending_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    quality: Mapped[str | None] = mapped_column(String(12), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_event_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

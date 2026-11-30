"""In-app notifications of the partner console (migration 0086 —
PLAN-CONSOLE-V1 CP-29 notification centre, CP-24 usage alerts).

PLATFORM table (not tenant-scoped, no RLS — same trust model as
``partners``): a notification belongs to a partner, optionally to one
member (``recipient_user_id`` = Better Auth user id, text, no FK — see
``partner_membership.py`` for why) and optionally refers to a client by
``external_client_ref`` — the partner's own identifier. No internal
``tenant_id`` is stored: this is a partner table (no per-tenant RLS, no
FK to ``tenants``), so the structural suites ``test_21``/``test_22`` do
not apply to it, and the API never has to translate ids.

``kind`` is a closed vocabulary (:class:`NotificationKind`) and the UI
renders it from ``payload`` in the viewer's language: no localized text is
stored, and — decision C8 — no customer message content ever goes into
``payload``.

``dedupe_key`` (unique, nullable) makes emitters idempotent
("partner:<id>:usage:80:2026-08"). Read state: ``read_at`` when the row is
addressed to one member; ``console_notification_reads`` (per user) when it
is addressed to everyone.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexus_api.db.base import Base


class NotificationKind(str, enum.Enum):
    """Closed vocabulary — extend here, render in the console's i18n."""

    USAGE_THRESHOLD = "usage.threshold"  # payload: {percent, cap, used, period}
    USAGE_CAP_REACHED = "usage.cap_reached"  # payload: {cap, used, period}
    QA_CAP_REACHED = "qa.cap_reached"  # payload: {period}
    CLIENT_ACTIVATED = "client.activated"  # payload: {external_client_ref}
    CHANNEL_DEGRADED = "channel.degraded"  # payload: {external_client_ref, channel_status}
    TEMPLATE_REJECTED = "template.rejected"  # payload: {external_client_ref, template_name}
    # D7 — saldo, no tope comercial. ``usage.*`` avisa de un tope que no
    # corta; ``wallet.*`` avisa de que los agentes se callan o se han
    # callado ya. payload: {percent, cap, available, period, clients_out}
    WALLET_LOW = "wallet.low"
    WALLET_EMPTY = "wallet.empty"
    # Spec 016 — el silencio por cliente se ve. ``wallet.*`` habla del
    # partner entero; éste de UN cliente que ya no contesta. Uno por cliente
    # y día. payload: {external_client_ref, remaining}
    CLIENT_OUT_OF_QUOTA = "client.out_of_quota"
    # Spec 016 (R5.3) — el plan dejó de incluir el modelo del cliente y se le
    # puso el de defecto. payload: {external_client_ref, from_model, to_model}
    CLIENT_MODEL_RESET = "client.model_reset"
    # Spec 005 — la escalera de impago. Distinto de ``wallet.*``: aquél avisa
    # de que el saldo se acaba, éstos de que **el cobro** falló. Un partner
    # puede tener saldo de sobra y la tarjeta caducada.
    BILLING_PAYMENT_FAILED = "billing.payment_failed"  # payload: {state, since}
    BILLING_UNPAID = "billing.unpaid"  # payload: {state, since}
    BILLING_CANCELED = "billing.canceled"  # payload: {state, since, credit_expires_at}
    MEMBER_JOINED = "member.joined"  # payload: {email, role}
    ONBOARDING_STEP = "onboarding.step"  # payload: {step}
    # Spec 030 — avisos para la persona de un cliente (``audience = client``).
    # Nunca contenido de mensajes en ``payload`` (C8).
    # Una conversación espera a una persona. payload: {conversation_id, contact}
    INBOX_WAITING = "inbox.waiting"
    # El saldo del cliente no llega a fin de mes. payload: {days_left}
    CLIENT_BALANCE_LOW = "client.balance_low"
    # El saldo del cliente se agotó: el agente no responde. payload: {}
    CLIENT_BALANCE_OUT = "client.balance_out"
    # Spec 047 (T049) — la lectura de la web del cliente terminó, para quien la
    # lanzó. payload: {external_client_ref, job_id} (+ error_code si falló).
    CLIENT_READ_DONE = "client.read.done"
    CLIENT_READ_FAILED = "client.read.failed"
    # Spec 047 — the rest of ``contracts/events.md`` §3 (partner and client
    # audiences; the ``ops.*`` ones go to the operator panel). The payload never
    # carries message bodies (C8) nor our cost (C9).
    CLIENT_WALLET_LOW = "client.wallet.low"
    CLIENT_WALLET_NOT_ENOUGH = "client.wallet.not_enough"
    CLIENT_WALLET_EMPTY = "client.wallet.empty"
    CLIENT_WALLET_REFILL_SHORT = "client.wallet.refill_short"
    CLIENT_BALANCE_REQUEST = "client.balance_request"
    AGENT_CAP_WARNING = "agent.cap.warning"
    AGENT_CAP_REACHED = "agent.cap.reached"
    AGENT_PAUSED = "agent.paused"
    AGENT_RESUMED = "agent.resumed"
    CHANNEL_PAUSED = "channel.paused"
    CHANNEL_RESUMED = "channel.resumed"
    CHANNEL_PROBLEM = "channel.problem"
    CHANNEL_CONNECTED = "channel.connected"
    INTEGRATION_REAUTH_REQUIRED = "integration.reauth_required"
    CLIENT_BUSINESS_CHANGED = "client.business_changed"
    AGENT_TESTS_FAILING = "agent.tests.failing"
    AGENT_SUGGESTIONS_READY = "agent.suggestions.ready"
    AGENT_CORRECTION_PROPOSED = "agent.correction.proposed"
    BUILD_BUDGET_WARNING = "build.budget.warning"
    BUILD_BUDGET_EXHAUSTED = "build.budget.exhausted"
    MODEL_RETIREMENT = "model.retirement"
    MODEL_PRICE_CHANGE = "model.price_change"
    # Spec 065 (8.2): el modelo de un agente salió de la lista del partner y vuelve al modelo
    # por defecto. payload: {external_client_ref, agent_id, agent, from_model, to_model}.
    AGENT_MODEL_RESET = "agent.model_reset"
    # Spec 050 — Meta changed something on the client's WhatsApp that stops or
    # will stop sends. payload: {external_client_ref, template_name?, phone?,
    # reason?, quality?, category?}
    TEMPLATE_PAUSED = "template.paused"
    TEMPLATE_DISABLED = "template.disabled"
    TEMPLATE_QUALITY_DROPPED = "template.quality_dropped"
    TEMPLATE_RECATEGORIZED = "template.recategorized"
    # Spec 043, R11.4 — a client still books in Google and cannot pass to Reservas
    # yet, or its pass failed. payload: {external_client_ref, reasons}
    RESERVAS_PASS_NOT_READY = "reservas.pass_not_ready"
    CHANNEL_ACCOUNT_REVIEW = "channel.account_review"
    CHANNEL_ACCOUNT_ALERT = "channel.account_alert"
    CHANNEL_NAME_REJECTED = "channel.name_rejected"
    # Spec 082 — una rutina contestó, contestó a medias, no pudo, o se paró
    # sola. Una parcial y una fallida **no se anuncian como hechas**: quien lee
    # la campana decide si entra a mirar, y para eso tiene que poder fiarse.
    # payload: {external_client_ref, schedule_id, schedule, run_id} (+ withheld
    # en la parcial, error_code en la fallida, reason en la pausa). Nunca la
    # respuesta (C8) ni lo que nos costó (C9).
    SCHEDULE_RUN_DONE = "schedule.run.done"
    SCHEDULE_RUN_PARTIAL = "schedule.run.partial"
    SCHEDULE_RUN_FAILED = "schedule.run.failed"
    SCHEDULE_PAUSED = "schedule.paused"


class NotificationAudience(str, enum.Enum):
    """Spec 030: a quién va un aviso. El mismo objeto, otro destinatario."""

    PARTNER = "partner"
    CLIENT = "client"


class NotificationSeverity(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class ConsoleNotification(Base):
    __tablename__ = "console_notifications"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('info', 'warning', 'critical')",
            name="ck_console_notifications_severity",
        ),
        Index(
            "uq_console_notifications_dedupe",
            "dedupe_key",
            unique=True,
            postgresql_where=text("dedupe_key IS NOT NULL"),
        ),
        Index("ix_console_notifications_partner_created", "partner_id", "created_at"),
        # Spec 056 (0227): los avisos «Espera a una persona» pendientes de una conversación.
        Index(
            "ix_console_notifications_waiting_pending",
            text("(payload->>'conversation_id')"),
            postgresql_where=text("kind = 'inbox.waiting' AND handled_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    partner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("partners.id", ondelete="CASCADE"), nullable=False
    )
    recipient_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    external_client_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(
        String(10), nullable=False, default="info", server_default="info"
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    dedupe_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Spec 030 (migración 0148): ``partner`` o ``client``.
    audience: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default=NotificationAudience.PARTNER.value,
        server_default="partner",
    )
    #: Spec 056 (migración 0227, requisito 8.1): un ``inbox.waiting`` atendido
    #: (tomada, devuelta, resuelta o liberada su conversación). Deja de contar
    #: en la campana y sigue en la lista. ``NULL``: pendiente.
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConsoleNotificationRead(Base):
    __tablename__ = "console_notification_reads"

    notification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("console_notifications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


__all__ = [
    "ConsoleNotification",
    "ConsoleNotificationRead",
    "NotificationKind",
    "NotificationSeverity",
]

"""Spec 102 — el tipo de cada entrante y por qué no tuvo respuesta.

``messages`` (particionada: ADD COLUMN y los CHECK llegan a cada partición, sin
valor por defecto y sin reescribir; las filas antiguas quedan en NULL):

- ``kind``: el tipo del entrante, lista cerrada ``ck_messages_kind``.
- ``details``: sus datos estructurados (``data-model.md`` de la 102).
- ``edited_at`` y ``previous_content``: la última edición aplicada.
- ``deleted_at``: el cliente borró el mensaje.
- ``no_reply_reason``: por qué este entrante no tuvo respuesta del agente, lista
  cerrada ``ck_messages_no_reply_reason``. ``skipped_reason`` no cambia.

``conversations.discard_streak``: borradores descartados seguidos (requisito
5.3). ``ADD COLUMN … NOT NULL DEFAULT 0`` no reescribe la tabla.

Las listas se copian aquí, como en la 0176: una migración no importa modelos.
La prueba de la 0254 compara los CHECK con ``MESSAGE_KINDS``, ``NO_REPLY_REASONS``
y la lista del adaptador.

Revision ID: 0254_messages_kind_and_reasons
Revises: 0253_retire_send_location
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0254_messages_kind_and_reasons"
down_revision: str | Sequence[str] | None = "0253_retire_send_location"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MESSAGE_KINDS = (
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
NO_REPLY_REASONS = (
    "reaction",
    "edit",
    "delete",
    "closing",
    "unreadable_repeat",
    "human_takeover",
    "paused",
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.execute("ALTER TABLE messages ADD COLUMN kind varchar(20)")
    op.execute(
        "ALTER TABLE messages ADD CONSTRAINT ck_messages_kind "
        f"CHECK (kind IS NULL OR kind IN ({_in(MESSAGE_KINDS)}))"
    )
    op.execute("ALTER TABLE messages ADD COLUMN details jsonb")
    op.execute("ALTER TABLE messages ADD COLUMN edited_at timestamptz")
    op.execute("ALTER TABLE messages ADD COLUMN previous_content text")
    op.execute("ALTER TABLE messages ADD COLUMN deleted_at timestamptz")
    op.execute("ALTER TABLE messages ADD COLUMN no_reply_reason varchar(40)")
    op.execute(
        "ALTER TABLE messages ADD CONSTRAINT ck_messages_no_reply_reason "
        f"CHECK (no_reply_reason IS NULL OR no_reply_reason IN ({_in(NO_REPLY_REASONS)}))"
    )

    op.execute("ALTER TABLE conversations ADD COLUMN discard_streak smallint NOT NULL DEFAULT 0")
    op.execute(
        "ALTER TABLE conversations ADD CONSTRAINT ck_conversations_discard_streak "
        "CHECK (discard_streak >= 0)"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE conversations DROP CONSTRAINT IF EXISTS ck_conversations_discard_streak"
    )
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS discard_streak")
    op.execute("ALTER TABLE messages DROP CONSTRAINT IF EXISTS ck_messages_no_reply_reason")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS no_reply_reason")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS deleted_at")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS previous_content")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS edited_at")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS details")
    op.execute("ALTER TABLE messages DROP CONSTRAINT IF EXISTS ck_messages_kind")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS kind")

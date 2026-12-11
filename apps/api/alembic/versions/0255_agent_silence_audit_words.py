"""La frase de auditoría del modo de silencio — spec 102, T043.

``PUT /admin/platform/agent-silence`` escribe ``admin.platform.agent_silence_mode``
en la auditoría de plataforma (``tenant_id`` nulo). Toda acción que el código
escribe tiene su frase en ``console_audit_vocabulary``
(``test_every_action_the_code_writes_has_a_sentence``): sin ella, la fila se lee
como código. Es de Auphere, como el modelo por defecto de los agentes (0237).

Revision ID: 0255_agent_silence_audit_words
Revises: 0254_messages_kind_and_reasons
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0255_agent_silence_audit_words"
down_revision: str | Sequence[str] | None = "0254_messages_kind_and_reasons"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VOCABULARY: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "admin.platform.agent_silence_mode",
        "admin",
        "info",
        "Auphere cambió cuándo callan los agentes ante un cierre.",
        "Auphere changed when agents stay silent before a closing.",
    ),
)


def upgrade() -> None:
    bind = op.get_bind()
    for action, category, severity, es, en in VOCABULARY:
        bind.execute(
            sa.text(
                """
                INSERT INTO console_audit_vocabulary
                    (action, category, severity, summary_es, summary_en)
                SELECT CAST(:a AS VARCHAR(80)), CAST(:c AS VARCHAR(40)),
                       CAST(:s AS VARCHAR(10)), CAST(:es AS TEXT), CAST(:en AS TEXT)
                WHERE NOT EXISTS (
                    SELECT 1 FROM console_audit_vocabulary WHERE action = CAST(:a AS VARCHAR(80))
                )
                """
            ),
            {"a": action, "c": category, "s": severity, "es": es, "en": en},
        )


def downgrade() -> None:
    bind = op.get_bind()
    for action, *_ in VOCABULARY:
        bind.execute(
            sa.text("DELETE FROM console_audit_vocabulary WHERE action = :a"), {"a": action}
        )

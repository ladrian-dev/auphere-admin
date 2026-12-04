from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import String, event
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, validates

from nexus_api.db.base import Base
from nexus_api.db.models._mixins import TimestampMixin, UUIDPrimaryKey


class AuditLog(UUIDPrimaryKey, TimestampMixin, Base):
    """Append-only operational audit log. Every mutation should write a row.

    ``actor`` is the operator (e.g. an admin user) when an admin endpoint
    is called, or ``system:<component>`` for runtime-driven actions.

    ``tenant_id`` is **nullable** (migration 0039) so platform-level
    actions (creating an Auphere channel, publishing a global skill,
    feature flags) can be audited without faking a tenant uuid.
    Tenant-scoped queries via ``tenant_scoped_session`` only see rows
    where ``tenant_id = app.tenant_id`` — NULL rows are returned only
    by direct (unscoped) sessions, matching the platform-audit
    surface pattern.
    """

    __tablename__ = "audit_log"

    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    before_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    @validates("actor")
    def _never_the_admin_secret(self, _key: str, value: str) -> str:
        """``require_admin_token`` returns the bearer itself, and one writer
        stored it whole as the actor of a client's row — where the partner
        reads it, in the console and in the CSV. Whatever the writer does,
        the secret never reaches the table: it becomes ``admin:<first 8>``,
        the form every other admin writer already uses."""
        from nexus_api.config import get_settings

        secret = get_settings().admin_token
        if secret and value == secret:
            return f"admin:{value[:8]}"
        return value


@event.listens_for(AuditLog, "before_insert")
def _stamp_the_routine(_mapper: Any, _connection: Any, target: AuditLog) -> None:
    """Spec 082 (13.1 y 13.2): si esto lo pidió una rutina, la fila lo dice.

    Se hace aquí y no en cada escritor porque el camino hasta la fila pasa por
    el modelo y por una herramienta cualquiera: el escritor que se olvidara
    dejaría una fila indistinguible de la misma acción hecha en una
    conversación, y nada habría fallado. Un sitio, y vale para todos.

    No pisa un ``origin`` que el escritor ya hubiera puesto: lo que él sabe de
    sí mismo es más preciso que lo que se deduce del contexto.
    """
    from nexus_api.core.routine_context import current_routine

    origin = current_routine()
    if origin is None:
        return
    after = dict(target.after_json or {})
    after.setdefault("origin", {"kind": "schedule", **origin.as_dict()})
    target.after_json = after

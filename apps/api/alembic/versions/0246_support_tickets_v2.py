"""Spec 087 — tickets de partners, de la consola al panel.

Builds on F4 (0099 + 0101) instead of next to it:

- ``tickets`` grows: optional partner (NULL = internal), kind, title, body,
  source, impact, priority, assignee, labels, due date, context, the
  partner-visibility flag, the SLA clock and the lifecycle timestamps.
- The partner policy becomes ``partner_id = GUC AND partner_visible``. The
  tables that hang from a ticket (messages, attachments, events, reads) do not
  repeat that condition with their own column: their policy is ``EXISTS`` over
  ``tickets``, which Postgres evaluates *with the policies of tickets* for the
  same role, so a hidden or foreign ticket hides everything under it.
- ``ticket_internal_notes`` has **only** the admin policy: with a partner GUC
  every query returns zero rows, even one with a broken filter.
- ``ticket_uploads`` holds images waiting to be attached (Vercel caps a request
  at 4.5 MB, so images travel one by one), scoped by ``partner_id``.

F4 rows are translated, not rewritten: they keep their ``AU-n`` and history.
``help`` → ``question`` and ``capability`` → ``idea``; ``open`` → ``new``,
``pending`` → ``in_progress`` (``under_review`` for an idea), ``closed`` stays
``closed`` — also for an idea, where F4 never said whether it shipped or was
declined (spec 087, Clarificaciones). Their events are translated the same way
before the new CHECKs go in.

``downgrade`` maps statuses back to F4 and **deletes** what F4 cannot hold:
tickets without a partner, and every row of the five new tables.

Revision ID: 0246_support_tickets_v2
Revises: 0245_schedules
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0246_support_tickets_v2"
down_revision: str | Sequence[str] | None = "0245_schedules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PARTNER = "(NULLIF(current_setting('app.partner_id', true), ''))::uuid"
_ADMIN = "current_setting('app.is_admin', true) = 'true'"

TICKET_STATUSES = ("new", "in_progress", "blocked", "waiting_on_partner", "resolved", "closed")
IDEA_STATUSES = ("new", "under_review", "planned", "shipped", "declined", "closed")
ALL_STATUSES = tuple(dict.fromkeys(TICKET_STATUSES + IDEA_STATUSES))
FINAL_STATUSES = ("closed", "shipped", "declined")
EVENT_KINDS = (
    "open",
    "status",
    "priority",
    "assign",
    "labels",
    "due",
    "visibility",
    "reminder",
    "link",
    "purge",
)

#: Tables that hang from a ticket and inherit its visibility through EXISTS.
_CHILDREN = ("ticket_messages", "ticket_attachments", "ticket_reads")

VOCABULARY: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "ticket.open",
        "support",
        "info",
        "{actor} abrió el ticket {ticket}",
        "{actor} opened ticket {ticket}",
    ),
    (
        "ticket.reply",
        "support",
        "info",
        "{actor} respondió en el ticket {ticket}",
        "{actor} replied on ticket {ticket}",
    ),
    (
        "ticket.note",
        "support",
        "info",
        "{actor} dejó una nota interna en el ticket {ticket}",
        "{actor} left an internal note on ticket {ticket}",
    ),
    (
        "ticket.priority",
        "support",
        "info",
        "{actor} cambió la prioridad del ticket {ticket}",
        "{actor} changed the priority of ticket {ticket}",
    ),
    (
        "ticket.assign",
        "support",
        "info",
        "{actor} cambió quién lleva el ticket {ticket}",
        "{actor} changed who handles ticket {ticket}",
    ),
    (
        "ticket.labels",
        "support",
        "info",
        "{actor} cambió las etiquetas del ticket {ticket}",
        "{actor} changed the labels of ticket {ticket}",
    ),
    (
        "ticket.due",
        "support",
        "info",
        "{actor} cambió la fecha límite del ticket {ticket}",
        "{actor} changed the due date of ticket {ticket}",
    ),
    (
        "ticket.visibility",
        "support",
        "info",
        "{actor} mostró el ticket {ticket} al partner",
        "{actor} showed ticket {ticket} to the partner",
    ),
    (
        "ticket.reminder",
        "support",
        "info",
        "Se recordó al partner que el ticket {ticket} espera su respuesta",
        "The partner was reminded that ticket {ticket} awaits their reply",
    ),
    (
        "ticket.auto_resolve",
        "support",
        "info",
        "El ticket {ticket} pasó solo a resuelto tras 7 días esperando al partner",
        "Ticket {ticket} was resolved automatically after 7 days awaiting the partner",
    ),
    (
        "ticket.auto_close",
        "support",
        "info",
        "El ticket {ticket} se cerró solo tras 7 días resuelto",
        "Ticket {ticket} closed automatically after 7 days resolved",
    ),
    (
        "ticket.attachments_purged",
        "support",
        "info",
        "Se borraron {count} capturas del ticket {ticket} a los 90 días de cerrarse",
        "{count} screenshots of ticket {ticket} were deleted 90 days after it closed",
    ),
)


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _status_check() -> str:
    return (
        f"(kind = 'idea' AND status IN ({_in(IDEA_STATUSES)})) "
        f"OR (kind <> 'idea' AND status IN ({_in(TICKET_STATUSES)}))"
    )


def _seed_vocabulary() -> None:
    for action, category, severity, es, en in VOCABULARY:
        es_q, en_q = es.replace("'", "''"), en.replace("'", "''")
        op.execute(
            "INSERT INTO console_audit_vocabulary "
            "(action, category, severity, summary_es, summary_en) "
            f"VALUES ('{action}', '{category}', '{severity}', '{es_q}', '{en_q}') "
            "ON CONFLICT (action) DO UPDATE SET category = EXCLUDED.category, "
            "severity = EXCLUDED.severity, summary_es = EXCLUDED.summary_es, "
            "summary_en = EXCLUDED.summary_en, updated_at = now()"
        )


def _force(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO nexus_app")
    op.execute(
        f"CREATE POLICY {table}_admin_unscoped ON {table} USING ({_ADMIN}) WITH CHECK ({_ADMIN})"
    )


def _through_ticket(table: str) -> None:
    cond = f"EXISTS (SELECT 1 FROM tickets t WHERE t.id = {table}.ticket_id)"
    op.execute(
        f"CREATE POLICY {table}_partner_isolation ON {table} USING ({cond}) WITH CHECK ({cond})"
    )


def upgrade() -> None:
    # ── tickets ────────────────────────────────────────────────────────────
    op.execute("ALTER TABLE tickets ALTER COLUMN partner_id DROP NOT NULL")
    op.execute("ALTER TABLE tickets ALTER COLUMN category DROP NOT NULL")
    op.execute("ALTER TABLE tickets ALTER COLUMN need DROP NOT NULL")
    op.execute("ALTER TABLE tickets DROP CONSTRAINT ck_tickets_status")
    op.execute(
        """
        ALTER TABLE tickets
            ADD COLUMN kind                  text        NULL,
            ADD COLUMN title                 text        NULL,
            ADD COLUMN body                  text        NULL,
            ADD COLUMN source                text        NULL,
            ADD COLUMN impact                text        NULL,
            ADD COLUMN priority              text        NOT NULL DEFAULT 'normal',
            ADD COLUMN assignee_operator_id  uuid        NULL
                REFERENCES operator_auth.principals(id) ON DELETE SET NULL,
            ADD COLUMN labels                text[]      NOT NULL DEFAULT '{}',
            ADD COLUMN due_on                date        NULL,
            ADD COLUMN context               jsonb       NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN partner_visible       boolean     NOT NULL DEFAULT true,
            ADD COLUMN related_ticket_id     uuid        NULL
                REFERENCES tickets(id) ON DELETE SET NULL,
            ADD COLUMN shipped_url           text        NULL,
            ADD COLUMN opened_by_name        text        NULL,
            ADD COLUMN response_due_at       timestamptz NULL,
            ADD COLUMN first_response_at     timestamptz NULL,
            ADD COLUMN status_changed_at     timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN waiting_reminded_at   timestamptz NULL,
            ADD COLUMN closed_at             timestamptz NULL,
            ADD COLUMN attachments_purged_at timestamptz NULL,
            ADD COLUMN last_activity_at      timestamptz NOT NULL DEFAULT now()
        """
    )
    # F4 rows: only the Companion could open them (the one POST was its own).
    op.execute(
        """
        UPDATE tickets SET
            kind = CASE category WHEN 'capability' THEN 'idea' ELSE 'question' END,
            title = left(coalesce(nullif(btrim(split_part(coalesce(need, ''), E'\\n', 1)), ''),
                                  'Ticket ' || ticket_ref), 120),
            body = left(coalesce(nullif(btrim(need), ''), ticket_ref), 5000),
            source = 'companion',
            status = CASE
                WHEN status = 'open' THEN 'new'
                WHEN status = 'pending' AND category = 'capability' THEN 'under_review'
                WHEN status = 'pending' THEN 'in_progress'
                ELSE status
            END,
            status_changed_at = updated_at,
            last_activity_at = updated_at,
            closed_at = CASE WHEN status = 'closed' THEN updated_at END
        """
    )
    for column in ("kind", "title", "body", "source"):
        op.execute(f"ALTER TABLE tickets ALTER COLUMN {column} SET NOT NULL")
    op.execute("ALTER TABLE tickets ALTER COLUMN status SET DEFAULT 'new'")
    checks = {
        "ck_tickets_kind": "kind IN ('bug', 'idea', 'question', 'task')",
        "ck_tickets_status": _status_check(),
        "ck_tickets_source": "source IN ('console', 'companion', 'panel')",
        "ck_tickets_impact": (
            "impact IS NULL OR (kind = 'bug' AND impact IN ('blocking', 'not_blocking'))"
        ),
        "ck_tickets_priority": "priority IN ('low', 'normal', 'high', 'urgent')",
        "ck_tickets_title": "char_length(title) BETWEEN 1 AND 120",
        "ck_tickets_body": "char_length(body) BETWEEN 1 AND 5000",
        "ck_tickets_labels": "cardinality(labels) <= 10",
        "ck_tickets_visible_needs_partner": "partner_id IS NOT NULL OR NOT partner_visible",
        "ck_tickets_shipped_url": (
            "shipped_url IS NULL OR (status = 'shipped' AND shipped_url LIKE 'https://%')"
        ),
    }
    for name, expr in checks.items():
        op.execute(f"ALTER TABLE tickets ADD CONSTRAINT {name} CHECK ({expr})")

    op.execute("DROP POLICY IF EXISTS tickets_partner_isolation ON tickets")
    visible = f"partner_id = {_PARTNER} AND partner_visible"
    op.execute(
        f"CREATE POLICY tickets_partner_isolation ON tickets USING ({visible}) "
        f"WITH CHECK ({visible})"
    )
    op.execute(
        "CREATE INDEX ix_tickets_partner_activity ON tickets "
        "(partner_id, last_activity_at DESC) WHERE partner_visible"
    )
    op.execute(
        "CREATE INDEX ix_tickets_assignee_open ON tickets (assignee_operator_id) "
        f"WHERE status NOT IN ({_in(FINAL_STATUSES)})"
    )
    op.execute(
        "CREATE INDEX ix_tickets_response_due ON tickets (response_due_at) "
        "WHERE response_due_at IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX ix_tickets_retention ON tickets (closed_at) "
        "WHERE closed_at IS NOT NULL AND attachments_purged_at IS NULL"
    )

    # ── ticket_events ──────────────────────────────────────────────────────
    op.execute("DROP POLICY IF EXISTS ticket_events_partner_isolation ON ticket_events")
    for name in (
        "ck_ticket_events_kind",
        "ck_ticket_events_to_status",
        "ck_ticket_events_from_status",
    ):
        op.execute(f"ALTER TABLE ticket_events DROP CONSTRAINT {name}")
    op.execute("ALTER TABLE ticket_events ALTER COLUMN partner_id DROP NOT NULL")
    op.execute("ALTER TABLE ticket_events ALTER COLUMN to_status DROP NOT NULL")
    op.execute(
        "ALTER TABLE ticket_events "
        "ADD COLUMN data jsonb NOT NULL DEFAULT '{}'::jsonb, "
        "ADD COLUMN actor_name text NULL"
    )
    for column in ("from_status", "to_status"):
        op.execute(
            f"""
            UPDATE ticket_events e SET {column} = CASE
                WHEN e.{column} = 'open' THEN 'new'
                WHEN e.{column} = 'pending' AND t.kind = 'idea' THEN 'under_review'
                WHEN e.{column} = 'pending' THEN 'in_progress'
                ELSE e.{column}
            END
            FROM tickets t WHERE t.id = e.ticket_id
            """
        )
    op.execute(
        f"ALTER TABLE ticket_events ADD CONSTRAINT ck_ticket_events_kind "
        f"CHECK (kind IN ({_in(EVENT_KINDS)}))"
    )
    op.execute(
        f"ALTER TABLE ticket_events ADD CONSTRAINT ck_ticket_events_to_status "
        f"CHECK (to_status IS NULL OR to_status IN ({_in(ALL_STATUSES)}))"
    )
    op.execute(
        f"ALTER TABLE ticket_events ADD CONSTRAINT ck_ticket_events_from_status "
        f"CHECK (from_status IS NULL OR from_status IN ({_in(ALL_STATUSES)}))"
    )
    _through_ticket("ticket_events")

    # ── the five new tables ────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE ticket_messages (
            id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            ticket_id    uuid        NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            author_kind  text        NOT NULL,
            author_actor text        NOT NULL,
            author_name  text        NOT NULL,
            operator_id  uuid        NULL,
            body         text        NOT NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_ticket_messages_id_ticket UNIQUE (id, ticket_id),
            CONSTRAINT ck_ticket_messages_author_kind
                CHECK (author_kind IN ('partner', 'operator', 'system')),
            CONSTRAINT ck_ticket_messages_body CHECK (char_length(body) BETWEEN 1 AND 5000)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_ticket_messages_ticket_created ON ticket_messages (ticket_id, created_at)"
    )
    op.execute(
        """
        CREATE TABLE ticket_internal_notes (
            id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            ticket_id    uuid        NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            operator_id  uuid        NULL,
            author_actor text        NOT NULL,
            author_name  text        NOT NULL,
            body         text        NOT NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_ticket_internal_notes_body
                CHECK (char_length(body) BETWEEN 1 AND 5000)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_ticket_internal_notes_ticket ON ticket_internal_notes "
        "(ticket_id, created_at)"
    )
    image_columns = """
            storage_key  text        NOT NULL UNIQUE,
            content_type text        NOT NULL
                CHECK (content_type IN ('image/png', 'image/jpeg', 'image/webp')),
            size_bytes   integer     NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 5242880),
            width        integer     NOT NULL CHECK (width > 0),
            height       integer     NOT NULL CHECK (height > 0),
            filename     text        NOT NULL CHECK (char_length(filename) BETWEEN 1 AND 120),
            created_at   timestamptz NOT NULL DEFAULT now()
    """
    op.execute(
        f"""
        CREATE TABLE ticket_attachments (
            id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            ticket_id    uuid        NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            message_id   uuid        NULL,
            {image_columns},
            CONSTRAINT fk_ticket_attachments_message FOREIGN KEY (message_id, ticket_id)
                REFERENCES ticket_messages (id, ticket_id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_ticket_attachments_ticket ON ticket_attachments (ticket_id)")
    op.execute(
        f"""
        CREATE TABLE ticket_uploads (
            id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            partner_id   uuid        NULL REFERENCES partners(id) ON DELETE CASCADE,
            uploaded_by  text        NOT NULL,
            {image_columns}
        )
        """
    )
    op.execute("CREATE INDEX ix_ticket_uploads_created ON ticket_uploads (created_at)")
    op.execute(
        """
        CREATE TABLE ticket_reads (
            ticket_id    uuid        NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            reader       text        NOT NULL,
            last_read_at timestamptz NOT NULL,
            PRIMARY KEY (ticket_id, reader)
        )
        """
    )

    for table in _CHILDREN:
        _force(table)
        _through_ticket(table)
    _force("ticket_internal_notes")  # admin only, on purpose: no partner policy
    _force("ticket_uploads")
    op.execute(
        f"CREATE POLICY ticket_uploads_partner_isolation ON ticket_uploads "
        f"USING (partner_id = {_PARTNER}) WITH CHECK (partner_id = {_PARTNER})"
    )

    _seed_vocabulary()


def downgrade() -> None:
    for action, *_rest in VOCABULARY:
        if action != "ticket.open":
            op.execute(f"DELETE FROM console_audit_vocabulary WHERE action = '{action}'")
    op.execute(
        "UPDATE console_audit_vocabulary SET "
        "summary_es = '{actor} abrió el ticket {ticket} ({category} · {topic})', "
        "summary_en = '{actor} opened ticket {ticket} ({category} · {topic})' "
        "WHERE action = 'ticket.open'"
    )

    for table in (
        "ticket_reads",
        "ticket_uploads",
        "ticket_attachments",
        "ticket_internal_notes",
        "ticket_messages",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")

    # What F4 cannot hold goes: tickets without a partner (and their events).
    op.execute("DELETE FROM tickets WHERE partner_id IS NULL")

    op.execute("DROP POLICY IF EXISTS ticket_events_partner_isolation ON ticket_events")
    for name in (
        "ck_ticket_events_kind",
        "ck_ticket_events_to_status",
        "ck_ticket_events_from_status",
    ):
        op.execute(f"ALTER TABLE ticket_events DROP CONSTRAINT {name}")
    for column in ("from_status", "to_status"):
        op.execute(
            f"""
            UPDATE ticket_events SET {column} = CASE
                WHEN {column} = 'new' THEN 'open'
                WHEN {column} IN ('in_progress', 'blocked', 'waiting_on_partner',
                                  'under_review', 'planned') THEN 'pending'
                WHEN {column} IN ('resolved', 'shipped', 'declined') THEN 'closed'
                ELSE {column}
            END
            """
        )
    op.execute("DELETE FROM ticket_events WHERE kind NOT IN ('open', 'status')")
    op.execute(
        "UPDATE ticket_events e SET partner_id = t.partner_id FROM tickets t "
        "WHERE t.id = e.ticket_id AND e.partner_id IS NULL"
    )
    op.execute("ALTER TABLE ticket_events DROP COLUMN data, DROP COLUMN actor_name")
    op.execute("ALTER TABLE ticket_events ALTER COLUMN partner_id SET NOT NULL")
    op.execute("ALTER TABLE ticket_events ALTER COLUMN to_status SET NOT NULL")
    op.execute(
        "ALTER TABLE ticket_events ADD CONSTRAINT ck_ticket_events_kind "
        "CHECK (kind IN ('open', 'status'))"
    )
    op.execute(
        "ALTER TABLE ticket_events ADD CONSTRAINT ck_ticket_events_to_status "
        "CHECK (to_status IN ('open', 'pending', 'closed'))"
    )
    op.execute(
        "ALTER TABLE ticket_events ADD CONSTRAINT ck_ticket_events_from_status "
        "CHECK (from_status IS NULL OR from_status IN ('open', 'pending', 'closed'))"
    )
    op.execute(
        f"CREATE POLICY ticket_events_partner_isolation ON ticket_events "
        f"USING (partner_id = {_PARTNER}) WITH CHECK (partner_id = {_PARTNER})"
    )

    op.execute("DROP POLICY IF EXISTS tickets_partner_isolation ON tickets")
    op.execute(
        f"CREATE POLICY tickets_partner_isolation ON tickets "
        f"USING (partner_id = {_PARTNER}) WITH CHECK (partner_id = {_PARTNER})"
    )
    for index in (
        "ix_tickets_partner_activity",
        "ix_tickets_assignee_open",
        "ix_tickets_response_due",
        "ix_tickets_retention",
    ):
        op.execute(f"DROP INDEX IF EXISTS {index}")
    for name in (
        "ck_tickets_kind",
        "ck_tickets_status",
        "ck_tickets_source",
        "ck_tickets_impact",
        "ck_tickets_priority",
        "ck_tickets_title",
        "ck_tickets_body",
        "ck_tickets_labels",
        "ck_tickets_visible_needs_partner",
        "ck_tickets_shipped_url",
    ):
        op.execute(f"ALTER TABLE tickets DROP CONSTRAINT IF EXISTS {name}")
    op.execute(
        """
        UPDATE tickets SET
            category = coalesce(category,
                                CASE kind WHEN 'idea' THEN 'capability' ELSE 'help' END),
            need = coalesce(need, body),
            status = CASE
                WHEN status = 'new' THEN 'open'
                WHEN status IN ('in_progress', 'blocked', 'waiting_on_partner',
                                'under_review', 'planned') THEN 'pending'
                ELSE 'closed'
            END
        """
    )
    op.execute(
        """
        ALTER TABLE tickets
            DROP COLUMN kind, DROP COLUMN title, DROP COLUMN body, DROP COLUMN source,
            DROP COLUMN impact, DROP COLUMN priority, DROP COLUMN assignee_operator_id,
            DROP COLUMN labels, DROP COLUMN due_on, DROP COLUMN context,
            DROP COLUMN partner_visible, DROP COLUMN related_ticket_id,
            DROP COLUMN shipped_url, DROP COLUMN opened_by_name, DROP COLUMN response_due_at,
            DROP COLUMN first_response_at, DROP COLUMN status_changed_at,
            DROP COLUMN waiting_reminded_at, DROP COLUMN closed_at,
            DROP COLUMN attachments_purged_at, DROP COLUMN last_activity_at
        """
    )
    op.execute("ALTER TABLE tickets ALTER COLUMN status SET DEFAULT 'open'")
    op.execute(
        "ALTER TABLE tickets ADD CONSTRAINT ck_tickets_status "
        "CHECK (status IN ('open', 'pending', 'closed'))"
    )
    op.execute("ALTER TABLE tickets ALTER COLUMN need SET NOT NULL")
    op.execute("ALTER TABLE tickets ALTER COLUMN category SET NOT NULL")
    op.execute("ALTER TABLE tickets ALTER COLUMN partner_id SET NOT NULL")

"""Spec 100 — the all-bookings calendar of a client (calendario del centro).

- ``reservation_center_calendar``: at most one row per client, with the same
  columns and names as ``reservation_staff_calendars`` (0174, 0228), so the code
  that reads a connection serves both.
- ``reservation_center_events``: where the event of each booking is in that
  calendar. A table of its own, never a column of ``reservations``: the pass
  writes it in a short transaction apart (043, 12.18), and the composite key to
  ``reservations (tenant_id, id)`` keeps a reference inside its client.
- Both under forced RLS, like the staff calendars.
- One calendar is never both a professional's and the centre's (043, 12.4 as
  amended): a trigger on both tables, with an advisory lock on (client,
  calendar) against two choices at once. A row being disconnected does not count,
  as in ``uq_staff_calendars_calendar``.
- ``channel_signup_links`` gains the ``calendar_center`` channel: no professional
  nor agent, one live link per client. 0251's rule for staff links stays as it is.
- The audit sentences of the centre (requisito 9.4).

Revision ID: 0252_center_calendar
Revises: 0251_calendar_signup_links
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0252_center_calendar"
down_revision: str | Sequence[str] | None = "0251_calendar_signup_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_POLICY = "(tenant_id = (NULLIF(current_setting('app.tenant_id', true), ''))::uuid)"
_STATES = "('pending', 'connected', 'needs_reauth', 'disconnecting')"
TABLES = ("reservation_center_calendar", "reservation_center_events")

VOCABULARY: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "reservations.center_calendar_link_created",
        "clients",
        "info",
        "{actor} creó un enlace para conectar el calendario del centro de {client}.",
        "{actor} created a link to connect the all-bookings calendar of {client}.",
    ),
    (
        "reservations.center_calendar_link_revoked",
        "clients",
        "info",
        "{actor} anuló el enlace del calendario del centro de {client}.",
        "{actor} voided the all-bookings calendar link of {client}.",
    ),
    (
        "reservations.center_calendar_link_used",
        "clients",
        "info",
        "Se conectó el calendario del centro de {client} ({account}) con el enlace que se mandó.",
        "The all-bookings calendar of {client} ({account}) was connected with the link that was sent.",
    ),
    (
        "reservations.center_calendar_link_closed",
        "clients",
        "info",
        "{actor} conectó el calendario del centro ({account}) de {client} por otra vía: "
        "el enlace que estaba pendiente deja de servir.",
        "{actor} connected the all-bookings calendar ({account}) of {client} another way: "
        "the pending link stops working.",
    ),
    (
        "reservations.center_calendar_connected",
        "clients",
        "info",
        "{actor} conectó la cuenta de Google ({account}) del calendario del centro de {client}.",
        "{actor} connected the Google account ({account}) of the all-bookings calendar of {client}.",
    ),
    (
        "reservations.center_calendar_chosen",
        "clients",
        "info",
        "{actor} eligió el calendario del centro de {client}.",
        "{actor} chose the all-bookings calendar of {client}.",
    ),
    (
        "reservations.center_calendar_disconnected",
        "clients",
        "warning",
        "{actor} desconectó el calendario del centro ({account}) de {client}.",
        "{actor} disconnected the all-bookings calendar ({account}) of {client}.",
    ),
)

STATEMENTS = (
    f"""
    CREATE TABLE reservation_center_calendar (
        tenant_id uuid PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
        calendar_id varchar(255),
        calendar_name varchar(255),
        connection_id varchar(255),
        connection_user_id varchar(255),
        connection_status varchar(16) NOT NULL DEFAULT 'pending',
        status_since timestamptz NOT NULL DEFAULT now(),
        account_label varchar(255),
        previous_connection_id varchar(255),
        previous_user_id varchar(255),
        connection_started_by text,
        last_error varchar(200),
        last_sync_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_center_calendar_connection_status CHECK (connection_status IN {_STATES})
    )
    """,
    """
    CREATE TABLE reservation_center_events (
        tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        reservation_id uuid NOT NULL,
        calendar_id varchar(255) NOT NULL,
        event_id varchar(255) NOT NULL,
        fingerprint char(32) NOT NULL,
        written_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, reservation_id),
        CONSTRAINT fk_center_events_reservation FOREIGN KEY (tenant_id, reservation_id)
            REFERENCES reservations (tenant_id, id) ON DELETE CASCADE
    )
    """,
    # One calendar, one owner (043, 12.4 as amended by spec 100, 6.1). Runs under the
    # caller's RLS: it only ever sees rows of the same client, which is what it compares.
    """
    CREATE FUNCTION reservation_calendar_owner_check() RETURNS trigger
    LANGUAGE plpgsql SECURITY INVOKER AS $$
    DECLARE
        taken boolean;
    BEGIN
        IF NEW.calendar_id IS NULL OR NEW.connection_status = 'disconnecting' THEN
            RETURN NEW;
        END IF;
        PERFORM pg_advisory_xact_lock(
            hashtextextended(NEW.tenant_id::text || '|' || NEW.calendar_id, 0)
        );
        IF TG_TABLE_NAME = 'reservation_center_calendar' THEN
            SELECT EXISTS (
                SELECT 1 FROM reservation_staff_calendars
                WHERE tenant_id = NEW.tenant_id AND calendar_id = NEW.calendar_id
                  AND connection_status <> 'disconnecting'
            ) INTO taken;
        ELSE
            SELECT EXISTS (
                SELECT 1 FROM reservation_center_calendar
                WHERE tenant_id = NEW.tenant_id AND calendar_id = NEW.calendar_id
                  AND connection_status <> 'disconnecting'
            ) INTO taken;
        END IF;
        IF taken THEN
            RAISE EXCEPTION 'uq_reservation_calendar_owner: calendar % already has an owner',
                NEW.calendar_id
                USING ERRCODE = 'unique_violation',
                      CONSTRAINT = 'uq_reservation_calendar_owner';
        END IF;
        RETURN NEW;
    END
    $$
    """,
)


def _triggers(table: str) -> tuple[str, str]:
    return (
        f"CREATE TRIGGER trg_{table}_owner_insert BEFORE INSERT ON {table} "
        "FOR EACH ROW WHEN (NEW.calendar_id IS NOT NULL) "
        "EXECUTE FUNCTION reservation_calendar_owner_check()",
        # Only when the calendar changes, or a row leaves «disconnecting»: a pass that
        # rewrites the row without changing them takes no lock.
        f"CREATE TRIGGER trg_{table}_owner_update BEFORE UPDATE OF calendar_id, connection_status "
        f"ON {table} FOR EACH ROW WHEN (NEW.calendar_id IS NOT NULL AND "
        "(NEW.calendar_id IS DISTINCT FROM OLD.calendar_id OR "
        "(OLD.connection_status = 'disconnecting' AND NEW.connection_status <> 'disconnecting'))) "
        "EXECUTE FUNCTION reservation_calendar_owner_check()",
    )


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            f"USING {_POLICY} WITH CHECK {_POLICY}"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO nexus_app")
    for table in ("reservation_center_calendar", "reservation_staff_calendars"):
        for trigger in _triggers(table):
            op.execute(trigger)
    op.execute(
        """
        ALTER TABLE channel_signup_links
            DROP CONSTRAINT ck_channel_signup_links_channel,
            ADD CONSTRAINT ck_channel_signup_links_channel CHECK (
                channel IN ('whatsapp', 'instagram', 'messenger', 'calendar', 'calendar_center')
            ),
            DROP CONSTRAINT ck_channel_signup_links_mode_per_channel,
            ADD CONSTRAINT ck_channel_signup_links_mode_per_channel CHECK (
                (channel = 'whatsapp' AND mode IN ('coexistence', 'cloud_api', 'whatsapp_login'))
                OR (channel IN ('instagram', 'messenger') AND mode = 'meta_login')
                OR (channel IN ('calendar', 'calendar_center') AND mode = 'google_calendar')
            ),
            ADD CONSTRAINT ck_channel_signup_links_center CHECK (
                channel <> 'calendar_center' OR (staff_id IS NULL AND agent_id IS NULL)
            )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_channel_signup_links_one_live_center "
        "ON channel_signup_links (tenant_id) "
        "WHERE channel = 'calendar_center' AND consumed_at IS NULL AND revoked_at IS NULL"
    )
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
    op.execute("DELETE FROM channel_signup_links WHERE channel = 'calendar_center'")
    op.execute("DROP INDEX IF EXISTS uq_channel_signup_links_one_live_center")
    op.execute(
        """
        ALTER TABLE channel_signup_links
            DROP CONSTRAINT IF EXISTS ck_channel_signup_links_center,
            DROP CONSTRAINT ck_channel_signup_links_mode_per_channel,
            ADD CONSTRAINT ck_channel_signup_links_mode_per_channel CHECK (
                (channel = 'whatsapp' AND mode IN ('coexistence', 'cloud_api', 'whatsapp_login'))
                OR (channel IN ('instagram', 'messenger') AND mode = 'meta_login')
                OR (channel = 'calendar' AND mode = 'google_calendar')
            ),
            DROP CONSTRAINT ck_channel_signup_links_channel,
            ADD CONSTRAINT ck_channel_signup_links_channel CHECK (
                channel IN ('whatsapp', 'instagram', 'messenger', 'calendar')
            )
        """
    )
    for table in ("reservation_center_calendar", "reservation_staff_calendars"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_owner_insert ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_owner_update ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reservation_calendar_owner_check()")
    op.execute("DROP TABLE IF EXISTS reservation_center_events")
    op.execute("DROP TABLE IF EXISTS reservation_center_calendar")

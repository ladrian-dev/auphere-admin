"""Spec 097: the owner link also connects a professional's calendar.

``channel_signup_links`` (spec 040, 0160; agent in 0191; Instagram and
Messenger in 0244) gains a destination: the Google Calendar of one
professional of the client (``reservation_staff``). The partner or the client
copies the link and sends it; the professional opens it within 7 days.

- ``channel`` admits ``calendar`` and ``mode`` admits ``google_calendar``,
  which ``ck_channel_signup_links_mode_per_channel`` ties to it alone.
- ``staff_id`` names the professional, with the composite key
  ``(tenant_id, staff_id)`` → ``reservation_staff (tenant_id, id)``: a link
  cannot point at a professional of another client (isolation guarantee 1).
- ``ck_channel_signup_links_calendar_staff``: a calendar link has a
  professional and no agent; a channel link has no professional.
- ``uq_channel_signup_links_one_live_calendar``: one live link per
  professional. Like 0191's, it cannot test ``now()``: whoever mints puts the
  expired ones away first.

The table keeps no RLS, on purpose (0160): the public page only knows the
token. What is done with a link runs under its client's tenant scope.

``reservation_staff_calendars.connection_started_by`` says who started the
connection in course (``link:<id>``, ``client:<email>``, ``console:<email>``).
The page of a link lists and chooses calendars only for the connection that
link started (decision 4: the partner never sees nor chooses another account's
calendars); a voided link's authorization is let go on the next pass; and the
trail says who really connected when a link closes another way (10.2).

The audit sentences of what spec 097 writes: the link used (with the account
that came in), and the partner's and the client's changes to the team, the
settings and the blocks (requisito 10). Without them the console shows the rows
as code (``test_console_audit_words``).

The downgrade drops the calendar links first (0244's CHECKs would refuse
them) and restores 0244's constraints.

Revision ID: 0251_calendar_signup_links
Revises: 0250_client_partner_move
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0251_calendar_signup_links"
down_revision: str | Sequence[str] | None = "0250_client_partner_move"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VOCABULARY: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "reservations.calendar_link_created",
        "clients",
        "info",
        "{actor} creó un enlace para que {staff} conecte su calendario de Google en {client}.",
        "{actor} created a link for {staff} to connect their Google calendar at {client}.",
    ),
    (
        "reservations.calendar_link_revoked",
        "clients",
        "info",
        "{actor} anuló el enlace del calendario de {staff} en {client}.",
        "{actor} revoked the calendar link of {staff} at {client}.",
    ),
    (
        "reservations.calendar_link_used",
        "clients",
        "info",
        "{staff} conectó su calendario de Google ({account}) en {client} con el enlace que recibió.",
        "{staff} connected their Google calendar ({account}) at {client} with the link they got.",
    ),
    (
        "reservations.calendar_link_closed",
        "clients",
        "info",
        "{actor} conectó el calendario de {staff} ({account}) en {client} por otra vía: "
        "el enlace que tenía pendiente deja de servir.",
        "{actor} connected the calendar of {staff} ({account}) at {client} another way: "
        "the link they had pending no longer works.",
    ),
    (
        "reservations.staff_created",
        "clients",
        "info",
        "{actor} dio de alta a {staff} en el equipo de {client}.",
        "{actor} added {staff} to the team of {client}.",
    ),
    (
        "reservations.staff_updated",
        "clients",
        "info",
        "{actor} cambió los datos de {staff} en el equipo de {client}.",
        "{actor} changed the details of {staff} in the team of {client}.",
    ),
    (
        "reservations.staff_archived",
        "clients",
        "warning",
        "{actor} archivó a {staff} del equipo de {client}.",
        "{actor} archived {staff} from the team of {client}.",
    ),
    (
        "reservations.settings_changed",
        "clients",
        "info",
        "{actor} cambió los ajustes de Reservas de {client}.",
        "{actor} changed the Reservations settings of {client}.",
    ),
    (
        "reservations.block_created",
        "clients",
        "info",
        "{actor} bloqueó horas de Reservas en {client}.",
        "{actor} blocked hours of Reservations at {client}.",
    ),
    (
        "reservations.block_removed",
        "clients",
        "info",
        "{actor} quitó un bloqueo de Reservas en {client}.",
        "{actor} removed a block of Reservations at {client}.",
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
    op.execute(
        """
        ALTER TABLE channel_signup_links
            ADD COLUMN staff_id UUID,
            ADD CONSTRAINT fk_channel_signup_links_staff
                FOREIGN KEY (tenant_id, staff_id)
                REFERENCES reservation_staff (tenant_id, id) ON DELETE CASCADE,
            DROP CONSTRAINT ck_channel_signup_links_channel,
            ADD CONSTRAINT ck_channel_signup_links_channel CHECK (
                channel IN ('whatsapp', 'instagram', 'messenger', 'calendar')
            ),
            DROP CONSTRAINT ck_channel_signup_links_mode,
            ADD CONSTRAINT ck_channel_signup_links_mode CHECK (
                mode IN (
                    'coexistence', 'cloud_api', 'whatsapp_login', 'meta_login', 'google_calendar'
                )
            ),
            DROP CONSTRAINT ck_channel_signup_links_mode_per_channel,
            ADD CONSTRAINT ck_channel_signup_links_mode_per_channel CHECK (
                (channel = 'whatsapp' AND mode IN ('coexistence', 'cloud_api', 'whatsapp_login'))
                OR (channel IN ('instagram', 'messenger') AND mode = 'meta_login')
                OR (channel = 'calendar' AND mode = 'google_calendar')
            ),
            ADD CONSTRAINT ck_channel_signup_links_calendar_staff CHECK (
                (channel = 'calendar') = (staff_id IS NOT NULL)
                AND (channel <> 'calendar' OR agent_id IS NULL)
            )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_channel_signup_links_one_live_calendar "
        "ON channel_signup_links (tenant_id, staff_id) "
        "WHERE consumed_at IS NULL AND revoked_at IS NULL AND staff_id IS NOT NULL"
    )
    op.execute("ALTER TABLE reservation_staff_calendars ADD COLUMN connection_started_by TEXT")


def downgrade() -> None:
    bind = op.get_bind()
    for action, *_ in VOCABULARY:
        bind.execute(
            sa.text("DELETE FROM console_audit_vocabulary WHERE action = :a"), {"a": action}
        )
    op.execute(
        "ALTER TABLE reservation_staff_calendars DROP COLUMN IF EXISTS connection_started_by"
    )
    op.execute("DELETE FROM channel_signup_links WHERE channel = 'calendar'")
    op.execute("DROP INDEX IF EXISTS uq_channel_signup_links_one_live_calendar")
    op.execute(
        """
        ALTER TABLE channel_signup_links
            DROP CONSTRAINT IF EXISTS ck_channel_signup_links_calendar_staff,
            DROP CONSTRAINT ck_channel_signup_links_mode_per_channel,
            ADD CONSTRAINT ck_channel_signup_links_mode_per_channel CHECK (
                (channel = 'whatsapp' AND mode IN ('coexistence', 'cloud_api', 'whatsapp_login'))
                OR (channel IN ('instagram', 'messenger') AND mode = 'meta_login')
            ),
            DROP CONSTRAINT ck_channel_signup_links_mode,
            ADD CONSTRAINT ck_channel_signup_links_mode CHECK (
                mode IN ('coexistence', 'cloud_api', 'whatsapp_login', 'meta_login')
            ),
            DROP CONSTRAINT ck_channel_signup_links_channel,
            ADD CONSTRAINT ck_channel_signup_links_channel CHECK (
                channel IN ('whatsapp', 'instagram', 'messenger')
            ),
            DROP CONSTRAINT IF EXISTS fk_channel_signup_links_staff,
            DROP COLUMN IF EXISTS staff_id
        """
    )

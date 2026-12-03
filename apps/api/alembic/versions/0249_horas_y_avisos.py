"""Horas del negocio y recordatorios configurables — spec 091 (T040, y la columna de T076).

``specs/091-horas-y-recordatorios/data-model.md`` §1, §2, §3 y §4b:

1. ``reservation_settings`` gana los dos avisos y la franja sin avisos:
   ``first_notice_enabled`` / ``first_notice_hours`` (de 12 a 72, 24),
   ``second_notice_enabled`` / ``second_notice_hours`` (de 2 a 12, 6, apagado) y
   ``quiet_from_hour`` (de 18 a 23, 21) / ``quiet_until_hour`` (de 5 a 11, 8), con sus
   CHECK y ``second_notice_hours < first_notice_hours``. La API rechaza antes con
   422; el CHECK es la red.
2. ``reservation_outbox`` gana ``notice`` (1 o 2), ``for_starts_at`` y ``send_at``.
   Van los tres juntos o ninguno: una fila de aviso sin ``send_at`` no deja al
   remitente decidir si llega tarde (research D11, paso 7).
3. ``ck_reservation_events_kind`` admite ``notice_skipped``.
4. ``business_profiles.time_format`` (``'12h'``, ``'24h'`` o ``NULL``, que es
   «Según el país»).

No inserta ni cambia filas y no añade ninguna FK. Las filas que ya existen toman
los valores por defecto de la base (5.11): el primer aviso a 24 h, el segundo
apagado, la franja de 21 a 8 y la ficha «Según el país». Las claves de antes
(``ask:{id}:auto``, ``reminder:{id}``) se quedan como están (5.12).

La bajada quita las columnas y sus CHECK, y devuelve el CHECK del historial a la
lista de la 0172. Las decisiones de no enviar (``notice_skipped``) vuelven como
``notify_failed``, que es lo que el código de antes escribía al saltarse un aviso,
con su ``data`` intacto: ninguna fila se pierde.

Revision ID: 0249_horas_y_avisos
Revises: 0247_amigable_cobro_v2
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0249_horas_y_avisos"
down_revision: str | Sequence[str] | None = "0247_amigable_cobro_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Los tipos de la 0172, congelados: la migración no lee el modelo, que seguirá cambiando.
EVENT_KINDS_BEFORE: tuple[str, ...] = (
    "created",
    "confirmed",
    "confirmation_requested",
    "reminder_sent",
    "replied_yes",
    "replied_no",
    "moved",
    "cancelled",
    "arrived",
    "noshow",
    "undone",
    "done",
    "waitlist_joined",
    "waitlist_accepted",
    "notified",
    "notify_failed",
    "released",
)
EVENT_KINDS: tuple[str, ...] = (*EVENT_KINDS_BEFORE, "notice_skipped")

_EVENTS_CHECK = "ck_reservation_events_kind"

#: ``data-model.md`` §1. Las filas que ya existen toman el ``DEFAULT``.
_SETTINGS_COLUMNS: tuple[tuple[str, str], ...] = (
    ("first_notice_enabled", "boolean NOT NULL DEFAULT true"),
    ("first_notice_hours", "smallint NOT NULL DEFAULT 24"),
    ("second_notice_enabled", "boolean NOT NULL DEFAULT false"),
    ("second_notice_hours", "smallint NOT NULL DEFAULT 6"),
    ("quiet_from_hour", "smallint NOT NULL DEFAULT 21"),
    ("quiet_until_hour", "smallint NOT NULL DEFAULT 8"),
)
_SETTINGS_CHECKS: tuple[tuple[str, str], ...] = (
    ("ck_reservation_settings_first_hours", "first_notice_hours BETWEEN 12 AND 72"),
    ("ck_reservation_settings_second_hours", "second_notice_hours BETWEEN 2 AND 12"),
    ("ck_reservation_settings_second_before_first", "second_notice_hours < first_notice_hours"),
    ("ck_reservation_settings_quiet_from", "quiet_from_hour BETWEEN 18 AND 23"),
    ("ck_reservation_settings_quiet_until", "quiet_until_hour BETWEEN 5 AND 11"),
)

#: ``data-model.md`` §2.
_OUTBOX_COLUMNS: tuple[tuple[str, str], ...] = (
    ("notice", "smallint"),
    ("for_starts_at", "timestamptz"),
    ("send_at", "timestamptz"),
)
_OUTBOX_CHECKS: tuple[tuple[str, str], ...] = (
    ("ck_reservation_outbox_notice", "notice IS NULL OR notice IN (1, 2)"),
    ("ck_reservation_outbox_for_starts_at", "(notice IS NULL) = (for_starts_at IS NULL)"),
    ("ck_reservation_outbox_send_at", "(notice IS NULL) = (send_at IS NULL)"),
)

#: ``data-model.md`` §4b.
_PROFILE_CHECK = (
    "ck_business_profiles_time_format",
    "time_format IS NULL OR time_format IN ('12h','24h')",
)

#: Lo que espera un ``ALTER`` por su candado: con una transacción larga abierta sobre la
#: cola o el historial, mejor fallar el despliegue que dejar en cola a los avisos detrás.
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _add_columns(table: str, columns: tuple[tuple[str, str], ...]) -> None:
    adds = ", ".join(f"ADD COLUMN {name} {ddl}" for name, ddl in columns)
    op.execute(f"ALTER TABLE {table} {adds}")


def _drop_columns(table: str, columns: tuple[tuple[str, str], ...]) -> None:
    drops = ", ".join(f"DROP COLUMN IF EXISTS {name}" for name, _ in columns)
    op.execute(f"ALTER TABLE {table} {drops}")


def _add_checks(table: str, checks: tuple[tuple[str, str], ...]) -> None:
    for name, expr in checks:
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expr}) NOT VALID")


def _drop_checks(table: str, checks: tuple[tuple[str, str], ...]) -> None:
    for name, _ in checks:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")


def _events_kind(values: Sequence[str]) -> None:
    op.execute(f"ALTER TABLE reservation_events DROP CONSTRAINT IF EXISTS {_EVENTS_CHECK}")
    op.execute(
        f"ALTER TABLE reservation_events ADD CONSTRAINT {_EVENTS_CHECK} "
        f"CHECK (kind IN ({_in(values)})) NOT VALID"
    )


def _validate(validations: Sequence[tuple[str, str]]) -> None:
    """Como en la 0229: ``env.py`` corre las migraciones en una transacción, y un
    ``VALIDATE`` dentro de ella mantiene el candado del ``ADD CONSTRAINT`` hasta el
    final. Fuera de ella, la comprobación de las filas que ya hay no bloquea las
    escrituras de la cola ni del historial."""
    with op.get_context().autocommit_block():
        for table, name in validations:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)

    _add_columns("reservation_settings", _SETTINGS_COLUMNS)
    _add_checks("reservation_settings", _SETTINGS_CHECKS)

    _add_columns("reservation_outbox", _OUTBOX_COLUMNS)
    _add_checks("reservation_outbox", _OUTBOX_CHECKS)

    _events_kind(EVENT_KINDS)

    op.execute("ALTER TABLE business_profiles ADD COLUMN time_format varchar(3)")
    _add_checks("business_profiles", (_PROFILE_CHECK,))

    _validate(
        [
            *(("reservation_settings", name) for name, _ in _SETTINGS_CHECKS),
            *(("reservation_outbox", name) for name, _ in _OUTBOX_CHECKS),
            ("reservation_events", _EVENTS_CHECK),
            ("business_profiles", _PROFILE_CHECK[0]),
        ]
    )


def downgrade() -> None:
    # El historial no pierde filas: la decisión de no enviar vuelve como el
    # ``notify_failed`` que el código de antes dejaba al saltarse un aviso.
    op.execute(
        "DO $$ BEGIN "
        "SET LOCAL row_security = off; "
        "UPDATE reservation_events SET kind = 'notify_failed' WHERE kind = 'notice_skipped'; "
        "END $$"
    )
    op.execute(LOCK_TIMEOUT)

    _drop_checks("business_profiles", (_PROFILE_CHECK,))
    op.execute("ALTER TABLE business_profiles DROP COLUMN IF EXISTS time_format")

    _events_kind(EVENT_KINDS_BEFORE)

    _drop_checks("reservation_outbox", _OUTBOX_CHECKS)
    _drop_columns("reservation_outbox", _OUTBOX_COLUMNS)

    _drop_checks("reservation_settings", _SETTINGS_CHECKS)
    _drop_columns("reservation_settings", _SETTINGS_COLUMNS)

    _validate([("reservation_events", _EVENTS_CHECK)])

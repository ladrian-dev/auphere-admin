"""Spec 091 T039 — la migración 0249: los dos avisos, la franja sin avisos y el formato de hora.

Lo que añade (``specs/091-horas-y-recordatorios/data-model.md`` §1, §2, §3 y §4b):

- ``reservation_settings`` gana el primer y el segundo aviso con sus horas y la
  franja sin avisos, con sus CHECK de márgenes y ``second < first``;
- ``reservation_outbox`` gana ``notice``, ``for_starts_at`` y ``send_at``, que
  van juntos o no van;
- ``ck_reservation_events_kind`` admite ``notice_skipped``;
- ``business_profiles.time_format`` (``NULL`` es «Según el país»).

No inserta ni cambia filas al subir: las que ya hay quedan con los valores por
defecto (5.11). La bajada vuelve atrás sin perder filas, también con filas que
ya usan lo nuevo.

Corre en su propio proceso de Alembic y deja la base en head pase lo que pase.
"""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import TEST_DB_URL

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_API = Path(__file__).resolve().parents[2]
_BEFORE = "0247_amigable_cobro_v2"
_AFTER = "0249_horas_y_avisos"

#: Lo que admite ``ck_reservation_events_kind`` desde la 0172, tal cual.
_KINDS_BEFORE: tuple[str, ...] = (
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

_SETTINGS_COLUMNS = (
    "first_notice_enabled",
    "first_notice_hours",
    "second_notice_enabled",
    "second_notice_hours",
    "quiet_from_hour",
    "quiet_until_hour",
)
_OUTBOX_COLUMNS = ("notice", "for_starts_at", "send_at")

_SETTINGS_CHECKS = {
    "ck_reservation_settings_first_hours",
    "ck_reservation_settings_second_hours",
    "ck_reservation_settings_second_before_first",
    "ck_reservation_settings_quiet_from",
    "ck_reservation_settings_quiet_until",
}
_OUTBOX_CHECKS = {
    "ck_reservation_outbox_notice",
    "ck_reservation_outbox_for_starts_at",
    "ck_reservation_outbox_send_at",
}
_PROFILE_CHECK = "ck_business_profiles_time_format"


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "--frozen", "alembic", *args],
        cwd=_API,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def at_head_afterwards() -> Any:
    yield
    _alembic("upgrade", "head")


async def _exec(sql: str, **params: Any) -> list[Any]:
    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(sa.text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        await engine.dispose()


async def _columns(table: str, names: tuple[str, ...]) -> dict[str, tuple[Any, ...]]:
    rows = await _exec(
        """
        SELECT column_name, data_type, is_nullable, column_default, character_maximum_length
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = :t AND column_name = ANY(:c)
        """,
        t=table,
        c=list(names),
    )
    return {r[0]: tuple(r[1:]) for r in rows}


async def _checks(table: str) -> dict[str, str]:
    rows = await _exec(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE contype = 'c' AND conrelid = CAST(:t AS regclass)",
        t=table,
    )
    return {r[0]: r[1] for r in rows}


def _kinds_in(definition: str) -> list[str]:
    return re.findall(r"'([a-z_]+)'", definition)


async def _tenant() -> uuid.UUID:
    tid = uuid.uuid4()
    await _exec(
        "INSERT INTO tenants (id, name, slug, plan, status) VALUES (:i, 'T', :s, 'pro', 'active')",
        i=tid,
        s=f"m091-{tid.hex[:10]}",
    )
    return tid


async def _world() -> dict[str, Any]:
    """Un negocio de Aforo con sus ajustes, su ficha, una reserva, su aviso de
    antes (``reminder:{id}``) y su evento ``created``, escritos solo con las
    columnas que existían antes de la 0249."""
    tid = await _tenant()
    rid = uuid.uuid4()
    await _exec(
        "INSERT INTO reservation_settings (tenant_id, mode, capacity_kind) "
        "VALUES (:t, 'capacity', 'restaurant')",
        t=tid,
    )
    await _exec(
        "INSERT INTO business_profiles (tenant_id, niche, timezone) "
        "VALUES (:t, 'Restaurante', 'America/Santiago')",
        t=tid,
    )
    await _exec(
        "INSERT INTO reservations (id, tenant_id, mode, status, starts_at, ends_at, origin, "
        "channel, created_by_kind) VALUES (:i, :t, 'capacity', 'pending', "
        "now() + interval '1 day', now() + interval '1 day 2 hours', 'person', 'phone', 'person')",
        i=rid,
        t=tid,
    )
    await _exec(
        "INSERT INTO reservation_outbox (tenant_id, reservation_id, kind, dedupe_key) "
        "VALUES (:t, :r, 'reminder', :k)",
        t=tid,
        r=rid,
        k=f"reminder:{rid}",
    )
    await _exec(
        "INSERT INTO reservation_events (tenant_id, reservation_id, kind, actor_kind) "
        "VALUES (:t, :r, 'created', 'person')",
        t=tid,
        r=rid,
    )
    return {"tenant": tid, "reservation": rid}


async def _counts(tid: uuid.UUID) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in (
        "reservation_settings",
        "reservations",
        "reservation_outbox",
        "reservation_events",
        "business_profiles",
    ):
        ((n,),) = await _exec(f"SELECT count(*) FROM {table} WHERE tenant_id = :t", t=tid)
        out[table] = n
    return out


async def test_0249_leaves_a_single_head() -> None:
    # Sin nombre de cabeza: la siguiente migración no debe poner esta prueba en rojo.
    heads = _alembic("heads")
    assert heads.returncode == 0, heads.stderr
    lines = [line for line in heads.stdout.splitlines() if line.strip()]
    assert len(lines) == 1 and lines[0].endswith("(head)"), lines
    history = _alembic("history", "-r", f"{_BEFORE}:{_AFTER}")
    assert history.returncode == 0, history.stderr
    assert f"{_BEFORE} -> {_AFTER}" in history.stdout


async def test_0249_upgrade_leaves_existing_rows_with_the_defaults(
    db_session: Any, at_head_afterwards: Any
) -> None:
    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr
    w = await _world()
    before = await _counts(w["tenant"])

    up = _alembic("upgrade", _AFTER)
    assert up.returncode == 0, up.stderr

    # 5.11: el primero a 24 h, el segundo apagado (6 h) y la franja de 21 a 8.
    rows = await _exec(
        f"SELECT {', '.join(_SETTINGS_COLUMNS)} FROM reservation_settings WHERE tenant_id = :t",
        t=w["tenant"],
    )
    assert rows == [(True, 24, False, 6, 21, 8)]

    # La fila de la cola no cambia: sin aviso, sin hora, la misma clave y el mismo estado.
    outbox = await _exec(
        "SELECT notice, for_starts_at, send_at, dedupe_key, status FROM reservation_outbox "
        "WHERE tenant_id = :t",
        t=w["tenant"],
    )
    assert outbox == [(None, None, None, f"reminder:{w['reservation']}", "pending")]

    # La ficha queda «Según el país»: el despliegue no elige por nadie.
    assert await _exec(
        "SELECT time_format FROM business_profiles WHERE tenant_id = :t", t=w["tenant"]
    ) == [(None,)]

    # No inserta ni borra filas.
    assert await _counts(w["tenant"]) == before


async def test_0249_column_shapes() -> None:
    settings = await _columns("reservation_settings", _SETTINGS_COLUMNS)
    assert {k: v[:3] for k, v in settings.items()} == {
        "first_notice_enabled": ("boolean", "NO", "true"),
        "first_notice_hours": ("smallint", "NO", "24"),
        "second_notice_enabled": ("boolean", "NO", "false"),
        "second_notice_hours": ("smallint", "NO", "6"),
        "quiet_from_hour": ("smallint", "NO", "21"),
        "quiet_until_hour": ("smallint", "NO", "8"),
    }

    outbox = await _columns("reservation_outbox", _OUTBOX_COLUMNS)
    assert {k: v[:3] for k, v in outbox.items()} == {
        "notice": ("smallint", "YES", None),
        "for_starts_at": ("timestamp with time zone", "YES", None),
        "send_at": ("timestamp with time zone", "YES", None),
    }

    profile = await _columns("business_profiles", ("time_format",))
    assert profile == {"time_format": ("character varying", "YES", None, 3)}


async def test_0249_no_foreign_keys_on_the_new_columns() -> None:
    rows = await _exec(
        """
        SELECT c.conrelid::regclass::text, a.attname
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.contype = 'f'
          AND c.conrelid::regclass::text IN ('reservation_settings', 'reservation_outbox',
                                             'business_profiles')
        """
    )
    new = set(_SETTINGS_COLUMNS) | set(_OUTBOX_COLUMNS) | {"time_format"}
    assert not {col for _, col in rows} & new


@pytest.mark.parametrize(
    ("values", "check"),
    [
        ({"first_notice_hours": 11}, "ck_reservation_settings_first_hours"),
        ({"first_notice_hours": 73}, "ck_reservation_settings_first_hours"),
        ({"second_notice_hours": 13}, "ck_reservation_settings_second_hours"),
        ({"second_notice_hours": 1}, "ck_reservation_settings_second_hours"),
        # El único par que cabe en los dos márgenes y no cumple ``second < first``.
        (
            {"first_notice_hours": 12, "second_notice_hours": 12},
            "ck_reservation_settings_second_before_first",
        ),
        ({"quiet_from_hour": 17}, "ck_reservation_settings_quiet_from"),
        ({"quiet_from_hour": 24}, "ck_reservation_settings_quiet_from"),
        ({"quiet_until_hour": 12}, "ck_reservation_settings_quiet_until"),
        ({"quiet_until_hour": 4}, "ck_reservation_settings_quiet_until"),
    ],
)
async def test_0249_settings_checks_reject(
    db_session: Any, values: dict[str, int], check: str
) -> None:
    tid = await _tenant()
    cols = ", ".join(values)
    binds = ", ".join(f":{c}" for c in values)
    with pytest.raises(IntegrityError) as exc:
        await _exec(
            f"INSERT INTO reservation_settings (tenant_id, mode, {cols}) "
            f"VALUES (:t, 'services', {binds})",
            t=tid,
            **values,
        )
    assert check in str(exc.value)


@pytest.mark.parametrize(
    "values",
    [
        {
            "first_notice_hours": 12,
            "second_notice_hours": 11,
            "quiet_from_hour": 18,
            "quiet_until_hour": 5,
        },
        {
            "first_notice_hours": 72,
            "second_notice_hours": 12,
            "quiet_from_hour": 23,
            "quiet_until_hour": 11,
        },
        {"first_notice_hours": 13, "second_notice_hours": 2},
    ],
)
async def test_0249_settings_checks_accept_the_edges(
    db_session: Any, values: dict[str, int]
) -> None:
    tid = await _tenant()
    cols = ", ".join(values)
    binds = ", ".join(f":{c}" for c in values)
    await _exec(
        f"INSERT INTO reservation_settings (tenant_id, mode, {cols}) "
        f"VALUES (:t, 'services', {binds})",
        t=tid,
        **values,
    )
    ((n,),) = await _exec("SELECT count(*) FROM reservation_settings WHERE tenant_id = :t", t=tid)
    assert n == 1


async def test_0249_the_new_checks_are_there_and_validated() -> None:
    rows = await _exec(
        "SELECT conname, convalidated FROM pg_constraint WHERE contype = 'c' AND conname = ANY(:n)",
        n=[*_SETTINGS_CHECKS, *_OUTBOX_CHECKS, _PROFILE_CHECK, "ck_reservation_events_kind"],
    )
    assert dict(rows) == {
        name: True
        for name in (
            *_SETTINGS_CHECKS,
            *_OUTBOX_CHECKS,
            _PROFILE_CHECK,
            "ck_reservation_events_kind",
        )
    }


async def test_0249_events_check_takes_notice_skipped_and_keeps_the_rest(db_session: Any) -> None:
    from nexus_api.db.models.reservation import EVENT_KINDS

    definition = (await _checks("reservation_events"))["ck_reservation_events_kind"]
    kinds = _kinds_in(definition)
    # Ni uno de menos (rompería las escrituras de hoy) ni uno repetido, y lo mismo
    # que dice el modelo.
    assert {*_KINDS_BEFORE, "notice_skipped"} <= set(kinds)
    assert len(kinds) == len(set(kinds))
    assert sorted(EVENT_KINDS) == sorted(kinds)

    w = await _world()
    await _exec(
        "INSERT INTO reservation_events (tenant_id, reservation_id, kind, actor_kind, data) "
        "VALUES (:t, :r, 'notice_skipped', 'system', CAST(:d AS jsonb))",
        t=w["tenant"],
        r=w["reservation"],
        d=json.dumps({"notice": 1, "why": "night"}),
    )
    with pytest.raises(IntegrityError) as exc:
        await _exec(
            "INSERT INTO reservation_events (tenant_id, reservation_id, kind, actor_kind) "
            "VALUES (:t, :r, 'notice_whatever', 'system')",
            t=w["tenant"],
            r=w["reservation"],
        )
    assert "ck_reservation_events_kind" in str(exc.value)


async def _outbox(w: dict[str, Any], key: str, **values: Any) -> None:
    cols = "".join(f", {c}" for c in values)
    binds = "".join(f", :{c}" for c in values)
    await _exec(
        f"INSERT INTO reservation_outbox (tenant_id, reservation_id, kind, dedupe_key{cols}) "
        f"VALUES (:t, :r, 'reminder', :k{binds})",
        t=w["tenant"],
        r=w["reservation"],
        k=key,
        **values,
    )


async def test_0249_outbox_notice_goes_with_its_hours(db_session: Any) -> None:
    w = await _world()
    ((starts_at,),) = await _exec(
        "SELECT starts_at FROM reservations WHERE id = :r", r=w["reservation"]
    )
    send_at = starts_at - timedelta(hours=24)
    epoch = int(starts_at.timestamp())

    # Los tres juntos entran, con los dos avisos.
    await _outbox(
        w, f"notice1:{w['reservation']}:{epoch}", notice=1, for_starts_at=starts_at, send_at=send_at
    )
    await _outbox(
        w, f"notice2:{w['reservation']}:{epoch}", notice=2, for_starts_at=starts_at, send_at=send_at
    )

    bad: list[tuple[dict[str, Any], str]] = [
        (
            {"notice": 3, "for_starts_at": starts_at, "send_at": send_at},
            "ck_reservation_outbox_notice",
        ),
        (
            {"notice": 0, "for_starts_at": starts_at, "send_at": send_at},
            "ck_reservation_outbox_notice",
        ),
        # Un aviso sin ``send_at`` no entra (el remitente no sabría si llega tarde).
        ({"notice": 1, "for_starts_at": starts_at}, "ck_reservation_outbox_send_at"),
        ({"notice": 1, "send_at": send_at}, "ck_reservation_outbox_for_starts_at"),
        ({"send_at": send_at}, "ck_reservation_outbox_send_at"),
        ({"for_starts_at": starts_at}, "ck_reservation_outbox_for_starts_at"),
    ]
    for n, (values, check) in enumerate(bad):
        with pytest.raises(IntegrityError) as exc:
            await _outbox(w, f"bad:{n}:{w['reservation']}", **values)
        assert check in str(exc.value), (values, str(exc.value))


async def test_0249_time_format(db_session: Any) -> None:
    for value in ("12h", "24h", None):
        tid = await _tenant()
        await _exec(
            "INSERT INTO business_profiles (tenant_id, niche, timezone, time_format) "
            "VALUES (:t, 'Barbería', 'America/Caracas', :f)",
            t=tid,
            f=value,
        )
    tid = await _tenant()
    with pytest.raises(IntegrityError) as exc:
        await _exec(
            "INSERT INTO business_profiles (tenant_id, niche, timezone, time_format) "
            "VALUES (:t, 'Barbería', 'America/Caracas', '13h')",
            t=tid,
        )
    assert _PROFILE_CHECK in str(exc.value)


async def test_0249_downgrade_keeps_every_row(db_session: Any, at_head_afterwards: Any) -> None:
    w = await _world()
    rid = w["reservation"]
    ((starts_at,),) = await _exec("SELECT starts_at FROM reservations WHERE id = :r", r=rid)
    # Filas que ya usan todo lo nuevo: sin ellas, una bajada rota pasaría igual.
    await _exec(
        "UPDATE reservation_settings SET first_notice_hours = 48, second_notice_enabled = true, "
        "second_notice_hours = 3, quiet_from_hour = 22, quiet_until_hour = 7 WHERE tenant_id = :t",
        t=w["tenant"],
    )
    await _exec(
        "UPDATE business_profiles SET time_format = '12h' WHERE tenant_id = :t", t=w["tenant"]
    )
    await _outbox(
        w,
        f"notice2:{rid}:{int(starts_at.timestamp())}",
        notice=2,
        for_starts_at=starts_at,
        send_at=starts_at - timedelta(hours=3),
    )
    await _exec(
        "INSERT INTO reservation_events (tenant_id, reservation_id, kind, actor_kind, data) "
        "VALUES (:t, :r, 'notice_skipped', 'system', CAST(:d AS jsonb))",
        t=w["tenant"],
        r=rid,
        d=json.dumps({"notice": 1, "why": "night"}),
    )
    before = await _counts(w["tenant"])

    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr

    assert await _counts(w["tenant"]) == before
    assert await _columns("reservation_settings", _SETTINGS_COLUMNS) == {}
    assert await _columns("reservation_outbox", _OUTBOX_COLUMNS) == {}
    assert await _columns("business_profiles", ("time_format",)) == {}
    for table, names in (
        ("reservation_settings", _SETTINGS_CHECKS),
        ("reservation_outbox", _OUTBOX_CHECKS),
        ("business_profiles", {_PROFILE_CHECK}),
    ):
        assert not set(await _checks(table)) & names, table

    # El CHECK vuelve a la lista de la 0172, validado.
    events_checks = await _checks("reservation_events")
    assert sorted(_kinds_in(events_checks["ck_reservation_events_kind"])) == sorted(_KINDS_BEFORE)
    assert await _exec(
        "SELECT convalidated FROM pg_constraint WHERE conname = 'ck_reservation_events_kind'"
    ) == [(True,)]

    # Una decisión de no enviar vuelve como lo que el código de antes escribía al
    # saltarse un aviso (``notify_failed``), con su ``data`` intacto.
    kinds = await _exec(
        "SELECT kind, data FROM reservation_events WHERE tenant_id = :t ORDER BY kind",
        t=w["tenant"],
    )
    assert kinds == [("created", {}), ("notify_failed", {"notice": 1, "why": "night"})]

    # Y vuelve a subir sin restos.
    up = _alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert await _counts(w["tenant"]) == before


async def test_0249_the_models_say_what_the_base_says() -> None:
    from nexus_api.db.models import reservation
    from nexus_api.db.models.business import BusinessProfile

    assert reservation.NOTICE_SKIP_REASONS == (
        "booked_after",
        "under_one_hour",
        "night",
        "next_to_second",
        "asked_by_hand",
        "late",
    )
    assert timedelta(minutes=15) == reservation.LATE_AFTER
    assert "notice_skipped" in reservation.EVENT_KINDS

    def orm_checks(model: Any) -> set[str]:
        return {c.name for c in model.__table__.constraints if isinstance(c, sa.CheckConstraint)}

    for model, table in (
        (reservation.ReservationSettings, "reservation_settings"),
        (reservation.ReservationOutbox, "reservation_outbox"),
        (reservation.ReservationEvent, "reservation_events"),
        (BusinessProfile, "business_profiles"),
    ):
        assert orm_checks(model) == set(await _checks(table)), table

    for model, names in (
        (reservation.ReservationSettings, _SETTINGS_COLUMNS),
        (reservation.ReservationOutbox, _OUTBOX_COLUMNS),
        (BusinessProfile, ("time_format",)),
    ):
        assert set(names) <= set(model.__table__.c.keys()), model

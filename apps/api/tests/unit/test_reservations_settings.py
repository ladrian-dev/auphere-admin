"""Spec 043 R1.3 y R2 — los valores de partida y lo que el negocio puede cambiar.

Spec 091 (5.1, 5.6, 5.11, 5.13): los dos avisos y la franja sin avisos.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import DefaultClause

from nexus_api.api.console.lite.reservas_schemas import SettingsPatchIn
from nexus_api.db.models import ReservationSettings
from nexus_api.services.reservations.settings import (
    SettingsError,
    apply_defaults,
    apply_patch,
    validate_schedule,
)


def _row(mode: str = "capacity", kind: str | None = "restaurant") -> ReservationSettings:
    row = ReservationSettings()
    apply_defaults(row, mode, kind)
    return row


def test_restaurant_starts_like_the_design() -> None:
    row = _row()
    assert (row.seats, row.stay_minutes, row.max_party, row.walkin_hold) == (64, 90, 10, 6)
    assert row.release_unconfirmed is True
    assert row.schedule is not None and row.schedule["model"] == "shifts"
    assert [s["name"] for s in row.schedule["shifts"]] == ["Comida", "Cena"]


@pytest.mark.parametrize(
    ("kind", "seats", "hold"),
    [("bar", 80, 16), ("classes", 20, 2), ("tours", 16, 0), ("rooms", 120, 0), ("spa", 14, 2)],
)
def test_every_kind_has_its_numbers(kind: str, seats: int, hold: int) -> None:
    row = _row(kind=kind)
    assert (row.seats, row.walkin_hold) == (seats, hold)


def test_services_has_no_capacity() -> None:
    row = _row("services", None)
    assert row.seats is None and row.schedule is None
    assert row.release_unconfirmed is False
    assert row.reminder_enabled is True and row.confirm_enabled is True


def test_capacity_needs_a_kind() -> None:
    with pytest.raises(SettingsError):
        _row("capacity", None)


def test_the_business_cannot_change_the_mode() -> None:
    with pytest.raises(SettingsError) as err:
        apply_patch(_row(), {"mode": "services"})
    assert err.value.field == "mode"


@pytest.mark.parametrize(
    ("patch", "field"),
    [
        ({"waitlist": {"lead_minutes": 90}}, "waitlist.lead_minutes"),
        ({"capacity": {"seats": 0}}, "capacity.seats"),
        ({"capacity": {"walkin_hold": 40}}, "capacity.walkin_hold"),
        ({"capacity": {"max_party": 70}}, "capacity.max_party"),
        ({"capacity": {"stay_minutes": 100}}, "capacity.stay_minutes"),
        ({"confirmation": {"when": "1h"}}, "confirmation.when"),
    ],
)
def test_out_of_range_names_the_field(patch: dict, field: str) -> None:
    with pytest.raises(SettingsError) as err:
        apply_patch(_row(), patch)
    assert err.value.field == field


def test_services_never_release_the_unconfirmed() -> None:
    with pytest.raises(SettingsError) as err:
        apply_patch(_row("services", None), {"release_unconfirmed": True})
    assert err.value.field == "release_unconfirmed"


def test_schedule_validation() -> None:
    ok = validate_schedule(
        {
            "model": "shifts",
            "step_minutes": 30,
            "shifts": [{"name": "Cena", "from": "20:00", "to": "22:00"}],
        }
    )
    assert ok["shifts"][0]["to"] == "22:00"
    with pytest.raises(SettingsError):  # el paso no divide el turno
        validate_schedule(
            {
                "model": "shifts",
                "step_minutes": 60,
                "shifts": [{"name": "C", "from": "20:00", "to": "21:30"}],
            }
        )
    with pytest.raises(SettingsError):  # se pisan
        validate_schedule(
            {
                "model": "shifts",
                "step_minutes": 30,
                "shifts": [
                    {"name": "A", "from": "13:00", "to": "15:00"},
                    {"name": "B", "from": "14:30", "to": "16:00"},
                ],
            }
        )
    assert validate_schedule({"model": "slots", "step_minutes": 60, "from": "12:00", "to": "23:00"})


def test_a_valid_patch_applies() -> None:
    row = _row()
    apply_patch(
        row,
        {
            "waitlist": {"enabled": False, "lead_minutes": 240},
            "confirmation": {"when": "same_day_12"},
            "capacity": {"seats": 70, "walkin_hold": 8},
        },
    )
    assert (row.waitlist_enabled, row.waitlist_lead_minutes) == (False, 240)
    assert row.confirm_when == "same_day_12"
    assert (row.seats, row.walkin_hold, row.stay_minutes) == (70, 8, 90)


# ── spec 064, requisito 1: la antelación del agente ──────────────────────────


@pytest.mark.parametrize("minutes", [0, 15, 30, 60, 120, 240, 1440])
def test_the_agent_notice_is_one_of_seven_values(minutes: int) -> None:
    row = _row("services", None)
    apply_patch(row, {"agent": {"min_notice_minutes": minutes}})
    assert row.agent_min_notice_minutes == minutes


@pytest.mark.parametrize("minutes", [-1, 45, 90, 1441])
def test_another_agent_notice_names_the_field(minutes: int) -> None:
    row = _row("services", None)
    with pytest.raises(SettingsError) as err:
        apply_patch(row, {"agent": {"min_notice_minutes": minutes}})
    assert err.value.field == "agent.min_notice_minutes"
    assert row.agent_min_notice_minutes == 60


@pytest.mark.parametrize("mode", ["services", "capacity"])
def test_the_agent_notice_still_starts_at_an_hour(mode: str) -> None:
    """Decisión de Luis (2026-11-18): el valor de partida no cambia."""
    assert _row(mode, "restaurant" if mode == "capacity" else None).agent_min_notice_minutes == 60


# ── spec 091: los dos avisos y la franja sin avisos ──────────────────────────

FIRST_RANGE = "El primer aviso va entre 12 y 72 horas antes."
SECOND_RANGE = "El segundo aviso va entre 2 y 12 horas antes."
SECOND_FIRST = "El segundo aviso tiene que salir más cerca de la cita que el primero."
QUIET_FROM = "La franja sin avisos empieza entre las 6:00 p. m. y las 11:00 p. m."
QUIET_UNTIL = "La franja sin avisos termina entre las 5:00 a. m. y las 11:00 a. m."
AFORO = "En Aforo los avisos se eligen con la confirmación."

NOTICE_COLUMNS = (
    "first_notice_enabled",
    "first_notice_hours",
    "second_notice_enabled",
    "second_notice_hours",
    "quiet_from_hour",
    "quiet_until_hour",
)


def _notices(row: ReservationSettings) -> tuple[Any, ...]:
    return tuple(getattr(row, name) for name in NOTICE_COLUMNS)


def test_a_new_services_client_gets_both_notices() -> None:
    """5.1 y D11 («Nuevos»): al activar Reservas en Servicios, el segundo aviso
    nace encendido; el resto, con los valores de la base."""
    assert _notices(_row("services", None)) == (True, 24, True, 6, 21, 8)


def test_aforo_starts_with_a_single_notice() -> None:
    """5.13: Aforo no lee los avisos; el segundo queda apagado, como en la base."""
    assert _notices(_row()) == (True, 24, False, 6, 21, 8)


def test_a_migrated_row_keeps_one_notice_a_day_before() -> None:
    """5.11: las filas que ya existen toman lo que pone la base (0249): el primer
    aviso a 24 h, el segundo apagado y la franja de 21 a 8."""
    columns = ReservationSettings.__table__.c
    defaults = {}
    for name in NOTICE_COLUMNS:
        clause = columns[name].server_default
        assert isinstance(clause, DefaultClause), name
        defaults[name] = str(clause.arg)
    assert defaults == {
        "first_notice_enabled": "true",
        "first_notice_hours": "24",
        "second_notice_enabled": "false",
        "second_notice_hours": "6",
        "quiet_from_hour": "21",
        "quiet_until_hour": "8",
    }


def test_the_notices_change_only_what_comes() -> None:
    row = _row("services", None)
    apply_patch(
        row,
        {"notices": {"first": {"enabled": False}, "second": {"hours": 4}, "quiet": {"until": 7}}},
    )
    assert _notices(row) == (False, 24, True, 4, 21, 7)
    apply_patch(row, {"notices": {"first": {"enabled": True, "hours": 48}, "quiet": {"from": 22}}})
    assert _notices(row) == (True, 48, True, 4, 22, 7)
    apply_patch(row, {"notices": {"second": {"enabled": False}}})
    assert _notices(row) == (True, 48, False, 4, 22, 7)


@pytest.mark.parametrize(
    ("notices", "field", "message"),
    [
        ({"first": {"hours": 11}}, "notices.first.hours", FIRST_RANGE),
        ({"first": {"hours": 73}}, "notices.first.hours", FIRST_RANGE),
        ({"second": {"hours": 1}}, "notices.second.hours", SECOND_RANGE),
        ({"second": {"hours": 13}}, "notices.second.hours", SECOND_RANGE),
        ({"first": {"hours": 12}, "second": {"hours": 12}}, "notices.second.hours", SECOND_FIRST),
        ({"quiet": {"from": 17}}, "notices.quiet.from", QUIET_FROM),
        ({"quiet": {"from": 24}}, "notices.quiet.from", QUIET_FROM),
        ({"quiet": {"until": 4}}, "notices.quiet.until", QUIET_UNTIL),
        ({"quiet": {"until": 12}}, "notices.quiet.until", QUIET_UNTIL),
        # Nada a medias: lo válido que llega con un error no se aplica.
        (
            {"first": {"enabled": False, "hours": 48}, "quiet": {"from": 17}},
            "notices.quiet.from",
            QUIET_FROM,
        ),
    ],
)
def test_a_notice_out_of_its_margins_names_the_field(
    notices: dict[str, Any], field: str, message: str
) -> None:
    row = _row("services", None)
    before = _notices(row)
    with pytest.raises(SettingsError) as err:
        apply_patch(row, {"notices": notices})
    assert (err.value.field, err.value.message) == (field, message)
    assert _notices(row) == before


@pytest.mark.parametrize(
    ("stored", "notices"),
    [
        # Baja el primero hasta el segundo guardado.
        ({"second_notice_hours": 12}, {"first": {"hours": 12}}),
        # Sube el segundo hasta el primero guardado.
        ({"first_notice_hours": 12}, {"second": {"hours": 12}}),
        # Con el segundo apagado sigue valiendo: la base lo exige igual.
        ({"first_notice_hours": 12, "second_notice_enabled": False}, {"second": {"hours": 12}}),
    ],
)
def test_the_second_notice_goes_closer_than_the_first(
    stored: dict[str, Any], notices: dict[str, Any]
) -> None:
    row = _row("services", None)
    for name, value in stored.items():
        setattr(row, name, value)
    before = _notices(row)
    with pytest.raises(SettingsError) as err:
        apply_patch(row, {"notices": notices})
    assert (err.value.field, err.value.message) == ("notices.second.hours", SECOND_FIRST)
    assert _notices(row) == before


def test_both_hours_are_compared_once_applied() -> None:
    """El segundo se compara con el primero que queda, no con el de antes."""
    row = _row("services", None)
    row.first_notice_hours, row.second_notice_hours = 12, 10
    apply_patch(row, {"notices": {"first": {"hours": 48}, "second": {"hours": 12}}})
    assert (row.first_notice_hours, row.second_notice_hours) == (48, 12)
    apply_patch(row, {"notices": {"first": {"hours": 12}, "second": {"hours": 2}}})
    assert (row.first_notice_hours, row.second_notice_hours) == (12, 2)


def test_a_null_changes_nothing() -> None:
    row = _row("services", None)
    before = _notices(row)
    apply_patch(
        row,
        {"notices": {"first": {"enabled": None, "hours": None}, "second": None, "quiet": None}},
    )
    apply_patch(row, {"notices": None})
    assert _notices(row) == before


@pytest.mark.parametrize("notices", [{"first": {"enabled": False}}, {"quiet": {"from": 22}}, {}])
def test_aforo_refuses_the_notices(notices: dict[str, Any]) -> None:
    """5.13: en Aforo los avisos se eligen con ``confirmation.when``."""
    row = _row()
    before = _notices(row)
    with pytest.raises(SettingsError) as err:
        apply_patch(row, {"notices": notices})
    assert (err.value.field, err.value.message) == ("notices", AFORO)
    assert _notices(row) == before


def test_aforo_still_chooses_when_to_confirm() -> None:
    row = _row()
    apply_patch(row, {"confirmation": {"when": "3h"}})
    assert row.confirm_when == "3h"


def test_services_no_longer_pin_the_confirmation_to_a_day() -> None:
    """La regla «services confirm 24h before» se va: en Servicios deciden los
    avisos, y ``confirmation.when`` (que Servicios no lee) ya no se rechaza."""
    row = _row("services", None)
    apply_patch(row, {"confirmation": {"when": "3h"}})
    assert row.confirm_when == "3h"


@pytest.mark.parametrize(
    ("notices", "loc"),
    [
        ({"quiet": {"enabled": False}}, ("notices", "quiet", "enabled")),
        ({"quiet": {"from_": 22}}, ("notices", "quiet", "from_")),
        ({"first": {"min": 12}}, ("notices", "first", "min")),
        ({"second": {"hours": 6, "when": "3h"}}, ("notices", "second", "when")),
        ({"third": {"enabled": True}}, ("notices", "third")),
    ],
)
def test_the_quiet_window_cannot_be_switched_off(
    notices: dict[str, Any], loc: tuple[str, ...]
) -> None:
    """5.6: la franja no tiene interruptor. Lo rechaza el esquema
    (``extra="forbid"``), antes de llegar a ``apply_patch``."""
    with pytest.raises(ValidationError) as err:
        SettingsPatchIn.model_validate({"notices": notices})
    assert [(e["type"], e["loc"]) for e in err.value.errors()] == [("extra_forbidden", loc)]
    assert "quiet_enabled" not in ReservationSettings.__table__.c


def test_the_quiet_window_reaches_the_service_as_from() -> None:
    """El campo se llama ``from`` en el JSON y llega con ese nombre al servicio."""
    body = SettingsPatchIn.model_validate({"notices": {"quiet": {"from": 22}}})
    patch = body.model_dump(exclude_unset=True)
    assert patch == {"notices": {"quiet": {"from": 22}}}
    row = _row("services", None)
    apply_patch(row, patch)
    assert row.quiet_from_hour == 22

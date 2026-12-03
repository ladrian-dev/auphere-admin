"""Ajustes de Reservas — spec 043 (Requisitos 1.3 y 2).

Los valores de partida por modo y, en Aforo, por tipo de negocio (la tabla del
diseño, ``data-model.md``), y la validación de lo que el negocio cambia. Puro.

Spec 091 (5.1, 5.6, 5.11, 5.13): en Servicios, los dos avisos automáticos y la
franja sin avisos (``contracts/reservas-settings.md``).
"""

from __future__ import annotations

from datetime import time
from itertools import pairwise
from typing import Any, Final

from nexus_api.db.models.reservation import CAPACITY_KINDS, CONFIRM_WHEN, ReservationSettings
from nexus_api.services.business.clock import ClockFormat, time_said


class SettingsError(ValueError):
    """Un ajuste fuera de rango: la API responde 422 con el campo."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


LEAD_MINUTES: Final = (60, 120, 240, 1440)
#: Spec 064 (requisito 1.2): la antelación mínima con la que el agente da
#: citas. 0 es «sin antelación». El valor de partida sigue siendo 60.
NOTICE_MINUTES: Final = (0, 15, 30, 60, 120, 240, 1440)
SLOT_STEPS: Final = (15, 30, 60)
SCHEDULE_STEPS: Final = (15, 30, 60, 90, 120)

#: Spec 091 (5.1): los márgenes, en horas y con los dos extremos dentro, de los dos
#: avisos y de la franja sin avisos. Son los CHECK de 0249: la API rechaza antes
#: con 422 y los publica en ``SettingsOut.notices`` para que nadie los copie.
FIRST_NOTICE_HOURS: Final = (12, 72)
SECOND_NOTICE_HOURS: Final = (2, 12)
QUIET_FROM_HOURS: Final = (18, 23)
QUIET_UNTIL_HOURS: Final = (5, 11)

#: Los 422 de ``contracts/reservas-settings.md``.
FIRST_NOTICE_MESSAGE: Final = (
    f"El primer aviso va entre {FIRST_NOTICE_HOURS[0]} y {FIRST_NOTICE_HOURS[1]} horas antes."
)
SECOND_NOTICE_MESSAGE: Final = (
    f"El segundo aviso va entre {SECOND_NOTICE_HOURS[0]} y {SECOND_NOTICE_HOURS[1]} horas antes."
)
SECOND_BEFORE_FIRST_MESSAGE: Final = (
    "El segundo aviso tiene que salir más cerca de la cita que el primero."
)


def _between(margins: tuple[int, int], clock: ClockFormat) -> str:
    """«entre las 6:00 p. m. y las 11:00 p. m.» o «entre las 18:00 y las 23:00.»,
    con el punto final una sola vez. Siempre en español, como el resto de la frase
    y los avisos (las horas de la franja nunca son la 1, así que siempre es «las»)."""
    low, high = (time_said(h, 0, clock=clock, language="es") for h in margins)
    said = f"entre las {low} y las {high}"
    return said if said.endswith(".") else f"{said}."


def quiet_from_message(clock: ClockFormat) -> str:
    """El 422 de ``notices.quiet.from``, con las horas en el formato del negocio
    (spec 091, 1.4; ``contracts/reservas-settings.md``)."""
    return f"La franja sin avisos empieza {_between(QUIET_FROM_HOURS, clock)}"


def quiet_until_message(clock: ClockFormat) -> str:
    """El 422 de ``notices.quiet.until``, como :func:`quiet_from_message`."""
    return f"La franja sin avisos termina {_between(QUIET_UNTIL_HOURS, clock)}"


#: Las de la tabla del contrato, en 12 h: lo que dice :func:`apply_patch` sin reloj.
QUIET_FROM_MESSAGE: Final = quiet_from_message("12h")
QUIET_UNTIL_MESSAGE: Final = quiet_until_message("12h")
CAPACITY_NOTICES_MESSAGE: Final = "En Aforo los avisos se eligen con la confirmación."

KIND_DEFAULTS: Final[dict[str, dict[str, Any]]] = {
    "restaurant": {
        "seats": 64,
        "stay_minutes": 90,
        "max_party": 10,
        "walkin_hold": 6,
        "schedule": {
            "model": "shifts",
            "step_minutes": 30,
            "shifts": [
                {"name": "Comida", "from": "13:00", "to": "15:00"},
                {"name": "Cena", "from": "20:00", "to": "22:00"},
            ],
        },
    },
    "bar": {
        "seats": 80,
        "stay_minutes": 120,
        "max_party": 12,
        "walkin_hold": 16,
        "schedule": {"model": "slots", "step_minutes": 60, "from": "12:00", "to": "23:00"},
    },
    "classes": {
        "seats": 20,
        "stay_minutes": 60,
        "max_party": 2,
        "walkin_hold": 2,
        "schedule": {
            "model": "shifts",
            "step_minutes": 60,
            "shifts": [
                {"name": "Mañana", "from": "07:00", "to": "10:00"},
                {"name": "Tarde", "from": "17:00", "to": "21:00"},
            ],
        },
    },
    "tours": {
        "seats": 16,
        "stay_minutes": 120,
        "max_party": 8,
        "walkin_hold": 0,
        "schedule": {"model": "slots", "step_minutes": 120, "from": "10:00", "to": "18:00"},
    },
    "rooms": {
        "seats": 120,
        "stay_minutes": 120,
        "max_party": 40,
        "walkin_hold": 0,
        "schedule": {"model": "slots", "step_minutes": 120, "from": "10:00", "to": "22:00"},
    },
    "spa": {
        "seats": 14,
        "stay_minutes": 90,
        "max_party": 4,
        "walkin_hold": 2,
        "schedule": {"model": "slots", "step_minutes": 60, "from": "10:00", "to": "21:00"},
    },
}


def apply_defaults(row: ReservationSettings, mode: str, capacity_kind: str | None) -> None:
    """La primera activación: los valores de partida del modo y del tipo."""
    row.mode = mode
    row.capacity_kind = capacity_kind if mode == "capacity" else None
    row.slot_step_minutes = 30
    row.waitlist_enabled = True
    row.waitlist_lead_minutes = 120
    row.agent_min_notice_minutes = 60
    row.agent_max_days_ahead = 60
    row.reminder_enabled = True
    row.confirm_enabled = True
    row.confirm_when = "24h"
    # Spec 091 (5.1, 5.11): los avisos de partida, los de la base salvo uno: en
    # Servicios el segundo nace encendido. Aforo no los lee (5.13).
    row.first_notice_enabled = True
    row.first_notice_hours = 24
    row.second_notice_enabled = mode == "services"
    row.second_notice_hours = 6
    row.quiet_from_hour = 21
    row.quiet_until_hour = 8
    if mode == "capacity":
        if capacity_kind not in CAPACITY_KINDS:
            raise SettingsError("capacity_kind", "required with capacity")
        d = KIND_DEFAULTS[capacity_kind]
        row.release_unconfirmed = True
        row.seats = d["seats"]
        row.stay_minutes = d["stay_minutes"]
        row.max_party = d["max_party"]
        row.walkin_hold = d["walkin_hold"]
        row.schedule = dict(d["schedule"])
    else:
        row.release_unconfirmed = False
        row.seats = row.stay_minutes = row.max_party = row.walkin_hold = None
        row.schedule = None


def _hhmm(field: str, raw: Any) -> time:
    try:
        h, m = str(raw).split(":")
        return time(int(h), int(m))
    except (ValueError, TypeError) as exc:
        raise SettingsError(field, "expected HH:MM") from exc


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def validate_schedule(raw: Any) -> dict[str, Any]:
    """Turnos o franjas: ``from``/``to`` son la primera y la última llegada; el
    paso divide cada tramo; los turnos no se pisan."""
    if not isinstance(raw, dict):
        raise SettingsError("capacity.schedule", "expected an object")
    step = raw.get("step_minutes")
    if step not in SCHEDULE_STEPS:
        raise SettingsError("capacity.schedule.step_minutes", f"one of {SCHEDULE_STEPS}")
    model = raw.get("model")
    if model == "slots":
        a = _hhmm("capacity.schedule.from", raw.get("from"))
        b = _hhmm("capacity.schedule.to", raw.get("to"))
        if b < a or (_minutes(b) - _minutes(a)) % int(step) != 0:
            raise SettingsError("capacity.schedule", "to must follow from by whole steps")
        return {"model": "slots", "step_minutes": step, "from": raw["from"], "to": raw["to"]}
    if model != "shifts":
        raise SettingsError("capacity.schedule.model", "shifts or slots")
    shifts = raw.get("shifts")
    if not isinstance(shifts, list) or not 1 <= len(shifts) <= 6:
        raise SettingsError("capacity.schedule.shifts", "between 1 and 6 shifts")
    clean: list[dict[str, str]] = []
    spans: list[tuple[int, int]] = []
    for i, s in enumerate(shifts):
        if not isinstance(s, dict):
            raise SettingsError(f"capacity.schedule.shifts[{i}]", "expected an object")
        name = str(s.get("name") or "").strip()
        if not 1 <= len(name) <= 40:
            raise SettingsError(f"capacity.schedule.shifts[{i}].name", "1 to 40 characters")
        a = _hhmm(f"capacity.schedule.shifts[{i}].from", s.get("from"))
        b = _hhmm(f"capacity.schedule.shifts[{i}].to", s.get("to"))
        if b < a or (_minutes(b) - _minutes(a)) % int(step) != 0:
            raise SettingsError(f"capacity.schedule.shifts[{i}]", "to must follow from by steps")
        spans.append((_minutes(a), _minutes(b)))
        clean.append({"name": name, "from": a.strftime("%H:%M"), "to": b.strftime("%H:%M")})
    ordered = sorted(spans)
    for (_a0, a1), (b0, _b1) in pairwise(ordered):
        if b0 <= a1:
            raise SettingsError("capacity.schedule.shifts", "shifts overlap")
    return {"model": "shifts", "step_minutes": step, "shifts": clean}


def apply_patch(
    row: ReservationSettings, patch: dict[str, Any], *, clock: ClockFormat | None = None
) -> None:
    """Lo que el negocio cambia. ``mode`` y ``capacity_kind`` no: son del admin.

    ``clock`` es el formato de hora efectivo del negocio (``load_clock``): los 422
    de la franja sin avisos dicen sus horas en él. Sin él, como en la tabla del
    contrato (12 h)."""
    if "mode" in patch or "capacity_kind" in patch:
        raise SettingsError("mode", "the mode is chosen by Auphere")
    if "waitlist" in patch:
        w = patch["waitlist"] or {}
        if "enabled" in w:
            row.waitlist_enabled = bool(w["enabled"])
        if "lead_minutes" in w:
            if w["lead_minutes"] not in LEAD_MINUTES:
                raise SettingsError("waitlist.lead_minutes", f"one of {LEAD_MINUTES}")
            row.waitlist_lead_minutes = int(w["lead_minutes"])
    if "agent" in patch:
        a = patch["agent"] or {}
        if "min_notice_minutes" in a:
            if a["min_notice_minutes"] not in NOTICE_MINUTES:
                raise SettingsError("agent.min_notice_minutes", f"one of {NOTICE_MINUTES}")
            row.agent_min_notice_minutes = int(a["min_notice_minutes"])
        if "max_days_ahead" in a:
            v = int(a["max_days_ahead"])
            if not 1 <= v <= 365:
                raise SettingsError("agent.max_days_ahead", "1 to 365")
            row.agent_max_days_ahead = v
    if "confirmation" in patch:
        c = patch["confirmation"] or {}
        if "enabled" in c:
            row.confirm_enabled = bool(c["enabled"])
        if "when" in c:
            if c["when"] not in CONFIRM_WHEN:
                raise SettingsError("confirmation.when", f"one of {CONFIRM_WHEN}")
            row.confirm_when = str(c["when"])
    if "reminder_enabled" in patch:
        row.reminder_enabled = bool(patch["reminder_enabled"])
    if patch.get("notices") is not None:
        if row.mode != "services":
            raise SettingsError("notices", CAPACITY_NOTICES_MESSAGE)
        _apply_notices(row, patch["notices"], clock=clock or "12h")
    if "release_unconfirmed" in patch:
        if row.mode != "capacity" and patch["release_unconfirmed"]:
            raise SettingsError("release_unconfirmed", "only in capacity mode")
        row.release_unconfirmed = bool(patch["release_unconfirmed"])
    if "slot_step_minutes" in patch:
        if patch["slot_step_minutes"] not in SLOT_STEPS:
            raise SettingsError("slot_step_minutes", f"one of {SLOT_STEPS}")
        row.slot_step_minutes = int(patch["slot_step_minutes"])
    if "capacity" in patch and patch["capacity"] is not None:
        if row.mode != "capacity":
            raise SettingsError("capacity", "only in capacity mode")
        _apply_capacity(row, patch["capacity"])


def _apply_capacity(row: ReservationSettings, c: dict[str, Any]) -> None:
    seats = int(c.get("seats", row.seats or 0))
    stay = int(c.get("stay_minutes", row.stay_minutes or 0))
    max_party = int(c.get("max_party", row.max_party or 0))
    hold = int(c.get("walkin_hold", row.walkin_hold or 0))
    if seats < 1:
        raise SettingsError("capacity.seats", "at least 1")
    if not 30 <= stay <= 480 or stay % 15:
        raise SettingsError("capacity.stay_minutes", "30 to 480, in 15-minute steps")
    if not 1 <= max_party <= seats:
        raise SettingsError("capacity.max_party", "1 to seats")
    if not 0 <= hold <= seats // 2:
        raise SettingsError("capacity.walkin_hold", "0 to half the seats")
    row.seats, row.stay_minutes, row.max_party, row.walkin_hold = seats, stay, max_party, hold
    if "schedule" in c:
        row.schedule = validate_schedule(c["schedule"])


def _hours(
    raw: dict[str, Any],
    key: str,
    current: int,
    margins: tuple[int, int],
    field: str,
    message: str,
) -> int:
    """La hora que queda: la que llega, si cae en ``margins``; si no llega (o
    llega ``null``), la de ahora."""
    value = raw.get(key)
    if value is None:
        return current
    low, high = margins
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise SettingsError(field, message)
    return value


def _apply_notices(row: ReservationSettings, n: dict[str, Any], *, clock: ClockFormat) -> None:
    """Spec 091 (5.1): ``notices.{first,second}.{enabled,hours}`` y
    ``notices.quiet.{from,until}``; lo que no llega no cambia.

    Se comprueba todo con los valores que quedan y solo entonces se aplica: un
    422 no deja nada a medias. ``second < first`` vale con los dos avisos
    encendidos o no, porque la base lo exige igual (0249)."""
    first = n.get("first") or {}
    second = n.get("second") or {}
    quiet = n.get("quiet") or {}
    first_hours = _hours(
        first,
        "hours",
        row.first_notice_hours,
        FIRST_NOTICE_HOURS,
        "notices.first.hours",
        FIRST_NOTICE_MESSAGE,
    )
    second_hours = _hours(
        second,
        "hours",
        row.second_notice_hours,
        SECOND_NOTICE_HOURS,
        "notices.second.hours",
        SECOND_NOTICE_MESSAGE,
    )
    if second_hours >= first_hours:
        raise SettingsError("notices.second.hours", SECOND_BEFORE_FIRST_MESSAGE)
    quiet_from = _hours(
        quiet,
        "from",
        row.quiet_from_hour,
        QUIET_FROM_HOURS,
        "notices.quiet.from",
        quiet_from_message(clock),
    )
    quiet_until = _hours(
        quiet,
        "until",
        row.quiet_until_hour,
        QUIET_UNTIL_HOURS,
        "notices.quiet.until",
        quiet_until_message(clock),
    )
    if first.get("enabled") is not None:
        row.first_notice_enabled = bool(first["enabled"])
    if second.get("enabled") is not None:
        row.second_notice_enabled = bool(second["enabled"])
    row.first_notice_hours, row.second_notice_hours = first_hours, second_hours
    row.quiet_from_hour, row.quiet_until_hour = quiet_from, quiet_until


__all__ = [
    "CAPACITY_NOTICES_MESSAGE",
    "FIRST_NOTICE_HOURS",
    "FIRST_NOTICE_MESSAGE",
    "KIND_DEFAULTS",
    "LEAD_MINUTES",
    "NOTICE_MINUTES",
    "QUIET_FROM_HOURS",
    "QUIET_FROM_MESSAGE",
    "QUIET_UNTIL_HOURS",
    "QUIET_UNTIL_MESSAGE",
    "SECOND_BEFORE_FIRST_MESSAGE",
    "SECOND_NOTICE_HOURS",
    "SECOND_NOTICE_MESSAGE",
    "SettingsError",
    "apply_defaults",
    "apply_patch",
    "quiet_from_message",
    "quiet_until_message",
    "validate_schedule",
]

"""Spec 091, T013 — el horario del negocio dicho en su formato (requisitos 1.2, 1.3 y 3.1).

- ``hours.phrase`` y ``hours.shifts_text`` (la frase «Así lo dirá el agente» y
  los turnos de una fecha especial), la línea de fechas especiales de
  ``compilation.py`` y la etiqueta corta de la app (``business_hours_label`` /
  ``week_label``) reciben el reloj del negocio.
- **En 24 h, los bytes de hoy.** Las salidas capturadas del código sin tocar
  (``tests/fixtures/091_goldens_24h.json``, de solo lectura) salen idénticas,
  con y sin reloj.
- **En 12 h**, «de 9:00 a. m. a 5:30 p. m.»; el cierre a las 24:00 es
  «12:00 a. m.», nunca «0:00»; una frase que acaba en «p. m.» no lleva un punto
  de más.

_Requisitos: 1.2, 1.3, 3.1_
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from nexus_api.services.business import hours as h
from nexus_api.services.business.clock import BusinessClock
from nexus_api.services.business.compilation import special_date_line
from nexus_api.services.business_hours import (
    business_hours_label,
    parse_business_hours,
    week_label,
)

pytestmark = pytest.mark.unit

GOLDENS: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "091_goldens_24h.json").read_text(
        encoding="utf-8"
    )
)

#: Relojes de verdad, como los arma ``load_clock``.
MADRID = BusinessClock.of("Europe/Madrid", country="ES")
LONDON = BusinessClock.of("Europe/London", country="GB")
CARACAS = BusinessClock.of("America/Caracas", country="VE")
NEW_YORK = BusinessClock.of("America/New_York", country="US")
#: Un negocio de 12 h que eligió 24 h en su ficha (1.6).
CARACAS_24 = BusinessClock.of("America/Caracas", country="VE", chosen="24h")

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri")
D = chr(0x2013)  # la raya corta de los tramos de la etiqueta


def _week(**days: list[tuple[str, str]]) -> h.Week:
    raw = {d: [{"open": a, "close": b} for a, b in shifts] for d, shifts in days.items()}
    return h.week_from_days("daily", raw)


#: Las semanas con que se capturaron los goldens, por su nombre.
WEEKS: dict[str, h.Week] = {
    "weekdays_9_1730_sat_10_14": _week(
        **{d: [("09:00", "17:30")] for d in WEEKDAYS}, sat=[("10:00", "14:00")]
    ),
    "split_every_day": _week(**{d: [("10:00", "14:00"), ("16:00", "20:00")] for d in h.DAY_KEYS}),
    "overnight_fri_sat": _week(
        **{d: [("12:00", "23:00")] for d in WEEKDAYS[:4]},
        fri=[("20:00", "02:00")],
        sat=[("20:00", "02:00")],
    ),
    "close_at_24": _week(**{d: [("13:00", "24:00")] for d in h.DAY_KEYS}),
    "with_1pm": _week(**{d: [("13:00", "19:00")] for d in (*WEEKDAYS, "sat")}),
    "all_closed": _week(),
}


def _shifts(pairs: list[list[str]]) -> tuple[h.Shift, ...]:
    return tuple(h.parse_shift(a, b) for a, b in pairs)


def _legacy(week: h.Week) -> Any:
    """La etiqueta corta se capturó desde la forma de antes: cada turno como
    ``{"from", "to"}`` y leído por ``parse_business_hours`` (un nocturno o un
    cierre a las 00:00 no se entiende y ese día sale cerrado)."""
    raw = {
        key: [{"from": s.hhmm()[0], "to": s.hhmm()[1]} for s in week.days[i]]
        for i, key in enumerate(h.LEGACY_DAYS)
    }
    return parse_business_hours(raw)


def _clock_for(locale: str) -> BusinessClock:
    return LONDON if locale == "en" else MADRID


# ── 24 h: los bytes de hoy ──────────────────────────────────────────────────


def test_every_golden_week_is_known() -> None:
    names = {
        g["week"] for key in ("phrase", "shifts_text", "business_hours_label") for g in GOLDENS[key]
    }
    assert names == set(WEEKS)


@pytest.mark.parametrize("g", GOLDENS["phrase"], ids=lambda g: f"{g['week']}-{g['locale']}")
def test_24h_phrase_is_todays_byte_for_byte(g: dict[str, Any]) -> None:
    week = WEEKS[g["week"]]
    assert h.phrase(week, locale=g["locale"]) == g["out"]
    assert h.phrase(week, locale=g["locale"], clock=_clock_for(g["locale"])) == g["out"]
    assert h.phrase(week, locale=g["locale"], clock=CARACAS_24) == g["out"]


@pytest.mark.parametrize(
    "g", GOLDENS["shifts_text"], ids=lambda g: f"{g['week']}-{g['locale']}-{g['shifts']}"
)
def test_24h_shifts_text_is_todays_byte_for_byte(g: dict[str, Any]) -> None:
    shifts = _shifts(g["shifts"])
    assert h.shifts_text(shifts, locale=g["locale"]) == g["out"]
    assert h.shifts_text(shifts, locale=g["locale"], clock=_clock_for(g["locale"])) == g["out"]


@pytest.mark.parametrize(
    "g", GOLDENS["business_hours_label"], ids=lambda g: f"{g['week']}-{g['locale']}"
)
def test_24h_label_is_todays_byte_for_byte(g: dict[str, Any]) -> None:
    ranges = _legacy(WEEKS[g["week"]])
    assert business_hours_label(ranges, g["locale"]) == g["out"]
    assert business_hours_label(ranges, g["locale"], clock=_clock_for(g["locale"])) == g["out"]


def test_24h_week_label_does_not_change_with_a_24h_clock() -> None:
    for week in WEEKS.values():
        for locale in ("es", "en"):
            assert week_label(week, locale, clock=_clock_for(locale)) == week_label(week, locale)


# ── 12 h ────────────────────────────────────────────────────────────────────


def test_12h_phrase_in_spanish() -> None:
    week = WEEKS["weekdays_9_1730_sat_10_14"]
    assert h.phrase(week, locale="es", clock=CARACAS) == (
        "Abrimos lunes a viernes de 9:00 a. m. a 5:30 p. m. y sábados de 10:00 a. m. "
        "a 2:00 p. m. Cerramos domingos."
    )


def test_12h_phrase_in_english() -> None:
    week = WEEKS["weekdays_9_1730_sat_10_14"]
    assert h.phrase(week, locale="en", clock=NEW_YORK) == (
        "We are open Monday to Friday from 9:00 AM to 5:30 PM and Saturdays from 10:00 AM "
        "to 2:00 PM. Closed on Sundays."
    )


def test_12h_phrase_that_ends_in_pm_has_one_period() -> None:
    assert h.phrase(WEEKS["split_every_day"], locale="es", clock=CARACAS) == (
        "Abrimos todos los días de 10:00 a. m. a 2:00 p. m. y de 4:00 p. m. a 8:00 p. m."
    )
    assert h.phrase(WEEKS["with_1pm"], locale="es", clock=CARACAS) == (
        "Abrimos lunes a sábado de 1:00 p. m. a 7:00 p. m. Cerramos domingos."
    )


def test_12h_close_at_midnight_is_12_am_never_0() -> None:
    week = WEEKS["close_at_24"]
    assert h.phrase(week, locale="es", clock=CARACAS) == (
        "Abrimos todos los días de 1:00 p. m. a 12:00 a. m."
    )
    assert h.phrase(week, locale="en", clock=NEW_YORK) == (
        "We are open every day from 1:00 PM to 12:00 AM."
    )
    assert h.shifts_text(week.days[0], locale="es", clock=CARACAS) == "de 1:00 p. m. a 12:00 a. m."
    assert "0:00" not in (h.phrase(week, locale="es", clock=CARACAS) or "").replace("10:00", "")


def test_12h_night_shift_says_the_next_day() -> None:
    assert h.phrase(WEEKS["overnight_fri_sat"], locale="es", clock=CARACAS) == (
        "Abrimos lunes a jueves de 12:00 p. m. a 11:00 p. m., y viernes y sábados de "
        "8:00 p. m. a 2:00 a. m. del día siguiente. Cerramos domingos."
    )
    assert (
        h.shifts_text(WEEKS["overnight_fri_sat"].days[4], locale="en", clock=NEW_YORK)
        == "from 8:00 PM to 2:00 AM (next day)"
    )


def test_12h_open_all_day_and_closed_do_not_change() -> None:
    all_day = _week(**{d: [("00:00", "24:00")] for d in h.DAY_KEYS})
    assert h.phrase(all_day, locale="es", clock=CARACAS) == "Abrimos las 24 horas, todos los días."
    assert h.phrase(WEEKS["all_closed"], locale="es", clock=CARACAS) == "Cerramos todos los días."
    assert h.phrase(None, clock=CARACAS) is None


def test_chosen_24h_beats_the_country() -> None:
    week = WEEKS["weekdays_9_1730_sat_10_14"]
    assert h.phrase(week, locale="es", clock=CARACAS_24) == h.phrase(week, locale="es")


# ── la línea de fechas especiales del prompt (compilation.py) ───────────────


def _special(*, closed: bool = False, location: bool = False, name: str | None = "Fiesta") -> Any:
    import uuid

    return h.SpecialDay(
        date_from=date(2026, 12, 24),
        date_to=date(2026, 12, 24),
        closed=closed,
        shifts=() if closed else (h.parse_shift("10:00", "14:00"),),
        name=name,
        location_id=uuid.UUID(int=7) if location else None,
    )


def test_special_date_line_in_24h_is_todays() -> None:
    names = {_special(location=True).location_id: "Centro"}
    assert special_date_line(_special(), names=names, locale="es") == (
        "24/12/2026 (Fiesta): de 10:00 a 14:00."
    )
    assert special_date_line(_special(), names=names, locale="es", clock=MADRID) == (
        "24/12/2026 (Fiesta): de 10:00 a 14:00."
    )
    assert special_date_line(_special(location=True), names=names, locale="es", clock=MADRID) == (
        "24/12/2026 (Fiesta): de 10:00 a 14:00 · solo en Centro."
    )
    assert special_date_line(_special(closed=True), names=names, locale="es") == (
        "24/12/2026 (Fiesta): cerrado."
    )


def test_special_date_line_in_12h() -> None:
    names = {_special(location=True).location_id: "Centro"}
    assert special_date_line(_special(), names=names, locale="es", clock=CARACAS) == (
        "24/12/2026 (Fiesta): de 10:00 a. m. a 2:00 p. m."
    )
    assert special_date_line(_special(location=True), names=names, locale="es", clock=CARACAS) == (
        "24/12/2026 (Fiesta): de 10:00 a. m. a 2:00 p. m. · solo en Centro."
    )
    assert special_date_line(_special(closed=True), names=names, locale="es", clock=CARACAS) == (
        "24/12/2026 (Fiesta): cerrado."
    )


# ── la etiqueta corta de la app, igual que la frase ─────────────────────────


def test_12h_label_says_the_hours_like_the_phrase() -> None:
    ranges = _legacy(WEEKS["weekdays_9_1730_sat_10_14"])
    assert business_hours_label(ranges, "es", clock=CARACAS) == (
        f"Lunes a viernes 9:00 a. m.{D}5:30 p. m., sábados 10:00 a. m.{D}2:00 p. m."
    )
    assert business_hours_label(ranges, "en", clock=NEW_YORK) == (
        f"Monday to Friday 9:00 AM{D}5:30 PM, Saturdays 10:00 AM{D}2:00 PM"
    )


def test_12h_week_label_closes_at_12_am() -> None:
    assert week_label(WEEKS["close_at_24"], "es", clock=CARACAS) == (
        f"Todos los días 1:00 p. m.{D}12:00 a. m."
    )
    assert week_label(WEEKS["overnight_fri_sat"], "en", clock=NEW_YORK) == (
        f"Monday to Thursday 12:00 PM{D}11:00 PM, Fridays to Saturday 8:00 PM{D}2:00 AM"
    )

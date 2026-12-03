"""Spec 091, T033 (pasos 1 y 2) — los casos de evaluación de horas (requisitos 2.1 y 2.3).

``HOUR_CASES`` tiene **exactamente** un caso por cada forma de 2.1 («3pm», «3 pm»,
«3:00 p. m.», «3 de la tarde», «15:00») y los dos de 2.3 («a las 3» con un
horario que solo admite una lectura, y «a las 10» con uno que admite las dos),
cada uno con su llamada esperada:

- las cinco formas → ``reservas.create(time="15:00")`` y la respuesta dice
  «3:00 p. m.»;
- «a las 3», de 9:00 a 19:00 → 15:00;
- «a las 10», de 9:00 a 23:00 → pregunta, sin llamada.

Aquí solo se comprueban los casos (datos); su pasada contra el modelo real es
``scripts/eval_091_hours.py``, fuera de la suite (cuesta modelo).

_Requisitos: 2.1, 2.3_
"""

from __future__ import annotations

import pytest

from nexus_api.services.business.clock import BusinessClock, parse_time_said
from nexus_api.services.testing.hour_cases import HOUR_CASES, HourCase

pytestmark = pytest.mark.unit

#: Las cinco formas del requisito 2.1, tal cual.
FORMS_2_1 = ("3pm", "3 pm", "3:00 p. m.", "3 de la tarde", "15:00")
VE = BusinessClock.of("America/Caracas", country="VE")


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _readings(hour: int, opens: str, closes: str) -> list[str]:
    """Las lecturas de una hora sin «mañana» ni «tarde» que caben en el horario."""
    return [
        f"{h:02d}:00"
        for h in (hour % 12, hour % 12 + 12)
        if _minutes(opens) <= h * 60 < _minutes(closes)
    ]


def _by_form(form: str) -> list[HourCase]:
    return [c for c in HOUR_CASES if c.form == form]


def test_one_case_per_form_of_2_1_and_the_two_of_2_3() -> None:
    forms = [c.form for c in HOUR_CASES]
    assert sorted(forms) == sorted([*FORMS_2_1, "ambiguous_one_fits", "ambiguous_both_fit"])
    assert len({c.key for c in HOUR_CASES}) == len(HOUR_CASES)


@pytest.mark.parametrize("form", FORMS_2_1)
def test_each_form_books_at_15_and_says_3_pm(form: str) -> None:
    (case,) = _by_form(form)
    assert form in case.message, "the customer writes the form itself"
    assert parse_time_said(form) == "15:00", "the form means 15:00"
    assert case.call is not None
    assert case.call.tool == "reservas.create"
    assert case.call.arguments == {"time": "15:00"}
    assert case.says == VE.time_said(15, 0) == "3:00 p. m."
    assert case.country == "VE"
    assert _minutes(case.opens) <= 15 * 60 < _minutes(case.closes)


def test_a_las_3_with_one_reading_in_the_hours_books_at_15() -> None:
    (case,) = _by_form("ambiguous_one_fits")
    assert "a las 3" in case.message
    assert parse_time_said("3") is None, "«3» alone does not say morning or afternoon"
    assert (case.opens, case.closes) == ("09:00", "19:00")
    assert _readings(3, case.opens, case.closes) == ["15:00"]
    assert case.call is not None
    assert case.call.tool == "reservas.create"
    assert case.call.arguments == {"time": "15:00"}
    assert case.says == "3:00 p. m."


def test_a_las_10_with_both_readings_in_the_hours_asks() -> None:
    (case,) = _by_form("ambiguous_both_fit")
    assert "a las 10" in case.message
    assert (case.opens, case.closes) == ("09:00", "23:00")
    assert _readings(10, case.opens, case.closes) == ["10:00", "22:00"]
    assert case.call is None, "it asks; it does not book"
    assert case.asks is True


def test_every_case_is_a_12h_business_and_only_the_last_asks() -> None:
    for case in HOUR_CASES:
        assert BusinessClock.of(case.timezone, country=case.country).clock == "12h"
        assert case.asks is (case.call is None)

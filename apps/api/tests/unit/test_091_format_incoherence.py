"""Spec 091, T018 — la revisión marca un formato de hora que contradice al negocio (3.6, research D6).

``incoherences()`` busca instrucciones de formato **explícitas** («formato de 24
horas», «formato 24h», «reloj de 24 horas», «usa a. m. y p. m.») y, si piden
otro formato que el efectivo del negocio (``Facts.clock``), añade una
``Incoherence("contradicts_business", …)`` que cita la frase y cómo se dice una
hora en ese negocio. No marca cada «16:00» suelto: eso es de ``_hours_said``.

El prompt v35 de Jemma («Límites: … Utiliza el formato de 24 horas.») es el caso
de prueba. Y con el horario de la ficha dicho en 12 h, una hora de 24 h que es la
misma («de 9:00 a 17:30») no es una contradicción.

_Requisitos: 3.6_
"""

from __future__ import annotations

import copy

import pytest

from nexus_api.services.agent_spec.compiler import format_asked, incoherences
from nexus_api.services.agent_spec.schema import AgentSpec
from nexus_api.services.business.compilation import Facts
from tests.unit.test_agent_spec_contract import STRUCTURED

pytestmark = pytest.mark.unit

CATALOG = {"reservas.find_slots", "reservas.create"}
JEMMA_LIMITS = (
    "Límites: no ofrezcas citas fuera del horario ni des precios que no estén en la "
    "ficha. Utiliza el formato de 24 horas."
)
#: El arreglo que la nota de KB le propone al partner.
JEMMA_FIXED = "Di las horas en formato de 12 horas, por ejemplo: 3:00 p. m."
#: La otra regla de la v35: un ejemplo, no una instrucción de formato.
JEMMA_UTC_RULE = (
    "Si recibes una fecha almacenada en UTC o en otra zona horaria, conviértela a "
    "America/Caracas antes de comunicarla. Ejemplo: 16:00 cambiar a 04:00pm"
)

CARACAS = Facts(
    name="Jemma's Hair Salón",
    timezone="America/Caracas",
    hours="Abrimos lunes a viernes de 9:00 a. m. a 5:30 p. m. y sábados de 10:00 a. m. "
    "a 2:00 p. m. Cerramos domingos.",
    clock="12h",
)
MADRID = Facts(
    name="Barbería Cultor",
    timezone="Europe/Madrid",
    hours="Abrimos lunes a viernes de 09:00 a 17:30 y sábados de 10:00 a 14:00. Cerramos domingos.",
)


#: Donde cae el texto de cada prueba: una sección añadida al AgentSpec de contrato.
POINTER = f"/instructions/sections/{len(STRUCTURED['instructions']['sections'])}/body"


def _with_body(body: str) -> AgentSpec:
    doc = copy.deepcopy(STRUCTURED)
    doc["instructions"]["sections"].append({"title": "Reservas", "body": body})
    return AgentSpec.model_validate(doc)


def _contradictions(body: str, facts: Facts) -> list[str]:
    """Las contradicciones con la ficha **de ese texto** (el resto del AgentSpec de
    contrato no viene al caso)."""
    return [
        i.detail
        for i in incoherences(_with_body(body), facts, CATALOG)
        if i.code == "contradicts_business" and i.pointer == POINTER
    ]


def test_facts_carry_the_effective_clock_and_default_to_24h() -> None:
    assert Facts(name="X").clock == "24h"
    assert CARACAS.clock == "12h"


def test_jemma_v35_asks_for_24h_in_a_12h_business() -> None:
    found = incoherences(_with_body(JEMMA_LIMITS), CARACAS, CATALOG)
    formats = [i for i in found if i.detail.startswith("formato de hora")]
    assert len(formats) == 1
    (inc,) = formats
    assert inc.code == "contradicts_business"
    assert inc.pointer == POINTER
    assert inc.detail == (
        "formato de hora «Utiliza el formato de 24 horas»; en este negocio, «3:00 p. m.»"
    )


def test_asking_for_the_business_format_is_not_a_contradiction() -> None:
    assert _contradictions("Usa el formato de 12 horas.", CARACAS) == []
    assert _contradictions(JEMMA_FIXED, CARACAS) == []
    assert _contradictions("Utiliza el formato de 24 horas.", MADRID) == []


def test_am_pm_in_a_24h_business_is_a_contradiction() -> None:
    assert _contradictions("Usa a. m. y p. m. al decir las horas.", MADRID) == [
        "formato de hora «Usa a. m. y p. m. al decir las horas»; en este negocio, «15:00»"
    ]
    assert _contradictions("Usa a. m. y p. m. al decir las horas.", CARACAS) == []


def test_a_bare_hour_is_not_a_format_instruction() -> None:
    assert _contradictions("Las citas de las 16:00 se confirman por la mañana.", CARACAS) == []
    assert _contradictions(JEMMA_UTC_RULE, CARACAS) == []
    assert _contradictions("Las citas de las 4:00 p. m. se confirman antes.", MADRID) == []


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("Utiliza el formato de 24 horas.", "24h"),
        ("Las horas, en formato 24h.", "24h"),
        ("Escribe las horas en formato 24 h, por favor.", "24h"),
        ("Usa el reloj de 24 horas.", "24h"),
        ("Usa el formato horario de 24 horas.", "24h"),
        ("Di las horas en formato de 12 horas.", "12h"),
        ("Usa a. m./p. m.", "12h"),
        ("Escribe las horas con am y pm.", "12h"),
        ("Always use the 24-hour format.", "24h"),
        ("Use AM/PM when you say a time.", "12h"),
        # Negada, pide la otra.
        ("No uses el formato de 24 horas.", "12h"),
        ("Nunca uses a. m. ni p. m.: di 15:00.", "24h"),
    ],
)
def test_explicit_format_instructions(text: str, asked: str) -> None:
    other = "12h" if asked == "24h" else "24h"
    assert format_asked(text, other) is not None, text
    assert format_asked(text, asked) is None, text


@pytest.mark.parametrize(
    "text",
    [
        "Abrimos las 24 horas, todos los días.",
        "Cancela con 24 horas de antelación.",
        "Recuerda la cita 12 horas antes.",
        "Tenemos horario de 24 horas en verano.",
        "El turno de 9 a. m. es el primero.",
    ],
)
def test_what_is_not_a_format_instruction(text: str) -> None:
    assert format_asked(text, "12h") is None
    assert format_asked(text, "24h") is None


def test_the_citation_is_the_whole_sentence_without_its_neighbours() -> None:
    cited = format_asked(JEMMA_LIMITS + " Sé amable.", "12h")
    assert cited == "Utiliza el formato de 24 horas"


# ── el horario de la ficha dicho en 12 h ────────────────────────────────────


def test_12h_ficha_hours_read_as_their_24h_hours() -> None:
    """«5:30 p. m.» son las 17: «de 9:00 a 17:30» no contradice la ficha."""
    assert _contradictions("Abrimos de 9:00 a 17:30 entre semana.", CARACAS) == []
    assert _contradictions("Abrimos de 9 a 5:30 pm entre semana.", CARACAS) == []
    assert _contradictions("Los sábados abrimos de 10 a 14.", CARACAS) == []
    assert _contradictions("Abrimos de 10 a 20 entre semana.", CARACAS) == ["horario «de 10 a 20»"]


def test_12h_special_dates_and_own_hours_read_as_their_24h_hours() -> None:
    facts = Facts(
        name="Jemma's Hair Salón",
        hours=CARACAS.hours,
        special_dates=("24/12/2026 (Nochebuena): de 10:00 a. m. a 1:00 p. m.",),
        locations=(
            "Sede Este · Horario propio: Abrimos todos los días de 8:00 p. m. a 11:00 p. m.",
        ),
        clock="12h",
    )
    assert _contradictions("El 24 abrimos de 10 a 13.", facts) == []
    assert _contradictions("En la sede Este abrimos de 20 a 23.", facts) == []

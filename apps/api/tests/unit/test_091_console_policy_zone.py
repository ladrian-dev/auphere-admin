"""Spec 091, T062 — la política del agente sin horario en la ficha (requisitos 7.2 y 3.1).

``agent_configs.policies["console"].schedule`` trae su zona, «UTC» por defecto, y
se guarda entera (``merge_console_policy`` hace ``model_dump``), así que una
política guardada lleva ``"timezone": "UTC"`` aunque nadie la eligiera. Con el
reloj del negocio (``BusinessClock``):

- esa «UTC» es la del negocio: el horario, «abierto o cerrado» y la hora de ahora
  se leen en su zona;
- el bloque «abierto o cerrado ahora» dice el día en el idioma del negocio y la
  hora en su formato («jueves 9:30 p. m.»);
- una zona que alguien sí eligió (otra que «UTC») se respeta.

Sin reloj, el bloque es el de siempre, byte a byte.

_Requisitos: 7.2, 3.1_
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from nexus_api.services.agent_console_policy import (
    ConsolePolicy,
    SchedulePolicy,
    is_open_now,
    merge_console_policy,
    read_console_policy,
    render_operating_policy,
)
from nexus_api.services.business.clock import BusinessClock

#: Jueves 3 de diciembre de 2026, 21:30 en Caracas; viernes 01:30 en UTC.
NOW = datetime(2026, 12, 4, 1, 30, tzinfo=UTC)
CARACAS = BusinessClock.of("America/Caracas", country="VE")
MADRID = BusinessClock.of("Europe/Madrid", country="ES")
US = BusinessClock.of("America/New_York", country="US")


def _stored(**schedule: Any) -> ConsolePolicy:
    """Una política como la lee el worker: guardada con ``merge_console_policy``."""
    weekly = [{"day": "thu", "open": "09:00", "close": "22:00"}]
    policy = ConsolePolicy.model_validate({"schedule": {"weekly": weekly, **schedule}})
    stored = merge_console_policy({}, policy, actor="tests")
    read = read_console_policy(stored)
    assert read is not None
    return read


def _now_line(block: str) -> str:
    [line] = [x for x in block.splitlines() if "Right now" in x]
    return line


def test_the_stored_policy_carries_utc_explicitly() -> None:
    """Por qué la regla mira el valor y no si vino: guardada, «UTC» siempre está."""
    assert _stored().schedule.timezone == "UTC"
    assert "timezone" in _stored().schedule.model_fields_set


def test_without_a_zone_it_uses_the_business_one_not_utc() -> None:
    block = render_operating_policy(_stored(), now=NOW, business=CARACAS)
    assert "(America/Caracas)" in block
    assert "UTC" not in block
    # En UTC ya es viernes y estaría cerrado; en Caracas es jueves y está abierto.
    assert "OPEN" in _now_line(block)
    assert is_open_now(_stored().schedule, now=NOW, business=CARACAS) is True
    assert is_open_now(_stored().schedule, now=NOW) is False


def test_the_now_block_is_in_the_business_format_and_language() -> None:
    line = _now_line(render_operating_policy(_stored(), now=NOW, business=CARACAS))
    assert "jueves 9:30 p. m." in line
    assert "21:30" not in line and "Thursday" not in line
    hours = render_operating_policy(_stored(), now=NOW, business=CARACAS)
    assert "jueves de 9:00 a. m. a 10:00 p. m." in hours


def test_a_24h_business_keeps_24h() -> None:
    block = render_operating_policy(_stored(), now=NOW, business=MADRID)
    assert "(Europe/Madrid)" in block
    # En Madrid son las 02:30 del viernes: cerrado.
    line = _now_line(block)
    # En 24 h, las palabras de antes (los mismos bytes salvo la zona), como en US1.
    assert "Friday 02:30" in line and "CLOSED" in line
    assert "p. m." not in block and "a. m." not in block


def test_an_english_business_says_it_in_english() -> None:
    line = _now_line(render_operating_policy(_stored(), now=NOW, business=US))
    assert "Thursday 8:30 PM" in line


def test_a_zone_someone_chose_is_kept() -> None:
    block = render_operating_policy(_stored(timezone="Europe/Madrid"), now=NOW, business=CARACAS)
    assert "(Europe/Madrid)" in block and "America/Caracas" not in block
    # La zona es la elegida; el formato y el idioma, los del negocio.
    assert "viernes 2:30 a. m." in _now_line(block)


def test_without_the_business_clock_the_block_is_byte_identical() -> None:
    policy = ConsolePolicy(
        schedule=SchedulePolicy(
            timezone="UTC",
            weekly=[{"day": "thu", "open": "09:00", "close": "22:00"}],  # type: ignore[list-item]
        )
    )
    assert render_operating_policy(policy, now=NOW) == (
        "Operating policy (set by the business — follow it):\n"
        "- Tone: warm and close (tú, friendly, concise).\n"
        "- Business hours (UTC): Thursday 09:00-22:00.\n"
        "  Right now it is Friday 01:30 local time — the business is CLOSED.\n"
        "  When closed, say so, give the next opening time and offer to take a message.\n"
        "- Escalate to a human when: the customer asks for a human; the customer is angry "
        "or distressed; the request is out of scope.\n"
        "- AI disclosure (mandatory): make clear at the start and whenever asked that you are "
        "an AI assistant, not a person. Never claim to be human."
    )

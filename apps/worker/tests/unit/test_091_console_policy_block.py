"""Spec 091, requisito 7.2: el bloque de política operativa del turno dice las
horas en el formato del negocio. Un negocio en 24 h recibe el bloque de siempre."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from nexus_worker.runtime.agent_loader import AgentBundle
from nexus_worker.runtime.console_context import render_operating_policy_block
from nexus_worker.runtime.pipeline import _build_handler_messages

# Jueves 2026-08-13, 21:30 en Caracas (UTC-4) = viernes 01:30 UTC.
_POLICIES: dict[str, Any] = {
    "console": {
        "schedule": {
            "timezone": "UTC",
            "weekly": [{"day": "thu", "open": "09:00", "close": "22:00"}],
        }
    }
}
_BEFORE = (
    "Operating policy (set by the business — follow it):\n"
    "- Tone: warm and close (tú, friendly, concise).\n"
    "- Business hours (UTC): Thursday 09:00-22:00.\n"
    "  Right now it is Friday 01:30 local time — the business is CLOSED.\n"
    "  When closed, say so, give the next opening time and offer to take a message."
)


def _block(clock: str, tz: str) -> str:
    from nexus_worker.runtime.turn_clock import simulated_clock

    bundle = AgentBundle(
        tenant_id=uuid.uuid4(),
        version=1,
        version_id=uuid.uuid4(),
        system_prompt="x",
        tools=frozenset(),
        policies=_POLICIES,
        timezone=tz,
        clock=clock,  # type: ignore[arg-type]
    )
    state = {"user_message": "hola", "channel_type": "whatsapp", "history": []}
    with simulated_clock(datetime(2026, 8, 14, 1, 30, tzinfo=UTC)):
        msgs = _build_handler_messages(
            state,  # type: ignore[arg-type]
            bundle,
            intent="info",
            kg_snapshot="",
        )
    return next(
        m["content"]
        for m in msgs
        if m["role"] == "system" and m["content"].startswith("Operating policy")
    )


_NOW = datetime(2026, 8, 14, 1, 30, tzinfo=UTC)


def test_a_12h_business_hears_its_hours_in_12h() -> None:
    from nexus_api.services.business.clock import BusinessClock

    business = BusinessClock.of("America/Caracas", country=None, chosen="12h")
    block = render_operating_policy_block(_POLICIES, now=_NOW, business=business)
    assert "- Business hours (America/Caracas): jueves de 9:00 a. m. a 10:00 p. m." in block
    assert "Right now it is jueves 9:30 p. m. local time" in block
    assert "09:00-22:00" not in block


def test_a_24h_business_gets_the_block_of_before_byte_for_byte() -> None:
    assert render_operating_policy_block(_POLICIES, now=_NOW) == _BEFORE + (
        "\n- Escalate to a human when: the customer asks for a human; the customer is angry "
        "or distressed; the request is out of scope.\n"
        "- AI disclosure (mandatory): make clear at the start and whenever asked that you are "
        "an AI assistant, not a person. Never claim to be human."
    )


def test_the_turn_reads_the_hours_in_the_business_zone_in_any_format() -> None:
    twelve = _block("12h", "America/Caracas")
    assert "jueves de 9:00 a. m. a 10:00 p. m." in twelve
    # En 24 h, las palabras de siempre, pero el horario se lee en la zona del negocio
    # y no en la «UTC» que la política guarda por defecto. (El «ahora» del bloque es el
    # reloj real, no el simulado del turno: aquí solo se mira la zona.)
    twenty_four = _block("24h", "America/Caracas")
    assert "- Business hours (America/Caracas): Thursday 09:00-22:00." in twenty_four
    assert "(UTC)" not in twenty_four and "a. m." not in twenty_four

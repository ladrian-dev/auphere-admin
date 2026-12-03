"""Spec 091, T012 (requisitos 1.3, 1.6, 2.3, 3.1 y 3.2): la hora del turno en el
formato del negocio.

En 12 h, la nota dice «3:00 p. m.» y lleva la frase de formato de research D4,
dentro de la misma nota: se escribe en cada turno y llega a todos los agentes a la
vez, también a los que viven en modo «instrucciones». En 24 h es **byte a byte** la
de hoy (``tests/fixtures/091_now_note_24h.json``, capturada de ``develop`` d947da25
antes de tocar nada): ningún otro cliente cambia (1.3).

El formato que llega al agente es el **efectivo** (1.6): el elegido en la ficha si lo
hay, si no el del país. Un negocio en ES que eligió 12 h habla en 12 h.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from nexus_worker.runtime import agent_loader
from nexus_worker.runtime.agent_loader import AgentBundle
from nexus_worker.runtime.pipeline import _build_handler_messages
from nexus_worker.runtime.turn_clock import (
    OWNER_BUSINESS,
    OWNER_PERSON,
    now_note,
    simulated_clock,
    turn_environment,
)

pytestmark = [pytest.mark.unit]

_GOLDEN = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "091_now_note_24h.json").read_text("utf-8")
)["now_note"]

#: La frase de research D4, tal cual.
_FORMAT_SENTENCE = (
    "Di las horas en formato de 12 horas, como «3:00 p. m.». Entiende cualquier forma "
    "(«3pm», «3 de la tarde», «15:00»); si no dice mañana o tarde, quédate con la que cae "
    "en el horario, y si caben las dos, pregunta."
)

#: Las 15:00 del jueves 3 de diciembre de 2026 en Caracas (UTC-4).
_CARACAS_15 = datetime(2026, 12, 3, 19, 0, tzinfo=UTC)


# ── 24 h: los bytes de hoy ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "case", _GOLDEN, ids=[f"{c['zone'] or 'empty'}-{c['now']}-{c['owner']}" for c in _GOLDEN]
)
def test_24h_is_byte_for_byte_the_note_of_today(case: dict[str, str]) -> None:
    now = datetime.fromisoformat(case["now"])
    assert now_note(case["zone"], clock="24h", now=now, owner=case["owner"]) == case["out"]
    # Quien no pasa formato (el compañero de consola, los dobles) recibe lo mismo.
    assert now_note(case["zone"], now=now, owner=case["owner"]) == case["out"]


def test_the_golden_covers_every_zone_and_owner() -> None:
    assert {c["zone"] for c in _GOLDEN} >= {"Europe/Madrid", "America/Caracas", "UTC", ""}
    assert {c["owner"] for c in _GOLDEN} == {OWNER_BUSINESS, OWNER_PERSON}


# ── 12 h ────────────────────────────────────────────────────────────────────


def test_12h_says_the_hour_in_12h_and_carries_the_format_sentence() -> None:
    note = now_note("America/Caracas", clock="12h", now=_CARACAS_15)

    assert note == (
        "Fecha y hora actuales en la zona horaria del negocio (America/Caracas): "
        "jueves 03/12/2026, 3:00 p. m. En formato ISO, hoy es 2026-12-03.\n"
        "Usa SIEMPRE esta fecha para resolver referencias relativas ('hoy', 'mañana', "
        "'el viernes', 'fin de mes', 'en 15 días') y para decidir si algo está vencido. "
        "NUNCA deduzcas el año ni la fecha de tu propio conocimiento: la de arriba es la "
        "única correcta.\n" + _FORMAT_SENTENCE
    )
    assert "15:00." not in note, "la hora del turno no sale en 24 h"
    assert ".." not in note, "«p. m.» ya acaba en punto"


@pytest.mark.parametrize(
    ("at", "said"),
    [
        (datetime(2026, 12, 3, 4, 5, tzinfo=UTC), "jueves 03/12/2026, 12:05 a. m."),
        (datetime(2026, 12, 3, 5, 0, tzinfo=UTC), "jueves 03/12/2026, 1:00 a. m."),
        (datetime(2026, 12, 3, 16, 0, tzinfo=UTC), "jueves 03/12/2026, 12:00 p. m."),
        (datetime(2026, 12, 4, 3, 59, tzinfo=UTC), "jueves 03/12/2026, 11:59 p. m."),
    ],
)
def test_12h_around_noon_and_midnight(at: datetime, said: str) -> None:
    note = now_note("America/Caracas", clock="12h", now=at)
    assert said in note
    assert note.endswith(_FORMAT_SENTENCE)


def test_12h_with_an_unknown_zone_still_falls_back_to_utc_visibly() -> None:
    note = now_note("Not/AZone", clock="12h", now=_CARACAS_15)
    assert "(UTC): jueves 03/12/2026, 7:00 p. m. En formato ISO" in note
    assert "Not/AZone" not in note
    assert note.endswith(_FORMAT_SENTENCE)


def test_the_format_sentence_is_only_for_12h() -> None:
    assert "formato de 12 horas" not in now_note("America/Caracas", clock="24h", now=_CARACAS_15)


# ── el compañero de consola no cambia ───────────────────────────────────────


def test_turn_environment_does_not_change() -> None:
    """Habla con una persona del partner, en su zona, y la persona no tiene país:
    queda en 24 h (research D4)."""
    (golden,) = [
        c["out"]
        for c in _GOLDEN
        if c["zone"] == "America/Caracas"
        and c["now"] == "2026-12-04T15:00:00+00:00"
        and c["owner"] == OWNER_PERSON
    ]
    env = turn_environment(
        timezone_name="America/Caracas",
        machine_present=True,
        now=datetime.fromisoformat("2026-12-04T15:00:00+00:00"),
    )
    assert env == golden + "\nTu máquina está conectada: puedes ejecutar ahora."
    assert "formato de 12 horas" not in env


# ── el turno del agente de canal lleva el formato del bundle ────────────────


def _bundle(*, timezone: str = "America/Caracas", clock: str = "24h") -> AgentBundle:
    return AgentBundle(
        tenant_id=uuid.uuid4(),
        version=1,
        version_id=uuid.uuid4(),
        system_prompt="Eres Sofía.",
        tools=frozenset(),
        timezone=timezone,
        clock=clock,  # type: ignore[arg-type]
    )


def _turn_note(bundle: AgentBundle) -> str:
    state = {"tenant_id": str(uuid.uuid4()), "channel_type": "whatsapp", "user_message": "hola"}
    with simulated_clock(_CARACAS_15):
        msgs = _build_handler_messages(state, bundle, intent="info", kg_snapshot="")  # type: ignore[arg-type]
    return next(m["content"] for m in msgs if "zona horaria del negocio" in m["content"])


def test_the_turn_of_a_12h_business_says_3_pm() -> None:
    note = _turn_note(_bundle(clock="12h"))
    assert "jueves 03/12/2026, 3:00 p. m. En formato ISO" in note
    assert note.endswith(_FORMAT_SENTENCE)


def test_the_turn_of_a_24h_business_is_the_note_of_today() -> None:
    assert _turn_note(_bundle(clock="24h")) == now_note(
        "America/Caracas", clock="24h", now=_CARACAS_15
    )
    assert _bundle().clock == "24h", "un bundle hecho a mano habla como hoy"


# ── el cargador: el formato efectivo llega al bundle ────────────────────────


class _Result:
    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self._row = row

    def one_or_none(self) -> tuple[Any, ...] | None:
        return self._row


class _Session:
    """Una sesión acotada de mentira: la zona del negocio y su ficha."""

    def __init__(self, profile: tuple[str | None, str | None] | None) -> None:
        self.profile = profile
        self.statements: list[str] = []

    async def scalar(self, stmt: Any) -> Any:
        return "America/Caracas"

    async def execute(self, stmt: Any) -> _Result:
        sql = str(stmt.compile(dialect=postgresql.dialect()))
        self.statements.append(sql)
        return _Result(self.profile if "business_profiles" in sql else None)


def _cfg() -> SimpleNamespace:
    return SimpleNamespace(
        agent_id=None,
        version=1,
        id=uuid.uuid4(),
        system_prompt_rendered="Eres la recepción.",
        tools=[],
        policies={},
        spec={},
        runtime_skills=[],
        runtime_mcp_servers=[],
        runtime_memory_tool=False,
        runtime_outcome_grader=False,
        runtime_mcp_connector=False,
        grader_mode="sampled",
        grader_sample_rate=0.1,
    )


@pytest.fixture
def _quiet_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    async def nothing(*a: Any, **k: Any) -> dict[str, Any]:
        return {}

    async def no_targets(*a: Any, **k: Any) -> tuple[Any, ...]:
        return ()

    monkeypatch.setattr(agent_loader, "load_bindings", nothing)
    monkeypatch.setattr(agent_loader, "runtime_snapshot", nothing)
    monkeypatch.setattr(agent_loader, "_reception_targets", no_targets)


@pytest.mark.asyncio
@pytest.mark.usefixtures("_quiet_reads")
@pytest.mark.parametrize(
    ("profile", "clock"),
    [
        (("ES", "12h"), "12h"),  # el elegido en la ficha, no el del país
        (("VE", "24h"), "24h"),
        (("VE", None), "12h"),  # «Según el país»
        (("ES", None), "24h"),
        ((None, None), "24h"),  # sin país, como hoy
        (None, "24h"),  # sin ficha, como hoy
    ],
)
async def test_the_loader_gives_the_effective_clock(
    profile: tuple[str | None, str | None] | None, clock: str
) -> None:
    session = _Session(profile)
    bundle = await agent_loader.bundle_of(session, uuid.uuid4(), _cfg())

    assert bundle.clock == clock
    assert bundle.timezone == "America/Caracas"
    (sql,) = [s for s in session.statements if "business_profiles" in s]
    assert "business_profiles.country" in sql
    assert "business_profiles.time_format" in sql

"""Spec 091, T017 (requisito 3.3): la nota de herramientas ya usadas dice la hora en
la zona y el formato del negocio, sin «UTC».

Hasta ahora cada línea decía «2026-11-04 18:27 UTC · herramienta: ok», y el modelo
tenía que pasar a la hora del negocio una hora que nadie le pedía pasar. Ahora es la
fecha y la hora locales, dichas como las dice el negocio: «2:27 p. m.» en Caracas,
«19:27» en Madrid.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from nexus_api.db.models import MessageDirection
from nexus_api.services.business.clock import BusinessClock

from nexus_worker.runtime import pipeline
from nexus_worker.runtime.agent_loader import AgentBundle
from nexus_worker.runtime.pipeline import _tools_already_used

pytestmark = [pytest.mark.unit]

_CARACAS = BusinessClock.of("America/Caracas", country="VE")
_MADRID = BusinessClock.of("Europe/Madrid", country="ES")


def _call(tool: str, *, at: str = "2026-11-04T18:27:04.123456+00:00") -> dict[str, Any]:
    return {"tool": tool, "status": "ok", "executed_at": at}


def _lines(note: dict[str, str] | None) -> list[str]:
    assert note is not None
    return [line for line in note["content"].splitlines() if line.startswith("- ")]


def test_a_12h_business_reads_its_own_hour_in_12h() -> None:
    assert _CARACAS.clock == "12h"
    note = _tools_already_used([[_call("reservas.book")]], clock=_CARACAS)

    assert _lines(note) == ["- 2026-11-04 2:27 p. m. · reservas.book: ok"]
    assert note is not None and "UTC" not in note["content"]


def test_a_24h_business_reads_its_own_hour_in_24h() -> None:
    assert _MADRID.clock == "24h"
    note = _tools_already_used([[_call("reservas.book")]], clock=_MADRID)

    assert _lines(note) == ["- 2026-11-04 19:27 · reservas.book: ok"]
    assert note is not None and "UTC" not in note["content"]


def test_the_day_is_the_business_day_not_the_utc_one() -> None:
    """02:10 UTC del 5 son las 22:10 del 4 en Caracas."""
    note = _tools_already_used(
        [[_call("reservas.book", at="2026-11-05T02:10:00+00:00")]], clock=_CARACAS
    )
    assert _lines(note) == ["- 2026-11-04 10:10 p. m. · reservas.book: ok"]


def test_a_time_without_offset_is_read_as_utc_and_a_broken_one_does_not_kill_the_turn() -> None:
    """Los sobres se escriben con ``datetime.now(UTC)``; uno sin desfase es UTC. Uno
    vacío o roto no trae hora, y la nota sigue diciendo qué herramienta corrió."""
    note = _tools_already_used(
        [
            [_call("a", at="2026-11-04T18:27:04")],
            [_call("b", at="")],
            [_call("c", at="ayer por la tarde")],
        ],
        clock=_CARACAS,
    )
    assert _lines(note) == [
        "- 2026-11-04 2:27 p. m. · a: ok",
        "- b: ok",
        "- c: ok",
    ]


def test_the_business_chosen_format_wins() -> None:
    """Un negocio en ES que eligió 12 h en la ficha (1.6)."""
    es_12h = BusinessClock.of("Europe/Madrid", country="ES", chosen="12h")
    note = _tools_already_used([[_call("reservas.book")]], clock=es_12h)
    assert _lines(note) == ["- 2026-11-04 7:27 p. m. · reservas.book: ok"]


# ── el turno la escribe con el reloj del bundle ─────────────────────────────


async def test_the_history_writes_the_note_with_the_clock_it_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [  # newest first, as the database gives them
        SimpleNamespace(
            id="reply",
            direction=MessageDirection.OUTBOUND,
            content="Cita confirmada",
            tool_calls=[_call("reservas.book")],
        ),
        SimpleNamespace(
            id="ask", direction=MessageDirection.INBOUND, content="Quiero cita", tool_calls=[]
        ),
    ]

    class _Session:
        async def execute(self, _query: Any) -> Any:
            return SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: rows), first=lambda: None
            )

    @asynccontextmanager
    async def _sessions() -> AsyncIterator[_Session]:
        yield _Session()

    @asynccontextmanager
    async def _scoped(_session: Any, _tenant: Any) -> AsyncIterator[None]:
        yield

    monkeypatch.setattr(pipeline, "get_sessionmaker", lambda: _sessions)
    monkeypatch.setattr(pipeline, "tenant_scoped_session", _scoped)

    history = await pipeline._load_recent_history(uuid.uuid4(), str(uuid.uuid4()), clock=_CARACAS)

    assert history[-1]["role"] == "system"
    assert "- 2026-11-04 2:27 p. m. · reservas.book: ok" in history[-1]["content"]
    assert "UTC" not in history[-1]["content"]


async def test_the_classify_node_passes_the_bundle_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def recent(*_a: Any, **k: Any) -> list[dict[str, str]]:
        seen.update(k)
        return []

    async def routed(*_a: Any, **_k: Any) -> tuple[str, dict[str, Any]]:
        return "info", {}

    bundle = AgentBundle(
        tenant_id=uuid.uuid4(),
        version=1,
        version_id=uuid.uuid4(),
        system_prompt="",
        tools=frozenset(),
        timezone="America/Caracas",
        clock="12h",
    )

    class _Loader:
        async def load(self, _tenant: uuid.UUID, _agent: uuid.UUID | None = None) -> AgentBundle:
            return bundle

    monkeypatch.setattr(pipeline, "_load_recent_history", recent)
    monkeypatch.setattr(pipeline, "_classify_routed", routed)
    node = pipeline.make_classify_node(_Loader(), SimpleNamespace())  # type: ignore[arg-type]

    out = await node(
        {  # type: ignore[arg-type]
            "tenant_id": str(bundle.tenant_id),
            "conversation_id": str(uuid.uuid4()),
            "user_message": "hola",
        }
    )

    assert out["intent"] == "info"
    clock = seen["clock"]
    assert isinstance(clock, BusinessClock)
    assert (clock.zone_name, clock.clock) == ("America/Caracas", "12h")

"""Spec 086 (CSO-1, 8.2; garantía 7) — el turno simulado de las pruebas no corre una
versión de otro agente.

``run_turn`` carga la versión por su id dentro del negocio (la RLS no la deja dentro
del agente). Si quien llama dice qué agente prueba y la versión es de otro, el turno
se rechaza antes de cargar nada más: ni el grafo ni ningún modelo, porque contestaría
el otro agente. Sin ``agent_id`` (el playground) sigue como antes.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from nexus_worker.runtime.llm import InMemoryProvider, LLMRouter
from nexus_worker.simulation import runner
from nexus_worker.simulation.runner import SimConversation, run_turn
from nexus_worker.simulation.world import World

pytestmark = pytest.mark.asyncio

TENANT = uuid.UUID("00000000-0000-4000-8000-000000000086")
TESTED = uuid.UUID("00000000-0000-4000-8000-0000000000a1")
OTHER = uuid.UUID("00000000-0000-4000-8000-0000000000a2")
VERSION = uuid.UUID("00000000-0000-4000-8000-0000000000f2")


class _Session:
    """La base: la versión ``VERSION`` es de ``OTHER``. Nada más se puede tocar."""

    def __init__(self) -> None:
        self.added: list[Any] = []

    async def get(self, _model: Any, _id: Any) -> Any:
        return SimpleNamespace(id=VERSION, agent_id=OTHER)

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None


async def test_a_version_of_another_agent_is_refused_before_any_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()

    @asynccontextmanager
    async def opened() -> AsyncIterator[_Session]:
        yield session

    @asynccontextmanager
    async def scoped(_session: Any, _tenant: uuid.UUID) -> AsyncIterator[None]:
        yield

    async def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("cargó el resto del turno con la versión de otro agente")

    monkeypatch.setattr(runner, "get_sessionmaker", lambda: opened)
    monkeypatch.setattr(runner, "tenant_scoped_session", scoped)
    monkeypatch.setattr(runner, "load_connector_tools", never)
    monkeypatch.setattr("nexus_worker.runtime.agent_loader.bundle_of", never)

    provider = InMemoryProvider()
    router = LLMRouter(
        provider=provider, classify_model="t/c", respond_model="t/r", fallback_model=""
    )
    conv = SimConversation(
        channel_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        identifier="sim::086",
    )

    with pytest.raises(LookupError, match="version_of_another_agent"):
        await run_turn(
            tenant_id=TENANT,
            version_id=VERSION,
            agent_id=TESTED,
            world=World(timezone="Europe/Madrid", now="2026-11-29T09:00:00+00:00", week=None),
            conv=conv,
            text="Hola",
            llm_router=router,
        )
    assert provider.calls == []
    assert session.added == [], "guardó el mensaje del cliente de un turno que no corre"

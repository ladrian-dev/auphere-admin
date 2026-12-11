"""Spec 102 (T046, requisitos 8.1 a 8.3 y 9.1): lo ilegible recibe un solo aviso.

Por el despachador y el grafo de verdad, contra la base, con un modelo de mentira:

1. un turno que solo trae ilegible (no soportado, «ver una vez» o una descarga
   fallida) lleva la nota de avisar sin suponer, y su fila saliente guarda
   ``details.notice='unreadable'``;
2. si se repite tras ese aviso sin nada legible entre medias, el agente calla con
   ``unreadable_repeat``, sin llamar al modelo;
3. con algo legible entre medias, el aviso vuelve;
4. un turno mixto lleva la nota de responder a lo legible y mencionar lo otro, y no
   marca la fila.

No depende del modo del silencio (decisión de la 102: el Requisito 8 no está detrás
del interruptor): aquí el modo es el de por defecto, ``off``.
"""

from __future__ import annotations

from typing import Any

import pytest
from langgraph.checkpoint.memory import MemorySaver
from nexus_worker.runtime.agent_loader import AgentLoader
from nexus_worker.runtime.dispatcher import accept_inbound, process_inbound
from nexus_worker.runtime.llm import InMemoryProvider, LLMCall, LLMRouter
from nexus_worker.runtime.pipeline import UNREADABLE_MIXED_NOTE, UNREADABLE_NOTE, build_pipeline

from nexus_api.core.log_pipeline import capture_rendered

from ._turn_world import World, inbound_rows, make_world, outbound_rows

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

NOTICE = "No puedo abrir ese tipo de mensaje, ¿me lo escribes?"


def _provider() -> InMemoryProvider:
    provider = InMemoryProvider()

    def responder(call: LLMCall) -> str:
        if call.role == "classify":
            return "fallback"
        return NOTICE

    provider.responder = responder
    return provider


def _pipeline(provider: InMemoryProvider) -> Any:
    router = LLMRouter(
        provider=provider, classify_model="t/c", respond_model="t/r", fallback_model=""
    )
    return build_pipeline(
        agent_loader=AgentLoader(),
        llm_router=router,
        checkpointer=MemorySaver(),
        use_ucm_formatter=False,
    )


def _poll(world: World) -> Any:
    return world.event(
        "[unsupported:poll]", kind="unsupported", details={"platform_type": "poll", "raw": "{}"}
    )


def _view_once(world: World) -> Any:
    return world.event(
        "[unsupported:unsupported]",
        kind="unsupported",
        details={"platform_type": "unsupported", "subtype": "view_once", "raw": "{}"},
    )


def _failed_photo(world: World) -> Any:
    # Un archivo sin archivo: la descarga no llegó a guardarlo.
    return world.event("[media:image]", kind="image", media_kind="image")


def _systems(call: LLMCall) -> list[str]:
    return [str(m.get("content")) for m in call.messages if m.get("role") == "system"]


def _handler_calls(provider: InMemoryProvider) -> list[LLMCall]:
    return [c for c in provider.calls if c.role != "classify"]


@pytest.mark.parametrize("first", [_poll, _view_once, _failed_photo])
async def test_an_unreadable_turn_gets_one_notice_and_then_silence(
    db_session: Any, first: Any
) -> None:
    world = await make_world(db_session)
    provider = _provider()
    pipeline = _pipeline(provider)

    await process_inbound(first(world), pipeline=pipeline)

    [handler] = _handler_calls(provider)
    assert UNREADABLE_NOTE in _systems(handler)
    [notice] = await outbound_rows(world)
    assert notice.content == NOTICE
    assert notice.details == {"notice": "unreadable"}

    calls_before = len(provider.calls)
    with capture_rendered() as out:
        result = await process_inbound(_poll(world), pipeline=pipeline)

    assert result.get("turn") == "silent"
    assert len(provider.calls) == calls_before, "no interviene el modelo"
    assert len(await outbound_rows(world)) == 1, "el aviso no se repite"
    _, repeat = await inbound_rows(world)
    assert repeat.no_reply_reason == "unreadable_repeat"
    [done] = [x for x in out.lines if x.get("event") == "pipeline.run.done"]
    assert (done["outcome"], done["reason"]) == ("silent", "unreadable_repeat")


async def test_something_readable_in_between_brings_the_notice_back(db_session: Any) -> None:
    world = await make_world(db_session)
    provider = _provider()
    pipeline = _pipeline(provider)
    await process_inbound(_poll(world), pipeline=pipeline)
    await process_inbound(world.event("hola"), pipeline=pipeline)

    await process_inbound(_view_once(world), pipeline=pipeline)

    rows = await outbound_rows(world)
    assert len(rows) == 3
    assert [r.details for r in rows] == [{"notice": "unreadable"}, None, {"notice": "unreadable"}]
    assert all(r.no_reply_reason is None for r in await inbound_rows(world))


async def test_a_mixed_turn_answers_the_readable_and_mentions_the_rest(db_session: Any) -> None:
    world = await make_world(db_session)
    provider = _provider()
    pipeline = _pipeline(provider)
    await accept_inbound(world.event("Te mando la foto del corte que quiero"))

    await process_inbound(_view_once(world), pipeline=pipeline)

    [handler] = _handler_calls(provider)
    systems = _systems(handler)
    assert UNREADABLE_MIXED_NOTE in systems
    assert UNREADABLE_NOTE not in systems
    [reply] = await outbound_rows(world)
    assert reply.details is None, "solo el aviso de un turno ilegible lleva la marca"

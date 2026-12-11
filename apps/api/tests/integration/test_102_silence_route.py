"""Spec 102 (T038, requisitos 4.1 a 4.3, 4.5, 4.8 y 9.1): un turno que calla, de punta
a punta y contra la base.

Por el despachador de verdad, con el grafo de verdad (``build_pipeline`` con
``MemorySaver``: dos turnos en el mismo hilo) y un modelo de mentira que responde
como uno con la salida forzada (``anthropic/…``; a ``t/c`` nunca se le pide
``silent``):

- con ``on`` y un cierre, el turno termina sin respuesta y sin disculpa, el mensaje
  queda con ``no_reply_reason='closing'``, el registro del turno en ``done`` con su
  motivo, el contador de descartes a 0 y ``pipeline.run.done outcome=silent``;
- con ``shadow``, responde por la misma ruta que con ``off`` y deja
  ``turn.silence_decision applied=false``;
- con una persona al mando no se decide nada: ni se llama al clasificador.

La parte sin base (vetos, evento, grafo) está en
``apps/worker/tests/unit/test_102_silence_route.py``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
import pytest_asyncio
import sqlalchemy as sa
from langgraph.checkpoint.memory import MemorySaver
from nexus_worker.runtime.agent_loader import AgentLoader
from nexus_worker.runtime.dispatcher import process_inbound
from nexus_worker.runtime.llm import InMemoryProvider, LLMCall, LLMRouter
from nexus_worker.runtime.pipeline import _EMPTY_RESPONSE_FALLBACK, build_pipeline

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Conversation, TurnEffect
from nexus_api.services import agent_silence

from ._turn_world import World, conversation_of, inbound_rows, make_world, outbound_rows

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

SetMode = Callable[[str], Awaitable[None]]
ASK = "¿Me reservas el martes a las cinco?"
BOOKED = "Perfecto, lo tengo en cuenta para el martes."
THANKS = "gracias"


async def _clear_mode() -> None:
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            sa.text("DELETE FROM platform_settings WHERE key = :k"),
            {"k": agent_silence.SETTING_KEY},
        )
    agent_silence.invalidate()


@pytest_asyncio.fixture
async def silence_mode() -> AsyncIterator[SetMode]:
    async def set_mode(mode: str) -> None:
        async with get_sessionmaker()() as session, session.begin():
            await agent_silence.store_mode(session, mode, actor="test")  # type: ignore[arg-type]
        agent_silence.invalidate()

    await _clear_mode()
    yield set_mode
    await _clear_mode()


def _latest(call: LLMCall) -> str:
    """El último mensaje del cliente, tal como lo marca ``classification_messages``."""
    quoted = str(call.messages[-1]["content"])
    if "</conversation>" not in quoted:
        return ""
    line = quoted.split("</conversation>")[0].strip().splitlines()[-1]
    return line.split("] ", 1)[-1]


def _provider(silent_on: frozenset[str] = frozenset({THANKS})) -> InMemoryProvider:
    """El clasificador dice ``book`` a la pregunta y ``fallback`` (con ``silent``) al
    cierre; el manejador contesta."""
    provider = InMemoryProvider()

    def responder(call: LLMCall) -> str:
        if call.role == "classify":
            latest = _latest(call)
            label = "book" if "reserv" in latest else "fallback"
            return json.dumps({"label": label, "silent": latest in silent_on})
        return BOOKED if call.role == "book" else "¡De nada! ¿Te ayudo con algo más?"

    provider.responder = responder
    return provider


def _pipeline(provider: InMemoryProvider) -> Any:
    router = LLMRouter(
        provider=provider,
        classify_model="anthropic/claude-haiku-5-5",
        respond_model="t/r",
        fallback_model="",
        retry_backoff_s=0.0,
    )
    return build_pipeline(
        agent_loader=AgentLoader(),
        llm_router=router,
        checkpointer=MemorySaver(),
        use_ucm_formatter=False,
    )


async def _record(world: World, turn_id: Any) -> dict[str, Any]:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, world.tenant_id):
        row = (
            await s.execute(
                sa.select(TurnEffect.result).where(TurnEffect.idempotency_key == f"{turn_id}:turn")
            )
        ).scalar_one()
    return dict(row or {})


async def _set_streak(world: World, value: int) -> None:
    conv = await conversation_of(world)
    async with get_sessionmaker()() as s, tenant_scoped_session(s, world.tenant_id):
        await s.execute(
            sa.update(Conversation).where(Conversation.id == conv.id).values(discard_streak=value)
        )
        await s.commit()


def _lines(lines: list[dict[str, Any]], event: str) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == event]


# ── on ───────────────────────────────────────────────────────────────────────


async def test_on_a_closing_with_nothing_pending_gets_no_reply(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    provider = _provider()
    pipeline = _pipeline(provider)
    await process_inbound(world.event(ASK), pipeline=pipeline)
    assert [r.content for r in await outbound_rows(world)] == [BOOKED]
    await _set_streak(world, 1)

    with capture_rendered() as out:
        result = await process_inbound(world.event(THANKS), pipeline=pipeline)

    assert result.get("turn") == "silent"
    assert result.get("response") == "", "lo que dejó el turno anterior no se arrastra"
    assert not result.get("interactive_payload")
    assert result.get("turn_failure") is None
    replies = await outbound_rows(world)
    assert [r.content for r in replies] == [BOOKED], "ni respuesta ni disculpa"
    assert all(_EMPTY_RESPONSE_FALLBACK not in (r.content or "") for r in replies)
    asked, thanks = await inbound_rows(world)
    assert asked.no_reply_reason is None
    assert thanks.no_reply_reason == "closing"
    assert thanks.turn_id is not None
    assert (await conversation_of(world)).discard_streak == 0, "callar pone el contador a 0"
    record = await _record(world, thanks.turn_id)
    assert (record["state"], record.get("reason")) == ("done", "closing")
    [done] = _lines(out.lines, "pipeline.run.done")
    assert (done["outcome"], done["reason"]) == ("silent", "closing")
    [decision] = _lines(out.lines, "turn.silence_decision")
    assert decision["applied"] is True
    assert decision["tenant_id"] == str(world.tenant_id)
    handler_roles = [c.role for c in provider.calls if c.role != "classify"]
    assert handler_roles == ["book"], "el turno del cierre no llega al manejador"
    for line in out.lines:
        assert THANKS not in json.dumps(line, ensure_ascii=False), "ningún evento lleva texto"


async def test_on_a_yes_to_a_question_is_answered(db_session: Any, silence_mode: SetMode) -> None:
    """El clasificador no pide callar: responde, con su ruta de siempre."""
    await silence_mode("on")
    world = await make_world(db_session)
    pipeline = _pipeline(_provider(silent_on=frozenset()))
    await process_inbound(world.event(ASK), pipeline=pipeline)

    result = await process_inbound(world.event("sí"), pipeline=pipeline)

    assert result.get("turn") != "silent"
    assert len(await outbound_rows(world)) == 2
    assert all(r.no_reply_reason is None for r in await inbound_rows(world))


async def test_on_a_question_mark_vetoes_the_model(db_session: Any, silence_mode: SetMode) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    text = "gracias, ¿y el sábado abren?"
    pipeline = _pipeline(_provider(silent_on=frozenset({text})))
    await process_inbound(world.event(ASK), pipeline=pipeline)

    with capture_rendered() as out:
        await process_inbound(world.event(text), pipeline=pipeline)

    assert len(await outbound_rows(world)) == 2
    [decision] = _lines(out.lines, "turn.silence_decision")
    assert (decision["silent"], decision["veto"], decision["applied"]) == (True, "question", False)


# ── shadow y off ─────────────────────────────────────────────────────────────


async def test_shadow_answers_by_the_same_route_as_off_and_logs_the_decision(
    db_session: Any, silence_mode: SetMode
) -> None:
    routes: dict[str, list[str]] = {}
    for mode in ("off", "shadow"):
        await silence_mode(mode)
        world = await make_world(db_session)
        provider = _provider()
        pipeline = _pipeline(provider)
        await process_inbound(world.event(ASK), pipeline=pipeline)
        with capture_rendered() as out:
            result = await process_inbound(world.event(THANKS), pipeline=pipeline)
        assert result.get("turn") != "silent"
        assert len(await outbound_rows(world)) == 2, mode
        assert all(r.no_reply_reason is None for r in await inbound_rows(world))
        routes[mode] = [c.role for c in provider.calls if c.role != "classify"]
        decisions = _lines(out.lines, "turn.silence_decision")
        if mode == "off":
            assert decisions == []
        else:
            [decision] = decisions
            assert (decision["mode"], decision["silent"], decision["applied"]) == (
                "shadow",
                True,
                False,
            )
    assert routes["shadow"] == routes["off"] == ["book", "fallback"]


# ── una persona al mando ─────────────────────────────────────────────────────


async def test_with_a_person_in_charge_nothing_is_decided(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    provider = _provider()
    pipeline = _pipeline(provider)
    await process_inbound(world.event(ASK), pipeline=pipeline)
    conv = await conversation_of(world)
    async with get_sessionmaker()() as s, tenant_scoped_session(s, world.tenant_id):
        await s.execute(
            sa.update(Conversation)
            .where(Conversation.id == conv.id)
            .values(agent_active=False, takeover_context={"operator_id": "luis@cultor"})
        )
        await s.commit()
    calls_before = len(provider.calls)

    with capture_rendered() as out:
        await process_inbound(world.event(THANKS), pipeline=pipeline)

    assert len(provider.calls) == calls_before, "ni siquiera se clasifica"
    assert _lines(out.lines, "turn.silence_decision") == []
    _, thanks = await inbound_rows(world)
    assert thanks.no_reply_reason is None, "manda la persona, como hoy"

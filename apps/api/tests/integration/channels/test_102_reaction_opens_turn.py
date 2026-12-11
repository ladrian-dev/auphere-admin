"""Spec 102, T040: una reacción al último mensaje del agente abre turno, solo con el
silencio encendido (3.2, D12).

Por el despachador y el grafo de verdad, contra la base:

1. con ``on``, un 👍 al último mensaje del agente abre turno: responde si ese mensaje
   preguntó algo y calla si no (lo decide el clasificador, que ve el mensaje del
   agente; aquí uno de mentira que mira si acaba en «?»);
2. con ``off`` o ``shadow`` no abre turno, como hoy;
3. un 👍 a un mensaje anterior nunca abre turno; uno a cualquiera de las filas de la
   última respuesta (texto y componente), sí;
4. retirar una reacción nunca abre turno;
5. toda reacción que no abre turno queda con ``no_reply_reason='reaction'``;
6. una entrega repetida de la reacción que abrió turno lo vuelve a pedir, aunque el
   modo haya cambiado entre medias: lo dice la fila guardada, no el modo.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
import pytest_asyncio
import sqlalchemy as sa
from langgraph.checkpoint.memory import MemorySaver
from nexus_worker.runtime.agent_loader import AgentLoader
from nexus_worker.runtime.dispatcher import accept_inbound, process_inbound
from nexus_worker.runtime.llm import InMemoryProvider, LLMCall, LLMRouter
from nexus_worker.runtime.pipeline import build_pipeline

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Message, MessageDirection, MessageStatus
from nexus_api.services import agent_silence

from .._turn_world import RecordingPipeline, World, conversation_of, make_world, outbound_rows

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

SetMode = Callable[[str], Awaitable[None]]
QUESTION = "¿Te reservo el martes a las 10:00?"
DONE = "Hecho, quedó anotado."
ANSWER = "Genial, seguimos entonces."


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


def _provider() -> InMemoryProvider:
    """Calla (``silent``) si el último mensaje del agente no preguntó nada."""
    provider = InMemoryProvider()

    def responder(call: LLMCall) -> str:
        if call.role == "classify":
            quoted = str(call.messages[-1]["content"])
            said = [ln for ln in quoted.splitlines() if ln.startswith("[assistant]")]
            asked = bool(said) and said[-1].rstrip().endswith("?")
            return json.dumps({"label": "book", "silent": not asked})
        return ANSWER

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


async def _opened(world: World) -> None:
    """La conversación ya existe y su primer mensaje ya tuvo su turno."""
    await process_inbound(world.event("hola"), pipeline=RecordingPipeline())


async def _agent_says(
    world: World,
    text: str,
    wamid: str,
    *,
    turn_id: uuid.UUID | None = None,
    interactive: dict[str, Any] | None = None,
    user: str = "+34600111222",
) -> None:
    conv = await conversation_of(world, user)
    async with get_sessionmaker()() as s, tenant_scoped_session(s, world.tenant_id):
        s.add(
            Message(
                tenant_id=world.tenant_id,
                conversation_id=conv.id,
                direction=MessageDirection.OUTBOUND,
                status=MessageStatus.SENT,
                content=text,
                actor_kind="agent",
                agent_id=world.agent_id,
                provider_message_id=wamid,
                turn_id=turn_id,
                interactive_payload=interactive,
            )
        )
        await s.commit()


def _reaction(world: World, target: str, emoji: str = "👍", wamid: str | None = None) -> Any:
    return world.event(
        f"[reaction:{emoji or '(removed)'}:on={target}]",
        kind="reaction",
        reaction_emoji=emoji,
        reaction_target_wamid=target,
        wamid=wamid or f"wamid.r.{uuid.uuid4().hex}",
    )


async def _reaction_row(world: World) -> Message:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, world.tenant_id):
        row = (
            await s.execute(
                sa.select(Message).where(
                    Message.direction == MessageDirection.INBOUND,
                    Message.reaction_target_wamid.is_not(None),
                )
            )
        ).scalar_one()
        s.expunge(row)
        return row


# ── 1: con on, abre turno ────────────────────────────────────────────────────


async def test_on_a_thumbs_up_to_a_question_opens_a_turn_and_is_answered(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.q")
    provider = _provider()

    result = await process_inbound(_reaction(world, "wamid.q"), pipeline=_pipeline(provider))

    assert result.get("skipped") is None and result.get("turn") != "silent"
    reaction = await _reaction_row(world)
    assert reaction.details == {"opens_turn": True}
    assert reaction.turn_id is not None
    assert reaction.no_reply_reason is None
    assert [r.content for r in await outbound_rows(world)][-1] == ANSWER
    [classify] = [c for c in provider.calls if c.role == "classify"]
    quoted = str(classify.messages[-1]["content"])
    assert f"[assistant] {QUESTION}" in quoted, "el clasificador ve lo que preguntó el agente"
    [handler] = [c for c in provider.calls if c.role == "book"]
    assert handler.messages[-1]["content"] == "[reaction:👍]", "sin el id del mensaje"


async def test_on_a_thumbs_up_to_a_statement_opens_a_turn_and_stays_silent(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, DONE, "wamid.d")

    result = await process_inbound(_reaction(world, "wamid.d"), pipeline=_pipeline(_provider()))

    assert result.get("turn") == "silent"
    reaction = await _reaction_row(world)
    assert reaction.details == {"opens_turn": True}
    assert reaction.no_reply_reason == "closing"
    assert [r.content for r in await outbound_rows(world)] == [DONE]


async def test_any_row_of_the_last_reply_counts(db_session: Any, silence_mode: SetMode) -> None:
    """La última respuesta pueden ser dos filas (texto y componente): las dos son «el
    último mensaje del agente»."""
    await silence_mode("on")
    world = await make_world(db_session)
    await _opened(world)
    turn = uuid.uuid4()
    await _agent_says(world, "Tengo el martes a las 10:00.", "wamid.text", turn_id=turn)
    await _agent_says(
        world,
        QUESTION,
        "wamid.buttons",
        turn_id=turn,
        interactive={"body": QUESTION, "buttons": [{"id": "y", "title": "Sí"}]},
    )

    accepted = await accept_inbound(_reaction(world, "wamid.text"))

    assert accepted.no_turn is None
    assert (await _reaction_row(world)).details == {"opens_turn": True}


# ── 2 a 5: no abre turno ─────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", ["off", "shadow"])
async def test_off_or_shadow_never_open_a_turn(
    db_session: Any, silence_mode: SetMode, mode: str
) -> None:
    await silence_mode(mode)
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.q")
    provider = _provider()

    result = await process_inbound(_reaction(world, "wamid.q"), pipeline=_pipeline(provider))

    assert result.get("skipped") == "reaction"
    assert provider.calls == []
    reaction = await _reaction_row(world)
    assert reaction.turn_id is None
    assert reaction.no_reply_reason == "reaction"
    assert reaction.details == {"opens_turn": False}


async def test_a_reaction_to_an_earlier_message_never_opens_a_turn(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.old")
    await _agent_says(world, DONE, "wamid.new")
    provider = _provider()

    result = await process_inbound(_reaction(world, "wamid.old"), pipeline=_pipeline(provider))

    assert result.get("skipped") == "reaction"
    assert provider.calls == []
    reaction = await _reaction_row(world)
    assert reaction.no_reply_reason == "reaction"
    assert reaction.details == {"opens_turn": False}


async def test_taking_a_reaction_back_never_opens_a_turn(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.q")

    accepted = await accept_inbound(_reaction(world, "wamid.q", emoji=""))

    assert accepted.no_turn == "reaction"
    assert (await _reaction_row(world)).no_reply_reason == "reaction"


async def test_a_reaction_to_a_customer_message_never_opens_a_turn(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    await accept_inbound(world.event("¿abren el sábado?", wamid="wamid.mine"))

    accepted = await accept_inbound(_reaction(world, "wamid.mine"))

    assert accepted.no_turn == "reaction"


async def test_a_reaction_to_another_conversations_message_never_opens_a_turn(
    db_session: Any, silence_mode: SetMode
) -> None:
    """Garantía 8: el id del mensaje lo manda el cliente; se busca solo en su
    conversación. El último mensaje del agente a otro cliente del mismo negocio no abre
    turno aquí."""
    await silence_mode("on")
    world = await make_world(db_session)
    other = "+34600999888"
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.mine")
    # El más reciente del negocio es el de la otra conversación: sin el filtro por
    # conversación, la búsqueda lo tomaría por «el último mensaje del agente».
    await process_inbound(world.event("hola", user=other), pipeline=RecordingPipeline())
    await _agent_says(world, DONE, "wamid.other", user=other)

    accepted = await accept_inbound(_reaction(world, "wamid.other"))

    assert accepted.no_turn == "reaction"
    assert (await _reaction_row(world)).details == {"opens_turn": False}


# ── 6: la entrega repetida ───────────────────────────────────────────────────


async def test_a_redelivered_opener_still_asks_for_its_turn(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("on")
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.q")
    event = _reaction(world, "wamid.q", wamid="wamid.r.once")
    first = await accept_inbound(event)
    await silence_mode("off")

    again = await accept_inbound(event)

    assert first.no_turn is None
    assert again.duplicate is True
    assert again.no_turn is None, "lo dice la fila guardada, no el modo de ahora"


async def test_a_redelivered_plain_reaction_stays_without_turn(
    db_session: Any, silence_mode: SetMode
) -> None:
    await silence_mode("off")
    world = await make_world(db_session)
    await _opened(world)
    await _agent_says(world, QUESTION, "wamid.q")
    event = _reaction(world, "wamid.q", wamid="wamid.r.twice")
    await accept_inbound(event)
    await silence_mode("on")

    again = await accept_inbound(event)

    assert again.duplicate is True
    assert again.no_turn == "reaction"

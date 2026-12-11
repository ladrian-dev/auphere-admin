"""Spec 102, T023 y T024: el modelo lee cada mensaje una vez (7.1) y el historial
no lleva marcas sueltas (3.4).

- T023: con una ráfaga de tres mensajes, ninguno de los tres entra en el
  historial (van en el mensaje del turno), y el límite del historial sigue
  contando solo mensajes anteriores. Sin ráfaga, el historial es el de antes, y
  ``forced_escalation`` cuenta lo mismo.
- T024: las reacciones sin turno, las ediciones, los borrados y los no
  soportados no entran. Un mensaje editado se lee con el texto que quedó.

Van con la base de verdad (``_load_recent_history`` lee ``messages``): en
``apps/api/tests/integration`` y no en las pruebas unitarias del worker.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from nexus_worker.runtime import turns
from nexus_worker.runtime.console_context import forced_escalation
from nexus_worker.runtime.dispatcher import accept_inbound
from nexus_worker.runtime.pipeline import _load_recent_history

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Message, MessageDirection

from ._turn_world import make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

#: Un tope de tres turnos del cliente: el tercero pasa a una persona.
POLICIES = {
    "console": {
        "schema_version": 1,
        "identity": {"name": "Sofía", "persona": "recepcionista"},
        "tone": {"style": "formal", "guidance": ""},
        "objective": "agendar citas",
        "schedule": {
            "timezone": "Europe/Madrid",
            "weekly": [{"day": "mon", "open": "09:00", "close": "18:00"}],
            "closed_message": "Cerrado, te escribimos mañana.",
        },
        "languages": {"primary": "es", "allowed": ["es", "en"]},
        "escalation": {
            "enabled": True,
            "triggers": ["after_n_turns"],
            "after_n_turns": 3,
            "handoff_message": "Te paso con una persona.",
        },
        "ai_disclosure": {"enabled": True, "disclosure_message": "Soy un asistente virtual."},
    },
}


async def _add(world: Any, conversation_id: Any, content: str, **values: Any) -> None:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        s.add(
            Message(
                tenant_id=world.tenant_id,
                conversation_id=conversation_id,
                direction=values.pop("direction", MessageDirection.INBOUND),
                content=content,
                tool_calls=[],
                **values,
            )
        )
        await s.commit()


async def _earlier(world: Any) -> Any:
    """Dos idas y vueltas ya respondidas."""
    first = await accept_inbound(world.event("hola", wamid="w.1"))
    conversation_id = first.conversation_id
    claim = await turns.claim_turn(world.tenant_id, conversation_id)
    assert claim.turn is not None
    await turns.finish_turn(claim.turn, state="done")
    await _add(
        world, conversation_id, "¡Hola! ¿En qué te ayudo?", direction=MessageDirection.OUTBOUND
    )
    await accept_inbound(world.event("¿abren el sábado?", wamid="w.2"))
    claim = await turns.claim_turn(world.tenant_id, conversation_id)
    assert claim.turn is not None
    await turns.finish_turn(claim.turn, state="done")
    await _add(world, conversation_id, "Sí, de 10 a 14.", direction=MessageDirection.OUTBOUND)
    return conversation_id


def _texts(history: list[dict[str, str]]) -> list[str]:
    return [m["content"] for m in history if m["role"] in {"user", "assistant"}]


async def test_a_burst_is_read_once(db_session) -> None:
    world = await make_world(db_session)
    conversation_id = await _earlier(world)
    burst = ("quiero cita", "para mañana", "a las 5")
    for n, text in enumerate(burst):
        await accept_inbound(world.event(text, wamid=f"w.burst.{n}"))
    claim = await turns.claim_turn(world.tenant_id, conversation_id)
    assert claim.turn is not None and len(claim.turn.message_ids) == 3

    with turns.turn_scope(claim.turn):
        history = await _load_recent_history(
            world.tenant_id,
            str(conversation_id),
            exclude_message_id=str(claim.turn.turn_id),
        )
        short = await _load_recent_history(
            world.tenant_id,
            str(conversation_id),
            exclude_message_id=str(claim.turn.turn_id),
            limit=2,
        )

    texts = _texts(history)
    assert not set(burst) & set(texts), "la ráfaga va en el mensaje del turno, no aquí"
    assert texts == ["hola", "¡Hola! ¿En qué te ayudo?", "¿abren el sábado?", "Sí, de 10 a 14."]
    assert _texts(short) == ["¿abren el sábado?", "Sí, de 10 a 14."], (
        "el límite cuenta mensajes anteriores, no los de la ráfaga"
    )


async def test_without_a_burst_the_history_and_the_turn_cap_are_unchanged(db_session) -> None:
    world = await make_world(db_session)
    conversation_id = await _earlier(world)
    await accept_inbound(world.event("gracias", wamid="w.single"))
    claim = await turns.claim_turn(world.tenant_id, conversation_id)
    assert claim.turn is not None

    before = await _load_recent_history(
        world.tenant_id, str(conversation_id), exclude_message_id=str(claim.turn.turn_id)
    )
    with turns.turn_scope(claim.turn):
        now = await _load_recent_history(
            world.tenant_id, str(conversation_id), exclude_message_id=str(claim.turn.turn_id)
        )

    assert now == before
    assert sum(m["role"] == "user" for m in now) == 2
    assert forced_escalation(POLICIES, now) is True, "el tope de turnos cuenta igual que antes"


async def test_the_history_skips_reactions_edits_deletes_and_unsupported(db_session) -> None:
    world = await make_world(db_session)
    conversation_id = await _earlier(world)
    await _add(
        world,
        conversation_id,
        "texto final",
        previous_content="texto viejo",
        edited_at=datetime.now(UTC),
    )
    await _add(
        world,
        conversation_id,
        "[reaction:👍:on=w.out]",
        kind="reaction",
        reaction_emoji="👍",
        reaction_target_wamid="w.out",
        no_reply_reason="reaction",
    )
    await _add(world, conversation_id, "[reaction:❤:on=w.old]", reaction_target_wamid="w.old")
    await _add(world, conversation_id, "", kind="edit", no_reply_reason="edit")
    await _add(world, conversation_id, "[unsupported:edit]")
    await _add(world, conversation_id, "", kind="delete", no_reply_reason="delete")
    await _add(world, conversation_id, "[unsupported:poll]", kind="unsupported")

    history = await _load_recent_history(world.tenant_id, str(conversation_id))

    texts = _texts(history)
    assert "texto final" in texts
    assert "texto viejo" not in texts
    assert not [t for t in texts if t.startswith(("[reaction:", "[unsupported:"))], texts

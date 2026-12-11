"""Spec 103 (1.5): una reacción guardada avisa a la Bandeja abierta.

La consola pinta la reacción sobre su mensaje (y la quita si se retiró). Para verlo
sin recargar, una reacción que no abre turno publica ``conversation.updated`` en
``inbox:{tenant}``, como una edición o un borrado (102, T017):

- después de guardarse, por los dos caminos del consumidor (con ventana,
  ``_save_and_schedule``, y en línea, ``process_inbound``);
- sin nada del cliente: ni el emoji ni el mensaje al que apunta;
- una sola vez: la entrega repetida de la misma reacción no vuelve a avisar.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from nexus_worker.runtime import turns
from nexus_worker.runtime.dispatcher import accept_inbound, process_inbound
from nexus_worker.streams.consumer import _save_and_schedule

from .._turn_world import RecordingPipeline, World, make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


class _Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, channel: str, body: str) -> int:
        self.published.append((channel, json.loads(body)))
        return 1

    def updates(self, world: World) -> list[dict[str, Any]]:
        return [
            body
            for channel, body in self.published
            if channel == f"inbox:{world.tenant_id}" and body.get("event") == "conversation.updated"
        ]


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    rec = _Recorder()
    monkeypatch.setattr("nexus_api.core.redis_client.get_redis", lambda: rec)
    return rec


async def _conversation(world: World) -> uuid.UUID:
    """La conversación ya existe y su primer mensaje ya tuvo su turno."""
    first = await accept_inbound(world.event("hola", wamid="wamid.first"))
    assert first.conversation_id is not None
    claim = await turns.claim_turn(world.tenant_id, first.conversation_id)
    assert claim.turn is not None
    await turns.finish_turn(claim.turn, state="done")
    return first.conversation_id


def _reaction(world: World, emoji: str = "😍", wamid: str | None = None) -> Any:
    return world.event(
        f"[reaction:{emoji or '(removed)'}:on=wamid.first]",
        kind="reaction",
        reaction_emoji=emoji,
        reaction_target_wamid="wamid.first",
        wamid=wamid or f"wamid.r.{uuid.uuid4().hex}",
    )


async def _by_consumer(world: World, event: Any) -> dict[str, Any]:
    return await _save_and_schedule(
        None,  # type: ignore[arg-type]  # una reacción sin turno no programa nada
        event,
        stream="nexus:inbound:standard",
        window_ms=1500,
    )


async def _inline(world: World, event: Any) -> dict[str, Any]:
    return await process_inbound(event, pipeline=RecordingPipeline())


@pytest.mark.parametrize("deliver", [_by_consumer, _inline], ids=["windowed", "inline"])
@pytest.mark.parametrize("emoji", ["😍", ""], ids=["reacts", "takes-it-back"])
async def test_a_reaction_updates_the_open_inbox(
    db_session: Any, recorder: _Recorder, deliver: Any, emoji: str
) -> None:
    world = await make_world(db_session)
    conversation_id = await _conversation(world)
    recorder.published.clear()

    result = await deliver(world, _reaction(world, emoji))

    assert result.get("skipped") == "reaction"
    updates = recorder.updates(world)
    assert [u.get("conversation_id") for u in updates] == [str(conversation_id)]
    assert set(updates[0]) == {"event", "conversation_id", "at"}, "sin nada del cliente"
    assert "😍" not in json.dumps(recorder.published, ensure_ascii=False)


async def test_a_redelivered_reaction_updates_it_once(db_session: Any, recorder: _Recorder) -> None:
    world = await make_world(db_session)
    await _conversation(world)
    event = _reaction(world, wamid="wamid.r.twice")
    recorder.published.clear()

    await _by_consumer(world, event)
    again = await accept_inbound(event)

    assert again.duplicate is True
    assert len(recorder.updates(world)) == 1

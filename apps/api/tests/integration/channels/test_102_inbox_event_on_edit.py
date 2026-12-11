"""Spec 102, T017: una edición o un borrado avisan a la Bandeja (2.2, 2.5).

Publican ``conversation.updated`` en ``inbox:{tenant}`` tras guardarse, para que
la Bandeja abierta enseñe el texto nuevo o el mensaje eliminado sin recargar.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from nexus_worker.runtime import turns
from nexus_worker.runtime.dispatcher import accept_inbound

from .._turn_world import make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


class _Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, channel: str, body: str) -> int:
        self.published.append((channel, json.loads(body)))
        return 1


@pytest.mark.parametrize("kind", ["edit", "delete"])
async def test_an_edit_or_a_delete_updates_the_inbox(db_session, monkeypatch, kind: str) -> None:
    recorder = _Recorder()
    monkeypatch.setattr("nexus_api.core.redis_client.get_redis", lambda: recorder)
    world = await make_world(db_session)
    first = await accept_inbound(world.event("hola", wamid="mid.x"))
    assert first.conversation_id is not None
    claim = await turns.claim_turn(world.tenant_id, first.conversation_id)
    assert claim.turn is not None
    await turns.finish_turn(claim.turn, state="done")
    recorder.published.clear()

    await accept_inbound(
        world.event(
            "hola!" if kind == "edit" else "",
            kind=kind,
            provider="meta_instagram",
            wamid=f"{kind}:mid.x:1",
            details={"target_provider_id": "mid.x"},
        )
    )

    updates = [
        body
        for channel, body in recorder.published
        if channel == f"inbox:{world.tenant_id}" and body.get("event") == "conversation.updated"
    ]
    assert [u.get("conversation_id") for u in updates] == [str(first.conversation_id)]

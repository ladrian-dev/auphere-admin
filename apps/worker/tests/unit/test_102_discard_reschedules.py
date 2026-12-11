"""Spec 102 (requisito 5.1, D7, T033): al descartar un borrador, el turno
siguiente se programa en la cola de forma explícita.

El mensaje nuevo que provocó el descarte suele tener ya su entrada en la cola,
pero esa entrada pudo vencer mientras el turno corría (``busy``) o la puede
borrar el ``settle`` del turno descartado. Para no depender de esa carrera, el
consumidor reprograma la conversación a «ahora más la espera de agrupación».
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fakeredis import aioredis as fakeaioredis

from nexus_worker.runtime import turns
from nexus_worker.streams import consumer as consumer_mod

pytestmark = pytest.mark.asyncio

STREAM = "nexus:inbound"
GROUP = "g"
WINDOW_MS = 3_000


def _discarded(conversation: uuid.UUID) -> Any:
    async def run(**_: Any) -> dict[str, Any]:
        return {
            "turn": "discarded",
            "reason": "new_message",
            "conversation_id": str(conversation),
        }

    return run


async def _parked(redis: Any, tenant: uuid.UUID, conversation: uuid.UUID) -> tuple[str, str, int]:
    queue = turns.due_queue(STREAM)
    await turns.schedule_turn(
        redis,
        queue=queue,
        tenant_id=tenant,
        conversation_id=conversation,
        window_ms=WINDOW_MS,
        now_ms=1_000,
    )
    members, token = await turns.pop_due(redis, queue=queue, limit=10, now_ms=10_000)
    [member] = members
    return queue, member, token


async def test_a_discarded_turn_puts_its_conversation_back_in_the_queue(monkeypatch) -> None:
    redis = fakeaioredis.FakeRedis()
    tenant, conversation = uuid.uuid4(), uuid.uuid4()
    queue, member, token = await _parked(redis, tenant, conversation)
    monkeypatch.setattr(consumer_mod, "run_turn", _discarded(conversation))

    await consumer_mod._execute_due_turn(
        redis,
        queue=queue,
        member=member,
        token=token,
        pipeline=None,
        window_ms=WINDOW_MS,
        now_ms=20_000,
        tenant_id=tenant,
        conversation_id=conversation,
    )

    assert await redis.zscore(queue, member) == 20_000 + WINDOW_MS


async def test_it_is_scheduled_even_when_the_new_message_had_its_entry(monkeypatch) -> None:
    """El mensaje nuevo ya movió la entrada mientras el turno corría: sigue
    habiendo turno, a ahora más la espera."""
    redis = fakeaioredis.FakeRedis()
    tenant, conversation = uuid.uuid4(), uuid.uuid4()
    queue, member, token = await _parked(redis, tenant, conversation)
    await turns.schedule_turn(
        redis,
        queue=queue,
        tenant_id=tenant,
        conversation_id=conversation,
        window_ms=WINDOW_MS,
        now_ms=15_000,
    )
    monkeypatch.setattr(consumer_mod, "run_turn", _discarded(conversation))

    await consumer_mod._execute_due_turn(
        redis,
        queue=queue,
        member=member,
        token=token,
        pipeline=None,
        window_ms=WINDOW_MS,
        now_ms=20_000,
        tenant_id=tenant,
        conversation_id=conversation,
    )

    assert await redis.zscore(queue, member) == 20_000 + WINDOW_MS


async def test_an_inline_turn_that_was_discarded_is_scheduled(monkeypatch) -> None:
    """Sin ventana (turno en línea): el descarte también deja la conversación
    en la cola diferida."""
    redis = fakeaioredis.FakeRedis()
    await redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    tenant, channel = uuid.uuid4(), uuid.uuid4()
    conversation = uuid.uuid4()
    await redis.xadd(
        STREAM,
        {
            "tenant_id": str(tenant),
            "channel_id": str(channel),
            "user_id": "56911112222",
            "content": "y a las cinco?",
            "provider": "meta",
            "provider_message_id": "wamid.cinco",
        },
    )

    async def discarded(event: Any, *, pipeline: Any) -> dict[str, Any]:
        return {"turn": "discarded", "reason": "new_message", "conversation_id": str(conversation)}

    monkeypatch.setattr(consumer_mod, "process_inbound", discarded)
    resp = await redis.xreadgroup(groupname=GROUP, consumername="c1", streams={STREAM: ">"})
    entry_id, raw = resp[0][1][0]

    acked = await consumer_mod.handle_entry(
        redis, pipeline=None, stream=STREAM, group=GROUP, entry_id=entry_id, raw_fields=raw
    )

    assert acked is True
    member = turns.member_for(tenant, conversation)
    assert await redis.zscore(turns.due_queue(STREAM), member) is not None

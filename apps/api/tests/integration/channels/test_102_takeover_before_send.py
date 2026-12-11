"""Spec 102 (requisito 6.2, D8, T030): al enviar se vuelve a mirar quién manda.

Una respuesta del agente que espera su envío no sale si, entretanto, una
persona tomó la conversación o se pausó el agente, el canal o el cliente.
Queda ``failed`` con ``human_takeover`` o ``paused``, y ``outbound.outcome``
lo dice, en ``info`` porque es una regla que se cumple. Lo que escribe una
persona, el sistema o una plantilla sale igual. El escalado del propio agente
(``operator_id='agent'``) no cuenta: el aviso al cliente sale.

Contra el despachador de verdad (``_drain_tenant``) y la base; el proveedor es
el adaptador de mentira de ``conftest``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from nexus_worker.streams.outbound import _drain_tenant
from sqlalchemy import update

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    Channel,
    ChannelStatus,
    Conversation,
    Message,
    MessageDirection,
    MessageStatus,
    Tenant,
    TenantStatus,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def _in_tenant(info: dict[str, Any], *statements: Any) -> None:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        for statement in statements:
            await session.execute(statement)
        await session.commit()


async def _open_window(info: dict[str, Any]) -> None:
    await _in_tenant(
        info,
        update(Conversation)
        .where(Conversation.id == info["conversation_id"])
        .values(last_inbound_at=datetime.now(UTC) - timedelta(minutes=1)),
    )


async def _pending(info: dict[str, Any], *, actor_kind: str | None, **fields: Any) -> uuid.UUID:
    sm = get_sessionmaker()
    msg = Message(
        tenant_id=info["tenant_id"],
        conversation_id=info["conversation_id"],
        direction=MessageDirection.OUTBOUND,
        status=MessageStatus.PENDING,
        content="Te espero el martes a las cinco.",
        tool_calls=[],
        actor_kind=actor_kind,
        **fields,
    )
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        session.add(msg)
        await session.commit()
        return msg.id


async def _row(info: dict[str, Any], message_id: uuid.UUID) -> Message:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        row = await session.get(Message, message_id)
        assert row is not None
        session.expunge(row)
        return row


async def _drain(info: dict[str, Any], adapter: Any) -> list[dict[str, Any]]:
    with capture_rendered() as out:
        await _drain_tenant(get_sessionmaker(), info["tenant_id"], {"meta": adapter}, batch_size=10)
    return [line for line in out.lines if line.get("event") == "outbound.outcome"]


async def _take(info: dict[str, Any], operator: str = "luis@cultor") -> None:
    await _in_tenant(
        info,
        update(Conversation)
        .where(Conversation.id == info["conversation_id"])
        .values(agent_active=False, takeover_context={"operator_id": operator}),
    )


async def _agent(info: dict[str, Any], *, lifecycle: str = "published") -> uuid.UUID:
    agent_id = uuid.uuid4()
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        session.add(
            Agent(
                id=agent_id,
                tenant_id=info["tenant_id"],
                name="Recepción",
                lifecycle=lifecycle,
                pause_reason="manual" if lifecycle == "paused" else None,
            )
        )
        await session.commit()
    return agent_id


async def test_an_agent_reply_after_a_takeover_fails_with_human_takeover(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _open_window(info)
    msg_id = await _pending(info, actor_kind="agent")
    await _take(info)

    [event] = await _drain(info, fake_adapter)

    row = await _row(info, msg_id)
    assert row.status == MessageStatus.FAILED
    assert row.failure_code == "human_takeover"
    assert event["outcome"] == "human_takeover"
    assert event["level"] == "info"
    assert fake_adapter.text_calls == [], "the held reply never reaches the provider"


@pytest.mark.parametrize("what", ["agent", "channel", "tenant"])
async def test_an_agent_reply_with_something_paused_fails_with_paused(
    two_tenants_with_channels, fake_adapter, what: str
) -> None:
    info = two_tenants_with_channels["a"]
    await _open_window(info)
    fields: dict[str, Any] = {}
    if what == "agent":
        fields["agent_id"] = await _agent(info, lifecycle="paused")
    msg_id = await _pending(info, actor_kind="agent", **fields)
    if what == "channel":
        await _in_tenant(
            info,
            update(Channel)
            .where(Channel.id == info["channel_id"])
            .values(status=ChannelStatus.PAUSED),
        )
    elif what == "tenant":
        await _in_tenant(
            info,
            update(Tenant).where(Tenant.id == info["tenant_id"]).values(status=TenantStatus.PAUSED),
        )

    [event] = await _drain(info, fake_adapter)

    row = await _row(info, msg_id)
    assert row.status == MessageStatus.FAILED
    assert row.failure_code == "paused"
    assert event["outcome"] == "paused"
    assert event["level"] == "info"
    assert fake_adapter.text_calls == []


@pytest.mark.parametrize("actor", ["operator", "owner", "member", "system", None])
async def test_what_a_person_the_system_or_a_template_writes_goes_out(
    two_tenants_with_channels, fake_adapter, actor: str | None
) -> None:
    info = two_tenants_with_channels["a"]
    await _open_window(info)
    msg_id = await _pending(info, actor_kind=actor)
    await _take(info)

    [event] = await _drain(info, fake_adapter)

    assert event["outcome"] == "sent"
    assert (await _row(info, msg_id)).status == MessageStatus.SENT


async def test_the_agents_own_escalation_lets_its_notice_out(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _open_window(info)
    msg_id = await _pending(info, actor_kind="agent")
    await _take(info, operator="agent")

    [event] = await _drain(info, fake_adapter)

    assert event["outcome"] == "sent"
    assert (await _row(info, msg_id)).status == MessageStatus.SENT


async def test_an_expired_takeover_does_not_hold_the_reply(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _open_window(info)
    msg_id = await _pending(info, actor_kind="agent")
    await _in_tenant(
        info,
        update(Conversation)
        .where(Conversation.id == info["conversation_id"])
        .values(
            agent_active=False,
            takeover_until=datetime.now(UTC) - timedelta(minutes=1),
            takeover_context={"operator_id": "app"},
        ),
    )

    [event] = await _drain(info, fake_adapter)

    assert event["outcome"] == "sent"
    assert (await _row(info, msg_id)).status == MessageStatus.SENT

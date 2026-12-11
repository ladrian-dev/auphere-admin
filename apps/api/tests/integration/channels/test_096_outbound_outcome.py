"""Spec 096 (requisito 7.2, T038): un ``outbound.outcome`` por mensaje saliente.

Contra el despachador de verdad (``_drain_tenant``) y la base; el proveedor es
un adaptador de mentira. Cada uno de los 18 resultados del contrato
(``events.md`` §2) sale una vez, cuando el mensaje queda enviado o falla para
siempre. Un reintento solo deja su evento intermedio (``outbound.dispatcher.retry``),
y un fallo de Meta lleva su código en ``error.code`` (escenario 5.2).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from nexus_channels.base import ChannelCapabilityError, SendResult, SendStatus
from nexus_channels.whatsapp_meta.exceptions import MetaAPIError, TokenInvalidatedError
from nexus_worker.streams import outbound
from nexus_worker.streams.outbound import MAX_ATTEMPTS, _drain_tenant, _send_one
from sqlalchemy import update

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Channel,
    ChannelType,
    Conversation,
    Customer,
    Message,
    MessageDirection,
    MessageStatus,
)
from nexus_api.services.media_storage import MediaStorageError

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

#: Los resultados del contrato.
CONTRACT_OUTCOMES = {
    "sent",
    "blocked_membership",
    "code_expired",
    "no_channel",
    "unsupported_channel",
    "no_whatsapp_phone",
    "unsupported_provider",
    "window_closed",
    "opted_out",
    "media_storage_failed",
    "internal_marker",
    "token_revoked",
    "refused",
    "unsupported_capability",
    "failed_no_retry",
    "failed_retries_exhausted",
    # Spec 102 (6.2): una respuesta del agente que ya no debe salir.
    "human_takeover",
    "paused",
}

IGSID = "530000000000096"


@dataclass
class Raising:
    """Un proveedor que contesta cada envío con ``exc``."""

    exc: Exception
    provider: str = "meta"
    channel_type: str = "whatsapp"
    text_calls: list[dict[str, Any]] = field(default_factory=list)

    async def send_text(self, **kwargs: Any) -> SendResult:
        self.text_calls.append(kwargs)
        raise self.exc


@dataclass
class Accepting:
    provider: str = "meta_instagram"
    channel_type: str = "instagram"

    async def send_text(self, **kwargs: Any) -> SendResult:
        return SendResult(provider_message_id="mid.096", status=SendStatus.SENT)


def _outcomes(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == "outbound.outcome"]


async def _pending(info: dict[str, Any], content: str = "hola", **fields: Any) -> uuid.UUID:
    sm = get_sessionmaker()
    msg = Message(
        tenant_id=info["tenant_id"],
        conversation_id=info["conversation_id"],
        direction=MessageDirection.OUTBOUND,
        status=MessageStatus.PENDING,
        content=content,
        tool_calls=[],
        **fields,
    )
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        session.add(msg)
        await session.flush()
        await session.refresh(msg)
        return msg.id


async def _drain(info: dict[str, Any], adapters: dict[str, Any]) -> list[dict[str, Any]]:
    with capture_rendered() as out:
        await _drain_tenant(get_sessionmaker(), info["tenant_id"], adapters, batch_size=10)
    return out.lines


async def _in_tenant(info: dict[str, Any], *statements: Any) -> None:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        for statement in statements:
            await session.execute(statement)


async def _as_instagram(info: dict[str, Any], *, last_dm_ago: timedelta) -> None:
    """El número del cliente pasa a ser una cuenta de Instagram."""
    await _in_tenant(
        info,
        update(Channel)
        .where(Channel.id == info["channel_id"])
        .values(
            type=ChannelType.INSTAGRAM,
            provider="meta_instagram",
            provider_identifier="17841400000000096",
            config={"account_id": "17841400000000096"},
        ),
        update(Customer)
        .where(Customer.id == info["customer_id"])
        .values(identifier=IGSID, phone=None),
        update(Conversation)
        .where(Conversation.id == info["conversation_id"])
        .values(last_inbound_at=datetime.now(UTC) - last_dm_ago),
    )


def _one(lines: list[dict[str, Any]], message_id: uuid.UUID) -> dict[str, Any]:
    [event] = _outcomes(lines)
    assert event["message_id"] == str(message_id)
    return event


# ── enviado ──────────────────────────────────────────────────────────────────


async def test_a_sent_message_says_sent(two_tenants_with_channels, fake_adapter) -> None:
    info = two_tenants_with_channels["a"]
    msg_id = await _pending(info)

    lines = await _drain(info, {"meta": fake_adapter})

    event = _one(lines, msg_id)
    assert event["outcome"] == "sent"
    assert event["level"] == "info"
    assert event["tenant_id"] == str(info["tenant_id"])
    assert event["channel_id"] == str(info["channel_id"])
    assert event["provider"] == "meta"
    assert event["kind"] == "text"
    assert isinstance(event["attempts"], int)
    assert isinstance(event["latency_ms"], int)
    assert event["provider_message_id"] and event["provider_message_id"] != "wamid.1", (
        "seudónimo: el identificador del proveedor lleva el teléfono dentro"
    )
    assert not [line for line in lines if line.get("event") == "outbound.dispatcher.sent"]


# ── finales antes de enviar ──────────────────────────────────────────────────


async def test_a_template_of_a_client_without_membership_says_blocked_membership(
    two_tenants_with_channels, fake_adapter, monkeypatch
) -> None:
    info = two_tenants_with_channels["a"]
    monkeypatch.setattr(outbound, "blocks_sending", AsyncMock(return_value=True))
    msg_id = await _pending(
        info, "", template_payload={"name": "aviso_cita_v1", "language": "es", "params": {}}
    )

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert (event["outcome"], event["kind"], event["template"]) == (
        "blocked_membership",
        "template",
        "aviso_cita_v1",
    )


async def test_a_stale_code_says_code_expired(two_tenants_with_channels, fake_adapter) -> None:
    info = two_tenants_with_channels["a"]
    queued = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    msg_id = await _pending(
        info,
        "",
        template_payload={"name": "codigo_v1", "otp": True, "queued_at": queued, "params": {}},
    )

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "code_expired"
    assert fake_adapter.template_calls == []


async def test_a_message_without_a_channel_says_no_channel() -> None:
    """La conversación ya no lleva a un canal: se ve desde ``_send_one``."""
    tenant_id = uuid.uuid4()
    msg = Message(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        conversation_id=uuid.uuid4(),
        direction=MessageDirection.OUTBOUND,
        status=MessageStatus.PENDING,
        content="hola",
        tool_calls=[],
        attempts=0,
    )
    nothing = AsyncMock()
    nothing.execute.return_value.first = lambda: None

    with capture_rendered() as out:
        await _send_one(nothing, msg, {}, tenant_id)

    event = _one(out.lines, msg.id)
    assert event["outcome"] == "no_channel"
    assert event["tenant_id"] == str(tenant_id)
    assert event["channel_id"] is None


async def test_a_channel_type_the_dispatcher_cannot_send_says_unsupported_channel(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _in_tenant(
        info, update(Channel).where(Channel.id == info["channel_id"]).values(type=ChannelType.WEB)
    )
    msg_id = await _pending(info)

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "unsupported_channel"
    assert event["level"] == "warning"


async def test_a_contact_without_a_whatsapp_phone_says_no_whatsapp_phone(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _in_tenant(
        info,
        update(Customer)
        .where(Customer.id == info["customer_id"])
        .values(identifier="sin-telefono", phone=None),
    )
    msg_id = await _pending(info)

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "no_whatsapp_phone"


async def test_a_provider_without_adapter_says_unsupported_provider(
    two_tenants_with_channels,
) -> None:
    info = two_tenants_with_channels["a"]
    msg_id = await _pending(info)

    event = _one(await _drain(info, {}), msg_id)

    assert (event["outcome"], event["provider"]) == ("unsupported_provider", "meta")


async def test_the_agent_after_the_window_says_window_closed(two_tenants_with_channels) -> None:
    info = two_tenants_with_channels["a"]
    await _as_instagram(info, last_dm_ago=timedelta(days=2))
    msg_id = await _pending(info, actor_kind="agent")

    event = _one(await _drain(info, {"meta_instagram": Accepting()}), msg_id)

    assert (event["outcome"], event["provider"]) == ("window_closed", "meta_instagram")


async def test_an_opted_out_contact_says_opted_out_without_its_phone(
    two_tenants_with_channels, fake_adapter, monkeypatch
) -> None:
    from nexus_api.services import whatsapp_opt_outs

    info = two_tenants_with_channels["a"]
    monkeypatch.setattr(whatsapp_opt_outs, "blocks", AsyncMock(return_value=True))
    msg_id = await _pending(info)

    with capture_rendered() as out:
        await _drain_tenant(get_sessionmaker(), info["tenant_id"], {"meta": fake_adapter}, 10)

    event = _one(out.lines, msg_id)
    assert event["outcome"] == "opted_out"
    assert "recipient" not in event
    assert info["customer_identifier"] not in out.text
    assert info["customer_identifier"].lstrip("+") not in out.text


# ── finales del envío ────────────────────────────────────────────────────────


async def test_media_that_cannot_be_read_says_media_storage_failed(
    two_tenants_with_channels, fake_adapter, monkeypatch
) -> None:
    info = two_tenants_with_channels["a"]
    monkeypatch.setattr(
        outbound, "_dispatch_message", AsyncMock(side_effect=MediaStorageError("s3 caído"))
    )
    msg_id = await _pending(info)

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "media_storage_failed"
    assert event["error"]["kind"].endswith("MediaStorageError")


async def test_an_internal_marker_says_internal_marker_and_never_goes_out(
    two_tenants_with_channels, fake_adapter
) -> None:
    """Bug ``ubicacion-sale-como-texto``: the location marker reached a customer."""
    info = two_tenants_with_channels["a"]
    msg_id = await _pending(info, "[location:lat=10.492600,lon=-66.852800]Jemma's Hair Salón")

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "internal_marker"
    assert fake_adapter.text_calls == []


async def test_a_dead_instagram_token_says_token_revoked(two_tenants_with_channels) -> None:
    info = two_tenants_with_channels["a"]
    await _as_instagram(info, last_dm_ago=timedelta(hours=1))
    dead = Raising(
        TokenInvalidatedError("token invalidated", status_code=401, code=190),
        provider="meta_instagram",
        channel_type="instagram",
    )
    msg_id = await _pending(info, actor_kind="agent")

    event = _one(await _drain(info, {"meta_instagram": dead}), msg_id)

    assert event["outcome"] == "token_revoked"
    assert event["tenant_id"] == str(info["tenant_id"])
    assert event["error"]["code"] == "190"


async def test_a_graph_refusal_says_refused_with_its_tenant_and_code(
    two_tenants_with_channels,
) -> None:
    info = two_tenants_with_channels["a"]
    await _as_instagram(info, last_dm_ago=timedelta(hours=1))
    gone = Raising(
        MetaAPIError("user unavailable", status_code=400, code=551),
        provider="meta_instagram",
        channel_type="instagram",
    )
    msg_id = await _pending(info, actor_kind="agent")

    event = _one(await _drain(info, {"meta_instagram": gone}), msg_id)

    assert event["outcome"] == "refused"
    assert event["tenant_id"] == str(info["tenant_id"]), "el viejo no llevaba negocio"
    assert event["error"]["code"] == "551"


async def test_a_capability_the_channel_lacks_says_unsupported_capability(
    two_tenants_with_channels,
) -> None:
    info = two_tenants_with_channels["a"]
    msg_id = await _pending(info)

    event = _one(
        await _drain(info, {"meta": Raising(ChannelCapabilityError("no templates here"))}),
        msg_id,
    )

    assert event["outcome"] == "unsupported_capability"
    # «unsupported_capability» no cabía en ``failure_code`` (varchar 20): la tanda
    # entera se deshacía y el mensaje se reintentaba en cada pasada.
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, info["tenant_id"]):
        msg = await session.get(Message, msg_id)
        assert msg is not None
        assert (msg.status, msg.failure_code) == (MessageStatus.FAILED, "no_capability")


async def test_a_meta_contract_failure_says_failed_no_retry_with_its_code(
    two_tenants_with_channels,
) -> None:
    """Escenario 5.2: el código de Meta, en ``error.code``."""
    info = two_tenants_with_channels["a"]
    msg_id = await _pending(info)

    event = _one(
        await _drain(
            info,
            {"meta": Raising(MetaAPIError("undeliverable", status_code=400, code=131026))},
        ),
        msg_id,
    )

    assert event["outcome"] == "failed_no_retry"
    assert event["level"] == "warning"
    assert event["error"]["code"] == "131026"
    assert event["attempts"] == 1


async def test_retries_leave_only_their_intermediate_event_until_the_last(
    two_tenants_with_channels,
) -> None:
    info = two_tenants_with_channels["a"]
    down = Raising(MetaAPIError("Bad Gateway", status_code=502))
    msg_id = await _pending(info)

    rounds = [await _drain(info, {"meta": down}) for _ in range(MAX_ATTEMPTS)]

    for lines in rounds[:-1]:
        assert _outcomes(lines) == []
        assert [line["event"] for line in lines if line["event"] == "outbound.dispatcher.retry"]
    event = _one(rounds[-1], msg_id)
    assert event["outcome"] == "failed_retries_exhausted"
    assert event["attempts"] == MAX_ATTEMPTS
    assert event["error"]["code"] == "502"


# ── el catálogo entero ───────────────────────────────────────────────────────


def test_the_eighteen_outcomes_are_the_contract() -> None:
    """Cada resultado de arriba es uno del contrato, y no falta ninguno."""
    import ast
    from pathlib import Path

    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    tested = {
        node.comparators[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Subscript)
        and isinstance(node.left.slice, ast.Constant)
        and node.left.slice.value == "outcome"
        and isinstance(node.comparators[0], ast.Constant)
    }
    tested |= {
        node.elts[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Tuple)
        and node.elts
        and isinstance(node.elts[0], ast.Constant)
        and node.elts[0].value in CONTRACT_OUTCOMES
    }
    assert tested == CONTRACT_OUTCOMES


# ── spec 102: quién manda al enviar ──────────────────────────────────────────


async def test_an_agent_reply_after_a_takeover_says_human_takeover(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _in_tenant(
        info,
        update(Conversation)
        .where(Conversation.id == info["conversation_id"])
        .values(
            last_inbound_at=datetime.now(UTC),
            agent_active=False,
            takeover_context={"operator_id": "luis@cultor"},
        ),
    )
    msg_id = await _pending(info, actor_kind="agent")

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "human_takeover"
    assert event["level"] == "info"


async def test_an_agent_reply_on_a_paused_channel_says_paused(
    two_tenants_with_channels, fake_adapter
) -> None:
    info = two_tenants_with_channels["a"]
    await _in_tenant(
        info,
        update(Conversation)
        .where(Conversation.id == info["conversation_id"])
        .values(last_inbound_at=datetime.now(UTC)),
        update(Channel).where(Channel.id == info["channel_id"]).values(status="paused"),
    )
    msg_id = await _pending(info, actor_kind="agent")

    event = _one(await _drain(info, {"meta": fake_adapter}), msg_id)

    assert event["outcome"] == "paused"
    assert event["level"] == "info"

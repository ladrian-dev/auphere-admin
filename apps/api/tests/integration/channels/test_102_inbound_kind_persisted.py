"""Spec 102, T006: del webhook a la fila, cada entrante guarda su tipo y sus datos (1.1, 1.3, 1.4).

- El webhook de WhatsApp publica ``details`` como un único campo JSON del stream, y
  el ``content`` que lee el modelo es el de siempre.
- El worker guarda ``kind`` (el de la base: ``interactive_reply``, no
  ``interactive``) y ``details``.
- Un ``details`` roto o ausente no tira el mensaje, y un tipo desconocido deja la
  columna vacía en vez de romper el guardado.
- Ningún registro lleva los datos ni el JSON original de lo no soportado.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
import structlog
from nexus_channels.whatsapp_meta.signature import sign_meta_request
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import Channel, ChannelStatus, ChannelType, Message

from ..business._business_world import Biz

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

META_APP_SECRET = "dev-meta-app-secret-change-me"
CASES: dict[str, Any] = json.loads(
    (
        Path(__file__).resolve().parents[4] / "channels/tests/fixtures/kinds_102/whatsapp.json"
    ).read_text()
)
NUMBER = "+34600000001"
PHONE = "34611000001"


@pytest.fixture
async def line(db_session: AsyncSession, biz: Biz) -> uuid.UUID:
    async with tenant_scoped_session(db_session, biz.tenant_id):
        channel = Channel(
            tenant_id=biz.tenant_id,
            type=ChannelType.WHATSAPP,
            provider="meta",
            provider_identifier=NUMBER,
            config={"phone_number_id": "106540352242922", "waba_id": "102290129340398"},
            status=ChannelStatus.ACTIVE,
            audience_mode="everyone",
        )
        db_session.add(channel)
        await db_session.flush()
        channel_id = channel.id
    await db_session.commit()
    return channel_id


def _envelope(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "102290129340398",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "34600000001",
                                "phone_number_id": "106540352242922",
                            },
                            "contacts": [{"profile": {"name": "Ana"}, "wa_id": PHONE}],
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def _message(case: str) -> dict[str, Any]:
    return dict(CASES[case], id=f"wamid.{case}.{uuid.uuid4().hex[:8]}")


async def _post_and_read(
    client: Any, fake_redis: Any, case: str, message: dict[str, Any] | None = None
) -> dict[str, str]:
    message = message or _message(case)
    body = json.dumps(_envelope(message)).encode()
    resp = await client.post(
        "/webhook/meta",
        content=body,
        headers={"X-Hub-Signature-256": sign_meta_request(META_APP_SECRET, body)},
    )
    assert resp.status_code == 200, resp.text
    raw = await fake_redis.xrange("nexus:inbound:standard", count=500)
    entries = [
        {
            (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
            for k, v in fields.items()
        }
        for _id, fields in raw
    ]
    (entry,) = [e for e in entries if e.get("provider_message_id") == message["id"]]
    return entry


async def _accept(entry: dict[str, str], db_session: AsyncSession, biz: Biz) -> Message:
    from nexus_worker.runtime.dispatcher import accept_inbound
    from nexus_worker.streams.consumer import _to_event

    accepted = await accept_inbound(_to_event(entry))
    assert accepted.message_id is not None
    async with tenant_scoped_session(db_session, biz.tenant_id):
        row = await db_session.get(Message, accepted.message_id)
        assert row is not None
        await db_session.refresh(row)
        return row


@pytest.mark.parametrize(
    ("case", "kind"),
    [
        ("text", "text"),
        ("location", "location"),
        ("contacts", "contacts"),
        ("button_reply", "interactive_reply"),
        ("order", "order"),
        # La edición de WhatsApp ya no se guarda como un mensaje con su
        # contenido: desde la Fase 3 (T018, D9) deja una fila del cambio, vacía y
        # sin turno, y solo si su autor tiene conversación. Lo prueba
        # ``test_102_edits.py`` (edición de WhatsApp sin origen).
        ("unsupported_other", "unsupported"),
    ],
)
async def test_the_row_keeps_its_kind_details_and_the_same_content(
    case: str,
    kind: str,
    client: Any,
    db_session: AsyncSession,
    biz: Biz,
    line: uuid.UUID,
    fake_redis: Any,
) -> None:
    from nexus_channels.whatsapp_meta.webhook_adapter import iter_inbound_messages

    from nexus_api.api.webhooks.meta import _render_content

    message = _message(case)
    entry = await _post_and_read(client, fake_redis, case, message)
    (parsed,) = list(iter_inbound_messages(_envelope(message)))
    assert entry["content"] == _render_content(parsed)
    assert entry["kind"] == parsed.kind.value

    row = await _accept(entry, db_session, biz)
    assert row.kind == kind
    assert row.details == parsed.details
    assert row.content == entry["content"]


async def test_a_quote_reaches_the_row(
    client: Any, db_session: AsyncSession, biz: Biz, line: uuid.UUID, fake_redis: Any
) -> None:
    row = await _accept(await _post_and_read(client, fake_redis, "text_quoting"), db_session, biz)
    assert (row.kind, row.details, row.context_message_id) == ("text", None, "wamid.PREV")


async def test_broken_or_missing_details_do_not_drop_the_message(
    client: Any, db_session: AsyncSession, biz: Biz, line: uuid.UUID, fake_redis: Any
) -> None:
    entry = await _post_and_read(client, fake_redis, "location")
    broken = await _accept(
        {**entry, "details": "{broken", "provider_message_id": "wamid.broken"}, db_session, biz
    )
    assert (broken.kind, broken.details) == ("location", None)
    missing = {k: v for k, v in entry.items() if k != "details"}
    gone = await _accept({**missing, "provider_message_id": "wamid.missing"}, db_session, biz)
    assert (gone.kind, gone.details) == ("location", None)


async def test_an_unknown_kind_leaves_the_column_empty(
    client: Any, db_session: AsyncSession, biz: Biz, line: uuid.UUID, fake_redis: Any
) -> None:
    entry = await _post_and_read(client, fake_redis, "text")
    row = await _accept(
        {**entry, "kind": "hologram", "provider_message_id": "wamid.hologram"}, db_session, biz
    )
    assert row.kind is None
    assert row.content == entry["content"]


async def test_no_log_carries_the_details(
    client: Any, db_session: AsyncSession, biz: Biz, line: uuid.UUID, fake_redis: Any
) -> None:
    with structlog.testing.capture_logs() as logs:
        entry = await _post_and_read(client, fake_redis, "unsupported_other")
        await _accept(entry, db_session, biz)
    details = json.loads(entry["details"])
    dumped = json.dumps(logs, default=str)
    assert details["raw"] not in dumped
    assert "view_once" not in dumped
    assert "details" not in {key for event in logs for key in event}

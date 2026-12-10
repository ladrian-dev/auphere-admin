"""Spec 102, T008: guardar una ubicación, un enlace o un contacto no sale a la red (1.6).

Una URL compartida o una ubicación se guardan tal como llegaron. Ni el adaptador
ni el worker las abren: una petición desde Auphere a una dirección que eligió el
cliente final sería una puerta para que alguien de fuera nos haga llamar a donde
quiera. Cualquier cliente HTTP que se use aquí falla, igual que la descarga de
archivos.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from .._turn_world import make_world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_FIXTURES = Path(__file__).resolve().parents[4] / "channels/tests/fixtures/kinds_102"
WHATSAPP: dict[str, Any] = json.loads((_FIXTURES / "whatsapp.json").read_text())
SOCIAL: dict[str, Any] = json.loads((_FIXTURES / "meta_social.json").read_text())


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def _refuse_async(self: Any, request: httpx.Request, *a: Any, **kw: Any) -> Any:
        calls.append(str(request.url))
        raise AssertionError(f"network call to {request.url}")

    def _refuse(self: Any, request: httpx.Request, *a: Any, **kw: Any) -> Any:
        calls.append(str(request.url))
        raise AssertionError(f"network call to {request.url}")

    async def _no_media(**kw: Any) -> Any:
        calls.append(f"media:{kw.get('media_provider_id')}")
        raise AssertionError("media fetch")

    monkeypatch.setattr(httpx.AsyncClient, "send", _refuse_async)
    monkeypatch.setattr(httpx.Client, "send", _refuse)
    monkeypatch.setattr("nexus_worker.runtime.dispatcher.fetch_inbound_media", _no_media)
    return calls


def _whatsapp(name: str) -> Any:
    from nexus_channels.whatsapp_meta.webhook_adapter import iter_inbound_messages

    envelope = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"display_phone_number": "1", "phone_number_id": "1"},
                            "messages": [WHATSAPP[name]],
                        },
                    }
                ],
            }
        ],
    }
    (msg,) = list(iter_inbound_messages(envelope))
    return msg


def _social(name: str) -> Any:
    from nexus_channels.meta_social.webhook_adapter import iter_events

    payload = {"object": "instagram", "entry": [{"id": "IGACC1", "messaging": [SOCIAL[name]]}]}
    (event,) = iter_events(payload)
    return event.inbound


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("whatsapp", "location"),
        ("whatsapp", "contacts"),
        ("social", "share"),
        ("social", "share_with_text"),
        ("social", "story_mention"),
        ("social", "fallback"),
    ],
)
async def test_storing_it_opens_nothing(
    source: str, name: str, no_network: list[str], db_session: Any
) -> None:
    from nexus_channels.message_kinds import details_to_stream
    from nexus_worker.runtime.dispatcher import accept_inbound
    from nexus_worker.streams.consumer import _to_event

    inbound = _whatsapp(name) if source == "whatsapp" else _social(name)
    assert inbound.details is not None

    world = await make_world(db_session)
    fields = {
        "tenant_id": str(world.tenant_id),
        "channel_id": str(world.channel_id),
        "user_id": "+34600111222",
        "content": inbound.text or f"[unsupported:{inbound.raw_event_type}]",
        "provider": "meta",
        "provider_message_id": f"wamid.{uuid.uuid4().hex}",
        "kind": inbound.kind.value,
        "details": details_to_stream(inbound.details) or "",
    }
    accepted = await accept_inbound(_to_event(fields))
    assert accepted.message_id is not None
    assert no_network == []

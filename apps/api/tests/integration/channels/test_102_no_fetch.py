"""Spec 102, T008: guardar una ubicación, un enlace o un contacto no sale a la red (1.6).

Una URL compartida o una ubicación se guardan tal como llegaron. Ni el adaptador
ni el worker las abren: una petición desde Auphere a una dirección que eligió el
cliente final sería una puerta para que alguien de fuera nos haga llamar a donde
quiera. Cualquier cliente HTTP que se use aquí falla, igual que la descarga de
archivos.

La historia es la excepción, y a propósito (spec 103, D8): Meta borra su foto o su
vídeo a las 24 h, así que se guarda una copia por la descarga de siempre. Se fija
por el camino de verdad (el webhook firmado, el stream y el worker, con el
``fetch_media_bytes`` real del adaptador de Instagram sobre un CDN simulado): se
pide **solo** la URL del archivo de la historia, y ninguna otra, ni la de algo
compartido ni un enlace escrito en el texto.
"""

from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from nexus_channels.meta_social.webhook_adapter import URL_MEDIA_PREFIX

from .._turn_world import make_world
from .test_103_story_media_saved import (  # noqa: F401 — fixtures y ayudas del camino de T008a
    JPEG,
    MP4,
    SCONTENT,
    _deliver,
    _mention,
    _reply,
    cdn,
    instagram,
)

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


@pytest.fixture
def no_real_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Cualquier petición que salga a la red de verdad. El cliente de la API
    (``ASGITransport``) y el CDN simulado (``MockTransport``) no pasan por aquí."""
    calls: list[str] = []

    async def _refuse_async(self: Any, request: httpx.Request) -> Any:
        calls.append(str(request.url))
        raise AssertionError(f"network call to {request.url}")

    def _refuse(self: Any, request: httpx.Request) -> Any:
        calls.append(str(request.url))
        raise AssertionError(f"network call to {request.url}")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _refuse_async)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _refuse)
    return calls


def _with_text(case: dict[str, Any], said: str) -> dict[str, Any]:
    case = copy.deepcopy(case)
    case["message"]["text"] = said
    return case


async def test_a_story_fetches_only_its_own_file(
    client: Any,
    db_session: Any,
    fake_redis: Any,
    instagram: uuid.UUID,  # noqa: F811
    cdn: Any,  # noqa: F811
    no_real_network: list[str],
) -> None:
    """Spec 103 (D8, 6.2): del webhook firmado al worker. La mención y la respuesta a
    una historia piden su archivo, y nada más: ni el enlace que el cliente escribió
    con la historia, ni lo compartido, ni un enlace en un texto suelto."""
    from nexus_worker.runtime.dispatcher import accept_inbound
    from nexus_worker.streams.consumer import _to_event

    mention = cdn.serve("mention-13", JPEG, "image/jpeg")
    reply = cdn.serve("reply-14", MP4, "video/mp4")
    events = [
        _mention(mention, said="mira https://example.com/promo"),
        _with_text(_reply(reply), "¡qué lindo! https://example.net/oferta"),
        SOCIAL["share"],
        SOCIAL["share_with_text"],
        SOCIAL["fallback"],
        _with_text(SOCIAL["text"], "los precios en https://example.org/lista"),
    ]
    stored: dict[str, str | None] = {}
    for case in events:
        entry = await _deliver(client, fake_redis, case)
        accepted = await accept_inbound(_to_event(entry))
        assert accepted.message_id is not None
        stored[entry["kind"] + ":" + entry["provider_message_id"]] = entry.get("media_provider_id")

    # Solo la URL de cada historia (``lookaside``), y su redirección al CDN de Meta.
    assert cdn.requests == [mention, f"{SCONTENT}mention-13", reply, f"{SCONTENT}reply-14"]
    assert no_real_network == []
    # Y solo las historias llevan algo que descargar al stream.
    offered = sorted(v for v in stored.values() if v)
    assert offered == sorted([URL_MEDIA_PREFIX + mention, URL_MEDIA_PREFIX + reply])

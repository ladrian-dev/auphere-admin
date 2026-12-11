"""Spec 102, T011a: Instagram y Messenger se suscriben a las ediciones (2.1, 2.7).

Sin ``message_edit`` (Instagram) ni ``message_edits`` (Messenger) Meta no manda
las ediciones y la decisión 2 de Luis no se cumple en ninguna plataforma.

Se piden **encima** de los campos de siempre, como ``feed`` en Messenger: si
Meta rechaza el campo (no está activado en el panel de la app, o el nombre
cambia), la cuenta se conecta igual y sigue sana. Una conexión que falla por
una edición sería peor que no recibirla.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from nexus_channels.meta_social.connect import MetaSocialConnector
from nexus_channels.meta_social.graph import (
    INSTAGRAM_FIELDS,
    INSTAGRAM_OPTIONAL_FIELDS,
    MESSENGER_FIELDS,
    MESSENGER_OPTIONAL_FIELDS,
)
from nexus_channels.whatsapp_meta.exceptions import MetaAPIError

pytestmark = pytest.mark.asyncio

APP_ID = "1234567890"
CHANNEL_ID = uuid.UUID(int=102)


class FakeClient:
    def __init__(self, *, refuse: str | None = None, subscribed: list[str] | None = None) -> None:
        self.refuse = refuse
        self.subscribed = subscribed or []
        self.asked: list[tuple[str, ...]] = []

    async def subscribe(self, *, object_id: str, access_token: str, fields: Any) -> bool:
        self.asked.append(tuple(fields))
        if self.refuse is not None and self.refuse in fields:
            raise MetaAPIError("field refused", status_code=400, code=100)
        self.subscribed = list(fields)
        return True

    async def subscribed_apps(self, *, object_id: str, access_token: str) -> list[dict[str, Any]]:
        return [{"id": APP_ID, "subscribed_fields": self.subscribed}]


@dataclass
class _Creds:
    send_token: str = "TOKEN"


class _Repo:
    async def get(self, _channel_id: uuid.UUID) -> _Creds:
        return _Creds()


@dataclass
class _Channel:
    provider: str
    provider_identifier: str = "17841400000000102"
    id: uuid.UUID = CHANNEL_ID


def _connector(client: FakeClient) -> MetaSocialConnector:
    connector = MetaSocialConnector(
        session=None,  # type: ignore[arg-type]
        redis=None,  # type: ignore[arg-type]
        client=client,  # type: ignore[arg-type]
        app_id=APP_ID,
    )
    connector._credentials = _Repo()  # type: ignore[assignment]
    return connector


def test_the_edit_fields_are_asked_for_on_top() -> None:
    assert "message_edit" in INSTAGRAM_OPTIONAL_FIELDS
    assert "message_edits" in MESSENGER_OPTIONAL_FIELDS
    assert "message_edit" not in INSTAGRAM_FIELDS, "nunca obligatorio: la conexión no depende"
    assert "message_edits" not in MESSENGER_FIELDS


@pytest.mark.parametrize(
    ("kind", "field", "required"),
    [
        ("instagram", "message_edit", INSTAGRAM_FIELDS),
        ("messenger", "message_edits", MESSENGER_FIELDS),
    ],
)
async def test_subscribing_asks_for_edits(kind: str, field: str, required: Any) -> None:
    client = FakeClient()
    await _connector(client)._subscribe(kind, object_id="X", token="T")  # type: ignore[arg-type]
    assert field in client.asked[0]
    assert set(required) <= set(client.asked[0])


@pytest.mark.parametrize(
    ("kind", "field", "required"),
    [
        ("instagram", "message_edit", INSTAGRAM_FIELDS),
        ("messenger", "message_edits", MESSENGER_FIELDS),
    ],
)
async def test_a_refused_edit_field_still_connects(kind: str, field: str, required: Any) -> None:
    client = FakeClient(refuse=field)
    await _connector(client)._subscribe(kind, object_id="X", token="T")  # type: ignore[arg-type]
    assert set(required) <= set(client.subscribed)
    assert field not in client.subscribed


@pytest.mark.parametrize(
    ("provider", "field", "required"),
    [
        ("meta_instagram", "message_edit", INSTAGRAM_FIELDS),
        ("meta_messenger", "message_edits", MESSENGER_FIELDS),
    ],
)
async def test_the_health_check_subscribes_connected_accounts_to_edits(
    provider: str, field: str, required: Any
) -> None:
    client = FakeClient(subscribed=list(required))
    result = await _connector(client).check(_Channel(provider))  # type: ignore[arg-type]
    assert result.ok
    assert field in client.subscribed, "una cuenta ya conectada se suscribe sola"


@pytest.mark.parametrize(
    ("provider", "field", "required"),
    [
        ("meta_instagram", "message_edit", INSTAGRAM_FIELDS),
        ("meta_messenger", "message_edits", MESSENGER_FIELDS),
    ],
)
async def test_a_refused_edit_field_never_makes_a_channel_unhealthy(
    provider: str, field: str, required: Any
) -> None:
    client = FakeClient(refuse=field, subscribed=list(required))
    result = await _connector(client).check(_Channel(provider))  # type: ignore[arg-type]
    assert result.ok and result.reason is None

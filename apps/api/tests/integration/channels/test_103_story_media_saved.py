"""Spec 103, T008a: la historia guarda su copia por la descarga de siempre (6.2, D8).

Meta borra a las 24 h la foto o el vídeo de una mención en una historia o de una
respuesta a una historia. El camino entero, sin atajos:

1. ``POST /webhook/meta`` firmado con el evento de Instagram;
2. la entrada del stream lleva ``media_provider_id`` (``url:…``) y ningún
   ``media_kind``: imagen o vídeo solo se sabe al descargar;
3. el worker (``accept_inbound``) descarga con el adaptador real de Instagram
   (``MetaSocialChannelAdapter.fetch_media_bytes``, con su lista de hosts) sobre
   un CDN simulado, guarda la copia y fija ``media_kind`` por el mime.

El tipo, los datos y el texto que lee el modelo no cambian, y la Bandeja la sigue
viendo como una historia. Una URL fuera de los hosts de Meta no se descarga nunca.
Si la descarga falla, la historia se guarda igual, sin copia: no se inventa si era
una foto o un vídeo.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from nexus_channels.meta_social import MetaSocialChannelAdapter
from nexus_channels.meta_social.graph import MetaSocialClient
from nexus_channels.meta_social.webhook_adapter import PROVIDER_INSTAGRAM, URL_MEDIA_PREFIX
from nexus_channels.whatsapp_meta.signature import sign_meta_request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import Channel, ChannelStatus, ChannelType, Conversation, Message
from nexus_api.services import inbox_view
from nexus_api.services.media_storage import get_media_storage
from nexus_api.services.message_view import view_of

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

APP_SECRET = "dev-meta-app-secret-change-me"
IG_ACCOUNT = "17841400000000103"
IGSID = "530000000000103"
_FIXTURES = Path(__file__).resolve().parents[4] / "channels/tests/fixtures/kinds_102"
CASES: dict[str, Any] = json.loads((_FIXTURES / "meta_social.json").read_text())

LOOKASIDE = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id="
SCONTENT = "https://scontent-mad1-1.cdninstagram.com/v/t51/story-"
JPEG = b"\xff\xd8\xff\xe0" + b"j" * 64
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"v" * 64


class _Cdn:
    """El CDN de Meta: ``lookaside`` redirige al host de contenido, como en vivo."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        self.files: dict[str, tuple[int, bytes, str]] = {}

    def serve(self, asset: str, body: bytes, mime: str, status: int = 200) -> str:
        self.files[asset] = (status, body, mime)
        return f"{LOOKASIDE}{asset}"

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if url.startswith(LOOKASIDE):
            asset = url.removeprefix(LOOKASIDE)
            return httpx.Response(302, headers={"location": f"{SCONTENT}{asset}"})
        if url.startswith(SCONTENT):
            status, body, mime = self.files.get(
                url.removeprefix(SCONTENT), (404, b"", "text/plain")
            )
            return httpx.Response(status, content=body, headers={"content-type": mime})
        return httpx.Response(599)


@pytest_asyncio.fixture
async def cdn() -> AsyncIterator[_Cdn]:
    """La descarga de siempre: el ``fetch_media_bytes`` del adaptador de Instagram
    (el que cablea ``bootstrap`` para los ``url:``), sobre un transporte simulado."""
    from nexus_worker.multimodal import media_fetch

    fake = _Cdn()
    client = MetaSocialClient(APP_SECRET, transport=httpx.MockTransport(fake.handler))

    async def _no_context(**_kw: Any) -> Any:  # pragma: no cover - descargar no lo usa
        raise AssertionError("downloading needs no send context")

    adapter = MetaSocialChannelAdapter(
        client, provider=PROVIDER_INSTAGRAM, context_loader=_no_context
    )
    media_fetch.set_media_fetcher(adapter.fetch_media_bytes)
    try:
        yield fake
    finally:
        media_fetch.set_media_fetcher(None)
        await client.close()


@pytest_asyncio.fixture
async def instagram(db_session: AsyncSession, seed_tenants: dict[str, uuid.UUID]) -> uuid.UUID:
    tenant_id = seed_tenants["a"]
    async with db_session.begin():
        await db_session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
        )
        await db_session.execute(text("SET LOCAL ROLE nexus_app"))
        db_session.add(
            Channel(
                tenant_id=tenant_id,
                type=ChannelType.INSTAGRAM,
                provider=PROVIDER_INSTAGRAM,
                provider_identifier=IG_ACCOUNT,
                status=ChannelStatus.ACTIVE,
                config={"account_id": IG_ACCOUNT},
            )
        )
    return tenant_id


def _mention(url: str, said: str | None = None) -> dict[str, Any]:
    case = copy.deepcopy(CASES["story_mention"])
    case["message"]["attachments"][0]["payload"]["url"] = url
    if said is not None:
        case["message"]["text"] = said
    return case


def _reply(url: str) -> dict[str, Any]:
    case = copy.deepcopy(CASES["story_reply"])
    case["message"]["reply_to"]["story"]["url"] = url
    return case


async def _deliver(client: Any, fake_redis: Any, case: dict[str, Any]) -> dict[str, str]:
    """El evento, firmado, por el webhook de verdad; devuelve su entrada del stream."""
    case = copy.deepcopy(case)
    mid = f"m_{uuid.uuid4().hex}"
    case["message"]["mid"] = mid
    case["sender"] = {"id": IGSID}
    case["recipient"] = {"id": IG_ACCOUNT}
    payload = {"object": "instagram", "entry": [{"id": IG_ACCOUNT, "time": 1, "messaging": [case]}]}
    body = json.dumps(payload).encode()
    resp = await client.post(
        "/webhook/meta",
        content=body,
        headers={
            "X-Hub-Signature-256": sign_meta_request(APP_SECRET, body),
            "Content-Type": "application/json",
        },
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
    (entry,) = [e for e in entries if e.get("provider_message_id") == mid]
    return entry


async def _accept(entry: dict[str, str], db_session: AsyncSession, tenant_id: uuid.UUID) -> Message:
    """El worker, como lo llama el consumidor: ``_to_event`` y ``accept_inbound``."""
    from nexus_worker.runtime.dispatcher import accept_inbound
    from nexus_worker.streams.consumer import _to_event

    accepted = await accept_inbound(_to_event(entry))
    assert accepted.message_id is not None
    assert accepted.no_turn is None, "una historia sigue abriendo su turno"
    async with tenant_scoped_session(db_session, tenant_id):
        row = await db_session.get(Message, accepted.message_id)
        assert row is not None
        await db_session.refresh(row)
        db_session.expunge(row)
    return row


@pytest.mark.parametrize(
    ("build", "body", "mime", "media_kind"),
    [
        (lambda url: _mention(url), JPEG, "image/jpeg", "image"),
        (lambda url: _mention(url, said="mira"), MP4, "video/mp4", "video"),
        (lambda url: _reply(url), MP4, "video/mp4", "video"),
        (lambda url: _reply(url), JPEG, "image/jpeg", "image"),
    ],
    ids=["mention-photo", "mention-with-text-video", "reply-video", "reply-photo"],
)
async def test_a_story_keeps_its_copy(
    build: Any,
    body: bytes,
    mime: str,
    media_kind: str,
    client: Any,
    db_session: AsyncSession,
    fake_redis: Any,
    instagram: uuid.UUID,
    cdn: _Cdn,
) -> None:
    url = cdn.serve(uuid.uuid4().hex, body, mime)
    case = build(url)

    entry = await _deliver(client, fake_redis, case)
    assert entry["kind"] == "story"
    assert entry["media_provider_id"] == URL_MEDIA_PREFIX + url
    assert "media_kind" not in entry, "imagen o vídeo lo dice la descarga, no el webhook"
    assert cdn.requests == [], "el webhook no descarga nada"

    row = await _accept(entry, db_session, instagram)

    assert cdn.requests[0] == url, "la descarga va a la URL de la historia"
    assert row.media_kind == media_kind
    assert row.media_mime == mime
    assert row.media_size_bytes == len(body)
    assert row.media_s3_key
    stored, stored_mime = await get_media_storage().get_object(row.media_s3_key)
    assert (stored, stored_mime) == (body, mime)
    # Lo de la 102 no cambia: el tipo, los datos y el texto que lee el modelo.
    assert row.kind == "story"
    assert row.content == entry["content"]
    assert row.details == json.loads(entry["details"])
    assert row.details["url"] == url
    assert row.media_transcript is None, "la copia no se describe"
    assert view_of(row).format == "story", "la Bandeja la sigue viendo como historia"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/story.jpg",
        "http://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1",
        "https://lookaside.fbsbx.com.evil.example/x",
        "https://scontent.cdninstagram.com@evil.example/x.jpg",
    ],
)
@pytest.mark.parametrize("build", [_mention, _reply], ids=["mention", "reply"])
async def test_a_url_outside_metas_hosts_is_never_downloaded(
    url: str,
    build: Any,
    client: Any,
    db_session: AsyncSession,
    fake_redis: Any,
    instagram: uuid.UUID,
    cdn: _Cdn,
) -> None:
    entry = await _deliver(client, fake_redis, build(url))
    assert "media_provider_id" not in entry
    assert "media_kind" not in entry

    row = await _accept(entry, db_session, instagram)

    assert cdn.requests == []
    assert row.kind == "story"
    assert (row.media_kind, row.media_s3_key) == (None, None)
    assert row.details["url"] == url, "la URL se queda en los datos, sin abrir"


async def test_a_failed_download_keeps_the_story_without_a_copy(
    client: Any, db_session: AsyncSession, fake_redis: Any, instagram: uuid.UUID, cdn: _Cdn
) -> None:
    """Como cualquier adjunto, el mensaje no se pierde. Sin archivo no se sabe si era
    una foto o un vídeo: la historia queda con su tarjeta y sin ``media_kind``."""
    url = cdn.serve(uuid.uuid4().hex, b"", "text/plain", status=404)

    row = await _accept(await _deliver(client, fake_redis, _reply(url)), db_session, instagram)

    assert cdn.requests, "se intentó"
    assert row.kind == "story"
    assert row.content == "¡qué lindo!"
    assert (row.media_kind, row.media_s3_key) == (None, None)
    # La marca duradera de que hubo archivo (6.1): la URL de la historia se queda.
    assert row.details is not None and row.details["url"] == url

    # Y el hilo de la Bandeja lo dice: «No se pudo descargar el archivo», sin tipo
    # inventado (``document``, el que la 1.3.1 ya pinta) y sin pedir nada.
    async with tenant_scoped_session(db_session, instagram):
        conversation = await db_session.get(Conversation, row.conversation_id)
        assert conversation is not None
        items, _ = await inbox_view.thread(
            db_session, conversation, tenant_id=instagram, me="", before=None, limit=100
        )
    (story,) = [i for i in items if i.id == row.id]
    assert (story.format, story.text) == ("story", "¡qué lindo!")
    assert (story.media_kind, story.media_stored, story.media_mime) == ("document", False, None)


async def test_a_copy_that_is_neither_photo_nor_video_is_kept_as_a_file(
    client: Any, db_session: AsyncSession, fake_redis: Any, instagram: uuid.UUID, cdn: _Cdn
) -> None:
    """Un mime que no es imagen ni vídeo no se pinta como uno: queda como archivo
    (``document``), que la Bandeja ofrece descargar."""
    url = cdn.serve(uuid.uuid4().hex, JPEG, "application/octet-stream")

    row = await _accept(await _deliver(client, fake_redis, _mention(url)), db_session, instagram)

    assert row.media_kind == "document"
    assert row.media_s3_key
    assert row.kind == "story"

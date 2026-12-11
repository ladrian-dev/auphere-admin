"""Spec 030 — archivos y tiempo real de la Bandeja (Requisitos 7.5 y 8.3).

- ``GET /console/lite/inbox/messages/{id}/media`` sirve los bytes con su tipo
  —ningún enlace de almacenamiento llega al navegador— y un mensaje de otro
  cliente no existe;
- ``GET /console/lite/inbox/stream`` solo reenvía lo que se publica en el canal
  del cliente de la sesión, solo los eventos del contrato, y late cuando no
  pasa nada.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from nexus_api.api.console.lite import inbox_stream as stream_route
from nexus_api.db.models import Message, MessageDirection, MessageStatus
from nexus_api.services.inbox_stream import inbox_channel, publish_inbox_event
from nexus_api.services.media_storage import InMemoryMediaStorage
from tests.conftest import add_client_member, make_client_access, make_inbox

pytestmark = pytest.mark.asyncio

MEDIA = "/console/lite/inbox/messages/{id}/media"
STREAM = "/console/lite/inbox/stream"


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> InMemoryMediaStorage:
    store = InMemoryMediaStorage()
    monkeypatch.setattr("nexus_api.api.console.lite.inbox_media.get_media_storage", lambda: store)
    return store


async def _media_message(
    db_session, inbox: dict[str, Any], tenant_id, key: str | None
) -> uuid.UUID:
    mid = uuid.uuid4()
    db_session.add(
        Message(
            id=mid,
            tenant_id=tenant_id,
            conversation_id=inbox["conversations"][0],
            direction=MessageDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            content="",
            media_kind="image" if key else None,
            media_s3_key=key,
            media_mime="image/jpeg" if key else None,
            media_filename="foto.jpg" if key else None,
        )
    )
    await db_session.commit()
    return mid


async def test_media_is_streamed_with_its_type(client, db_session, console_world, storage) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    stored = await storage.put_inbound(
        tenant_slug="cliente-a", wamid="wamid.1", content=b"\xff\xd8jpeg", content_type="image/jpeg"
    )
    mid = await _media_message(db_session, inbox, w["tenant_id"], stored.key)

    r = await client.get(MEDIA.format(id=mid), headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    assert r.content == b"\xff\xd8jpeg"
    assert r.headers["content-type"].startswith("image/jpeg")
    assert r.headers["cache-control"].startswith("private")
    assert 'filename="foto.jpg"' in r.headers["content-disposition"]

    plain = await _media_message(db_session, inbox, w["tenant_id"], None)
    assert (await client.get(MEDIA.format(id=plain), headers=inbox["headers"]())).status_code == 404


async def test_what_a_stranger_declares_is_never_rendered_in_place(
    client, db_session, console_world, storage
) -> None:
    """The type of a received file is whatever the SENDER declared: a contact
    can send a «document» as ``text/html`` or SVG. Only media that cannot run
    code is shown in place; the rest is a download of opaque bytes. A name
    with emoji does not break the header either."""
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    for mime, name in (("text/html", "factura 😀.html"), ("image/svg+xml", "logo.svg")):
        stored = await storage.put_inbound(
            tenant_slug="cliente-a",
            wamid=f"wamid.{name}",
            content=b"<script>x</script>",
            content_type=mime,
        )
        mid = uuid.uuid4()
        db_session.add(
            Message(
                id=mid,
                tenant_id=w["tenant_id"],
                conversation_id=inbox["conversations"][0],
                direction=MessageDirection.INBOUND,
                status=MessageStatus.DELIVERED,
                content="",
                media_kind="document",
                media_s3_key=stored.key,
                media_mime=mime,
                media_filename=name,
            )
        )
        await db_session.commit()
        r = await client.get(MEDIA.format(id=mid), headers=inbox["headers"]())
        assert r.status_code == 200, r.text
        assert r.headers["content-type"] == "application/octet-stream"
        assert r.headers["content-disposition"].startswith("attachment;")
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in r.headers["content-security-policy"]
        if name.startswith("factura"):
            assert (
                "filename*=UTF-8''factura%20%F0%9F%98%80.html" in r.headers["content-disposition"]
            )


async def test_media_of_another_client_does_not_exist(
    client, db_session, console_world, storage
) -> None:
    a, b = console_world["a"], console_world["b"]
    mine = await make_inbox(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    theirs = await make_inbox(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    stored = await storage.put_inbound(
        tenant_slug="cliente-b", wamid="wamid.2", content=b"ajeno", content_type="image/jpeg"
    )
    foreign = await _media_message(db_session, theirs, b["tenant_id"], stored.key)
    r = await client.get(MEDIA.format(id=foreign), headers=mine["headers"]())
    assert r.status_code == 404
    assert b"ajeno" not in r.content


# ── Spec 103 (T006, D5): rangos, para que el vídeo y el audio se puedan saltar ──

VIDEO = b"0123456789"


async def _video(db_session, storage, w) -> tuple[dict[str, Any], uuid.UUID]:
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    stored = await storage.put_inbound(
        tenant_slug="cliente-a", wamid="wamid.v", content=VIDEO, content_type="video/mp4"
    )
    mid = uuid.uuid4()
    db_session.add(
        Message(
            id=mid,
            tenant_id=w["tenant_id"],
            conversation_id=inbox["conversations"][0],
            direction=MessageDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            content="",
            media_kind="video",
            media_s3_key=stored.key,
            media_mime="video/mp4",
            media_filename="clip.mp4",
        )
    )
    await db_session.commit()
    return inbox, mid


def _kept_safe(r: Any) -> None:
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-security-policy"] == "sandbox; default-src 'none'"


@pytest.mark.parametrize(
    ("asked", "expected", "content_range"),
    [
        ("bytes=0-3", b"0123", "bytes 0-3/10"),
        ("bytes=4-", b"456789", "bytes 4-9/10"),
        ("bytes=-3", b"789", "bytes 7-9/10"),
        ("bytes=5-100", b"56789", "bytes 5-9/10"),
        ("bytes=0-0", b"0", "bytes 0-0/10"),
        ("bytes=-50", VIDEO, "bytes 0-9/10"),
    ],
)
async def test_a_range_answers_206_with_its_piece(
    client, db_session, console_world, storage, asked: str, expected: bytes, content_range: str
) -> None:
    inbox, mid = await _video(db_session, storage, console_world["a"])
    r = await client.get(MEDIA.format(id=mid), headers={**inbox["headers"](), "Range": asked})
    assert r.status_code == 206, r.text
    assert r.content == expected
    assert r.headers["content-range"] == content_range
    assert r.headers["content-length"] == str(len(expected))
    assert r.headers["accept-ranges"] == "bytes"
    assert r.headers["content-type"].startswith("video/mp4")
    assert r.headers["content-disposition"].startswith("inline;")
    _kept_safe(r)


@pytest.mark.parametrize(
    "asked",
    [
        "bytes=10-",
        "bytes=20-30",
        "bytes=5-2",
        "bytes=-0",
        "bytes=0-1,4-5",
        "bytes=-",
        "items=0-3",
        "bytes=abc",
        "bytes=" + "9" * 40 + "-",
    ],
)
async def test_a_range_that_does_not_fit_answers_416(
    client, db_session, console_world, storage, asked: str
) -> None:
    inbox, mid = await _video(db_session, storage, console_world["a"])
    r = await client.get(MEDIA.format(id=mid), headers={**inbox["headers"](), "Range": asked})
    assert r.status_code == 416, (asked, r.status_code)
    assert r.headers["content-range"] == "bytes */10"
    assert VIDEO not in r.content
    _kept_safe(r)


async def test_without_a_range_the_whole_file_and_a_promise_of_ranges(
    client, db_session, console_world, storage
) -> None:
    inbox, mid = await _video(db_session, storage, console_world["a"])
    r = await client.get(MEDIA.format(id=mid), headers=inbox["headers"]())
    assert r.status_code == 200
    assert r.content == VIDEO
    assert r.headers["accept-ranges"] == "bytes"
    assert "content-range" not in r.headers
    _kept_safe(r)


async def test_a_range_of_another_client_does_not_exist(
    client, db_session, console_world, storage
) -> None:
    a, b = console_world["a"], console_world["b"]
    mine = await make_inbox(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    _, foreign = await _video(db_session, storage, b)
    r = await client.get(
        MEDIA.format(id=foreign), headers={**mine["headers"](), "Range": "bytes=0-3"}
    )
    assert r.status_code == 404
    assert b"0123" not in r.content


class _RangedS3:
    """Lo que S3 contesta a un ``GET`` con ``Range``: el trozo y su ``ContentRange``."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.asked: list[str] = []

    def get_object(self, **kw: Any) -> dict[str, Any]:
        spec = kw["Range"]
        self.asked.append(spec)
        first, last = spec.removeprefix("bytes=").split("-")
        total = len(self.data)
        if not first:
            start, end = max(0, total - int(last)), total - 1
        else:
            start, end = int(first), min(int(last) if last else total - 1, total - 1)
        if start >= total:
            error = RuntimeError("InvalidRange")
            error.response = {  # type: ignore[attr-defined]
                "Error": {"Code": "InvalidRange"},
                "ResponseMetadata": {"HTTPStatusCode": 416},
            }
            raise error
        return {
            "Body": SimpleNamespace(read=lambda: self.data[start : end + 1]),
            "ContentType": "video/mp4",
            "ContentRange": f"bytes {start}-{end}/{total}",
        }

    def head_object(self, **kw: Any) -> dict[str, Any]:
        return {"ContentLength": len(self.data)}


async def test_s3_asks_only_for_the_piece() -> None:
    from nexus_api.services.media_storage.storage import RangeNotSatisfiable, S3MediaStorage

    fake = _RangedS3(VIDEO)
    s3 = S3MediaStorage.__new__(S3MediaStorage)
    s3._bucket = "media"  # type: ignore[attr-defined]
    s3._client = fake  # type: ignore[attr-defined]

    part = await s3.get_object_range("k", first=2, last=4)
    assert (part.body, part.start, part.end, part.total) == (b"234", 2, 4, 10)
    tail = await s3.get_object_range("k", first=None, last=3)
    assert (tail.body, tail.start, tail.end) == (b"789", 7, 9)
    assert fake.asked == ["bytes=2-4", "bytes=-3"]
    with pytest.raises(RangeNotSatisfiable) as missed:
        await s3.get_object_range("k", first=50, last=None)
    assert missed.value.total == 10
    assert await s3.object_size("k") == 10


class _Request:
    """Una conexión que se cierra tras ``turns`` vueltas del bucle."""

    def __init__(self, turns: int) -> None:
        self.turns = turns

    async def is_disconnected(self) -> bool:
        self.turns -= 1
        return self.turns < 0


async def test_stream_relays_only_its_clients_channel(
    monkeypatch: pytest.MonkeyPatch, fake_redis
) -> None:
    monkeypatch.setattr(stream_route, "HEARTBEAT_SECONDS", 0.01)
    mine, theirs = uuid.uuid4(), uuid.uuid4()
    conv, foreign = uuid.uuid4(), uuid.uuid4()
    response = await stream_route.stream(
        request=_Request(turns=5),  # type: ignore[arg-type]
        principal=SimpleNamespace(tenant_id=mine, phone_id=None, has=lambda m: m == "inbox"),  # type: ignore[arg-type]
        redis=fake_redis,
    )
    events = response.body_iterator.__aiter__()
    assert (await events.__anext__())["event"] == "ready"

    await publish_inbox_event(
        fake_redis, tenant_id=mine, event="message.new", conversation_id=conv, direction="inbound"
    )
    await publish_inbox_event(
        fake_redis, tenant_id=theirs, event="message.new", conversation_id=foreign
    )
    # Algo que no es del contrato no se reenvía aunque llegue al canal.
    await fake_redis.publish(inbox_channel(mine), json.dumps({"event": "body", "text": "hola"}))

    rest = [e async for e in events]
    named = [e for e in rest if e["event"] != "ping"]
    assert [e["event"] for e in named] == ["message.new"]
    data = json.loads(named[0]["data"])
    assert data["conversation_id"] == str(conv)
    assert "text" not in data
    assert str(foreign) not in json.dumps(rest)
    assert any(e["event"] == "ping" for e in rest)


async def test_stream_needs_the_inbox_module(client, db_session, console_world) -> None:
    w = console_world["a"]
    await make_client_access(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], modules=("panel",)
    )
    member = await add_client_member(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"]
    )
    assert (await client.get(STREAM, headers=member["headers"]())).status_code == 403
    assert (await client.get(STREAM, headers=w["headers"]())).status_code == 403

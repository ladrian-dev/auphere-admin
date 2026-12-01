"""Spec 087 (13.1, 13.3): el almacenamiento guarda con clave propia y sabe borrar.

Las capturas de un ticket viven bajo ``support/``, que no es de ningún tenant,
y se borran a los 90 días de cerrar el ticket. Borrar algo que ya no está no es
un error: la retención reintenta, y un segundo borrado tiene que salir bien.
"""

from __future__ import annotations

from typing import Any

import pytest

from nexus_api.services.media_storage import (
    InMemoryMediaStorage,
    MediaStorageError,
    S3MediaStorage,
)

pytestmark = pytest.mark.asyncio


async def test_in_memory_put_object_then_get_then_delete() -> None:
    storage = InMemoryMediaStorage()
    stored = await storage.put_object(
        key="support/p1/abc.png", content=b"\x89PNG data", content_type="image/png"
    )
    assert stored.key == "support/p1/abc.png"
    assert stored.size_bytes == 9 and stored.content_type == "image/png"
    assert await storage.get_object("support/p1/abc.png") == (b"\x89PNG data", "image/png")
    await storage.delete_object("support/p1/abc.png")
    with pytest.raises(MediaStorageError):
        await storage.get_object("support/p1/abc.png")
    await storage.delete_object("support/p1/abc.png")  # twice is fine


class _FakeS3:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_delete = False

    def put_object(self, **kw: Any) -> None:
        self.calls.append(("put", kw))

    def delete_object(self, **kw: Any) -> None:
        if self.fail_delete:
            raise RuntimeError("boom")
        self.calls.append(("delete", kw))


def _s3(fake: _FakeS3, *, sse: bool = True) -> S3MediaStorage:
    storage = S3MediaStorage.__new__(S3MediaStorage)
    storage._bucket = "media"  # type: ignore[attr-defined]
    storage._presign_ttl = 60  # type: ignore[attr-defined]
    storage._sse_enabled = sse  # type: ignore[attr-defined]
    storage._client = fake  # type: ignore[attr-defined]
    return storage


async def test_s3_put_object_keeps_the_key_and_the_encryption() -> None:
    fake = _FakeS3()
    stored = await _s3(fake).put_object(
        key="support/internal/x.webp", content=b"RIFF....WEBP", content_type="image/webp"
    )
    assert stored.bucket == "media" and stored.key == "support/internal/x.webp"
    kind, params = fake.calls[0]
    assert kind == "put"
    assert params["Key"] == "support/internal/x.webp"
    assert params["ContentType"] == "image/webp"
    assert params["ServerSideEncryption"] == "AES256"


async def test_s3_delete_object_twice_is_fine_and_a_failure_raises() -> None:
    fake = _FakeS3()
    storage = _s3(fake)
    await storage.delete_object("support/p1/abc.png")
    await storage.delete_object("support/p1/abc.png")
    assert [c[0] for c in fake.calls] == ["delete", "delete"]
    fake.fail_delete = True
    with pytest.raises(MediaStorageError):
        await storage.delete_object("support/p1/abc.png")


def test_set_media_storage_is_exported_for_tests() -> None:
    from nexus_api.services.media_storage import set_media_storage

    assert callable(set_media_storage)

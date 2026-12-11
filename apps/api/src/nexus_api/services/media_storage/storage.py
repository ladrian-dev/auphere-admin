"""S3-compatible media storage adapter.

Implementation notes:

- The boto3 client is sync. We wrap every call in
  ``asyncio.to_thread`` so the FastAPI event loop never blocks on the
  network. boto3 itself reuses connections via its session, so the
  thread-pool cost is amortised after the first call.
- ``StoredMedia`` is the canonical handle returned by ``put_inbound``;
  it carries the S3 key, the bucket, the content-type and the size so
  the caller can persist directly into ``messages.media_*`` columns.
- Object keys: ``inbound/{tenant_slug}/{yyyy}/{mm}/{dd}/{wamid}.{ext}``.
  The slug-not-id prefix makes lifecycle policies and bucket
  inspection human-readable; the tenant slug is stable for the lifetime
  of the tenant and IDs are easier to recover from the path. The
  ``yyyy/mm/dd`` shard keeps any given prefix below S3's 3500 PUT/s
  limit even for high-volume tenants.
"""

from __future__ import annotations

import abc
import asyncio
import hashlib
import logging
import mimetypes
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from nexus_api.config import get_settings

log = logging.getLogger(__name__)


class MediaStorageError(RuntimeError):
    """Raised when an upload, presign or fetch fails."""


class RangeNotSatisfiable(MediaStorageError):
    """Spec 103 (D5): the asked range falls outside the object. ``total`` is its
    size, for ``Content-Range: bytes */total``."""

    def __init__(self, total: int) -> None:
        super().__init__(f"range not satisfiable for an object of {total} bytes")
        self.total = total


@dataclass(frozen=True)
class ObjectRange:
    """A piece of an object: bytes ``start``…``end`` (inclusive) of ``total``."""

    body: bytes
    content_type: str
    start: int
    end: int
    total: int


def resolve_range(first: int | None, last: int | None, total: int) -> tuple[int, int]:
    """``a-b``, ``a-`` (``last`` is None) or ``-n`` (``first`` is None: the last
    ``n`` bytes) over an object of ``total`` bytes, as RFC 9110 (14.1.2) reads
    them. An end past the object is cut to it; a start past it does not fit."""
    if first is None:
        if not last or total == 0:
            raise RangeNotSatisfiable(total)
        return max(0, total - last), total - 1
    if first >= total or (last is not None and last < first):
        raise RangeNotSatisfiable(total)
    return first, total - 1 if last is None else min(last, total - 1)


@dataclass(frozen=True)
class StoredMedia:
    """Handle returned by ``put_inbound``. Carries everything the caller
    needs to persist into ``messages.media_*``."""

    bucket: str
    key: str
    content_type: str
    size_bytes: int
    sha256: str


class MediaStorage(abc.ABC):
    """Storage interface. Two impls: S3 (prod) and in-memory (tests)."""

    @abc.abstractmethod
    async def put_inbound(
        self,
        *,
        tenant_slug: str,
        wamid: str,
        content: bytes,
        content_type: str | None,
        suggested_extension: str | None = None,
        sha256: str | None = None,
    ) -> StoredMedia:
        """Store an inbound media object. Returns the canonical handle."""

    @abc.abstractmethod
    async def put_outbound(
        self,
        *,
        tenant_slug: str,
        content: bytes,
        content_type: str,
        filename: str | None = None,
    ) -> StoredMedia:
        """Store an outbound media object ahead of generating a presigned URL."""

    @abc.abstractmethod
    async def presign_get(self, key: str, *, ttl_seconds: int | None = None) -> str:
        """Return a short-TTL HTTPS URL Meta can fetch."""

    @abc.abstractmethod
    async def get_object(self, key: str) -> tuple[bytes, str]:
        """Read an object's bytes + content-type. Used by the multimodal pipeline."""

    async def get_object_range(
        self, key: str, *, first: int | None, last: int | None
    ) -> ObjectRange:
        """Spec 103 (D5): a piece of an object, so a video or a voice note can
        be skipped through (``206``). This default reads the whole object and
        cuts it: fine in memory, not for S3, which asks only for the piece."""
        body, content_type = await self.get_object(key)
        start, end = resolve_range(first, last, len(body))
        return ObjectRange(body[start : end + 1], content_type, start, end, len(body))

    async def object_size(self, key: str) -> int:
        """The size of an object, for a ``416`` that says how big it is."""
        body, _ = await self.get_object(key)
        return len(body)

    @abc.abstractmethod
    async def put_object(self, *, key: str, content: bytes, content_type: str) -> StoredMedia:
        """Store bytes under a key the caller chose (spec 087: ``support/…``,
        which belongs to no tenant)."""

    @abc.abstractmethod
    async def delete_object(self, key: str) -> None:
        """Delete an object. Deleting a key that is already gone succeeds: the
        retention job retries, and a second pass must not fail (spec 087, 13.3)."""


# ── helpers ─────────────────────────────────────────────────────────────────


def _extension_for(content_type: str | None, suggested: str | None) -> str:
    if suggested:
        # Strip any leading "."; normalise common aliases.
        ext = suggested.lstrip(".").lower()
        if ext:
            return ext
    if content_type:
        bare = content_type.split(";", 1)[0].strip().lower()
        # Hand-rolled overrides for WhatsApp media types whose ``mimetypes``
        # fallback returns a less-recognisable extension than what users
        # expect. Crucial cases:
        #
        # - ``audio/ogg`` (voice notes, Opus codec) — Python's ``mimetypes``
        #   returns ``.oga`` on most platforms; we want ``.ogg`` because
        #   WhatsApp/Whisper tooling assumes that file ending.
        # - ``audio/mp4`` / ``audio/aac`` — same family, both use ``.m4a``
        #   in practice and ``mimetypes`` is inconsistent across platforms.
        if bare.startswith("audio/ogg"):
            return "ogg"
        if bare == "audio/mp4" or bare == "audio/aac":
            return "m4a"
        if bare.startswith("audio/mpeg"):
            return "mp3"
        guess = mimetypes.guess_extension(bare)
        if guess:
            return guess.lstrip(".")
    return "bin"


def _key_for_inbound(*, tenant_slug: str, wamid: str, extension: str) -> str:
    now = datetime.now(UTC)
    safe_wamid = wamid.replace("/", "_").replace(" ", "_")[:200]
    return (
        f"inbound/{tenant_slug}/{now.year:04d}/{now.month:02d}/{now.day:02d}/"
        f"{safe_wamid}.{extension}"
    )


def _key_for_outbound(*, tenant_slug: str, filename: str | None, extension: str) -> str:
    now = datetime.now(UTC)
    base = uuid.uuid4().hex[:16]
    if filename:
        # Best-effort preserve the operator's filename for documents.
        clean = "".join(c for c in filename if c.isalnum() or c in "._-")
        if clean:
            return (
                f"outbound/{tenant_slug}/{now.year:04d}/{now.month:02d}/{now.day:02d}/"
                f"{base}_{clean[:120]}"
            )
    return f"outbound/{tenant_slug}/{now.year:04d}/{now.month:02d}/{now.day:02d}/{base}.{extension}"


# ── S3 impl ─────────────────────────────────────────────────────────────────


class S3MediaStorage(MediaStorage):
    """Real S3-compatible storage. Built on synchronous boto3 wrapped via
    ``asyncio.to_thread`` so the event loop doesn't block on PUT/GET."""

    def __init__(
        self,
        *,
        bucket: str,
        region: str,
        endpoint_url: str | None,
        access_key_id: str,
        secret_access_key: str,
        presign_ttl_seconds: int,
        sse_enabled: bool,
    ) -> None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover — runtime guard
            msg = "boto3 is required for S3MediaStorage; add `boto3>=1.34` to deps"
            raise RuntimeError(msg) from exc
        self._bucket = bucket
        self._presign_ttl = presign_ttl_seconds
        self._sse_enabled = sse_enabled
        # virtual-host style breaks against MinIO and Cloudflare R2 — fall
        # back to path style when an endpoint_url is configured.
        s3_config = Config(
            signature_version="s3v4",
            s3={"addressing_style": "path" if endpoint_url else "virtual"},
        )
        self._client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key_id or None,
            aws_secret_access_key=secret_access_key or None,
            config=s3_config,
        )

    async def put_inbound(
        self,
        *,
        tenant_slug: str,
        wamid: str,
        content: bytes,
        content_type: str | None,
        suggested_extension: str | None = None,
        sha256: str | None = None,
    ) -> StoredMedia:
        ext = _extension_for(content_type, suggested_extension)
        key = _key_for_inbound(tenant_slug=tenant_slug, wamid=wamid, extension=ext)
        normalised_ct = (
            content_type or mimetypes.guess_type(f"file.{ext}")[0] or "application/octet-stream"
        )
        digest = sha256 or hashlib.sha256(content).hexdigest()
        await self._put(key=key, body=content, content_type=normalised_ct)
        return StoredMedia(
            bucket=self._bucket,
            key=key,
            content_type=normalised_ct,
            size_bytes=len(content),
            sha256=digest,
        )

    async def put_outbound(
        self,
        *,
        tenant_slug: str,
        content: bytes,
        content_type: str,
        filename: str | None = None,
    ) -> StoredMedia:
        ext = _extension_for(content_type, suggested=None)
        key = _key_for_outbound(tenant_slug=tenant_slug, filename=filename, extension=ext)
        digest = hashlib.sha256(content).hexdigest()
        await self._put(key=key, body=content, content_type=content_type)
        return StoredMedia(
            bucket=self._bucket,
            key=key,
            content_type=content_type,
            size_bytes=len(content),
            sha256=digest,
        )

    async def presign_get(self, key: str, *, ttl_seconds: int | None = None) -> str:
        ttl = ttl_seconds or self._presign_ttl
        return await asyncio.to_thread(self._presign_blocking, key, ttl)

    async def get_object(self, key: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self._get_blocking, key)

    async def get_object_range(
        self, key: str, *, first: int | None, last: int | None
    ) -> ObjectRange:
        return await asyncio.to_thread(self._get_range_blocking, key, first, last)

    async def object_size(self, key: str) -> int:
        return await asyncio.to_thread(self._size_blocking, key)

    async def put_object(self, *, key: str, content: bytes, content_type: str) -> StoredMedia:
        await self._put(key=key, body=content, content_type=content_type)
        return StoredMedia(
            bucket=self._bucket,
            key=key,
            content_type=content_type,
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )

    async def delete_object(self, key: str) -> None:
        # S3 answers 204 for a key that does not exist, so a retry is safe.
        try:
            await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)
        except Exception as exc:
            raise MediaStorageError(f"s3 DELETE failed for {key}: {exc}") from exc

    # ── blocking helpers ─────────────────────────────────────────────────────

    def _put_blocking(self, *, key: str, body: bytes, content_type: str) -> None:
        params: dict[str, Any] = {
            "Bucket": self._bucket,
            "Key": key,
            "Body": body,
            "ContentType": content_type,
        }
        if self._sse_enabled:
            params["ServerSideEncryption"] = "AES256"
        self._client.put_object(**params)

    async def _put(self, *, key: str, body: bytes, content_type: str) -> None:
        try:
            await asyncio.to_thread(
                self._put_blocking, key=key, body=body, content_type=content_type
            )
        except Exception as exc:
            raise MediaStorageError(f"s3 PUT failed for {key}: {exc}") from exc

    def _presign_blocking(self, key: str, ttl: int) -> str:
        try:
            # boto3 has no stubs so the return type is ``Any``. The
            # contract is a URL string; cast through ``str()`` to keep
            # mypy --strict happy.
            url: str = str(
                self._client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self._bucket, "Key": key},
                    ExpiresIn=ttl,
                )
            )
            return url
        except Exception as exc:
            raise MediaStorageError(f"s3 presign failed for {key}: {exc}") from exc

    def _get_blocking(self, key: str) -> tuple[bytes, str]:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            body = response["Body"].read()
            ct = response.get("ContentType") or "application/octet-stream"
            return body, ct
        except Exception as exc:
            raise MediaStorageError(f"s3 GET failed for {key}: {exc}") from exc

    def _get_range_blocking(self, key: str, first: int | None, last: int | None) -> ObjectRange:
        spec = (
            f"bytes=-{last}" if first is None else f"bytes={first}-{'' if last is None else last}"
        )
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key, Range=spec)
            body: bytes = response["Body"].read()
        except Exception as exc:
            if _is_invalid_range(exc):
                raise RangeNotSatisfiable(self._size_blocking(key)) from None
            raise MediaStorageError(f"s3 ranged GET failed for {key}: {exc}") from exc
        ct = response.get("ContentType") or "application/octet-stream"
        given = _CONTENT_RANGE.fullmatch(response.get("ContentRange") or "")
        if given is None:
            # Without ``ContentRange`` the whole object came back: cut it here.
            start, end = resolve_range(first, last, len(body))
            return ObjectRange(body[start : end + 1], ct, start, end, len(body))
        start, end, total = (int(g) for g in given.groups())
        return ObjectRange(body, ct, start, end, total)

    def _size_blocking(self, key: str) -> int:
        try:
            return int(self._client.head_object(Bucket=self._bucket, Key=key)["ContentLength"])
        except Exception as exc:
            raise MediaStorageError(f"s3 HEAD failed for {key}: {exc}") from exc


#: ``ContentRange`` of a ranged S3 answer: ``bytes 0-99/1234``.
_CONTENT_RANGE = re.compile(r"bytes ([0-9]+)-([0-9]+)/([0-9]+)")


def _is_invalid_range(exc: Exception) -> bool:
    """S3 answers a start past the object with ``416 InvalidRange``."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    code = (response.get("Error") or {}).get("Code")
    status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
    return code == "InvalidRange" or status == 416


# ── in-memory impl (tests + dev without S3) ─────────────────────────────────


class InMemoryMediaStorage(MediaStorage):
    """Process-local map. Useful for unit tests + ``docker-compose`` dev
    when no S3 is wired. Returns a fake ``data:`` URL on presign so the
    media outbound path can still be exercised end-to-end."""

    def __init__(self) -> None:
        self._objects: dict[str, tuple[bytes, str]] = {}

    async def put_inbound(
        self,
        *,
        tenant_slug: str,
        wamid: str,
        content: bytes,
        content_type: str | None,
        suggested_extension: str | None = None,
        sha256: str | None = None,
    ) -> StoredMedia:
        ext = _extension_for(content_type, suggested_extension)
        key = _key_for_inbound(tenant_slug=tenant_slug, wamid=wamid, extension=ext)
        ct = content_type or "application/octet-stream"
        digest = sha256 or hashlib.sha256(content).hexdigest()
        self._objects[key] = (content, ct)
        return StoredMedia(
            bucket="memory",
            key=key,
            content_type=ct,
            size_bytes=len(content),
            sha256=digest,
        )

    async def put_outbound(
        self,
        *,
        tenant_slug: str,
        content: bytes,
        content_type: str,
        filename: str | None = None,
    ) -> StoredMedia:
        ext = _extension_for(content_type, suggested=None)
        key = _key_for_outbound(tenant_slug=tenant_slug, filename=filename, extension=ext)
        digest = hashlib.sha256(content).hexdigest()
        self._objects[key] = (content, content_type)
        return StoredMedia(
            bucket="memory",
            key=key,
            content_type=content_type,
            size_bytes=len(content),
            sha256=digest,
        )

    async def presign_get(self, key: str, *, ttl_seconds: int | None = None) -> str:
        if key not in self._objects:
            raise MediaStorageError(f"in-memory storage: unknown key {key!r}")
        return f"memory://{key}"

    async def get_object(self, key: str) -> tuple[bytes, str]:
        if key not in self._objects:
            raise MediaStorageError(f"in-memory storage: unknown key {key!r}")
        return self._objects[key]

    async def put_object(self, *, key: str, content: bytes, content_type: str) -> StoredMedia:
        self._objects[key] = (content, content_type)
        return StoredMedia(
            bucket="memory",
            key=key,
            content_type=content_type,
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )

    async def delete_object(self, key: str) -> None:
        self._objects.pop(key, None)


# ── singleton accessor ──────────────────────────────────────────────────────


_singleton: MediaStorage | None = None


def get_media_storage() -> MediaStorage:
    """Return the process-wide storage adapter.

    Picks S3MediaStorage when settings are populated; falls back to
    InMemoryMediaStorage otherwise. The singleton lives for the whole
    process — boto3 reuses its connection pool which is what makes the
    PUT path cheap.
    """
    global _singleton
    if _singleton is not None:
        return _singleton
    settings = get_settings()
    if settings.media_s3_enabled:
        _singleton = S3MediaStorage(
            bucket=settings.media_s3_bucket,
            region=settings.media_s3_region,
            endpoint_url=settings.media_s3_endpoint_url,
            access_key_id=settings.media_s3_access_key_id,
            secret_access_key=settings.media_s3_secret_access_key,
            presign_ttl_seconds=settings.media_s3_presign_ttl_seconds,
            sse_enabled=settings.media_s3_sse_enabled,
        )
    else:
        log.warning(
            "media_storage.using_in_memory",
            extra={"reason": "S3 settings incomplete; only safe in tests/dev"},
        )
        _singleton = InMemoryMediaStorage()
    return _singleton


def set_media_storage(storage: MediaStorage | None) -> None:
    """Test hook to inject a fake storage instance (or reset to default)."""
    global _singleton
    _singleton = storage

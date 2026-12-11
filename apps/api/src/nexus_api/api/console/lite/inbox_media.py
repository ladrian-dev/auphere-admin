"""Archivos de la Bandeja — spec 030 (R8.3, R10.3; plan D15, D16).

* ``GET …/messages/{id}/media`` sirve los bytes de un archivo recibido (o
  enviado) **por streaming**: la BFF los pasa al navegador, y ningún enlace
  firmado de S3 llega nunca a él. La RLS decide de quién es el mensaje.
  Con ``Range: bytes=a-b`` (también ``a-`` y ``-n``) responde ``206`` con ese
  trozo, para que el vídeo y el audio se puedan saltar (spec 103, D5); un rango
  que no cabe, o más de uno, es ``416``.
* ``POST …/conversations/{id}/attachments`` sube una imagen o un PDF y lo deja
  como mensaje saliente ``member``: el despachador de salida lo envía por
  enlace firmado como los del agente. Mismas precondiciones que el texto.

Tipos y tamaños: un subconjunto de lo que WhatsApp admite —JPEG y PNG hasta
5 MB, PDF hasta 16 MB—, rechazado antes de subir con el límite dicho.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

import sqlalchemy as sa
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Path,
    UploadFile,
    status,
)
from fastapi.responses import Response
from redis.asyncio import Redis

from nexus_api.api.deps import get_redis
from nexus_api.db.models import (
    AuditLog,
    Channel,
    Conversation,
    Customer,
    Message,
    MessageDirection,
    MessageStatus,
)
from nexus_api.services import lite_send_idempotency as idempotency
from nexus_api.services.inbox_view import _in_inbox, _shown_message
from nexus_api.services.media_storage.storage import (
    MediaStorageError,
    RangeNotSatisfiable,
    get_media_storage,
)

from .deps import LiteScope, lite_scope
from .inbox import SentOut, _answer_prior, _can_send, _conversation, _insert_once, _publish, _sent

router = APIRouter(prefix="/inbox")

MB = 1024 * 1024

#: What a browser may show in place (``inline``): the media WhatsApp itself
#: carries and that cannot run code. The type comes from whoever SENT the file
#: (a contact can send a «document» declared ``text/html`` or SVG); anything
#: outside this list is served as a download of opaque bytes, never rendered
#: on the console's origin — whose CSP would be the only barrier otherwise.
INLINE_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
        "audio/ogg",
        "audio/mpeg",
        "audio/mp4",
        "audio/aac",
        "audio/amr",
        "video/mp4",
        "video/3gpp",
        "application/pdf",
    }
)


def _disposition(kind: str, filename: str | None) -> str:
    """``inline|attachment; filename="ascii"; filename*=UTF-8''…`` (RFC 6266).
    A name with emoji or CJK would otherwise not even fit in the header
    (latin-1) and the download would fail with a 500."""
    name = (filename or "archivo").replace("\r", " ").replace("\n", " ")
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else "_" for c in name)
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


#: ``mime → (tipo de mensaje, tamaño máximo)``.
ALLOWED: dict[str, tuple[str, int]] = {
    "image/jpeg": ("image", 5 * MB),
    "image/png": ("image", 5 * MB),
    "application/pdf": ("document", 16 * MB),
}


#: Un solo rango de bytes (spec 103, D5). Quince cifras dan para petabytes y
#: evitan convertir un número sin fin.
_RANGE = re.compile(r"bytes=([0-9]{0,15})-([0-9]{0,15})")

#: Lo que acompaña a todo archivo de un desconocido, sea entero, un trozo o un 416.
_SAFE = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
}


def _parse_range(header: str) -> tuple[int | None, int | None] | None:
    """``(primero, último)`` de ``bytes=a-b``, ``bytes=a-`` o ``bytes=-n``
    (``primero`` vacío: los ``n`` últimos). ``None`` si no es un único rango
    de bytes bien escrito."""
    match = _RANGE.fullmatch(header.strip())
    if match is None:
        return None
    first, last = match.groups()
    if not first and not last:
        return None
    return (int(first) if first else None, int(last) if last else None)


@router.get(
    "/messages/{message_id}/media",
    responses={
        206: {"description": "A piece of the file (Range)"},
        416: {"description": "The range does not fit the file"},
    },
)
async def read_media(
    message_id: uuid.UUID = Path(...),
    scope: LiteScope = Depends(lite_scope("inbox")),
    range_header: str | None = Header(default=None, alias="Range", max_length=100),
) -> Response:
    msg = (
        await scope.session.execute(
            sa.select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(Channel, Channel.id == Conversation.channel_id)
            # Spec 045: solo lo que la Bandeja enseña. El id llega por el
            # stream y la ruta no pasa por la conversación (/cso CSO-002).
            .where(Message.id == message_id, _in_inbox(), _shown_message())
        )
    ).scalar_one_or_none()
    if msg is None or not msg.media_s3_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown media")
    storage = get_media_storage()
    piece: tuple[int, int, int] | None = None
    try:
        if not range_header:
            body, content_type = await storage.get_object(msg.media_s3_key)
        else:
            wanted = _parse_range(range_header)
            if wanted is None:
                raise RangeNotSatisfiable(await storage.object_size(msg.media_s3_key))
            part = await storage.get_object_range(msg.media_s3_key, first=wanted[0], last=wanted[1])
            body, content_type = part.body, part.content_type
            piece = (part.start, part.end, part.total)
    except RangeNotSatisfiable as missed:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={**_SAFE, "Content-Range": f"bytes */{missed.total}"},
        )
    except MediaStorageError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown media") from None
    declared = (msg.media_mime or content_type or "").split(";")[0].strip().lower()
    inline = declared in INLINE_TYPES
    headers = {
        "Content-Disposition": _disposition(
            "inline" if inline else "attachment", msg.media_filename
        ),
        "Cache-Control": "private, max-age=300",
        "Accept-Ranges": "bytes",
        **_SAFE,
    }
    if piece is not None:
        headers["Content-Range"] = f"bytes {piece[0]}-{piece[1]}/{piece[2]}"
    return Response(
        content=body,
        status_code=status.HTTP_206_PARTIAL_CONTENT if piece else status.HTTP_200_OK,
        media_type=declared if inline else "application/octet-stream",
        headers=headers,
    )


@router.get("/conversations/{conversation_id}/avatar")
async def read_avatar(
    conversation_id: uuid.UUID = Path(...),
    scope: LiteScope = Depends(lite_scope("inbox")),
) -> Response:
    """The profile picture of the person in this conversation (Instagram /
    Messenger; owner, 2026-10-30), streamed like a message's media: RLS
    decides whose it is and no storage link reaches the browser."""
    key = (
        await scope.session.execute(
            sa.select(Customer.avatar_s3_key)
            .join(Conversation, Conversation.customer_id == Customer.id)
            .join(Channel, Channel.id == Conversation.channel_id)
            .where(Conversation.id == conversation_id, _in_inbox())
        )
    ).scalar_one_or_none()
    if not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar")
    try:
        body, content_type = await get_media_storage().get_object(key)
    except MediaStorageError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar") from None
    declared = (content_type or "").split(";")[0].strip().lower()
    if not declared.startswith("image/") or declared not in INLINE_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar")
    return Response(
        content=body,
        media_type=declared,
        headers={
            "Content-Disposition": "inline",
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )


@router.post(
    "/conversations/{conversation_id}/attachments",
    response_model=SentOut,
    status_code=status.HTTP_201_CREATED,
    responses={413: {"description": "Too large"}, 415: {"description": "Type not allowed"}},
)
async def send_attachment(
    response: Response,
    conversation_id: uuid.UUID = Path(...),
    file: UploadFile = File(...),
    caption: str | None = Form(default=None, max_length=1024),
    scope: LiteScope = Depends(lite_scope("inbox")),
    redis: Redis = Depends(get_redis),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SentOut:
    """Envía un archivo. Con ``Idempotency-Key`` (spec 031, R6.4) un reintento
    no lo sube ni lo manda otra vez: el replay va antes de leer el archivo."""
    key = idempotency.parse_key(idempotency_key)
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    rule = ALLOWED.get(content_type)
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "type_not_allowed", "allowed": sorted(ALLOWED)},
        )
    kind, limit = rule
    conv = await _conversation(scope, conversation_id)
    if key is not None:
        prior = await idempotency.prior_send(scope.session, key=key, conversation_id=conv.id)
        if prior is not None:
            return await _answer_prior(scope, redis, conv, prior, response)
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "too_large", "limit_bytes": limit},
        )
    await _can_send(scope, conv)
    stored = await get_media_storage().put_outbound(
        tenant_slug=scope.tenant.slug,
        content=data,
        content_type=content_type,
        filename=file.filename,
    )
    now = datetime.now(UTC)
    msg = Message(
        tenant_id=conv.tenant_id,
        conversation_id=conv.id,
        direction=MessageDirection.OUTBOUND,
        status=MessageStatus.PENDING,
        content=(caption or "").strip(),
        tool_calls=[],
        actor_kind="member",
        actor_id=scope.principal.membership.id,
        media_kind=kind,
        media_s3_key=stored.key,
        media_mime=content_type,
        media_size_bytes=len(data),
        media_filename=file.filename,
        idempotency_key=key,
    )
    raced = await _insert_once(scope, msg, key=key, conversation_id=conv.id)
    if raced is not None:
        response.status_code = status.HTTP_200_OK
        return _sent(raced)
    conv.last_message_at = now
    scope.session.add(
        AuditLog(
            tenant_id=conv.tenant_id,
            actor=scope.principal.actor,
            action="inbox.attachment_sent",
            target=f"conversation:{conv.id}",
            after_json={"kind": kind, "bytes": len(data)},
        )
    )
    await scope.session.flush()
    await scope.session.refresh(msg)
    _publish(redis, scope, conv.id, "message.new", message_id=str(msg.id), direction="outbound")
    return SentOut(id=msg.id, at=msg.created_at, delivery="pending")

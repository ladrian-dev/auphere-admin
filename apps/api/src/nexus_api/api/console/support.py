"""``/console/support/*`` — los tickets de un partner (CO-08, F4, spec 087).

``POST /tickets`` acepta dos cuerpos: el del diálogo «Nuevo ticket» de la
consola (``kind``, ``title``, ``body``…) y el de F4 que aplica el Companion
después de que una persona dijera que sí (``category``, ``topic``, ``need``…).
Los dos aterrizan en la misma tabla por ``services.support_tickets.open_ticket``
(un flujo por concepto). **Ningún correo** sale de aquí (spec 087, D6): ni el
acuse al partner ni el aviso interno a Auphere. El equipo se entera por la
bandeja del panel; la línea de log ``console.support.ticket_opened`` se queda.

Las imágenes viajan de una en una (``POST /uploads``) porque Vercel corta cada
petición a 4,5 MB, y se ligan al ticket al abrirlo (research R2).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.deps import get_db_session, get_redis
from nexus_api.config import get_settings
from nexus_api.core.console_auth import ConsolePrincipal, require_console_principal
from nexus_api.core.rate_limit import allow
from nexus_api.db.models.support_ticket import MAX_IMAGE_BYTES
from nexus_api.services.support_tickets import partner as soporte
from nexus_api.services.support_tickets.common import (
    TicketNotFound,
    UploadNotAvailable,
    console_reader,
)
from nexus_api.services.support_tickets.files import read_attachment
from nexus_api.services.support_tickets.opening import (
    TooManyPending,
    discard_upload,
    open_ticket,
    stage_upload,
)
from nexus_api.services.support_tickets.states import InvalidTransition, TicketIsFinal

from .deps import resolve_mapping
from .schemas_capabilities import SupportTicketIn
from .schemas_support import (
    ConsoleTicketIn,
    PartnerReplyIn,
    SupportOpenedOut,
    SupportUnreadOut,
    SupportUploadOut,
    TicketDetailOut,
    TicketListOut,
    TicketTimelineItemOut,
    TicketTransitionIn,
)

router = APIRouter(prefix="/support")

#: ``partner:read`` a propósito: lo tienen los cinco roles. Abrir un ticket no
#: cambia nada del partner, y negarlo por rol significaría que justo quien topa
#: con la pared no puede contarlo.
_READ = require_console_principal("partner:read")


def unknown_ticket() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown ticket")


async def _limited(redis: Redis, key: str, per_minute: int) -> None:
    if not await allow(redis, key=key, per_minute=per_minute, surface="console"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many in a row — give the first ones a moment.",
        )


@router.post(
    "/uploads",
    response_model=SupportUploadOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        413: {"description": "More than 5 MB (``too_large``)."},
        415: {"description": "Not a PNG, JPEG or WebP (``unsupported_type``)."},
        429: {"description": "Too many uploads in a short window."},
    },
)
async def upload_image(
    file: UploadFile = File(...),
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> SupportUploadOut:
    """Una imagen en espera: 24 h para ligarla a un ticket o a una respuesta."""
    from nexus_api.services.support_tickets.images import ImageRejected

    await _limited(
        redis,
        f"console:support_upload:{principal.user_id}",
        get_settings().console_support_uploads_per_minute,
    )
    data = await file.read(MAX_IMAGE_BYTES + 1)
    try:
        if len(data) > MAX_IMAGE_BYTES:
            raise ImageRejected("too_large")
        row = await stage_upload(
            session,
            partner_id=principal.partner.id,
            uploaded_by=console_reader(principal.user_id),
            filename=file.filename or "",
            data=data,
        )
    except TooManyPending:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="too_many_pending"
        ) from None
    except ImageRejected as exc:
        code = (
            status.HTTP_413_CONTENT_TOO_LARGE
            if exc.reason == "too_large"
            else status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        )
        raise HTTPException(status_code=code, detail=exc.reason) from None
    return SupportUploadOut(
        id=row.id,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        width=row.width,
        height=row.height,
        filename=row.filename,
    )


@router.delete(
    "/uploads/{upload_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Not one of this person's waiting images."}},
)
async def discard_image(
    upload_id: uuid.UUID,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    removed = await discard_upload(
        session,
        partner_id=principal.partner.id,
        upload_id=upload_id,
        uploaded_by=console_reader(principal.user_id),
    )
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown upload")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/tickets",
    response_model=SupportOpenedOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": "A client or related ticket this partner does not reach."},
        409: {"description": "An image that is not this person's, or already used."},
        429: {"description": "Too many support tickets in a short window."},
    },
)
async def open_support_ticket(
    body: ConsoleTicketIn | SupportTicketIn,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> SupportOpenedOut:
    await _limited(
        redis,
        f"console:support_ticket:{principal.user_id}",
        get_settings().console_support_tickets_per_minute,
    )
    if body.client_ref is not None:
        # Un ref ajeno y uno inexistente dan el mismo 404 opaco: si no, esto
        # sería un oráculo de la cartera de otro partner.
        await resolve_mapping(session, principal, body.client_ref)
    try:
        opened = await open_ticket(session, principal=principal, body=body)
    except TicketNotFound:
        raise unknown_ticket() from None
    except UploadNotAvailable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="upload_not_available"
        ) from None
    return SupportOpenedOut(
        ticket_ref=opened.ticket_ref,
        kind=opened.kind,
        status=opened.status,
        category=opened.category,
        topic=opened.topic,
        sla=opened.sla,
        opened_at=opened.opened_at,
    )


# ── Soporte: lo que el partner lee y hace con sus tickets (historia 3) ────────


@router.get("/tickets", response_model=TicketListOut)
async def list_support_tickets(
    state: str = Query(default="open", pattern="^(open|resolved)$"),
    q: str | None = Query(default=None, max_length=120),
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> TicketListOut:
    """Los tickets visibles del partner, de todo su equipo (D3)."""
    return TicketListOut.model_validate(
        await soporte.list_for_partner(session, principal, state=state, q=q)
    )


@router.get("/unread", response_model=SupportUnreadOut)
async def support_unread(
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> SupportUnreadOut:
    """El punto del icono de Soporte: tickets con algo de Auphere sin leer por
    esta persona (4.9)."""
    return SupportUnreadOut(tickets=await soporte.unread_count(session, principal))


@router.get(
    "/tickets/{ticket_ref}",
    response_model=TicketDetailOut,
    responses={404: {"description": "Unknown ticket (foreign, internal, hidden or missing)."}},
)
async def get_support_ticket(
    ticket_ref: str,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> TicketDetailOut:
    try:
        return TicketDetailOut.model_validate(
            await soporte.partner_detail(session, principal, ticket_ref)
        )
    except TicketNotFound:
        raise unknown_ticket() from None


@router.post(
    "/tickets/{ticket_ref}/messages",
    response_model=TicketTimelineItemOut,
    status_code=status.HTTP_201_CREATED,
    responses={404: {"description": "Unknown ticket."}, 409: {"description": "ticket_closed"}},
)
async def reply_support_ticket(
    ticket_ref: str,
    body: PartnerReplyIn,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> TicketTimelineItemOut:
    await _limited(
        redis,
        f"console:support_reply:{principal.user_id}",
        get_settings().console_support_replies_per_minute,
    )
    try:
        out = await soporte.reply_as_partner(
            session, principal, ticket_ref, body=body.body, upload_ids=list(body.upload_ids)
        )
    except TicketNotFound:
        raise unknown_ticket() from None
    except TicketIsFinal:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="ticket_closed") from None
    except UploadNotAvailable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="upload_not_available"
        ) from None
    return TicketTimelineItemOut.model_validate(out)


@router.post(
    "/tickets/{ticket_ref}/transitions",
    response_model=TicketDetailOut,
    responses={404: {"description": "Unknown ticket."}, 409: {"description": "invalid_transition"}},
)
async def transition_support_ticket(
    ticket_ref: str,
    body: TicketTransitionIn,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> TicketDetailOut:
    await _limited(
        redis,
        f"console:support_reply:{principal.user_id}",
        get_settings().console_support_replies_per_minute,
    )
    try:
        return TicketDetailOut.model_validate(
            await soporte.transition(session, principal, ticket_ref, body.action)
        )
    except TicketNotFound:
        raise unknown_ticket() from None
    except InvalidTransition:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="invalid_transition"
        ) from None


@router.post(
    "/tickets/{ticket_ref}/read",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Unknown ticket."}},
)
async def read_support_ticket(
    ticket_ref: str,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    try:
        await soporte.mark_read(session, principal, ticket_ref)
    except TicketNotFound:
        raise unknown_ticket() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/attachments/{attachment_id}",
    responses={404: {"description": "Unknown attachment."}},
)
async def support_attachment(
    attachment_id: uuid.UUID,
    principal: ConsolePrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Los bytes de una imagen, solo a quien alcanza su ticket (2.4)."""
    found = await read_attachment(session, attachment_id, partner_id=principal.partner.id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown attachment")
    return Response(
        content=found.content,
        media_type=found.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )

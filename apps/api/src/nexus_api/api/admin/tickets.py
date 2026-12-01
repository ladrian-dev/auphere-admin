"""``/admin/tickets/*`` — la bandeja y el detalle de trabajo del panel (spec 087).

Sustituye a la bandeja de F4. Toda llamada lleva el token de servicio del panel
**y** ``X-Operator-Id`` de un operador habilitado (ADR-034): las lecturas piden
el permiso ``read`` de la spec 079 y las escrituras ``operate`` (admin y
qa_operator). La auditoría nombra al operador, nunca al token. Lo que se lee va
por la política de administración (``app.is_admin``), sin BYPASSRLS.

Ningún correo sale de aquí (D6): el partner se entera por su campana, y solo si
el ticket es visible para él.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.admin.operator import require_enabled_operator
from nexus_api.api.deps import get_db_session
from nexus_api.core.operator_permissions import has_permission
from nexus_api.core.security import require_admin_token
from nexus_api.db.models import OperatorAccount
from nexus_api.db.models.support_ticket import MAX_IMAGE_BYTES
from nexus_api.schemas.admin_tickets import (
    AdminNoteIn,
    AdminOperatorOut,
    AdminReplyIn,
    AdminTicketCountsOut,
    AdminTicketCreatedOut,
    AdminTicketCreateIn,
    AdminTicketDetailOut,
    AdminTicketListOut,
    AdminTicketPatchIn,
    AdminTimelineItemOut,
    AdminUploadOut,
)
from nexus_api.services.support_tickets import team
from nexus_api.services.support_tickets.common import (
    TicketIsHidden,
    TicketNotFound,
    UploadNotAvailable,
    operator_uploader,
)
from nexus_api.services.support_tickets.files import read_attachment
from nexus_api.services.support_tickets.opening import TooManyPending, stage_upload
from nexus_api.services.support_tickets.states import InvalidTransition

router = APIRouter(prefix="/tickets", dependencies=[Depends(require_admin_token)])

_LIST_KEYS = frozenset({"view", "kind", "partner_id", "priority", "assignee", "label", "q"})


def _can(permission: str) -> Callable[..., Coroutine[Any, Any, team.Operator]]:
    async def dependency(
        account: OperatorAccount = Depends(require_enabled_operator),
    ) -> team.Operator:
        if not has_permission(account.role, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")
        return team.Operator.of(account)

    return dependency


_read = _can("read")
_operate = _can("operate")


def _unknown() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown ticket")


@router.get("", response_model=AdminTicketListOut)
async def list_tickets(
    request: Request,
    view: str = Query(default="open", pattern="^(open|unassigned|mine|waiting|internal|resolved)$"),
    kind: str | None = Query(default=None, pattern="^(bug|idea|question|task)$"),
    partner_id: uuid.UUID | None = None,
    priority: str | None = Query(default=None, pattern="^(low|normal|high|urgent)$"),
    assignee: str | None = Query(default=None, max_length=64),
    label: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=120),
    operator: team.Operator = Depends(_read),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTicketListOut:
    if set(request.query_params) - _LIST_KEYS:
        raise HTTPException(status_code=422, detail="extra fields not permitted")
    try:
        rows = await team.list_for_admin(
            session,
            operator=operator,
            view=view,
            kind=kind,
            partner_id=partner_id,
            priority=priority,
            assignee=assignee,
            label=label,
            q=q,
        )
    except team.InvalidChange:
        raise HTTPException(status_code=422, detail="invalid filter") from None
    return AdminTicketListOut.model_validate({"items": rows})


@router.get("/counts", response_model=AdminTicketCountsOut)
async def ticket_counts(
    operator: team.Operator = Depends(_read),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTicketCountsOut:
    return AdminTicketCountsOut.model_validate(
        await team.counts_for_admin(session, operator=operator)
    )


@router.get("/operators", response_model=list[AdminOperatorOut])
async def ticket_operators(
    _operator: team.Operator = Depends(_read),
    session: AsyncSession = Depends(get_db_session),
) -> list[AdminOperatorOut]:
    return [AdminOperatorOut.model_validate(o) for o in await team.list_operators(session)]


@router.post(
    "/uploads",
    response_model=AdminUploadOut,
    status_code=status.HTTP_201_CREATED,
    responses={413: {"description": "too_large"}, 415: {"description": "unsupported_type"}},
)
async def upload_image(
    file: UploadFile = File(...),
    operator: team.Operator = Depends(_operate),
    session: AsyncSession = Depends(get_db_session),
) -> AdminUploadOut:
    from nexus_api.services.support_tickets.images import ImageRejected

    data = await file.read(MAX_IMAGE_BYTES + 1)
    try:
        if len(data) > MAX_IMAGE_BYTES:
            raise ImageRejected("too_large")
        row = await stage_upload(
            session,
            partner_id=None,
            uploaded_by=operator_uploader(operator.id),
            filename=file.filename or "",
            data=data,
        )
    except TooManyPending:
        raise HTTPException(status_code=429, detail="too_many_pending") from None
    except ImageRejected as exc:
        code = 413 if exc.reason == "too_large" else 415
        raise HTTPException(status_code=code, detail=exc.reason) from None
    return AdminUploadOut(
        id=row.id,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        width=row.width,
        height=row.height,
        filename=row.filename,
    )


@router.get("/attachments/{attachment_id}", responses={404: {"description": "Not found."}})
async def attachment_bytes(
    attachment_id: uuid.UUID,
    _operator: team.Operator = Depends(_read),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    found = await read_attachment(session, attachment_id, partner_id=None)
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown attachment")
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


@router.post("", response_model=AdminTicketCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_ticket(
    body: AdminTicketCreateIn,
    operator: team.Operator = Depends(_operate),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTicketCreatedOut:
    try:
        ref = await team.create_from_panel(
            session,
            operator=operator,
            kind=body.kind,
            title=body.title,
            body=body.body,
            partner_id=body.partner_id,
            assignee_operator_id=body.assignee_operator_id,
            due_on=body.due_on,
            partner_visible=body.partner_visible,
            upload_ids=list(body.upload_ids),
        )
    except team.InvalidChange as exc:
        raise HTTPException(status_code=422, detail=f"invalid {exc}") from None
    except UploadNotAvailable:
        raise HTTPException(status_code=409, detail="upload_not_available") from None
    return AdminTicketCreatedOut(ticket_ref=ref)


@router.get(
    "/{ticket_ref}",
    response_model=AdminTicketDetailOut,
    responses={404: {"description": "Unknown ticket"}},
)
async def get_ticket(
    ticket_ref: str,
    _operator: team.Operator = Depends(_read),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTicketDetailOut:
    try:
        return AdminTicketDetailOut.model_validate(await team.admin_detail(session, ticket_ref))
    except TicketNotFound:
        raise _unknown() from None


@router.patch(
    "/{ticket_ref}",
    response_model=AdminTicketDetailOut,
    responses={404: {"description": "Unknown ticket"}, 409: {"description": "Invalid transition"}},
)
async def patch_ticket(
    ticket_ref: str,
    body: AdminTicketPatchIn,
    operator: team.Operator = Depends(_operate),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTicketDetailOut:
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    if "shipped_url" in changes and changes["shipped_url"] is not None:
        changes["shipped_url"] = str(changes["shipped_url"])
    try:
        await team.update_ticket(session, ticket_ref, operator=operator, changes=changes)
    except TicketNotFound:
        raise _unknown() from None
    except InvalidTransition as exc:
        raise HTTPException(status_code=409, detail=f"invalid transition: {exc}") from None
    except team.InvalidChange as exc:
        raise HTTPException(status_code=422, detail=f"invalid {exc}") from None
    return AdminTicketDetailOut.model_validate(await team.admin_detail(session, ticket_ref))


@router.post(
    "/{ticket_ref}/messages",
    response_model=AdminTimelineItemOut,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "The partner does not see this ticket."}},
)
async def reply_to_partner(
    ticket_ref: str,
    body: AdminReplyIn,
    operator: team.Operator = Depends(_operate),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTimelineItemOut:
    try:
        out = await team.reply_as_operator(
            session, ticket_ref, operator=operator, body=body.body, upload_ids=list(body.upload_ids)
        )
    except TicketNotFound:
        raise _unknown() from None
    except TicketIsHidden:
        raise HTTPException(status_code=409, detail="ticket_hidden") from None
    except UploadNotAvailable:
        raise HTTPException(status_code=409, detail="upload_not_available") from None
    return AdminTimelineItemOut.model_validate(out)


@router.post(
    "/{ticket_ref}/notes", response_model=AdminTimelineItemOut, status_code=status.HTTP_201_CREATED
)
async def add_note(
    ticket_ref: str,
    body: AdminNoteIn,
    operator: team.Operator = Depends(_operate),
    session: AsyncSession = Depends(get_db_session),
) -> AdminTimelineItemOut:
    try:
        return AdminTimelineItemOut.model_validate(
            await team.add_note(session, ticket_ref, operator=operator, body=body.body)
        )
    except TicketNotFound:
        raise _unknown() from None

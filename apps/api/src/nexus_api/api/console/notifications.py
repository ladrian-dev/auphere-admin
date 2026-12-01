"""``/console/notifications`` — the partner's in-app notification centre
(CP-29; table from migration 0086).

Visible to a member: every notification of their partner addressed to
everyone (``recipient_user_id IS NULL``) or to them. Read state:
``read_at`` on the row when it is personal, one
``console_notification_reads`` row per user when it is broadcast. A
client is referenced by ``external_client_ref`` (never a tenant id).

Cursor paging on ``(created_at, id)`` — newest first.

Spec 030: a notification also has an ``audience``. The partner's bell lists
``partner`` only; the client user's bell (``/console/lite/notifications``)
lists ``client`` notices of its own client only. Both bells run the SAME
logic below with a different :class:`Viewer` — one place decides what a
person sees, so the two cannot drift.

Spec 071: a notice that states a **condition** (``attention.CONDITION_CODES``) is
counted by «Ahora», the live list (``GET /console/attention``), not by the bell:
for a partner on the new console it carries ``condition: true``, it is left out
of the unread count, and «Mark all as read» does not touch it — it is fixed, not
read, and it resolves itself (``handled``) when the condition is gone. The old
console and the client's bell (lite) keep today's behaviour (research.md §R6 and §R7).
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.deps import get_db_session
from nexus_api.core.console_auth import ConsolePrincipal, require_console_principal
from nexus_api.db.models import (
    ConsoleNotification,
    ConsoleNotificationRead,
    NotificationAudience,
)
from nexus_api.services.attention import CONDITION_CODES

from .schemas_onboarding import NotificationOut, NotificationPageOut, ReadAllOut, UnreadCountOut

router = APIRouter(prefix="/notifications")

NotificationId = Path(..., description="Notification id")


@dataclass(frozen=True)
class Viewer:
    """Who is looking at a bell. ``client_ref`` only for a client user."""

    partner_id: uuid.UUID
    user_id: str
    audience: str
    client_ref: str | None = None
    #: Spec 071: this bell has «Ahora» — condition notices are fixed, not read.
    conditions: bool = False


def partner_viewer(principal: ConsolePrincipal) -> Viewer:
    return Viewer(
        partner_id=principal.partner.id,
        user_id=principal.user_id,
        audience=NotificationAudience.PARTNER.value,
        conditions=principal.partner.console_v2_enabled_at is not None,
    )


def _informative(viewer: Viewer) -> sa.ColumnElement[bool]:
    """What the bell counts and «Mark all as read» marks: everything, or — with
    «Ahora» — everything but the condition notices (spec 071, 3.1 and 3.3)."""
    if not viewer.conditions:
        return sa.true()
    return ConsoleNotification.kind.not_in(tuple(CONDITION_CODES))


def _visible(viewer: Viewer) -> sa.ColumnElement[bool]:
    clauses: list[sa.ColumnElement[bool]] = [
        ConsoleNotification.partner_id == viewer.partner_id,
        ConsoleNotification.audience == viewer.audience,
        sa.or_(
            ConsoleNotification.recipient_user_id.is_(None),
            ConsoleNotification.recipient_user_id == viewer.user_id,
        ),
    ]
    if viewer.audience == NotificationAudience.CLIENT.value:
        # A client user sees its own client, never another of the partner.
        clauses.append(ConsoleNotification.external_client_ref == viewer.client_ref)
    return sa.and_(*clauses)


def _read_expr(user_id: str) -> sa.ColumnElement[bool]:
    """``read`` = personal row marked, or a per-user read row exists — or, spec
    056 (8.2), the notice is handled: an ``inbox.waiting`` whose conversation no
    longer waits is not pending for anyone. It stays in the list, never in the
    count."""
    exists = (
        sa.select(sa.literal(1))
        .select_from(ConsoleNotificationRead)
        .where(
            ConsoleNotificationRead.notification_id == ConsoleNotification.id,
            ConsoleNotificationRead.user_id == user_id,
        )
        .exists()
    )
    return sa.or_(
        ConsoleNotification.read_at.is_not(None),
        ConsoleNotification.handled_at.is_not(None),
        exists,
    )


def _encode_cursor(created_at: datetime, id_: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{id_}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        text = base64.urlsafe_b64decode(padded.encode()).decode()
        ts, id_ = text.split("|", 1)
        return datetime.fromisoformat(ts), uuid.UUID(id_)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="bad cursor"
        ) from None


#: Spec 047 (events.md §3): el enlace al arreglo de cada aviso nuevo. ``{ref}``
#: es el cliente; ``{agent}``, ``{channel}``, ``{connection}`` y ``{schedule}``,
#: los ids que trae el aviso.
LINKS: dict[str, str] = {
    "client.wallet.low": "/clients/{ref}?assign=1",
    "client.wallet.not_enough": "/clients/{ref}?assign=1",
    "client.wallet.empty": "/clients/{ref}?assign=1",
    "client.wallet.refill_short": "/usage",
    "client.balance_request": "/clients/{ref}?assign=1",
    "agent.cap.warning": "/clients/{ref}/agents/{agent}?tab=advanced",
    "agent.cap.reached": "/clients/{ref}/agents/{agent}?tab=advanced",
    "agent.paused": "/clients/{ref}/agents/{agent}",
    "agent.resumed": "/clients/{ref}/agents/{agent}",
    "channel.paused": "/clients/{ref}/channels/{channel}",
    "channel.resumed": "/clients/{ref}/channels/{channel}",
    "channel.problem": "/clients/{ref}/channels/{channel}",
    "channel.connected": "/clients/{ref}/channels/{channel}",
    "integration.reauth_required": "/clients/{ref}/integrations/{connection}",
    "client.business_changed": "/clients/{ref}/business",
    "client.read.done": "/clients/{ref}/business",
    "client.read.failed": "/clients/{ref}/business",
    "agent.tests.failing": "/clients/{ref}/agents/{agent}?tab=tests",
    "agent.suggestions.ready": "/clients/{ref}/agents/{agent}?tab=performance",
    "agent.correction.proposed": "/clients/{ref}/agents/{agent}?tab=improvements",
    # Spec 082: el hilo de la rutina, que es donde está la respuesta.
    "schedule.run.done": "/schedules/{schedule}?client={ref}",
    "schedule.run.partial": "/schedules/{schedule}?client={ref}",
    "schedule.run.failed": "/schedules/{schedule}?client={ref}",
    "schedule.paused": "/schedules/{schedule}?client={ref}",
    "build.budget.warning": "/usage",
    "build.budget.exhausted": "/usage",
    "model.retirement": "/clients/{ref}/agents/{agent}?tab=quality",
    "agent.model_reset": "/clients/{ref}/agents/{agent}?tab=quality",
    "model.price_change": "/clients/{ref}/agents/{agent}?tab=quality",
    "reservas.pass_not_ready": "/clients/{ref}",
    # Spec 087 (4.3): un aviso de un ticket lleva a ese ticket en Soporte. Los
    # dos de F4 también: sus filas siguen en las campanas de hoy.
    **{
        kind: "/soporte/{ticket}"
        for kind in (
            "support.reply",
            "support.waiting",
            "support.resolved",
            "support.closed",
            "support.idea_status",
            "support.reminder",
            "support.opened_by_auphere",
            "support.ticket_opened",
            "support.capability_requested",
        )
    },
}


#: Los avisos que también ve la persona del cliente (``audience = client``,
#: events.md §3.1) enlazan a SU consola, la lite: allí no hay ``/clients/…``.
#: Spec 056 (requisitos 2.4 y 2.7): los de agentes y números siguen llegando a su
#: campana, pero sin enlace, porque Agentes ya no es una pantalla del cliente.
LITE_LINKS: dict[str, str] = {
    "inbox.waiting": "/inbox",
    "client.balance_low": "/usage",
    "client.balance_out": "/usage",
    "client.wallet.low": "/usage",
    "client.wallet.not_enough": "/usage",
    "client.wallet.empty": "/usage",
}


def link_for(
    kind: str, ref: str | None, data: dict[str, Any], *, audience: str = "partner"
) -> str | None:
    """El enlace del aviso, o ``None`` si le falta lo que necesita (un aviso de
    cliente sin cliente no enlaza a un sitio roto). Al cliente, su consola."""
    if audience == "client":
        lite = LITE_LINKS.get(kind)
        conversation = data.get("conversation_id")
        if lite == "/inbox" and conversation:
            return f"/inbox?c={conversation}"
        return lite
    template = LINKS.get(kind)
    if template is None:
        return None
    values = {
        "ref": ref,
        "agent": data.get("agent_id"),
        "channel": data.get("channel_id"),
        "connection": data.get("connection_id"),
        # Spec 082: la rutina, para abrir su hilo y no la lista entera.
        "schedule": data.get("schedule_id"),
        # Spec 087: el ticket, por su AU-n.
        "ticket": data.get("ticket_ref"),
    }
    needed = [
        k
        for k in ("ref", "agent", "channel", "connection", "schedule", "ticket")
        if "{" + k + "}" in template
    ]
    if any(not values[k] for k in needed):
        # Sin el agente o el canal, la página del cliente; sin cliente, nada.
        if values["ref"] and "{ref}" in template:
            return f"/clients/{values['ref']}"
        return None
    return template.format(**{k: v for k, v in values.items() if v})


def _out(n: ConsoleNotification, *, read: bool, conditions: bool = False) -> NotificationOut:
    data = dict(n.payload or {})
    return NotificationOut(
        id=n.id,
        kind=n.kind,
        severity=n.severity,
        data=data,
        external_client_ref=n.external_client_ref,
        read=read,
        handled=n.handled_at is not None,
        condition=conditions and n.kind in CONDITION_CODES,
        created_at=n.created_at,
        href=link_for(n.kind, n.external_client_ref, data, audience=n.audience),
    )


async def _unread_count(session: AsyncSession, viewer: Viewer) -> int:
    value = await session.scalar(
        sa.select(sa.func.count())
        .select_from(ConsoleNotification)
        .where(_visible(viewer), _informative(viewer), sa.not_(_read_expr(viewer.user_id)))
    )
    return int(value or 0)


async def list_for(
    session: AsyncSession,
    viewer: Viewer,
    *,
    unread: bool | None,
    limit: int,
    cursor: str | None,
) -> NotificationPageOut:
    read_expr = _read_expr(viewer.user_id)
    stmt = (
        sa.select(ConsoleNotification, read_expr.label("is_read"))
        .where(_visible(viewer))
        .order_by(ConsoleNotification.created_at.desc(), ConsoleNotification.id.desc())
        .limit(limit + 1)
    )
    if unread is True:
        stmt = stmt.where(sa.not_(read_expr))
    elif unread is False:
        stmt = stmt.where(read_expr)
    if cursor:
        c_at, c_id = _decode_cursor(cursor)
        stmt = stmt.where(
            sa.or_(
                ConsoleNotification.created_at < c_at,
                sa.and_(ConsoleNotification.created_at == c_at, ConsoleNotification.id < c_id),
            )
        )
    async with session.begin():
        rows = (await session.execute(stmt)).all()
        page = rows[:limit]
        unread_total = await _unread_count(session, viewer)
    items = [_out(n, read=bool(is_read), conditions=viewer.conditions) for n, is_read in page]
    next_cursor = None
    if len(rows) > limit and page:
        last = page[-1][0]
        next_cursor = _encode_cursor(last.created_at, last.id)
    return NotificationPageOut(items=items, next_cursor=next_cursor, unread=unread_total)


async def unread_count_for(session: AsyncSession, viewer: Viewer) -> UnreadCountOut:
    async with session.begin():
        return UnreadCountOut(unread=await _unread_count(session, viewer))


async def read_all_for(session: AsyncSession, viewer: Viewer) -> ReadAllOut:
    now = datetime.now(UTC)
    async with session.begin():
        unread_rows = (
            await session.execute(
                sa.select(ConsoleNotification.id, ConsoleNotification.recipient_user_id).where(
                    _visible(viewer), _informative(viewer), sa.not_(_read_expr(viewer.user_id))
                )
            )
        ).all()
        personal = [nid for nid, rcpt in unread_rows if rcpt is not None]
        broadcast = [nid for nid, rcpt in unread_rows if rcpt is None]
        if personal:
            await session.execute(
                sa.update(ConsoleNotification)
                .where(ConsoleNotification.id.in_(personal))
                .values(read_at=now)
            )
        for nid in broadcast:
            session.add(
                ConsoleNotificationRead(notification_id=nid, user_id=viewer.user_id, read_at=now)
            )
        await session.flush()
    return ReadAllOut(marked=len(unread_rows))


async def mark_read_for(
    session: AsyncSession, viewer: Viewer, notification_id: uuid.UUID
) -> NotificationOut:
    async with session.begin():
        row = await session.scalar(
            sa.select(ConsoleNotification).where(
                ConsoleNotification.id == notification_id, _visible(viewer)
            )
        )
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Unknown notification"
            )
        now = datetime.now(UTC)
        if row.recipient_user_id is not None:
            if row.read_at is None:
                row.read_at = now
        else:
            existing = await session.get(ConsoleNotificationRead, (row.id, viewer.user_id))
            if existing is None:
                session.add(
                    ConsoleNotificationRead(
                        notification_id=row.id, user_id=viewer.user_id, read_at=now
                    )
                )
        await session.flush()
        out = _out(row, read=True, conditions=viewer.conditions)
    return out


@router.get("", response_model=NotificationPageOut)
async def list_notifications(
    principal: ConsolePrincipal = Depends(require_console_principal("partner:read")),
    session: AsyncSession = Depends(get_db_session),
    unread: bool | None = Query(default=None, description="Only unread (true) / only read (false)"),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=200),
) -> NotificationPageOut:
    return await list_for(
        session, partner_viewer(principal), unread=unread, limit=limit, cursor=cursor
    )


@router.get("/unread-count", response_model=UnreadCountOut)
async def unread_count(
    principal: ConsolePrincipal = Depends(require_console_principal("partner:read")),
    session: AsyncSession = Depends(get_db_session),
) -> UnreadCountOut:
    return await unread_count_for(session, partner_viewer(principal))


@router.post("/read-all", response_model=ReadAllOut)
async def read_all(
    principal: ConsolePrincipal = Depends(require_console_principal("partner:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ReadAllOut:
    return await read_all_for(session, partner_viewer(principal))


@router.post(
    "/{notification_id}/read",
    response_model=NotificationOut,
    responses={404: {"description": "Not one of yours."}},
)
async def mark_read(
    notification_id: uuid.UUID = NotificationId,
    principal: ConsolePrincipal = Depends(require_console_principal("partner:read")),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationOut:
    return await mark_read_for(session, partner_viewer(principal), notification_id)


__all__ = [
    "Viewer",
    "list_for",
    "mark_read_for",
    "partner_viewer",
    "read_all_for",
    "router",
    "unread_count_for",
]

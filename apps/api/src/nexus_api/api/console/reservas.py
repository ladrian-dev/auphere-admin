"""``/console/clients/{ref}/reservas/*`` — the partner leaves the client's
bookings ready (spec 097).

What the client's console (lite) does for its team, its settings and each
professional's calendar, done by the partner's member on one of its clients:

- the client comes out of ``ref`` through the partner's membership, with the
  usual opaque 404, and the RLS is set in the same transaction
  (``client_scope``);
- reading needs ``clients:read``; writing ``clients:write`` (the analyst gets
  403, spec 1.3);
- every change is audited with ``console:<email>`` (spec 10.1);
- the logic is the lite's own (``services/reservations/configure.py``): one
  way per concept, two doors.

The partner never chooses a professional's calendar nor sees the account's
calendars (decision 4, spec 9.3 and 11.3): there is no ``GET .../calendars``
nor ``PUT .../calendar`` here.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from redis.asyncio import Redis

from nexus_api.api.console.deps import ClientScope, client_scope
from nexus_api.api.console.lite.reservas_schemas import (
    BlockCreatedOut,
    BlockIn,
    BlockListOut,
    CalendarShareOut,
    CalendarStatus,
    SettingsOut,
    SettingsPatchIn,
    StaffIn,
    StaffListOut,
    StaffOut,
    StaffPatchIn,
)
from nexus_api.api.console.lite.reservas_templates import ReservasTemplatesOut, templates_out
from nexus_api.api.deps import get_redis
from nexus_api.services.reservations import configure
from nexus_api.services.reservations.core import Ctx

router = APIRouter(prefix="/clients/{ref}/reservas", tags=["console-reservas"])
READ = client_scope("clients:read")
WRITE = client_scope("clients:write")
#: The longest range of days a list of blocks reads at once (the lite's).
MAX_RANGE_DAYS = 62


def _now() -> datetime:
    return datetime.now(UTC)


def _who(scope: ClientScope) -> configure.Who:
    """The partner's member. The audit string is the principal's own, so a
    Companion call still reads as the Companion's."""
    m = scope.principal.membership
    who = configure.Who.partner(email=m.email, user_id=scope.principal.user_id, name=m.display_name)
    return dataclasses.replace(who, audit=scope.principal.actor)


async def _ctx(scope: ClientScope) -> Ctx:
    return await configure.load(scope.session, scope.tenant.id)


def _version(if_match: str | None) -> int:
    """The version that was read. Unlike the lite, it is mandatory here: the partner
    edits someone else's business and must not overwrite a change it never saw (4.3)."""
    if if_match is None:
        raise HTTPException(
            status_code=428, detail={"code": "version_required", "header": "If-Match"}
        )
    try:
        return int(if_match.strip().strip('"'))
    except ValueError:
        raise HTTPException(status_code=400, detail="If-Match must be an integer version") from None


# ── ajustes ─────────────────────────────────────────────────────────────────


@router.get("/settings", response_model=SettingsOut)
async def read_settings(scope: ClientScope = Depends(READ)) -> SettingsOut:
    return _partner_view(await configure.settings_out(scope.session, await _ctx(scope)))


def _partner_view(out: SettingsOut) -> SettingsOut:
    """Spec 100 (9.2): the partner sees the centre's state and account, never its calendar."""
    out.center_calendar.calendar_name = None
    return out


@router.patch(
    "/settings",
    response_model=SettingsOut,
    responses={
        412: {"description": "{code: stale, version}: someone changed them since they were read"},
        428: {"description": "If-Match is required"},
    },
)
async def patch_settings(
    body: SettingsPatchIn,
    scope: ClientScope = Depends(WRITE),
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> SettingsOut:
    expected = _version(if_match)
    ctx = await _ctx(scope)
    return _partner_view(
        await configure.patch_settings(scope.session, ctx, _who(scope), body, expected=expected)
    )


# ── equipo ──────────────────────────────────────────────────────────────────


@router.get("/staff", response_model=StaffListOut)
async def list_staff(
    archived: bool = Query(default=False), scope: ClientScope = Depends(READ)
) -> StaffListOut:
    return await configure.list_staff(scope.session, await _ctx(scope), archived=archived)


@router.post("/staff", response_model=StaffOut, status_code=201)
async def create_staff(
    body: StaffIn,
    scope: ClientScope = Depends(WRITE),
    redis: Redis = Depends(get_redis),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> StaffOut:
    ctx = await _ctx(scope)
    return await configure.create_staff(
        scope.session, redis, ctx, _who(scope), body, idempotency_key
    )


@router.patch("/staff/{staff_id}", response_model=StaffOut)
async def patch_staff(
    staff_id: uuid.UUID, body: StaffPatchIn, scope: ClientScope = Depends(WRITE)
) -> StaffOut:
    ctx = await _ctx(scope)
    return await configure.patch_staff(scope.session, ctx, _who(scope), staff_id, body)


@router.post("/staff/{staff_id}/archive", status_code=204)
async def archive_staff(staff_id: uuid.UUID, scope: ClientScope = Depends(WRITE)) -> Response:
    """Archives, lets go of the calendar and voids the live link (spec 2.3)."""
    ctx = await _ctx(scope)
    await configure.archive_staff(scope.session, ctx, _who(scope), staff_id, now=_now())
    return Response(status_code=204)


# ── el calendario de un profesional ─────────────────────────────────────────
#
# The partner sends the link, voids it, looks at how the row stands and can
# disconnect. It never chooses a calendar nor reads the account's list: that is
# the professional's, on their page, or the client's (decision 4, spec 9.3).


@router.post(
    "/staff/{staff_id}/calendar/link",
    response_model=CalendarShareOut,
    status_code=201,
    responses={
        409: {
            "description": "calendar_already_connected, calendar_disconnecting or "
            "calendar_unavailable"
        }
    },
)
async def link_staff_calendar(
    staff_id: uuid.UUID, scope: ClientScope = Depends(WRITE)
) -> CalendarShareOut:
    """«Enviar enlace»: 7 days, one use; the earlier one stops working (7.1, 7.2). The
    address is shown once."""
    ctx = await _ctx(scope)
    return await configure.calendar_link(scope.session, ctx, _who(scope), staff_id)


@router.delete("/staff/{staff_id}/calendar/link", status_code=204)
async def revoke_staff_calendar_link(
    staff_id: uuid.UUID, scope: ClientScope = Depends(WRITE)
) -> Response:
    """«Anular» (7.3). With no live link, 204 too."""
    ctx = await _ctx(scope)
    await configure.revoke_calendar_link(scope.session, ctx, _who(scope), staff_id)
    return Response(status_code=204)


@router.delete("/staff/{staff_id}/calendar", status_code=204)
async def disconnect_staff_calendar(
    staff_id: uuid.UUID, scope: ClientScope = Depends(WRITE)
) -> Response:
    """What the lite's ``PUT null`` does (043, 12.8; 097, 9.1): the busy hours stop
    blocking now, the row says disconnecting, and the next pass cleans up. 404 when the
    professional has no calendar."""
    ctx = await _ctx(scope)
    await configure.calendar_disconnect(scope.session, ctx, _who(scope), staff_id, must_exist=True)
    return Response(status_code=204)


@router.post("/staff/{staff_id}/calendar/refresh", response_model=StaffOut)
async def refresh_staff_calendar(
    staff_id: uuid.UUID, scope: ClientScope = Depends(WRITE), redis: Redis = Depends(get_redis)
) -> StaffOut:
    """How the row stands now, without waiting for the pass; at most one look every few
    seconds. The state and the account, never the account's calendars."""
    ctx = await _ctx(scope)
    return await configure.refresh(scope.session, redis, ctx, staff_id)


# ── el calendario del centro (spec 100) ─────────────────────────────────────
#
# Like a professional's: the link, void it, disconnect and look. Never the list nor
# the choice (6.4), and never the calendar's name (097, 11.3).


@router.post(
    "/center-calendar/link",
    response_model=CalendarShareOut,
    status_code=201,
    responses={
        409: {
            "description": "calendar_already_connected, calendar_disconnecting or "
            "calendar_unavailable"
        }
    },
)
async def link_center_calendar(scope: ClientScope = Depends(WRITE)) -> CalendarShareOut:
    """«Enviar enlace» for the all-bookings calendar (4.1, 4.2)."""
    ctx = await _ctx(scope)
    return await configure.center_link(scope.session, ctx, _who(scope))


@router.delete("/center-calendar/link", status_code=204)
async def revoke_center_calendar_link(scope: ClientScope = Depends(WRITE)) -> Response:
    ctx = await _ctx(scope)
    await configure.center_revoke_link(scope.session, ctx, _who(scope))
    return Response(status_code=204)


@router.delete("/center-calendar", status_code=204)
async def disconnect_center_calendar(scope: ClientScope = Depends(WRITE)) -> Response:
    """7.1; 404 when there is no all-bookings calendar."""
    ctx = await _ctx(scope)
    await configure.center_disconnect(scope.session, ctx, _who(scope), must_exist=True)
    return Response(status_code=204)


@router.post("/center-calendar/refresh", response_model=CalendarStatus)
async def refresh_center_calendar(
    scope: ClientScope = Depends(WRITE), redis: Redis = Depends(get_redis)
) -> CalendarStatus:
    ctx = await _ctx(scope)
    return await configure.center_refresh(scope.session, redis, ctx, with_calendar_name=False)


# ── modo mesas: bloqueos ────────────────────────────────────────────────────


@router.get("/blocks", response_model=BlockListOut)
async def list_blocks(
    from_: date = Query(alias="from"), to: date = Query(), scope: ClientScope = Depends(READ)
) -> BlockListOut:
    ctx = await _ctx(scope)
    return await configure.list_blocks(scope.session, ctx, from_, to, max_days=MAX_RANGE_DAYS)


@router.post("/blocks", response_model=BlockCreatedOut, status_code=201)
async def create_block(
    body: BlockIn,
    scope: ClientScope = Depends(WRITE),
    redis: Redis = Depends(get_redis),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> BlockCreatedOut:
    ctx = await _ctx(scope)
    return await configure.create_block(
        scope.session, redis, ctx, _who(scope), body, idempotency_key
    )


@router.post("/blocks/{block_id}/remove", status_code=204)
async def remove_block(block_id: uuid.UUID, scope: ClientScope = Depends(WRITE)) -> Response:
    ctx = await _ctx(scope)
    await configure.remove_block(scope.session, ctx, _who(scope), block_id)
    return Response(status_code=204)


# ── plantillas ──────────────────────────────────────────────────────────────


@router.get("/templates", response_model=ReservasTemplatesOut)
async def read_templates(scope: ClientScope = Depends(READ)) -> ReservasTemplatesOut:
    """How the six Reservas templates stand, and only those: the lite's view (6.1)."""
    await _ctx(scope)
    return await templates_out(scope.session)


__all__ = ["router"]

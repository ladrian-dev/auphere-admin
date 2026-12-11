"""Spec 100 — el calendario del centro: un Google del negocio con todas sus reservas.

Lo que aquí se decide (research D1 a D12):

- **Una fila por cliente** (``reservation_center_calendar``), con las columnas de la de un
  profesional. Su identidad en el proveedor es ``tenant_<slug>_center``: nunca la del
  «Google del negocio» antiguo (``tenant_<slug>``, spec 023) ni la de un profesional.
- **Solo refleja** (decisión de Luis): de ese calendario solo se leen los eventos con la
  marca del centro, ``auphere:centro:<reserva>``. Lo demás no bloquea ni se lee (3.5).
- **Cada reserva viva** (pendiente o confirmada) de los próximos 60 días tiene un evento
  con «servicio · cliente (con profesional)» o «N personas · cliente». Dónde
  está cada uno lo dice ``reservation_center_events``, con una huella de lo que se
  escribió: si cambia, se borra y se vuelve a escribir (D3).
- **La referencia se escribe en una transacción aparte** (``_own_tx``), nunca en la de la
  pasada: su clave ajena a ``reservations`` tomaría un candado sobre la reserva durante
  toda la pasada (043, 12.18).
- **Con tope de tiempo** (``CENTER_BUDGET``): si la pasada de un cliente pasa de sus 300 s,
  se deshace entera, con lo de los profesionales. Lo que no llega, queda para la siguiente.
- **El principal no se elige solo** (5.3): quien conecta elige, y se recomienda uno solo
  para las reservas.
"""

from __future__ import annotations

import asyncio
import hashlib
import time as monotonic_clock
import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Any, Final, Protocol, TypeVar

import sqlalchemy as sa
import structlog
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import AuditLog, Tenant
from nexus_api.services import channel_signup_links as links
from nexus_api.services.reservations.calendar import _status_of
from nexus_api.services.reservations.calendar_sync import (
    _DID_NOT_FINISH,
    CENTER_MARK,
    CONNECTED,
    DISCONNECT_GIVES_UP_AFTER,
    DISCONNECTING,
    ERROR_AUTH,
    ERROR_CALENDAR_GONE,
    ERROR_CALENDAR_IN_USE,
    ERROR_NO_CALENDAR,
    ERROR_WRITE,
    NEEDS_REAUTH,
    PENDING,
    PENDING_EXPIRES_AFTER,
    SYNC_AHEAD,
    UNKNOWN_EVENT,
    Busy,
    CalendarError,
    Connection,
    GoogleCalendarGateway,
    _failure,
    _own_tx,
    _started_by_a_voided_link,
)
from nexus_api.services.reservations.core import Ctx

log = structlog.get_logger(__name__)
_T = TypeVar("_T")

#: Seconds of wall clock the centre gets in a pass (research D10).
CENTER_BUDGET: Final = 90.0
#: Events written in one pass, at most (CE-003: 200 bookings in two or three passes).
CENTER_WRITES_PER_PASS: Final = 100
#: «Comprobar»: an HTTP request cannot wait for 100 writes.
REFRESH_BUDGET: Final = 10.0
REFRESH_WRITES: Final = 10
#: A whole pass could not move anything forward in its time.
ERROR_SLOW: Final = "slow"
_LIVE: Final = ("pending", "confirmed")
#: Under way or over: their event stays, like that of a booking already past.
_HAPPENED: Final = ("arrived", "done")
_TEXT_MAX: Final = 255
_TITLE_MAX: Final = 250


def center_user_id(tenant_slug: str) -> str:
    """Its identity at the provider. A slug never has «_» (``schemas/tenant.py``), so it
    is never another client's ``tenant_<slug>`` (4.6)."""
    return f"tenant_{tenant_slug}_center"


class _CenterGateway(Protocol):
    """What the centre asks of the provider once connected: the real gateway, or the same
    cut at the centre's budget (``_Bounded``)."""

    async def account_state(self, connection_id: str) -> str: ...

    async def list_calendars(self, conn: Connection) -> list[dict[str, Any]]: ...

    async def revoke(self, connection_id: str) -> None: ...

    async def delete_busy(self, conn: Connection, calendar_id: str, event_id: str) -> None: ...

    async def create_event(
        self,
        conn: Connection,
        calendar_id: str,
        start: datetime,
        end: datetime,
        *,
        title: str,
        description: str,
        timezone: str,
    ) -> str: ...

    async def marked_events(
        self, conn: Connection, calendar_id: str, start: datetime, end: datetime, *, tz: tzinfo
    ) -> list[Busy]: ...


@dataclass(frozen=True)
class CenterCalendar:
    calendar_id: str | None
    calendar_name: str | None
    connection: Connection | None
    status: str
    since: datetime
    previous: Connection | None
    started_by: str | None
    account: str | None
    last_error: str | None
    last_sync_at: datetime | None

    @property
    def syncs(self) -> bool:
        return self.status == CONNECTED and self.connection is not None and bool(self.calendar_id)


async def center_row(session: AsyncSession) -> CenterCalendar | None:
    """The client's row; the RLS says which client."""
    r = (
        await session.execute(
            sa.text(
                "SELECT calendar_id, calendar_name, connection_id, connection_user_id, "
                "connection_status, status_since, previous_connection_id, previous_user_id, "
                "connection_started_by, account_label, last_error, last_sync_at "
                "FROM reservation_center_calendar"
            )
        )
    ).first()
    if r is None:
        return None
    return CenterCalendar(
        calendar_id=r.calendar_id,
        calendar_name=r.calendar_name,
        connection=Connection(r.connection_user_id, r.connection_id)
        if r.connection_id and r.connection_user_id
        else None,
        status=r.connection_status,
        since=r.status_since,
        previous=Connection(r.previous_user_id, r.previous_connection_id)
        if r.previous_connection_id and r.previous_user_id
        else None,
        started_by=r.connection_started_by,
        account=r.account_label,
        last_error=r.last_error,
        last_sync_at=r.last_sync_at,
    )


def center_status(
    row: CenterCalendar | None,
    link: Any | None,
    *,
    with_calendar_name: bool,
) -> dict[str, Any]:
    """Its row on screen (9.1), as ``CalendarStatus``. The partner never sees the
    calendar's name (097, 11.3); the account, both."""
    out: dict[str, Any] = {"status": "none"}
    if row is not None and row.status != DISCONNECTING:
        error = ERROR_AUTH if row.status == NEEDS_REAUTH and not row.last_error else row.last_error
        out = {
            "status": _status_of(row.status, row.calendar_id, error),
            "calendar_name": row.calendar_name if with_calendar_name else None,
            "account": row.account,
            "last_sync_at": row.last_sync_at,
            "last_error": error,
        }
    if link is not None:
        out["link"] = {"expires_at": link.expires_at, "created_by": link.created_by}
    return out


# ── el título y la huella ───────────────────────────────────────────────────


def center_title(
    *,
    mode: str,
    status: str,
    party_size: int,
    service_name: str | None,
    staff_name: str | None,
    customer_name: str | None,
) -> str:
    """2.2 to 2.4: the title of a booking's event, in Spanish (decided without Luis)."""
    name = (customer_name or "").strip() or None
    if mode == "capacity":
        people = "1 persona" if party_size == 1 else f"{party_size} personas"
        body = f"{people} · {name}" if name else people
    else:
        service = (service_name or "").strip() or "Cita"
        body = f"{service} · {name}" if name else service
        staff = (staff_name or "").strip()
        if staff:
            body = f"{body} (con {staff})"
    if status == "pending":
        body = f"Por confirmar · {body}"
    return body[:_TITLE_MAX]


def fingerprint(calendar_id: str, start: datetime, end: datetime, title: str) -> str:
    """What was written, without keeping the text: the client's name is not copied (D3)."""
    raw = f"{calendar_id}|{start.isoformat()}|{end.isoformat()}|{title}".encode()
    return hashlib.blake2b(raw, digest_size=16).hexdigest()


@dataclass(frozen=True)
class _Wanted:
    reservation_id: str
    starts_at: datetime
    ends_at: datetime
    title: str


@dataclass(frozen=True)
class _Ref:
    reservation_id: str
    calendar_id: str
    event_id: str
    fingerprint: str
    ends_at: datetime
    status: str

    def to_come(self, now: datetime) -> bool:
        """Still ahead and not under way: its event goes when the booking goes."""
        return self.ends_at > now and self.status not in _HAPPENED


async def _wanted(session: AsyncSession, ctx: Ctx, now: datetime) -> dict[str, _Wanted]:
    """Every live booking of the next 60 days, of anyone, in any mode (2.1). The title is
    the one of the client's mode now: a change of mode rewrites them all (7.3)."""
    rows = await session.execute(
        sa.text(
            "SELECT r.id, r.status, r.starts_at, r.ends_at, r.party_size, "
            "r.service_name, s.name AS staff_name, "
            "COALESCE(NULLIF(btrim(r.contact_name), ''), c.name) AS customer_name "
            "FROM reservations r "
            "LEFT JOIN reservation_staff s ON s.tenant_id = r.tenant_id AND s.id = r.staff_id "
            "LEFT JOIN customers c ON c.id = r.customer_id "
            "WHERE r.status IN :live AND r.ends_at > :now AND r.starts_at < :until "
            "ORDER BY r.starts_at"
        ).bindparams(sa.bindparam("live", expanding=True)),
        {"live": list(_LIVE), "now": now, "until": now + SYNC_AHEAD},
    )
    return {
        str(r.id): _Wanted(
            str(r.id),
            r.starts_at,
            r.ends_at,
            center_title(
                mode=ctx.mode,
                status=r.status,
                party_size=int(r.party_size or 1),
                service_name=r.service_name,
                staff_name=r.staff_name,
                customer_name=r.customer_name,
            ),
        )
        for r in rows.all()
    }


async def _refs(session: AsyncSession) -> dict[str, _Ref]:
    rows = await session.execute(
        sa.text(
            "SELECT e.reservation_id, e.calendar_id, e.event_id, e.fingerprint, r.ends_at, "
            "r.status "
            "FROM reservation_center_events e "
            "JOIN reservations r ON r.tenant_id = e.tenant_id AND r.id = e.reservation_id"
        )
    )
    return {
        str(r.reservation_id): _Ref(
            str(r.reservation_id), r.calendar_id, r.event_id, r.fingerprint, r.ends_at, r.status
        )
        for r in rows.all()
    }


async def _save_ref(
    ctx: Ctx, reservation_id: str, calendar_id: str, event_id: str, print_: str
) -> bool:
    """In a short transaction apart (043, 12.18). If not now, the next pass adopts it."""
    try:
        async with _own_tx(ctx.tenant_id) as session:
            await session.execute(
                sa.text(
                    "INSERT INTO reservation_center_events (tenant_id, reservation_id, "
                    "calendar_id, event_id, fingerprint) VALUES (:t, :r, :c, :e, :f) "
                    "ON CONFLICT (tenant_id, reservation_id) DO UPDATE SET "
                    "calendar_id = EXCLUDED.calendar_id, event_id = EXCLUDED.event_id, "
                    "fingerprint = EXCLUDED.fingerprint, written_at = now()"
                ),
                {
                    "t": ctx.tenant_id,
                    "r": reservation_id,
                    "c": calendar_id,
                    "e": event_id,
                    "f": print_,
                },
            )
        return True
    except DBAPIError as exc:
        log.warning(
            "reservation_center.ref_not_saved",
            tenant_id=str(ctx.tenant_id),
            reservation_id=reservation_id,
            error_kind=type(exc).__name__,
        )
        return False


async def _drop_refs(ctx: Ctx, reservation_ids: list[str] | None = None) -> None:
    """Forget references; ``None``, all of the client's."""
    if reservation_ids is not None and not reservation_ids:
        return
    try:
        async with _own_tx(ctx.tenant_id) as session:
            if reservation_ids is None:
                await session.execute(sa.text("DELETE FROM reservation_center_events"))
            else:
                await session.execute(
                    sa.text(
                        "DELETE FROM reservation_center_events WHERE reservation_id IN :ids"
                    ).bindparams(sa.bindparam("ids", expanding=True)),
                    {"ids": [uuid.UUID(i) for i in reservation_ids]},
                )
    except DBAPIError as exc:
        log.warning(
            "reservation_center.ref_not_dropped",
            tenant_id=str(ctx.tenant_id),
            error_kind=type(exc).__name__,
        )


async def _revoke_quietly(ctx: Ctx, gateway: _CenterGateway, connection_id: str) -> None:
    try:
        await gateway.revoke(connection_id)
    except Exception as exc:
        log.warning(
            "reservation_center.revoke_failed",
            tenant_id=str(ctx.tenant_id),
            error_kind=type(exc).__name__,
        )


# ── conectar, elegir, desconectar ───────────────────────────────────────────


async def center_works(session: AsyncSession, row: CenterCalendar | None = None) -> bool:
    """Connected, with a calendar and no failure: no link nor «Ir a Google» replaces it (4.4)."""
    row = row if row is not None else await center_row(session)
    return row is not None and row.syncs and row.last_error is None


async def start_center(
    session: AsyncSession,
    ctx: Ctx,
    gateway: GoogleCalendarGateway,
    *,
    callback_url: str,
    now: datetime,
    started_by: str | None,
) -> str:
    """The authorization of the centre, with its own identity (4.6). Connecting again keeps
    the calendar and the working connection until the new one works."""
    row = await center_row(session)
    if row is not None and row.status == DISCONNECTING:
        raise CalendarError(409, "calendar_disconnecting")
    if await center_works(session, row):
        raise CalendarError(409, "calendar_already_connected")
    slug = await session.scalar(sa.select(Tenant.slug).where(Tenant.id == ctx.tenant_id))
    if not slug:
        raise CalendarError(409, "calendar_unavailable")
    user_id = center_user_id(str(slug))
    try:
        connection_id, redirect_url = await gateway.link(user_id, callback_url)
    except Exception as exc:
        log.warning(
            "reservation_center.link_failed",
            tenant_id=str(ctx.tenant_id),
            error_kind=type(exc).__name__,
        )
        raise CalendarError(409, "calendar_unavailable") from None
    previous = row.previous if row is not None else None
    if row is not None and row.connection is not None:
        if row.status == CONNECTED:
            if previous is not None:
                await _revoke_quietly(ctx, gateway, previous.connection_id)
            previous = row.connection
        else:
            await _revoke_quietly(ctx, gateway, row.connection.connection_id)
    await session.execute(
        sa.text(
            "INSERT INTO reservation_center_calendar (tenant_id, connection_id, "
            "connection_user_id, connection_status, status_since, previous_connection_id, "
            "previous_user_id, connection_started_by) "
            "VALUES (:t, :c, :u, :pending, :now, :pc, :pu, :by) "
            "ON CONFLICT (tenant_id) DO UPDATE SET "
            "connection_id = EXCLUDED.connection_id, "
            "connection_user_id = EXCLUDED.connection_user_id, "
            "connection_status = EXCLUDED.connection_status, "
            "status_since = EXCLUDED.status_since, "
            "previous_connection_id = EXCLUDED.previous_connection_id, "
            "previous_user_id = EXCLUDED.previous_user_id, last_error = NULL, "
            "connection_started_by = EXCLUDED.connection_started_by"
        ),
        {
            "t": ctx.tenant_id,
            "c": connection_id,
            "u": user_id,
            "pending": PENDING,
            "now": now,
            "pc": previous.connection_id if previous else None,
            "pu": previous.user_id if previous else None,
            "by": started_by,
        },
    )
    return redirect_url


async def _give_back(
    session: AsyncSession,
    ctx: Ctx,
    gateway: _CenterGateway,
    row: CenterCalendar,
    now: datetime,
    *,
    error: str | None = None,
) -> None:
    """The authorization did not finish: the row goes back to how it was (5.6)."""
    if row.connection is not None:
        await _revoke_quietly(ctx, gateway, row.connection.connection_id)
    if row.previous is not None:
        await session.execute(
            sa.text(
                "UPDATE reservation_center_calendar SET connection_id = :c, "
                "connection_user_id = :u, connection_status = :s, status_since = :now, "
                "previous_connection_id = NULL, previous_user_id = NULL, last_error = :e"
            ),
            {
                "c": row.previous.connection_id,
                "u": row.previous.user_id,
                "s": CONNECTED,
                "now": now,
                "e": error,
            },
        )
    elif row.calendar_id:
        # It had a calendar and lost the permission: it keeps it for the next try (7.6).
        await session.execute(
            sa.text(
                "UPDATE reservation_center_calendar SET connection_id = NULL, "
                "connection_user_id = NULL, connection_status = :s, status_since = :now, "
                "last_error = :e"
            ),
            {"s": NEEDS_REAUTH, "now": now, "e": error or ERROR_AUTH},
        )
    else:
        await session.execute(sa.text("DELETE FROM reservation_center_calendar"))


async def settle_center(
    session: AsyncSession,
    ctx: Ctx,
    gateway: _CenterGateway,
    row: CenterCalendar,
    now: datetime,
) -> None:
    """Did the authorization finish? Connected, then; with the calendar it had if this
    account has it, else waiting for someone to choose (5.3: never the primary alone)."""
    assert row.connection is not None
    if await _started_by_a_voided_link(session, row.started_by):
        await _give_back(session, ctx, gateway, row, now)
        return
    try:
        state = await gateway.account_state(row.connection.connection_id)
    except Exception as exc:
        log.warning(
            "reservation_center.account_state_failed",
            tenant_id=str(ctx.tenant_id),
            error_kind=type(exc).__name__,
        )
        if now - row.since >= PENDING_EXPIRES_AFTER:
            await _give_back(session, ctx, gateway, row, now)
        return
    if state != "ACTIVE":
        if state in _DID_NOT_FINISH or now - row.since >= PENDING_EXPIRES_AFTER:
            await _give_back(session, ctx, gateway, row, now)
        return
    try:
        calendars = await gateway.list_calendars(row.connection)
    except Exception as exc:
        code = _failure(exc, "read")
        if code == ERROR_AUTH:
            await _give_back(session, ctx, gateway, row, now, error=ERROR_AUTH)
        elif now - row.since >= PENDING_EXPIRES_AFTER:
            await _give_back(session, ctx, gateway, row, now)
        return
    primary = next((c for c in calendars if c.get("primary")), None)
    label = str(primary["id"])[:_TEXT_MAX] if primary is not None else None
    session.add(
        AuditLog(
            tenant_id=ctx.tenant_id,
            actor=row.started_by or links.CLOSED_BY_UNKNOWN,
            action="reservations.center_calendar_connected",
            target=f"reservation_center_calendar:{ctx.tenant_id}",
            after_json={"account": label},
        )
    )
    await session.flush()  # before the savepoint below: a clash must not take it away
    kept = next((c for c in calendars if row.calendar_id and c["id"] == row.calendar_id), None)
    values = {
        "s": CONNECTED,
        "now": now,
        "label": label,
        "c": str(kept["id"]) if kept else None,
        "n": str(kept["name"])[:_TEXT_MAX] if kept else None,
        "e": None if calendars else ERROR_NO_CALENDAR,
    }
    update = sa.text(
        "UPDATE reservation_center_calendar SET connection_status = :s, status_since = :now, "
        "account_label = :label, calendar_id = :c, calendar_name = :n, last_error = :e, "
        "previous_connection_id = NULL, previous_user_id = NULL, last_sync_at = NULL"
    )
    try:
        async with session.begin_nested():
            await session.execute(update, values)
    except IntegrityError:
        # A professional took it meanwhile: the trigger says so (6.1).
        await session.execute(update, {**values, "c": None, "n": None, "e": ERROR_CALENDAR_IN_USE})
        kept = None
    if row.previous is not None:
        await _revoke_quietly(ctx, gateway, row.previous.connection_id)
    if kept is not None:
        await _link_done(session, ctx, label)


async def _link_done(session: AsyncSession, ctx: Ctx, account: str | None) -> None:
    """The centre is connected with a calendar: its live link is used, or closed."""
    try:
        async with session.begin_nested():
            await links.consume_center_link(session, tenant_id=ctx.tenant_id, account=account)
    except DBAPIError as exc:
        log.warning(
            "reservation_center.link_not_consumed",
            tenant_id=str(ctx.tenant_id),
            error_kind=type(exc).__name__,
        )


async def _staff_using(session: AsyncSession, calendar_id: str) -> str | None:
    found = await session.scalar(
        sa.text(
            "SELECT s.name FROM reservation_staff_calendars c "
            "JOIN reservation_staff s ON s.tenant_id = c.tenant_id AND s.id = c.staff_id "
            "WHERE c.calendar_id = :c AND c.connection_status <> :gone"
        ),
        {"c": calendar_id, "gone": DISCONNECTING},
    )
    return str(found) if found is not None else None


async def center_calendars(
    session: AsyncSession, gateway: _CenterGateway, *, started_by: str | None = None
) -> list[dict[str, Any]]:
    """The writable calendars of the centre's account, each with the professional that
    uses it (5.3). ``started_by``: only for the connection that link started (097, T045)."""
    row = await center_row(session)
    if started_by is not None and (row is None or row.started_by != started_by):
        # Another connection, whatever its state: never through this link (097, T045).
        raise CalendarError(409, "calendar_not_started_here")
    if row is None or row.connection is None or row.status not in (CONNECTED, NEEDS_REAUTH):
        raise CalendarError(409, "calendar_not_connected")
    try:
        calendars = await gateway.list_calendars(row.connection)
    except Exception:
        raise CalendarError(409, "calendar_unavailable") from None
    return [
        {
            **c,
            "primary": bool(c.get("primary")),
            "used_by": await _staff_using(session, str(c["id"])),
        }
        for c in calendars
    ]


async def choose_center(
    session: AsyncSession,
    ctx: Ctx,
    gateway: _CenterGateway,
    calendar_id: str,
    *,
    started_by: str | None = None,
) -> CenterCalendar:
    """Choose the centre's calendar (5.4, 6.1, 6.2, 6.5). The events of another calendar
    move in the next pass: their references keep where they were written."""
    calendars = await center_calendars(session, gateway, started_by=started_by)
    chosen = next((c for c in calendars if c.get("id") == calendar_id), None)
    if chosen is None:
        raise CalendarError(422, "unknown_calendar")
    if chosen.get("used_by"):
        raise CalendarError(409, "calendar_in_use", used_by=chosen["used_by"])
    try:
        async with session.begin_nested():
            await session.execute(
                sa.text(
                    "UPDATE reservation_center_calendar SET calendar_id = :c, calendar_name = :n, "
                    "last_sync_at = NULL, last_error = NULL"
                ),
                {"c": calendar_id, "n": str(chosen.get("name") or calendar_id)[:_TEXT_MAX]},
            )
    except IntegrityError:
        raise CalendarError(
            409, "calendar_in_use", used_by=await _staff_using(session, calendar_id)
        ) from None
    row = await center_row(session)
    assert row is not None
    await _link_done(session, ctx, row.account)
    return row


async def disconnect_center(session: AsyncSession) -> CenterCalendar:
    """Stop writing now (7.1): the next pass removes the events to come and revokes."""
    row = await center_row(session)
    if row is None or row.status == DISCONNECTING:
        raise CalendarError(404, "calendar_not_connected")
    await session.execute(
        sa.text(
            "UPDATE reservation_center_calendar SET connection_status = :s, status_since = now()"
        ),
        {"s": DISCONNECTING},
    )
    return row


# ── la pasada ───────────────────────────────────────────────────────────────


class _Clock:
    """The centre's budget, in wall-clock seconds (research D10)."""

    def __init__(self, budget: float) -> None:
        self._until = monotonic_clock.monotonic() + budget

    @property
    def left(self) -> float:
        return self._until - monotonic_clock.monotonic()

    @property
    def out(self) -> bool:
        return self.left <= 0


class _Bounded:
    """The gateway, each call cut at what is left of the budget: the provider's client
    has no timeout of its own, and one hung call must not take the professionals' pass
    with it (3.8). A write cut halfway may still land: the next pass adopts it by its
    mark, so it is never written twice."""

    def __init__(self, gateway: GoogleCalendarGateway, clock: _Clock) -> None:
        self._gateway = gateway
        self._clock = clock

    async def _cut(self, call: Awaitable[_T]) -> _T:
        return await asyncio.wait_for(call, timeout=max(self._clock.left, 0.001))

    async def account_state(self, connection_id: str) -> str:
        return await self._cut(self._gateway.account_state(connection_id))

    async def list_calendars(self, conn: Connection) -> list[dict[str, Any]]:
        return await self._cut(self._gateway.list_calendars(conn))

    async def revoke(self, connection_id: str) -> None:
        await self._cut(self._gateway.revoke(connection_id))

    async def delete_busy(self, conn: Connection, calendar_id: str, event_id: str) -> None:
        await self._cut(self._gateway.delete_busy(conn, calendar_id, event_id))

    async def create_event(
        self,
        conn: Connection,
        calendar_id: str,
        start: datetime,
        end: datetime,
        *,
        title: str,
        description: str,
        timezone: str,
    ) -> str:
        return await self._cut(
            self._gateway.create_event(
                conn,
                calendar_id,
                start,
                end,
                title=title,
                description=description,
                timezone=timezone,
            )
        )

    async def marked_events(
        self, conn: Connection, calendar_id: str, start: datetime, end: datetime, *, tz: tzinfo
    ) -> list[Busy]:
        return await self._cut(self._gateway.marked_events(conn, calendar_id, start, end, tz=tz))


class _StopCenter(Exception):
    """The centre's connection or calendar no longer serves: nothing more this pass."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def _delete(
    ctx: Ctx,
    gateway: _Bounded,
    conn: Connection,
    calendar_id: str,
    event_id: str,
    *,
    current: str | None,
    stats: dict[str, int],
) -> bool:
    """Remove one of our events. ``True``: forget its reference (removed, or nothing left
    to remove); ``False``: keep it and try again next pass. A lost permission or a
    calendar that is gone stops the pass only for the calendar in use; in an old one,
    the event is let go, as 043 does (12.8)."""
    if event_id == UNKNOWN_EVENT:
        return True
    try:
        await gateway.delete_busy(conn, calendar_id, event_id)
    except TimeoutError:
        raise
    except Exception as exc:
        code = _failure(exc, ERROR_WRITE)
        log.warning(
            "reservation_center.delete_failed",
            tenant_id=str(ctx.tenant_id),
            error_code=code,
            error_kind=type(exc).__name__,
        )
        if code in (ERROR_AUTH, ERROR_CALENDAR_GONE):
            if calendar_id == current:
                raise _StopCenter(code) from None
            return True
        return False
    stats["deleted"] += 1
    return True


async def _finish_disconnect(
    session: AsyncSession,
    ctx: Ctx,
    gateway: _Bounded,
    row: CenterCalendar,
    now: datetime,
    stats: dict[str, int],
) -> None:
    """Remove the events of bookings to come; then forget, revoke and drop the row. If it
    can no longer delete (permission lost, or an hour trying), it revokes all the same and
    does not try again (7.1, as 043's ``_finish_disconnects``)."""
    refs = await _refs(session)
    left: list[str] = []
    gives_up = now - row.since >= DISCONNECT_GIVES_UP_AFTER
    for ref in refs.values():
        if not ref.to_come(now) or row.connection is None:
            continue
        try:
            gone = await _delete(
                ctx,
                gateway,
                row.connection,
                ref.calendar_id,
                ref.event_id,
                current=None,
                stats=stats,
            )
        except TimeoutError:
            gone = False
        if not gone:
            left.append(ref.reservation_id)
    if left and not gives_up and row.connection is not None:
        await _drop_refs(ctx, [r for r in refs if r not in left])
        return
    await _drop_refs(ctx)
    for conn in (row.connection, row.previous):
        if conn is not None:
            await _revoke_quietly(ctx, gateway, conn.connection_id)
    await session.execute(sa.text("DELETE FROM reservation_center_calendar"))


def _same_span(ev: Busy, w: _Wanted) -> bool:
    return ev.starts_at == w.starts_at and ev.ends_at == w.ends_at


async def sync_center(
    session: AsyncSession,
    ctx: Ctx,
    gateway: GoogleCalendarGateway,
    *,
    now: datetime,
    budget: float = CENTER_BUDGET,
    max_writes: int = CENTER_WRITES_PER_PASS,
) -> dict[str, int]:
    """The centre's part of the pass. Its failures stay in its row: the professionals'
    calendars and other clients never notice (3.8). In three steps, each until the clock
    runs out: put away what is no longer as it should be, look at what is really there,
    and write what is missing. Looking before writing brings back, in the same pass, an
    event someone deleted or moved by hand (3.4)."""
    stats = {"written": 0, "deleted": 0}
    row = await center_row(session)
    if row is None:
        return stats
    clock = _Clock(budget)
    bounded = _Bounded(gateway, clock)
    if row.status == PENDING and row.connection is not None:
        await settle_center(session, ctx, bounded, row, now)
        row = await center_row(session)
        if row is None:
            return stats
    if row.status == DISCONNECTING:
        await _finish_disconnect(session, ctx, bounded, row, now, stats)
        return stats
    if not row.syncs:
        return stats
    assert row.connection is not None and row.calendar_id is not None
    conn, calendar_id = row.connection, row.calendar_id
    error: str | None = None
    unfinished = False
    try:
        wanted = await _wanted(session, ctx, now)
        unfinished = await _put_away(ctx, bounded, conn, calendar_id, wanted, now, clock, stats)
        if not unfinished and not clock.out:
            await _repair(ctx, bounded, conn, calendar_id, wanted, now, stats)
        refs = await _refs(session)
        for w in wanted.values():
            if w.reservation_id in refs:
                continue
            if stats["written"] >= max_writes or clock.out:
                unfinished = True
                break
            event_id = await bounded.create_event(
                conn,
                calendar_id,
                w.starts_at,
                w.ends_at,
                title=w.title,
                description=f"{CENTER_MARK}{w.reservation_id}",
                timezone=str(ctx.tz),
            )
            stats["written"] += 1
            print_ = fingerprint(calendar_id, w.starts_at, w.ends_at, w.title)
            saved = await _save_ref(ctx, w.reservation_id, calendar_id, event_id, print_)
            if not saved:
                # Without its reference nobody would remove it: out now, again next pass.
                await _delete(ctx, bounded, conn, calendar_id, event_id, current=None, stats=stats)
    except TimeoutError:
        unfinished = True
    except _StopCenter as stop:
        error = stop.code
    except Exception as exc:
        error = _failure(exc, ERROR_WRITE)
        log.warning(
            "reservation_center.sync_failed",
            tenant_id=str(ctx.tenant_id),
            error_code=error,
            error_kind=type(exc).__name__,
        )
    if error is None and unfinished and not any(stats.values()):
        error = ERROR_SLOW
    await session.execute(
        sa.text(
            "UPDATE reservation_center_calendar SET last_error = :e, "
            # 7.6: a lost permission stops the writing until someone connects again.
            "connection_status = CASE WHEN :lost THEN :reauth ELSE connection_status END, "
            "last_sync_at = CASE WHEN :done THEN :now ELSE last_sync_at END"
        ),
        {
            "e": error,
            "lost": error == ERROR_AUTH,
            "reauth": NEEDS_REAUTH,
            "done": error is None and not unfinished,
            "now": now,
        },
    )
    return stats


async def _put_away(
    ctx: Ctx,
    gateway: _Bounded,
    conn: Connection,
    calendar_id: str,
    wanted: dict[str, _Wanted],
    now: datetime,
    clock: _Clock,
    stats: dict[str, int],
) -> bool:
    """Remove the events that are no longer as they should be: of a booking no longer live,
    in another calendar, or with another title or time (3.1 to 3.3). They are written again
    below. A booking that happened, or that is under way (arrived, done), keeps its event,
    and we forget it. ``True`` if the clock ran out."""
    async with _own_tx(ctx.tenant_id) as session:
        refs = await _refs(session)
    forget: list[str] = []
    out_of_time = False
    try:
        for ref in refs.values():
            w = wanted.get(ref.reservation_id)
            if w is None and not ref.to_come(now):
                forget.append(ref.reservation_id)  # it happened: its event stays (7.1)
                continue
            if (
                w is not None
                and ref.calendar_id == calendar_id
                and ref.fingerprint == fingerprint(calendar_id, w.starts_at, w.ends_at, w.title)
            ):
                continue
            if clock.out:
                out_of_time = True
                break
            if await _delete(
                ctx,
                gateway,
                conn,
                ref.calendar_id,
                ref.event_id,
                current=calendar_id,
                stats=stats,
            ):
                forget.append(ref.reservation_id)
    finally:
        await _drop_refs(ctx, forget)
    return out_of_time


async def _repair(
    ctx: Ctx,
    gateway: _Bounded,
    conn: Connection,
    calendar_id: str,
    wanted: dict[str, _Wanted],
    now: datetime,
    stats: dict[str, int],
) -> None:
    """What is really in the calendar, only the events with the centre's mark (3.5): one
    moved by hand is removed and written again at its time (3.4); one of ours that lost
    its reference is adopted (3.6); one of a booking no longer live, or of none, or a
    duplicate, is removed. A booking under way (arrived, done) keeps its own."""
    seen = await gateway.marked_events(conn, calendar_id, now, now + SYNC_AHEAD, tz=ctx.tz)
    async with _own_tx(ctx.tenant_id) as session:
        refs = await _refs(session)
        under_way = {
            str(i)
            for i in await session.scalars(
                sa.text(
                    "SELECT id FROM reservations WHERE status IN :kept AND ends_at > :now"
                ).bindparams(sa.bindparam("kept", expanding=True)),
                {"kept": list(_HAPPENED), "now": now},
            )
        }
    by_event = {r.event_id: r for r in refs.values() if r.calendar_id == calendar_id}
    seen_ids: set[str] = set()
    forget: list[str] = []
    try:
        for ev in seen:
            if ev.event_id is None:
                continue
            seen_ids.add(ev.event_id)
            ref = by_event.get(ev.event_id)
            w = wanted.get(ev.marker or "")
            if ref is not None:
                moved = w is not None and not _same_span(ev, w)
                if moved and await _delete(
                    ctx, gateway, conn, calendar_id, ev.event_id, current=calendar_id, stats=stats
                ):
                    # Moved by hand: written again at its time below (3.4).
                    forget.append(ref.reservation_id)
                continue
            own = refs.get(ev.marker or "")
            if w is not None and (own is None or own.event_id == UNKNOWN_EVENT):
                # Ours, lost: adopted. A title changed by hand is not watched (3.7).
                await _save_ref(
                    ctx,
                    w.reservation_id,
                    calendar_id,
                    ev.event_id,
                    fingerprint(calendar_id, w.starts_at, w.ends_at, w.title),
                )
                continue
            if ev.ends_at > now and (ev.marker or "") not in under_way:
                await _delete(
                    ctx, gateway, conn, calendar_id, ev.event_id, current=calendar_id, stats=stats
                )
        for ref in refs.values():
            if (
                ref.reservation_id in wanted
                and ref.calendar_id == calendar_id
                and ref.event_id != UNKNOWN_EVENT
                and ref.event_id not in seen_ids
            ):
                forget.append(ref.reservation_id)  # deleted by hand: written again below
    finally:
        await _drop_refs(ctx, forget)


async def refresh_center(
    session: AsyncSession, ctx: Ctx, gateway: GoogleCalendarGateway, *, now: datetime
) -> None:
    """«Comprobar» (contract): settle, look, and write a few. The rest is the cron's."""
    await sync_center(
        session, ctx, gateway, now=now, budget=REFRESH_BUDGET, max_writes=REFRESH_WRITES
    )


async def has_center_work(session: AsyncSession) -> bool:
    found = await session.scalar(
        sa.text(
            "SELECT 1 FROM reservation_center_calendar UNION ALL "
            "SELECT 1 FROM reservation_center_events LIMIT 1"
        )
    )
    return found is not None


async def center_connections(session: AsyncSession) -> list[str]:
    """For the deletion of the client (7.5): its connection and the one it kept."""
    r = (
        await session.execute(
            sa.text("SELECT connection_id, previous_connection_id FROM reservation_center_calendar")
        )
    ).first()
    if r is None:
        return []
    return [c for c in (r.connection_id, r.previous_connection_id) if c]


__all__ = [
    "CENTER_BUDGET",
    "CENTER_WRITES_PER_PASS",
    "ERROR_SLOW",
    "CenterCalendar",
    "center_calendars",
    "center_connections",
    "center_row",
    "center_status",
    "center_title",
    "center_user_id",
    "center_works",
    "choose_center",
    "disconnect_center",
    "fingerprint",
    "has_center_work",
    "refresh_center",
    "settle_center",
    "start_center",
    "sync_center",
]

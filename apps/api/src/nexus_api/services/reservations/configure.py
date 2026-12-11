"""Configurar Reservas: ajustes, equipo, calendarios, bloqueos y plantillas.

Spec 097 (research D2): lo que hacían las rutas lite pasa aquí, con el cliente
y quien lo hace (:class:`Who`). Lo llaman la consola del cliente
(``api/console/lite/reservas.py``, la persona del cliente) y la del partner
(``api/console/reservas.py``, un miembro del partner): las mismas reglas, los
mismos mensajes y la misma auditoría (requisitos 1.4, 9.1 y 10). Quién puede
llamar lo decide cada ruta; aquí todo corre ya bajo la RLS del cliente.

Los «no» salen como ``HTTPException`` con el código que la pantalla traduce:
son los mismos para las dos consolas.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

import sqlalchemy as sa
from fastapi import HTTPException
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.console.business import hours_view
from nexus_api.api.console.lite.reservas_schemas import (
    BlockCreatedOut,
    BlockIn,
    BlockListOut,
    BlockOut,
    CalendarShareOut,
    CalendarStatus,
    CenterCalendarsOut,
    SettingsOut,
    SettingsPatchIn,
    StaffCalendarsOut,
    StaffIn,
    StaffListOut,
    StaffOut,
    StaffPatchIn,
)
from nexus_api.api.console.schemas_business_sections import HoursOut
from nexus_api.db.models import (
    AuditLog,
    Reservation,
    ReservationBlock,
    ReservationServiceStaff,
    ReservationStaff,
)
from nexus_api.db.models.business import BusinessLocation
from nexus_api.services import channel_signup_links as signup_links
from nexus_api.services.business import hours as ficha_hours
from nexus_api.services.business import services_catalog
from nexus_api.services.business.clock import load_clock
from nexus_api.services.business.sections import Actor as FichaActor
from nexus_api.services.business_hours import (
    BusinessHoursError,
    canonical_business_hours,
    parse_business_hours,
    to_canonical,
    week_canonical,
    week_label,
    week_of,
)
from nexus_api.services.reservations import calendar_sync, center_calendar
from nexus_api.services.reservations.calendar import staff_calendar_status
from nexus_api.services.reservations.core import Actor, Ctx, load_ctx, staff_warnings
from nexus_api.services.reservations.settings import (
    FIRST_NOTICE_HOURS,
    QUIET_FROM_HOURS,
    QUIET_UNTIL_HOURS,
    SECOND_NOTICE_HOURS,
    SettingsError,
    apply_patch,
)

#: El freno de «refrescar» de un profesional: Google no se llama más de una vez
#: cada tanto, lo pulse quien lo pulse.
REFRESH_EVERY_SECONDS = 5
#: Una petición no se queda colgada de un proveedor que no contesta.
REFRESH_TIMEOUT_SECONDS: float = 25.0
#: Cuánto se recuerda la primera respuesta de una creación reintentada.
IDEM_TTL_SECONDS = 86400


@dataclass(frozen=True)
class Who:
    """Quien configura, con las tres formas que piden los sitios donde escribe:
    la auditoría (``console:<correo>`` o ``client:<correo>``), el nombre en lo
    que crea (un bloqueo) y el autor de la ficha (spec 047, 13.5)."""

    audit: str
    actor: Actor
    ficha: FichaActor

    @classmethod
    def partner(cls, *, email: str, user_id: str, name: str | None) -> Who:
        return cls(
            audit=f"console:{email}",
            actor=Actor("person", (name or email)[:120]),
            ficha=FichaActor(kind="partner_member", id=user_id, origin="console"),
        )

    @classmethod
    def client(cls, *, email: str, user_id: str, name: str | None, from_app: bool) -> Who:
        return cls(
            audit=f"client:{email}",
            actor=Actor("person", (name or email)[:120]),
            ficha=FichaActor(
                kind="client_user", id=user_id, origin="app" if from_app else "lite_web"
            ),
        )


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(
    session: AsyncSession,
    ctx: Ctx,
    who: Who | str,
    action: str,
    target: str,
    after: dict[str, Any],
) -> None:
    session.add(
        AuditLog(
            tenant_id=ctx.tenant_id,
            actor=who.audit if isinstance(who, Who) else who,
            action=action,
            target=target,
            after_json=after,
        )
    )


# ── el cliente, su modo y los reintentos ────────────────────────────────────


async def load(session: AsyncSession, tenant_id: uuid.UUID) -> Ctx:
    ctx = await load_ctx(session, tenant_id)
    if ctx is None:
        # El módulo sin ajustes no existe: se enciende en Acceso, con su modo.
        raise HTTPException(status_code=409, detail={"code": "not_configured"})
    return ctx


def need(ctx: Ctx, mode: str) -> None:
    if ctx.mode != mode:
        raise HTTPException(status_code=409, detail={"code": "wrong_mode", "mode": ctx.mode})


def idem_key(tenant_id: uuid.UUID, kind: str, key: str) -> str:
    return f"reservas:idem:{tenant_id}:{kind}:{key[:120]}"


def refresh_key(tenant_id: uuid.UUID, staff_id: uuid.UUID) -> str:
    return f"reservas:calendar:refresh:{tenant_id}:{staff_id}"


async def idem(redis: Redis, ctx: Ctx, kind: str, key: str | None) -> uuid.UUID | None:
    """La reintentada de una creación sin columna propia: el id de la primera."""
    if not key:
        return None
    raw = await redis.get(idem_key(ctx.tenant_id, kind, key))
    if not raw:
        return None
    return uuid.UUID(raw.decode() if isinstance(raw, bytes) else str(raw))


async def remember(redis: Redis, ctx: Ctx, kind: str, key: str | None, oid: uuid.UUID) -> None:
    if key:
        await redis.set(idem_key(ctx.tenant_id, kind, key), str(oid), ex=IDEM_TTL_SECONDS)


def hm(raw: str) -> time:
    h, m = raw.split(":")
    return time(int(h), int(m))


def check_range(start: date, end: date, limit: int) -> None:
    if end < start or (end - start).days >= limit:
        raise HTTPException(status_code=422, detail={"code": "bad_range", "max_days": limit})


# ── ajustes ─────────────────────────────────────────────────────────────────


async def hours_out(session: AsyncSession, ctx: Ctx) -> HoursOut:
    """El horario del negocio con la forma de la ficha (spec 056, 5.1)."""
    return await hours_view(session, ctx.tenant_id, None, allowed=["edit"])


async def _location_hours(session: AsyncSession) -> list[dict[str, Any]]:
    """Las sedes vivas y su horario propio: se enseña, no se edita (5.1). La frase,
    en el formato de hora del negocio (spec 091, 1.4)."""
    locale = await ficha_hours.business_locale(session)
    clock = await load_clock(session)
    rows = (
        await session.scalars(
            sa.select(BusinessLocation)
            .where(BusinessLocation.archived_at.is_(None))
            .order_by(BusinessLocation.position, BusinessLocation.name)
        )
    ).all()
    out: list[dict[str, Any]] = []
    for loc in rows:
        own = await ficha_hours.load_week(session, location_id=loc.id)
        out.append(
            {
                "location": {"id": loc.id, "name": loc.name},
                "has_own_hours": own is not None,
                "label": ficha_hours.phrase(own, locale=locale, clock=clock)
                if own is not None
                else None,
            }
        )
    return out


async def settings_out(session: AsyncSession, ctx: Ctx) -> SettingsOut:
    s = ctx.settings
    week = ctx.hours.week if ctx.hours is not None else None
    lang = "es"
    clock = await load_clock(session)
    return SettingsOut.model_validate(
        {
            "mode": s.mode,
            "capacity_kind": s.capacity_kind,
            "timezone": str(ctx.tz),
            "clock": clock.clock,
            "currency": ctx.currency,
            "currency_set": await services_catalog.known_currency(session) is not None,
            "business_hours": week_canonical(week),
            "business_hours_label": week_label(week, lang, clock=clock),
            "hours": await hours_out(session, ctx),
            "location_hours": await _location_hours(session),
            "hours_missing": week is None,
            "slot_step_minutes": s.slot_step_minutes,
            "waitlist": {"enabled": s.waitlist_enabled, "lead_minutes": s.waitlist_lead_minutes},
            "agent": {
                "min_notice_minutes": s.agent_min_notice_minutes,
                "max_days_ahead": s.agent_max_days_ahead,
            },
            "confirmation": {"enabled": s.confirm_enabled, "when": s.confirm_when},
            "reminder_enabled": s.reminder_enabled,
            "release_unconfirmed": s.release_unconfirmed,
            "capacity": {
                "seats": s.seats,
                "stay_minutes": s.stay_minutes,
                "max_party": s.max_party,
                "walkin_hold": s.walkin_hold,
                "schedule": s.schedule,
            }
            if s.mode == "capacity"
            else None,
            # Spec 091 (5.1): los avisos y la franja, con sus márgenes; solo en
            # Servicios (en Aforo la clave no aparece).
            "notices": {
                "first": {
                    "enabled": s.first_notice_enabled,
                    "hours": s.first_notice_hours,
                    "min": FIRST_NOTICE_HOURS[0],
                    "max": FIRST_NOTICE_HOURS[1],
                },
                "second": {
                    "enabled": s.second_notice_enabled,
                    "hours": s.second_notice_hours,
                    "min": SECOND_NOTICE_HOURS[0],
                    "max": SECOND_NOTICE_HOURS[1],
                },
                "quiet": {
                    "from": s.quiet_from_hour,
                    "until": s.quiet_until_hour,
                    "from_min": QUIET_FROM_HOURS[0],
                    "from_max": QUIET_FROM_HOURS[1],
                    "until_min": QUIET_UNTIL_HOURS[0],
                    "until_max": QUIET_UNTIL_HOURS[1],
                },
            }
            if s.mode == "services"
            else None,
            "version": s.version,
            "center_calendar": await center_status(session, ctx),
        }
    )


async def patch_settings(
    session: AsyncSession, ctx: Ctx, who: Who, body: SettingsPatchIn, *, expected: int | None
) -> SettingsOut:
    """Con la versión que se leyó: si alguien guardó mientras tanto, ``412 stale``
    con la de ahora, y no se pisa nada (spec 097, 4.3)."""
    if expected is not None and ctx.settings.version != expected:
        raise HTTPException(
            status_code=412, detail={"code": "stale", "version": ctx.settings.version}
        )
    changes = body.model_dump(exclude_unset=True)
    try:
        apply_patch(ctx.settings, changes, clock=(await load_clock(session)).clock)
    except SettingsError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid", "field": exc.field, "message": exc.message}
        ) from None
    ctx.settings.version += 1
    ctx.settings.updated_by = who.audit
    _audit(
        session,
        ctx,
        who,
        "reservations.settings_changed",
        f"reservation_settings:{ctx.tenant_id}",
        {"fields": sorted(changes), "version": ctx.settings.version},
    )
    await session.flush()
    return await settings_out(session, ctx)


# ── equipo ──────────────────────────────────────────────────────────────────


async def calendars(session: AsyncSession, ctx: Ctx) -> dict[uuid.UUID, dict[str, Any]]:
    """El estado del calendario de cada profesional, con su enlace vivo si lo
    tiene: cuándo caduca y quién lo pidió (spec 097, 7.3)."""
    out = await staff_calendar_status(session)
    for staff_id, link in (await signup_links.live_staff_links(session, ctx.tenant_id)).items():
        out.setdefault(staff_id, {"status": "none"})["link"] = {
            "expires_at": link.expires_at,
            "created_by": link.created_by,
        }
    return out


def staff_out(ctx: Ctx, m: ReservationStaff, cals: dict[uuid.UUID, dict[str, Any]]) -> StaffOut:
    own = parse_business_hours(m.hours) if m.hours else None
    business = week_canonical(ctx.hours.week) if ctx.hours is not None else None
    return StaffOut.model_validate(
        {
            "id": m.id,
            "name": m.name,
            "email": m.email,
            "hours": to_canonical(own) if own else None,
            "effective_hours": to_canonical(own) if own else business,
            "position": m.position,
            "archived": m.archived_at is not None,
            "calendar": cals.get(m.id, {"status": "none"}),
            "warnings": staff_warnings(m),
        }
    )


def _clean_hours(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        hours = week_of(canonical_business_hours(raw))
    except BusinessHoursError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid", "message": str(exc)}
        ) from None
    if any(len(r) > 2 for r in hours.values()):
        raise HTTPException(status_code=422, detail={"code": "invalid", "message": "max 2 ranges"})
    return hours


async def staff(session: AsyncSession, staff_id: uuid.UUID) -> ReservationStaff:
    """Uno del equipo de este cliente: el de otro da el mismo 404 que uno inventado."""
    m = await session.get(ReservationStaff, staff_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Not found")
    return m


async def list_staff(session: AsyncSession, ctx: Ctx, *, archived: bool) -> StaffListOut:
    need(ctx, "services")
    stmt = sa.select(ReservationStaff).order_by(
        ReservationStaff.position, ReservationStaff.created_at
    )
    if not archived:
        stmt = stmt.where(ReservationStaff.archived_at.is_(None))
    cals = await calendars(session, ctx)
    return StaffListOut(
        items=[staff_out(ctx, m, cals) for m in (await session.execute(stmt)).scalars()]
    )


async def create_staff(
    session: AsyncSession,
    redis: Redis,
    ctx: Ctx,
    who: Who,
    body: StaffIn,
    key: str | None,
) -> StaffOut:
    need(ctx, "services")
    prior = await idem(redis, ctx, "staff", key)
    if prior is not None:
        found = await session.get(ReservationStaff, prior)
        if found is not None:
            return staff_out(ctx, found, {})
    count = await session.scalar(sa.select(sa.func.count()).select_from(ReservationStaff))
    m = ReservationStaff(
        tenant_id=ctx.tenant_id,
        name=body.name.strip(),
        email=(body.email or "").strip() or None,
        hours=_clean_hours(body.hours),
        position=int(count or 0) + 1,
    )
    session.add(m)
    await session.flush()
    _audit(
        session,
        ctx,
        who,
        "reservations.staff_created",
        f"reservation_staff:{m.id}",
        {"staff": m.name},
    )
    await remember(redis, ctx, "staff", key, m.id)
    return staff_out(ctx, m, {})


async def patch_staff(
    session: AsyncSession, ctx: Ctx, who: Who, staff_id: uuid.UUID, body: StaffPatchIn
) -> StaffOut:
    m = await staff(session, staff_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("name"):
        m.name = data["name"].strip()
    if "email" in data:
        m.email = (data["email"] or "").strip() or None
    if "hours" in data:
        m.hours = _clean_hours(data["hours"])
    if "position" in data and data["position"] is not None:
        m.position = int(data["position"])
    _audit(
        session,
        ctx,
        who,
        "reservations.staff_updated",
        f"reservation_staff:{m.id}",
        {"staff": m.name},
    )
    await session.flush()
    return staff_out(ctx, m, await calendars(session, ctx))


async def archive_staff(
    session: AsyncSession, ctx: Ctx, who: Who, staff_id: uuid.UUID, *, now: datetime
) -> None:
    """Con reservas por venir, ``409 live_reservations`` con cuántas. Si no, deja
    de ofrecer sus servicios, su calendario se desconecta y su enlace vivo deja
    de servir (spec 097, 2.2 y 2.3)."""
    m = await staff(session, staff_id)
    live = await session.scalar(
        sa.select(sa.func.count())
        .select_from(Reservation)
        .where(
            Reservation.staff_id == m.id,
            Reservation.status.in_(("pending", "confirmed")),
            Reservation.starts_at > now,
        )
    )
    if live:
        raise HTTPException(
            status_code=409, detail={"code": "live_reservations", "count": int(live)}
        )
    m.archived_at = now
    await session.execute(
        sa.delete(ReservationServiceStaff).where(ReservationServiceStaff.staff_id == m.id)
    )
    _audit(
        session,
        ctx,
        who,
        "reservations.staff_archived",
        f"reservation_staff:{m.id}",
        {"staff": m.name},
    )
    # Quien ya no está en el equipo no se sigue sincronizando (la pasada revoca la conexión).
    await _disconnect(session, ctx, who, m, now=now)
    await signup_links.revoke_staff_links(
        session, tenant_id=ctx.tenant_id, staff_id=m.id, actor=who.audit, reason="archived"
    )


# ── el calendario de cada profesional (spec 043, requisito 12; 097, 7 a 9) ──


def calendar_error(exc: calendar_sync.CalendarError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, **exc.info})


def _calendar_audit(
    session: AsyncSession,
    ctx: Ctx,
    who: Who | str,
    member: ReservationStaff,
    *,
    action: str,
    account: str | None = None,
) -> None:
    """Una persona del negocio, del partner o el propio enlace tocan el calendario de
    alguien: queda escrito quién y de quién. Al desconectar, también qué cuenta era
    (spec 097, 10.2): es del equipo del cliente, no de un cliente final."""
    after: dict[str, Any] = {"staff": member.name}
    if action == "reservations.calendar_disconnected":
        after["account"] = account
    _audit(session, ctx, who, action, f"reservation_staff:{member.id}", after)


async def connect(
    session: AsyncSession,
    ctx: Ctx,
    who: Who | str,
    staff_id: uuid.UUID,
    *,
    callback_url: str,
) -> str:
    """La autorización del proveedor para **ese** profesional, creada ahora (dura una
    hora). La piden «Ir a Google» de la consola del cliente y «Conectar con Google» de
    la página del enlace (spec 097, D4)."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    try:
        redirect_url = await calendar_sync.start_connection(
            session,
            ctx,
            calendar_sync.default_gateway(),
            member.id,
            callback_url=callback_url,
            now=_now(),
            started_by=who.audit if isinstance(who, Who) else who,
        )
    except calendar_sync.CalendarError as exc:
        raise calendar_error(exc) from None
    _calendar_audit(session, ctx, who, member, action="reservations.calendar_connect_started")
    return redirect_url


async def calendar_link(
    session: AsyncSession, ctx: Ctx, who: Who, staff_id: uuid.UUID
) -> CalendarShareOut:
    """El enlace que se manda al profesional: 7 días, un uso, se puede anular (spec
    097, requisito 7). Con una conexión que funciona no se crea: primero se
    desconecta (7.4). Sin la autorización del proveedor configurada, tampoco (7.6)."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    row = await calendar_sync.staff_calendar(session, member.id)
    if row is not None and row.status == calendar_sync.DISCONNECTING:
        raise HTTPException(status_code=409, detail={"code": "calendar_disconnecting"})
    if await calendar_sync.connection_works(session, member.id):
        raise HTTPException(status_code=409, detail={"code": "calendar_already_connected"})
    if not await calendar_sync.default_gateway().configured():
        raise HTTPException(status_code=409, detail={"code": "calendar_unavailable"})
    minted = await signup_links.mint_calendar_link(
        session, tenant_id=ctx.tenant_id, staff_id=member.id, actor=who.audit
    )
    return CalendarShareOut(url=minted.url, expires_at=minted.link.expires_at)


async def revoke_calendar_link(
    session: AsyncSession, ctx: Ctx, who: Who, staff_id: uuid.UUID
) -> None:
    """«Anular»: el enlace vivo de ese profesional deja de servir. Sin ninguno, nada."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    await signup_links.revoke_staff_links(
        session, tenant_id=ctx.tenant_id, staff_id=member.id, actor=who.audit
    )


async def refresh(
    session: AsyncSession,
    redis: Redis,
    ctx: Ctx,
    staff_id: uuid.UUID,
    *,
    timeout: float = REFRESH_TIMEOUT_SECONDS,
) -> StaffOut:
    """Mira ya cómo quedó ese profesional: al volver de Google y al reintentar, sin
    esperar a la pasada. Pulsarlo muchas veces no llama a Google más de una vez cada
    poco."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    if await redis.set(
        refresh_key(ctx.tenant_id, member.id), "1", nx=True, ex=REFRESH_EVERY_SECONDS
    ):
        await sync_one(session, ctx, member.id, timeout=timeout)
    return staff_out(ctx, member, await calendars(session, ctx))


async def sync_one(session: AsyncSession, ctx: Ctx, staff_id: uuid.UUID, *, timeout: float) -> None:
    """La pasada de un profesional, con su tope: sin respuesta, ``409 calendar_unavailable``."""
    try:
        await asyncio.wait_for(
            calendar_sync.sync_tenant(
                session, ctx, calendar_sync.default_gateway(), now=_now(), only=staff_id
            ),
            timeout=timeout,
        )
    except TimeoutError:
        raise calendar_error(calendar_sync.CalendarError(409, "calendar_unavailable")) from None


async def calendar_options(
    session: AsyncSession, ctx: Ctx, staff_id: uuid.UUID
) -> StaffCalendarsOut:
    """Los calendarios de la cuenta de **ese** profesional en los que se puede escribir.
    Solo los ven la consola del cliente y la página del enlace: el partner no (11.3)."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    try:
        items = await calendar_sync.calendars_of(
            session, calendar_sync.default_gateway(), member.id
        )
    except calendar_sync.CalendarError as exc:
        raise calendar_error(exc) from None
    return StaffCalendarsOut.model_validate({"calendars": items})


async def choose(
    session: AsyncSession, ctx: Ctx, who: Who | str, staff_id: uuid.UUID, calendar_id: str
) -> ReservationStaff:
    """Elige un calendario de su cuenta. El enlace vivo de ese profesional queda usado:
    ya está conectado con calendario (data-model.md)."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    try:
        await calendar_sync.choose_calendar(
            session, calendar_sync.default_gateway(), member.id, calendar_id
        )
    except calendar_sync.CalendarError as exc:
        raise calendar_error(exc) from None
    _calendar_audit(session, ctx, who, member, action="reservations.calendar_changed")
    return member


async def _disconnect(
    session: AsyncSession, ctx: Ctx, who: Who, member: ReservationStaff, *, now: datetime
) -> bool:
    row = await calendar_sync.staff_calendar(session, member.id)
    account = await session.scalar(
        sa.text("SELECT account_label FROM reservation_staff_calendars WHERE staff_id = :s"),
        {"s": member.id},
    )
    if row is not None:
        _calendar_audit(
            session,
            ctx,
            who,
            member,
            action="reservations.calendar_disconnected",
            account=str(account) if account else None,
        )
    await calendar_sync.disconnect(session, member.id, now=now)
    return row is not None


async def calendar_disconnect(
    session: AsyncSession, ctx: Ctx, who: Who, staff_id: uuid.UUID, *, must_exist: bool = False
) -> StaffOut:
    """Lo mismo desde las dos consolas (043, 12.8; 097, 9.1): su ocupado deja de
    bloquear al momento, la fila dice sin calendario, y la pasada siguiente quita sus
    eventos y revoca la conexión. ``must_exist``: sin calendario, 404 (el partner)."""
    need(ctx, "services")
    member = await staff(session, staff_id)
    had = await _disconnect(session, ctx, who, member, now=_now())
    if must_exist and not had:
        raise HTTPException(status_code=404, detail="Not found")
    return staff_out(ctx, member, await calendars(session, ctx))


# ── el calendario del centro (spec 100) ─────────────────────────────────────
#
# One per client, in both modes: no ``need("services")``. The partner sends the link,
# voids it, disconnects and looks; it never lists nor chooses (6.4, 097 11.3).


def center_refresh_key(tenant_id: uuid.UUID) -> str:
    return f"reservas:center:refresh:{tenant_id}"


async def center_status(
    session: AsyncSession, ctx: Ctx, *, with_calendar_name: bool = True
) -> dict[str, Any]:
    """Its row on screen (9.1), with its live link."""
    return center_calendar.center_status(
        await center_calendar.center_row(session),
        await signup_links.live_center_link(session, ctx.tenant_id),
        with_calendar_name=with_calendar_name,
    )


async def center_out(
    session: AsyncSession, ctx: Ctx, *, with_calendar_name: bool = True
) -> CalendarStatus:
    return CalendarStatus.model_validate(
        await center_status(session, ctx, with_calendar_name=with_calendar_name)
    )


def _center_audit(
    session: AsyncSession, ctx: Ctx, who: Who | str, action: str, after: dict[str, Any]
) -> None:
    """9.4: who did it; never the provider's identity nor the connection."""
    _audit(session, ctx, who, action, f"reservation_center_calendar:{ctx.tenant_id}", after)


async def center_link(session: AsyncSession, ctx: Ctx, who: Who) -> CalendarShareOut:
    """The 7-day, one-use link to send to the owner (4.1, 4.2). Not with a connection
    that works (4.4) nor without the provider configured (4.7)."""
    row = await center_calendar.center_row(session)
    if row is not None and row.status == calendar_sync.DISCONNECTING:
        raise HTTPException(status_code=409, detail={"code": "calendar_disconnecting"})
    if await center_calendar.center_works(session, row):
        raise HTTPException(status_code=409, detail={"code": "calendar_already_connected"})
    if not await calendar_sync.default_gateway().configured():
        raise HTTPException(status_code=409, detail={"code": "calendar_unavailable"})
    minted = await signup_links.mint_center_link(session, tenant_id=ctx.tenant_id, actor=who.audit)
    return CalendarShareOut(url=minted.url, expires_at=minted.link.expires_at)


async def center_revoke_link(session: AsyncSession, ctx: Ctx, who: Who) -> None:
    """«Anular». With no live link, nothing."""
    await signup_links.revoke_center_links(session, tenant_id=ctx.tenant_id, actor=who.audit)


async def center_connect(
    session: AsyncSession, ctx: Ctx, who: Who | str, *, callback_url: str
) -> str:
    """The provider's authorization for the centre, with its own identity (4.6). Asked by
    «Ir a Google» in the client's console and by «Conectar con Google» on the link page."""
    try:
        return await center_calendar.start_center(
            session,
            ctx,
            calendar_sync.default_gateway(),
            callback_url=callback_url,
            now=_now(),
            started_by=who.audit if isinstance(who, Who) else who,
        )
    except calendar_sync.CalendarError as exc:
        raise calendar_error(exc) from None


async def center_sync(session: AsyncSession, ctx: Ctx, *, timeout: float) -> None:
    """The centre's part of the pass, small: settle, look and write a few."""
    try:
        await asyncio.wait_for(
            center_calendar.refresh_center(
                session, ctx, calendar_sync.default_gateway(), now=_now()
            ),
            timeout=timeout,
        )
    except TimeoutError:
        raise calendar_error(calendar_sync.CalendarError(409, "calendar_unavailable")) from None


async def center_refresh(
    session: AsyncSession,
    redis: Redis,
    ctx: Ctx,
    *,
    with_calendar_name: bool = True,
    timeout: float = REFRESH_TIMEOUT_SECONDS,
) -> CalendarStatus:
    """«Comprobar»: at most one look every few seconds."""
    if await redis.set(center_refresh_key(ctx.tenant_id), "1", nx=True, ex=REFRESH_EVERY_SECONDS):
        await center_sync(session, ctx, timeout=timeout)
    return await center_out(session, ctx, with_calendar_name=with_calendar_name)


async def center_options(session: AsyncSession, ctx: Ctx) -> CenterCalendarsOut:
    """The account's calendars, for the client's console only (6.4)."""
    try:
        items = await center_calendar.center_calendars(session, calendar_sync.default_gateway())
    except calendar_sync.CalendarError as exc:
        raise calendar_error(exc) from None
    return CenterCalendarsOut.model_validate({"items": items})


async def center_choose(
    session: AsyncSession,
    ctx: Ctx,
    who: Who | str,
    calendar_id: str,
    *,
    started_by: str | None = None,
) -> CalendarStatus:
    """Choose the centre's calendar (5.4, 6.1, 6.2, 6.5)."""
    try:
        await center_calendar.choose_center(
            session, ctx, calendar_sync.default_gateway(), calendar_id, started_by=started_by
        )
    except calendar_sync.CalendarError as exc:
        raise calendar_error(exc) from None
    _center_audit(session, ctx, who, "reservations.center_calendar_chosen", {})
    return await center_out(session, ctx)


async def center_disconnect(
    session: AsyncSession, ctx: Ctx, who: Who, *, must_exist: bool = False
) -> CalendarStatus:
    """Stop writing now; the next pass removes what is to come and revokes (7.1).
    ``must_exist``: without a centre, 404 (the partner)."""
    row = await center_calendar.center_row(session)
    if row is None or row.status == calendar_sync.DISCONNECTING:
        if must_exist:
            raise HTTPException(status_code=404, detail="Not found")
        return await center_out(session, ctx)
    await center_calendar.disconnect_center(session)
    _center_audit(
        session, ctx, who, "reservations.center_calendar_disconnected", {"account": row.account}
    )
    return await center_out(session, ctx)


# ── bloqueos (Aforo) ────────────────────────────────────────────────────────


def block_out(b: ReservationBlock) -> BlockOut:
    return BlockOut.model_validate(
        {
            "id": b.id,
            "date": b.day,
            "from": b.from_time.strftime("%H:%M"),
            "until": b.until_time.strftime("%H:%M"),
            "label": b.label,
            "created_by_name": b.created_by_name,
        }
    )


async def list_blocks(
    session: AsyncSession, ctx: Ctx, start: date, end: date, *, max_days: int
) -> BlockListOut:
    need(ctx, "capacity")
    check_range(start, end, max_days)
    rows = await session.execute(
        sa.select(ReservationBlock)
        .where(
            ReservationBlock.day >= start,
            ReservationBlock.day <= end,
            ReservationBlock.removed_at.is_(None),
        )
        .order_by(ReservationBlock.day, ReservationBlock.from_time)
    )
    return BlockListOut(items=[block_out(b) for b in rows.scalars()])


async def create_block(
    session: AsyncSession, redis: Redis, ctx: Ctx, who: Who, body: BlockIn, key: str | None
) -> BlockCreatedOut:
    need(ctx, "capacity")
    a, b = hm(body.from_), hm(body.until)
    if b < a:
        raise HTTPException(status_code=422, detail={"code": "invalid", "field": "until"})
    prior = await idem(redis, ctx, "block", key)
    block = await session.get(ReservationBlock, prior) if prior else None
    if block is None:
        block = ReservationBlock(
            tenant_id=ctx.tenant_id,
            day=body.date,
            from_time=a,
            until_time=b,
            label=body.label.strip(),
            created_by_name=who.actor.name,
        )
        session.add(block)
        await session.flush()
        _audit(
            session,
            ctx,
            who,
            "reservations.block_created",
            f"reservation_block:{block.id}",
            {"day": body.date.isoformat(), "from": body.from_, "to": body.until},
        )
        await remember(redis, ctx, "block", key, block.id)
    lo, hi = ctx.at(body.date, a), ctx.at(body.date, b)
    overlapping = await session.scalar(
        sa.select(sa.func.count())
        .select_from(Reservation)
        .where(
            Reservation.status.in_(("pending", "confirmed", "arrived")),
            Reservation.starts_at >= lo,
            Reservation.starts_at <= hi,
        )
    )
    return BlockCreatedOut(block=block_out(block), overlapping_bookings=int(overlapping or 0))


async def remove_block(session: AsyncSession, ctx: Ctx, who: Who, block_id: uuid.UUID) -> None:
    block = await session.get(ReservationBlock, block_id)
    if block is None:
        raise HTTPException(status_code=404, detail="Not found")
    if block.removed_at is None:
        block.removed_at = _now()
        _audit(
            session,
            ctx,
            who,
            "reservations.block_removed",
            f"reservation_block:{block.id}",
            {"day": block.day.isoformat()},
        )


__all__ = [
    "IDEM_TTL_SECONDS",
    "REFRESH_EVERY_SECONDS",
    "REFRESH_TIMEOUT_SECONDS",
    "Who",
    "archive_staff",
    "block_out",
    "calendar_disconnect",
    "calendar_error",
    "calendar_link",
    "calendar_options",
    "calendars",
    "check_range",
    "choose",
    "connect",
    "create_block",
    "create_staff",
    "hm",
    "hours_out",
    "idem",
    "idem_key",
    "list_blocks",
    "list_staff",
    "load",
    "need",
    "patch_settings",
    "patch_staff",
    "refresh",
    "refresh_key",
    "remember",
    "remove_block",
    "revoke_calendar_link",
    "settings_out",
    "staff",
    "staff_out",
    "sync_one",
]

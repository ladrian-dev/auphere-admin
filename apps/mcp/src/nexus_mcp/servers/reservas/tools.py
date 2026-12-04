"""reservas.* — el agente reserva en la agenda que el negocio ve (spec 043).

Todas sobre ``nexus_api.services.reservations``: las mismas reglas que la consola
y la app (horario del negocio, aforo y guardadas, bloqueos, ofertas en curso) y
la misma revalidación con candado al escribir.

Dos ejes de aislamiento, como ``booking.*``: el negocio lo resuelve la RLS
(``tool_session``); **la persona, el turno** (``current_customer_or_refuse``).
Ninguna herramienta acepta un cliente. Una reserva de otra persona se lee igual
que una que no existe. ``reservas.create.phone`` (spec 086, 4.4) es el teléfono de
la propia persona del turno, que el agente pide si su contacto no tiene uno al que
escribir. Las reglas son las de la consola, en un solo sitio (``create_booking``
con ``phone_by="agent"``): se guarda en ese contacto o, si es de otro, va solo a la
cita, y la respuesta es la misma en los dos casos.

Y un tercero desde la spec 047 (requisito 11.4, garantía 9): **los servicios son
los del agente del turno** —el que contesta en la conversación (``_turn``): el del
número o, si Recepción la derivó, el de destino; nunca un argumento del modelo—. ``services`` solo lista los suyos, y buscar huecos,
reservar o apuntarse a la espera con un servicio de su hermano responde
``not_offered``.

El servicio y la persona van por id o por nombre (fallo
``la-reserva-del-turno-siguiente-pierde-los-ids``): entre turnos el agente solo
conserva el texto, y el id de un turno no llega al siguiente. ``_pick_service`` y
``_pick_staff`` los resuelven contra el catálogo vivo del cliente (la RLS) y el
equipo activo; lo que no se resuelve —un id inventado, un nombre que no está o que
empata— es ``unknown_*`` / ``ambiguous_*`` con las opciones de **este** agente para
reintentar, nunca un error ni un «ocupado». Un servicio de la vecina, por id o por
nombre, es uno que no existe.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from datetime import date as Date  # noqa: N812 - como en los esquemas
from typing import Any

import sqlalchemy as sa
from nexus_api.core.tenant_context import (
    get_current_conversation,
    get_current_customer,
    require_current_tenant,
)
from nexus_api.db.models import (
    Agent,
    Channel,
    ClientAccess,
    Conversation,
    Customer,
    Reservation,
    ReservationService,
    ReservationStaff,
)
from nexus_api.db.models.reservation import CHANNELS
from nexus_api.services.business import services_catalog
from nexus_api.services.business.clock import BusinessClock, load_clock
from nexus_api.services.contacts import whatsapp_phone
from nexus_api.services.reception import agent_for_conversation
from nexus_api.services.reservations import waitlist
from nexus_api.services.reservations.core import (
    NO_STAFF,
    Actor,
    Ctx,
    NewBooking,
    ReservationError,
    active_staff,
    add_event,
    cancel_booking,
    capacity_day,
    create_booking,
    load_ctx,
    move_booking,
    services_free,
    staff_for_service,
    transition,
)
from nexus_api.services.reservations.engine import capacity_fit, first_fit
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_mcp._customer import current_customer_or_refuse
from nexus_mcp._db import tool_session
from nexus_mcp.base import InputModel, OutputModel, ToolBase, ToolError
from nexus_mcp.servers.reservas.names import (
    AMBIGUOUS_SERVICE,
    AMBIGUOUS_STAFF,
    UNKNOWN_SERVICE,
    UNKNOWN_STAFF,
    fold,
    matches,
)
from nexus_mcp.servers.reservas.said import said
from nexus_mcp.servers.reservas.schemas import (
    FIRST_FREE_TOP,
    WEEKDAYS,
    AnswerOfferInput,
    AnswerOfferOutput,
    BookingBrief,
    CancelInput,
    CancelOutput,
    ConfirmAttendanceInput,
    ConfirmAttendanceOutput,
    CreateInput,
    CreateOutput,
    FindSlotsInput,
    FindSlotsOutput,
    JoinWaitlistInput,
    JoinWaitlistOutput,
    ListMineInput,
    ListMineOutput,
    Money,
    RescheduleInput,
    RescheduleOutput,
    ServiceItem,
    ServiceRef,
    ServicesInput,
    ServicesOutput,
    SlotOut,
    StaffRef,
)

NOT_ACTIVE = "Reservas no está activo para este negocio."
REFUSALS = {
    "slot_taken",
    "too_large",
    "too_soon",
    "too_far",
    "closed",
    "hours_missing",
    "not_bookable",
    "not_offered",
    "no_staff",
    # Spec 086 (4.4): sin teléfono al que escribir, el agente lo pide antes de
    # reservar. Lo decide ``create_booking`` (``phone_by="agent"``), como en la consola.
    "phone_required",
}
#: Spec 086 (research R9): los canales que una cita admite (``ck_reservations_channel``).
#: El de la conversación del turno, si cabe; si no, ``whatsapp``, por donde se avisa.
BOOKING_CHANNELS: tuple[str, ...] = CHANNELS
FALLBACK_CHANNEL = "whatsapp"


def _now() -> datetime:
    return datetime.now(UTC)


def _hm(raw: str) -> time:
    h, m = raw.split(":")
    return time(int(h), int(m))


async def _ctx(session: AsyncSession) -> Ctx:
    """Los ajustes del cliente, solo con el módulo activo."""
    tenant_id = require_current_tenant()
    access = await session.get(ClientAccess, tenant_id)
    # Spec 048 (decision 16): the module on the list is enough; whether the
    # client's people can sign in (``enabled``) is not the agent's business.
    if access is None or not access.reservas_on:
        raise ToolError(NOT_ACTIVE)
    ctx = await load_ctx(session, tenant_id)
    if ctx is None:
        raise ToolError(NOT_ACTIVE)
    return ctx


async def _brief(
    session: AsyncSession, ctx: Ctx, clock: BusinessClock, r: Reservation
) -> BookingBrief:
    """La cita en el día y las horas del negocio. Spec 091 (3.3): sin el instante
    UTC, y con el texto con el que se dicen sus horas (``clock``)."""
    staff_name: str | None = None
    if r.staff_id:
        staff = await session.get(ReservationStaff, r.staff_id)
        staff_name = staff.name if staff else None
    starts = ctx.local(r.starts_at)
    start, end = starts.strftime("%H:%M"), ctx.local(r.ends_at).strftime("%H:%M")
    return BookingBrief(
        id=r.id,
        status=r.status,
        date=starts.date(),
        start=start,
        end=end,
        start_said=said(clock, start),
        end_said=said(clock, end),
        party_size=r.party_size,
        service_name=r.service_name,
        staff_name=staff_name,
        note=r.note,
    )


async def _mine(
    session: AsyncSession, booking_id: uuid.UUID, customer_id: uuid.UUID
) -> Reservation:
    res = await session.get(Reservation, booking_id)
    if res is None or res.customer_id != customer_id:
        raise ToolError(f"booking {booking_id} not found for this customer")
    return res


async def _contact(session: AsyncSession, customer_id: uuid.UUID) -> tuple[str | None, str | None]:
    """El nombre y el teléfono de la persona del turno para la cita. Spec 086 (R3):
    el teléfono sale de la regla única (``whatsapp_phone``); el id de Meta de
    Instagram o Messenger y el BSUID nunca son un teléfono."""
    cust = await session.get(Customer, customer_id)
    if cust is None:
        return None, None
    digits = await whatsapp_phone(session, cust)
    return cust.name, (f"+{digits}" if digits is not None else None)


async def _turn(
    session: AsyncSession, customer_id: uuid.UUID, conversation_id: uuid.UUID | None
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """La conversación del turno (la que nombra el runtime, o la última de esta
    persona) y el agente que contesta en ella."""
    conv: Conversation | None = None
    # Spec 076 (research D7): the turn's own conversation first. Without it, a
    # model that does not send ``conversation_id`` would fall back to the
    # person's latest conversation, which can be on another number of the same
    # business — and the booking would be measured for the wrong WhatsApp account.
    for candidate in (get_current_conversation(), conversation_id):
        if candidate is None:
            continue
        conv = await session.get(Conversation, candidate)
        if conv is not None and conv.customer_id == customer_id:
            break
        conv = None
    if conv is None:
        conv = await session.scalar(
            sa.select(Conversation)
            .where(Conversation.customer_id == customer_id)
            .order_by(Conversation.last_message_at.desc().nulls_last())
            .limit(1)
        )
    if conv is None:
        return None, None
    # Spec 047 (requisito 53): el que contesta en la conversación —el del número
    # o, si Recepción la derivó, el de destino— con sus servicios.
    return conv.id, await agent_for_conversation(session, conv)


async def _booking_channel(session: AsyncSession, conversation_id: uuid.UUID | None) -> str:
    """El canal de la cita del agente: el de la conversación del turno (la que
    resolvió ``_turn``, nunca un argumento), si la cita lo admite.

    Spec 086 (research R9) quería el de la conversación en vez de ``whatsapp`` fijo,
    sin migración. Pero la cita solo admite ``whatsapp``, ``phone`` e ``in_person``
    (``ck_reservations_channel``, y el esquema y los tipos de la consola), así que una
    conversación de Instagram o Messenger se queda en ``whatsapp``: es por donde se le
    avisa, con el teléfono que el agente pide. Admitir esos canales es otra decisión
    (migración, ``reservas_schemas`` y la consola); ``BOOKING_CHANNELS`` la sigue."""
    if conversation_id is None:
        return FALLBACK_CHANNEL
    kind = await session.scalar(
        sa.select(Channel.type)
        .join(Conversation, Conversation.channel_id == Channel.id)
        .where(Conversation.id == conversation_id)
    )
    value = kind.value if kind is not None else None
    return value if value in BOOKING_CHANNELS else FALLBACK_CHANNEL


async def _turn_agent(session: AsyncSession) -> uuid.UUID | None:
    """El agente del turno: el que contesta en la conversación de la persona. Sin
    persona (una prueba sin turno), ``None``: el agente principal."""
    customer_id = get_current_customer()
    if customer_id is None:
        return None
    _conv, agent_id = await _turn(session, customer_id, None)
    return agent_id


@dataclass
class _Pick:
    """El servicio y la persona que nombró el modelo, resueltos; o por qué no, con
    las opciones para reintentar en el mismo turno."""

    service: ReservationService | None = None
    staff_id: uuid.UUID | None = None
    refused: str | None = None
    services: list[ServiceRef] = field(default_factory=list)
    staff: list[StaffRef] = field(default_factory=list)


def _one(found: list[Any], wanted: str, allowed: set[uuid.UUID]) -> tuple[Any, list[Any]]:
    """De lo que nombra ``wanted`` (``matches``), lo que se puede usar: ``(el elegido,
    [])`` o ``(None, los empatados)``. Uno solo que se puede usar es ese si es el único
    que nombra o si se llama exactamente así: un «Corte» del hermano no empata con el
    «Corte» propio, que es el que este agente reserva."""
    usable = [x for x in found if x.id in allowed]
    if len(usable) == 1 and (len(found) == 1 or fold(usable[0].name) == fold(wanted)):
        return usable[0], []
    return None, usable


async def _pick_service(
    session: AsyncSession,
    agent_id: uuid.UUID | None,
    service_id: uuid.UUID | None,
    service_name: str | None,
) -> _Pick:
    """El servicio, si es uno que el agente del turno ofrece (garantía 9). El id
    manda; sin él, o con uno que no existe, el nombre. Uno del hermano es
    ``not_offered``; uno que no está en el catálogo del cliente —inventado, archivado
    o de la vecina, que la RLS no deja ver—, ``unknown_service``."""
    offered = await services_catalog.services_for_agent(session, agent_id)
    mine = {s.id for s in offered}
    options = [ServiceRef(id=s.id, name=s.name) for s in offered if s.bookable]
    catalog = await services_catalog.list_services(session)
    if service_id is not None:
        svc = next((s for s in offered if s.id == service_id), None)
        if svc is not None:
            return _Pick(service=svc)
        if any(s.id == service_id for s in catalog):
            return _Pick(refused="not_offered")
    if not service_name or not fold(service_name):
        return _Pick(refused=UNKNOWN_SERVICE, services=options)
    found = matches(service_name, catalog, lambda s: s.name)
    if not found:
        return _Pick(refused=UNKNOWN_SERVICE, services=options)
    chosen, tied = _one(found, service_name, mine)
    if chosen is not None:
        return _Pick(service=chosen)
    if not tied:
        return _Pick(refused="not_offered")
    return _Pick(
        refused=AMBIGUOUS_SERVICE, services=[ServiceRef(id=s.id, name=s.name) for s in tied]
    )


async def _pick_staff(
    session: AsyncSession,
    service: ReservationService,
    staff_id: uuid.UUID | None,
    staff_name: str | None,
) -> _Pick:
    """La persona, entre el equipo activo (no archivado), para ``service``. Sin id ni
    nombre, cualquiera. Una que existe y no hace el servicio es ``not_offered``
    (R14.4) con quienes sí; una que no existe, ``unknown_staff``."""
    if staff_id is None and not (staff_name and fold(staff_name)):
        return _Pick(service=service)
    able = await staff_for_service(session, service)
    can = {s.id for s in able}
    options = [StaffRef(id=s.id, name=s.name) for s in able]
    team = await active_staff(session)
    if staff_id is not None:
        if staff_id in can:
            return _Pick(service=service, staff_id=staff_id)
        if any(s.id == staff_id for s in team):
            return _Pick(refused="not_offered", staff=options)
    if not staff_name or not fold(staff_name):
        return _Pick(refused=UNKNOWN_STAFF, staff=options)
    found = matches(staff_name, team, lambda s: s.name)
    if not found:
        return _Pick(refused=UNKNOWN_STAFF, staff=options)
    chosen, tied = _one(found, staff_name, can)
    if chosen is not None:
        return _Pick(service=service, staff_id=chosen.id)
    if not tied:
        return _Pick(refused="not_offered", staff=options)
    return _Pick(refused=AMBIGUOUS_STAFF, staff=[StaffRef(id=s.id, name=s.name) for s in tied])


async def _pick(
    session: AsyncSession,
    agent_id: uuid.UUID | None,
    *,
    service_id: uuid.UUID | None,
    service_name: str | None,
    staff_id: uuid.UUID | None,
    staff_name: str | None,
) -> _Pick:
    picked = await _pick_service(session, agent_id, service_id, service_name)
    if picked.service is None:
        return picked
    return await _pick_staff(session, picked.service, staff_id, staff_name)


# ── lectura ─────────────────────────────────────────────────────────────────


class Services(ToolBase):
    name = "reservas.services"
    description = (
        "What can be booked: in services mode, the services YOU handle, with duration, price "
        "and who does each one (use their ids in find_slots/create, or their names in a "
        "later turn, when the ids are no longer there); a service that is not "
        "bookable has no times — explain how it is ordered. In capacity mode, the largest "
        "group the agent may book."
    )
    input_model = ServicesInput
    output_model = ServicesOutput
    side_effects = ()

    async def run(self, payload: InputModel) -> OutputModel:
        async with tool_session() as session:
            ctx = await _ctx(session)
            if ctx.mode == "capacity":
                return ServicesOutput(mode="capacity", max_party=ctx.settings.max_party)
            agent_id = await _turn_agent(session)
            items: list[ServiceItem] = []
            for svc in await services_catalog.services_for_agent(session, agent_id):
                staff = await staff_for_service(session, svc) if svc.bookable else []
                nobody = svc.bookable and not staff
                kind = services_catalog.price_kind_of(svc)
                items.append(
                    ServiceItem(
                        id=svc.id,
                        name=svc.name,
                        bookable=svc.bookable and not nobody,
                        why_not=NO_STAFF if nobody else None,
                        duration_minutes=svc.duration_minutes,
                        description=svc.description,
                        price_kind=kind,
                        price=Money(amount_minor=int(svc.price_minor or 0), currency=svc.currency)
                        if kind == "amount"
                        else None,
                        staff=[StaffRef(id=s.id, name=s.name) for s in staff],
                    )
                )
            return ServicesOutput(mode="services", services=items)


class FindSlots(ToolBase):
    name = "reservas.find_slots"
    description = (
        "Free times, only within the business's opening hours and its rules. "
        "Leave date out when the customer names no day or asks for the earliest: you get "
        "the first free times from now on, in order and across days, each with its date "
        "and weekday; offer them in that order, today's first. Pass date only when the "
        "customer names a day. "
        "Services mode: pass the service (service_id, or service_name as the customer said "
        "it) and the team member (staff_id or staff_name, or omit both for anyone). Capacity "
        "mode: pass party_size. Offer only the times in slots; if closed or empty, say so "
        "and suggest another day (in capacity mode, first_fit when it has one); "
        "why_closed none_in_window means nothing is free in the days you may book. "
        "too_soon lists times that are free but closer "
        "than the notice this business asks of you: do not offer or book them, and never say "
        "there is no availability while too_soon has times; say the business confirms a time "
        "that soon itself and offer to pass the conversation to a person. "
        "If refused is unknown_service, unknown_staff, "
        "ambiguous_service or ambiguous_staff, the service or person was not recognised and "
        "nothing was searched: call again with one of the returned services/staff, or ask "
        "the customer; it says nothing about free times."
    )
    input_model = FindSlotsInput
    output_model = FindSlotsOutput
    side_effects = ()

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, FindSlotsInput)
        now = _now()
        async with tool_session() as session:
            ctx = await _ctx(session)
            clock = await load_clock(session)
            if ctx.hours is None:
                return FindSlotsOutput(date=payload.date, closed=True, why_closed="hours_missing")
            if payload.date is not None and not ctx.day_ranges(payload.date):
                return FindSlotsOutput(date=payload.date, closed=True, why_closed="closed")
            not_before = now + _notice(ctx)
            if ctx.mode == "services":
                picked = await _pick(
                    session,
                    await _turn_agent(session),
                    service_id=payload.service_id,
                    service_name=payload.service_name,
                    staff_id=payload.staff_id,
                    staff_name=payload.staff_name,
                )
                if picked.refused == "not_offered":
                    return FindSlotsOutput(
                        date=payload.date,
                        closed=True,
                        why_closed="not_offered",
                        staff=picked.staff,
                    )
                if picked.refused is not None or picked.service is None:
                    return FindSlotsOutput(
                        date=payload.date,
                        closed=False,
                        refused=picked.refused,
                        services=picked.services,
                        staff=picked.staff,
                    )
                svc = picked.service
                if not svc.bookable:
                    return FindSlotsOutput(
                        date=payload.date, closed=True, why_closed="not_bookable"
                    )
                if not await staff_for_service(session, svc):
                    return FindSlotsOutput(date=payload.date, closed=True, why_closed=NO_STAFF)
                names = {s.id: s.name for s in await staff_for_service(session, svc)}

                async def services_day(day: Date) -> tuple[list[SlotOut], list[str]]:
                    # Spec 064 (1.5): one read from now on, split by the agent's notice.
                    free = await services_free(
                        session,
                        ctx,
                        day=day,
                        service=svc,
                        staff_ids=[picked.staff_id] if picked.staff_id else None,
                        not_before=now,
                    )
                    mine = {t: ids for t, ids in free.items() if _at(ctx, day, t) >= not_before}
                    return [
                        SlotOut(
                            time=t,
                            staff=[StaffRef(id=i, name=names.get(i, "—")) for i in ids],
                            said=said(clock, t),
                        )
                        for t, ids in mine.items()
                    ], [t for t in free if t not in mine]

                if payload.date is None:
                    return await _first_free(ctx, now, services_day)
                slots, too_soon = await services_day(payload.date)
                return FindSlotsOutput(
                    date=payload.date, closed=False, slots=slots, too_soon=too_soon
                )
            n = payload.party_size or 1
            if n > (ctx.settings.max_party or n):
                return FindSlotsOutput(date=payload.date, closed=False, why_closed="too_large")

            async def capacity_on(day: Date) -> tuple[list[SlotOut], list[str], Any]:
                cap = await capacity_day(session, ctx, day)
                slots: list[SlotOut] = []
                too_soon: list[str] = []
                for s in cap.slots:
                    if s.at < now:
                        continue
                    fit = capacity_fit(
                        cap.slots, cap.blocked, cap.people, cap.rules, s.at, n, now=now
                    )
                    if not fit.fits:
                        continue
                    hhmm = s.at.strftime("%H:%M")
                    if s.at < not_before:
                        too_soon.append(hhmm)
                    else:
                        slots.append(SlotOut(time=hhmm, left=fit.left, said=said(clock, hhmm)))
                return slots, too_soon, cap

            if payload.date is None:

                async def capacity_day_slots(day: Date) -> tuple[list[SlotOut], list[str]]:
                    slots, too_soon, _cap = await capacity_on(day)
                    return slots, too_soon

                return await _first_free(ctx, now, capacity_day_slots)
            slots, too_soon, cap = await capacity_on(payload.date)
            nxt = first_fit(cap.slots, cap.blocked, cap.people, cap.rules, n, now=not_before)
            fit_at = nxt.strftime("%H:%M") if nxt else None
            return FindSlotsOutput(
                date=payload.date,
                closed=not cap.slots,
                slots=slots,
                first_fit=fit_at,
                first_fit_said=said(clock, fit_at) if fit_at else None,
                too_soon=too_soon,
            )


async def _first_free(
    ctx: Ctx,
    now: datetime,
    on_day: Callable[[Date], Awaitable[tuple[list[SlotOut], list[str]]]],
) -> FindSlotsOutput:
    """Spec 080, requisito 3: a search without a date. Day by day from today (the
    business's), skipping the days it is closed, until ``FIRST_FREE_TOP`` free times
    or the end of the window the agent may book in (``agent_max_days_ahead``). Each
    time says its date and weekday; ``too_soon`` says the day too."""
    horizon = now + timedelta(days=ctx.settings.agent_max_days_ahead)
    first = ctx.today(now)
    last = ctx.local(horizon).date()
    found: list[SlotOut] = []
    too_soon: list[str] = []
    day = first
    while day <= last:
        if ctx.day_ranges(day):
            slots, soon = await on_day(day)
            too_soon.extend(f"{day.isoformat()} {t}" for t in soon)
            for slot in slots:
                if _at(ctx, day, slot.time) > horizon:
                    break
                found.append(
                    slot.model_copy(update={"date": day, "weekday": WEEKDAYS[day.weekday()]})
                )
            if len(found) >= FIRST_FREE_TOP:
                break
        if day == last:
            break
        day += timedelta(days=1)
    return FindSlotsOutput(
        date=None,
        searched_from=first,
        searched_to=day,
        closed=False,
        why_closed=None if found else "none_in_window",
        slots=found[:FIRST_FREE_TOP],
        too_soon=too_soon,
    )


def _notice(ctx: Ctx) -> timedelta:
    return timedelta(minutes=ctx.settings.agent_min_notice_minutes)


def _at(ctx: Ctx, day: Date, hhmm: str) -> datetime:
    """A slot's ``HH:MM`` on ``day``, in the business's time zone."""
    at: datetime = ctx.at(day, time.fromisoformat(hhmm))
    return at


class ListMine(ToolBase):
    name = "reservas.list_mine"
    description = "The bookings of the person you are talking to (only theirs)."
    input_model = ListMineInput
    output_model = ListMineOutput
    side_effects = ()

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, ListMineInput)
        customer_id = get_current_customer()
        if customer_id is None:
            return ListMineOutput(bookings=[])
        async with tool_session() as session:
            ctx = await _ctx(session)
            clock = await load_clock(session)
            stmt = sa.select(Reservation).where(Reservation.customer_id == customer_id)
            if payload.only_upcoming:
                stmt = stmt.where(
                    Reservation.starts_at > _now(),
                    Reservation.status.in_(("pending", "confirmed")),
                )
            rows = (await session.execute(stmt.order_by(Reservation.starts_at).limit(20))).scalars()
            return ListMineOutput(
                bookings=[await _brief(session, ctx, clock, r) for r in list(rows)]
            )


# ── escritura ───────────────────────────────────────────────────────────────


def _agent_key(customer_id: uuid.UUID, key: str) -> str:
    """La clave que eligió el modelo, de esta persona.

    El modelo no conoce el id de la conversación, así que dos personas pueden
    mandar la misma clave («sabado-2100»). Sin esto, la segunda recibía la
    reserva de la primera (/cso CSO-001). Cabe en la columna (120).
    """
    digest = hashlib.sha256(f"{customer_id}:{key}".encode()).hexdigest()
    return f"agent:{digest}"


class Create(ToolBase):
    name = "reservas.create"
    description = (
        "Book for the person you are talking to, at a time find_slots returned. You cannot "
        "book for anyone else. Pass the service and the team member by id, or by name "
        "(service_name, staff_name) when the ids are not in this turn — e.g. the customer "
        "picked the time in a later message. Idempotent by idempotency_key. If refused is "
        "'too_large', the group is above what you may book: escalate to a person. If refused "
        "is unknown_service, unknown_staff, ambiguous_service or ambiguous_staff, the time "
        "was NOT checked: call again in this turn with one of the returned services/staff, "
        "or ask the customer which one; never tell them the time is taken. Only 'slot_taken' "
        "means the time is taken. If refused is 'too_soon', the time is closer than the "
        "notice this business asks of you: say the business confirms a time that soon itself "
        "and offer to pass the conversation to a person; do not say it is taken. If refused "
        "is 'phone_required', nothing was booked: ask the customer for their own phone "
        "number with country code and call again with it in `phone`. Confirm the "
        "booking to the customer only when booking is returned."
    )
    input_model = CreateInput
    output_model = CreateOutput
    side_effects = ("mutates_db",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, CreateInput)
        customer_id = current_customer_or_refuse("reservar")
        now = _now()
        async with tool_session() as session:
            ctx = await _ctx(session)
            conversation_id, agent_id = await _turn(session, customer_id, payload.conversation_id)
            service_id, staff_id = payload.service_id, payload.staff_id
            if ctx.mode == "services":
                picked = await _pick(
                    session,
                    agent_id,
                    service_id=payload.service_id,
                    service_name=payload.service_name,
                    staff_id=payload.staff_id,
                    staff_name=payload.staff_name,
                )
                if picked.refused is not None or picked.service is None:
                    return CreateOutput(
                        refused=picked.refused, services=picked.services, staff=picked.staff
                    )
                service_id, staff_id = picked.service.id, picked.staff_id
            channel = await _booking_channel(session, conversation_id)
            agent_name = (
                await session.scalar(sa.select(Agent.name).where(Agent.id == agent_id))
                if agent_id
                else None
            )
            try:
                res, replay = await create_booking(
                    session,
                    ctx,
                    NewBooking(
                        day=payload.date,
                        at=_hm(payload.time),
                        origin="agent",
                        channel=channel,
                        # Spec 086 (4.4, research R9): el teléfono que la persona del
                        # turno le da, si lo dio. Las reglas son las de la consola, en
                        # ``create_booking``: ``phone_required`` si su contacto no
                        # tiene uno al que escribir; guardarlo en ese contacto o, si es
                        # de otro, dejarlo solo en la cita. ``phone_kept_on_booking``
                        # no llega al modelo: sin oráculo de enumeración (garantía 8).
                        # El contacto es el del turno, nunca este número; su nombre
                        # lo pone ``create_booking``.
                        contact_phone=payload.phone,
                        phone_by="agent",
                        party_size=payload.party_size,
                        staff_id=staff_id,
                        service_id=service_id,
                        any_staff=payload.any_staff,
                        note=payload.note,
                        join_waitlist=payload.join_waitlist,
                        idempotency_key=_agent_key(customer_id, payload.idempotency_key),
                        customer_id=customer_id,
                        conversation_id=conversation_id,
                        agent_id=agent_id,
                        as_agent=True,
                    ),
                    actor=Actor("agent", str(agent_name) if agent_name else None),
                    now=now,
                )
            except ReservationError as exc:
                if exc.code in REFUSALS:
                    ff = exc.info.get("first_fit")
                    return CreateOutput(
                        refused=exc.code, first_fit=ff.get("time") if isinstance(ff, dict) else None
                    )
                # Esa persona no hace este servicio (R14.4): no es un fallo, es un no.
                # ``_pick_staff`` ya lo dice antes; esto queda por si el equipo cambia
                # entre la resolución y el candado.
                if exc.code == "not_found" and staff_id is not None:
                    return CreateOutput(refused="not_offered")
                raise ToolError(exc.code) from None
            return CreateOutput(
                booking=await _brief(session, ctx, await load_clock(session), res),
                idempotent_replay=replay,
            )


class Reschedule(ToolBase):
    name = "reservas.reschedule"
    description = (
        "Move a booking of the person you are talking to, to a time find_slots returned, "
        "optionally with another team member (staff_id, or staff_name when the id is not "
        "in this turn). A booking that is not theirs reads as not found. If refused is "
        "unknown_staff or ambiguous_staff, the person was not recognised and nothing was "
        "moved: retry with one of the returned staff or ask the customer; never say the "
        "time is taken. If refused is 'too_soon', the new time is closer than the notice "
        "this business asks of you: say the business confirms it itself and offer to pass "
        "the conversation to a person."
    )
    input_model = RescheduleInput
    output_model = RescheduleOutput
    side_effects = ("mutates_db",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, RescheduleInput)
        customer_id = current_customer_or_refuse("mover una reserva")
        now = _now()
        async with tool_session() as session:
            ctx = await _ctx(session)
            res = await _mine(session, payload.booking_id, customer_id)
            staff_id = payload.staff_id
            if res.service_id is not None and (payload.staff_id or payload.staff_name):
                svc = await session.get(ReservationService, res.service_id)
                if svc is not None:
                    picked = await _pick_staff(session, svc, payload.staff_id, payload.staff_name)
                    if picked.refused is not None:
                        return RescheduleOutput(refused=picked.refused, staff=picked.staff)
                    staff_id = picked.staff_id
            try:
                await move_booking(
                    session,
                    ctx,
                    res,
                    day=payload.date,
                    at=_hm(payload.time),
                    staff_id=staff_id,
                    party_size=None,
                    notify=False,
                    actor=Actor("agent"),
                    now=now,
                    as_agent=True,
                )
            except ReservationError as exc:
                if exc.code in REFUSALS:
                    ff = exc.info.get("first_fit")
                    return RescheduleOutput(
                        refused=exc.code, first_fit=ff.get("time") if isinstance(ff, dict) else None
                    )
                raise ToolError(exc.code) from None
            return RescheduleOutput(
                booking=await _brief(session, ctx, await load_clock(session), res)
            )


class Cancel(ToolBase):
    name = "reservas.cancel"
    description = (
        "Cancel a booking of the person you are talking to. A booking that is not theirs "
        "reads as not found. The freed time may be offered to the waitlist."
    )
    input_model = CancelInput
    output_model = CancelOutput
    side_effects = ("mutates_db",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, CancelInput)
        customer_id = current_customer_or_refuse("cancelar una reserva")
        now = _now()
        async with tool_session() as session:
            ctx = await _ctx(session)
            res = await _mine(session, payload.booking_id, customer_id)
            # Spec 080, requisito 4: the customer decided (``by``, which the notices
            # follow), the agent did it (``actor``, which the history shows).
            agent_id = await _turn_agent(session)
            agent_name = (
                await session.scalar(sa.select(Agent.name).where(Agent.id == agent_id))
                if agent_id
                else None
            )
            try:
                await cancel_booking(
                    session,
                    ctx,
                    res,
                    by="customer",
                    actor=Actor("agent", str(agent_name) if agent_name else None),
                    now=now,
                )
            except ReservationError as exc:
                raise ToolError(exc.code) from None
            offer = None
            if ctx.mode == "services":
                offer = await waitlist.open_after_cancel(session, ctx, res, now)
            else:
                offers = await waitlist.open_capacity(
                    session, ctx, day=ctx.local(res.starts_at).date(), now=now
                )
                offer = offers[0] if offers else None
            return CancelOutput(
                booking=await _brief(session, ctx, await load_clock(session), res),
                offered_to_waitlist=offer is not None,
            )


class ConfirmAttendance(ToolBase):
    name = "reservas.confirm_attendance"
    description = (
        "The person answers the confirmation request: attending=true confirms their next "
        "unconfirmed booking (or booking_id), attending=false cancels it."
    )
    input_model = ConfirmAttendanceInput
    output_model = ConfirmAttendanceOutput
    side_effects = ("mutates_db",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, ConfirmAttendanceInput)
        customer_id = current_customer_or_refuse("confirmar una reserva")
        now = _now()
        async with tool_session() as session:
            ctx = await _ctx(session)
            if payload.booking_id is not None:
                res = await _mine(session, payload.booking_id, customer_id)
            else:
                found = await session.scalar(
                    sa.select(Reservation)
                    .where(
                        Reservation.customer_id == customer_id,
                        Reservation.status == "pending",
                        Reservation.starts_at > now,
                    )
                    .order_by(Reservation.starts_at)
                    .limit(1)
                )
                if found is None:
                    raise ToolError("no unconfirmed booking for this customer")
                res = found
            try:
                if payload.attending:
                    if res.status == "pending":
                        await transition(
                            session, ctx, res, "confirm", actor=Actor("customer"), now=now
                        )
                    add_event(session, res, "replied_yes", Actor("customer"))
                else:
                    add_event(session, res, "replied_no", Actor("customer"))
                    await cancel_booking(
                        session, ctx, res, by="customer", actor=Actor("customer"), now=now
                    )
            except ReservationError as exc:
                raise ToolError(exc.code) from None
            return ConfirmAttendanceOutput(
                booking=await _brief(session, ctx, await load_clock(session), res)
            )


class JoinWaitlist(ToolBase):
    name = "reservas.join_waitlist"
    description = (
        "Put the person you are talking to on the waitlist. Capacity mode: date, time and "
        "party_size of the full hour they wanted. Services mode: the service (service_id or "
        "service_name; with booking_id, the booking's) and the team member (staff_id or "
        "staff_name, or anyone), and either a day, an 'until' day, or booking_id if they "
        "want to bring an existing booking forward. If refused is unknown_* or ambiguous_*, "
        "nobody was put on the list: retry with one of the returned services/staff."
    )
    input_model = JoinWaitlistInput
    output_model = JoinWaitlistOutput
    side_effects = ("mutates_db",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, JoinWaitlistInput)
        customer_id = current_customer_or_refuse("apuntar en la lista de espera")
        async with tool_session() as session:
            ctx = await _ctx(session)
            reservation_id = None
            booked_service: uuid.UUID | None = None
            if payload.booking_id is not None:
                booking = await _mine(session, payload.booking_id, customer_id)
                reservation_id, booked_service = booking.id, booking.service_id
            service_id, staff_id = payload.service_id, payload.staff_id
            if ctx.mode == "services":
                named = payload.service_id is not None or bool(payload.service_name)
                picked = await _pick(
                    session,
                    await _turn_agent(session),
                    service_id=payload.service_id if named else booked_service,
                    service_name=payload.service_name,
                    staff_id=payload.staff_id,
                    staff_name=payload.staff_name,
                )
                if picked.refused is not None or picked.service is None:
                    return JoinWaitlistOutput(
                        refused=picked.refused, services=picked.services, staff=picked.staff
                    )
                service_id, staff_id = picked.service.id, picked.staff_id
            elif service_id is not None and not await services_catalog.offers(
                session, await _turn_agent(session), service_id
            ):
                return JoinWaitlistOutput(refused="not_offered")
            name, phone = await _contact(session, customer_id)
            try:
                entry = await waitlist.join(
                    session,
                    ctx,
                    waitlist.NewEntry(
                        contact_name=name,
                        contact_phone=phone,
                        joined_by_kind="agent",
                        customer_id=customer_id,
                        party_size=payload.party_size,
                        desired_day=payload.date,
                        desired_time=_hm(payload.time) if payload.time else None,
                        desired_until=payload.until,
                        service_id=service_id,
                        staff_id=staff_id,
                        reservation_id=reservation_id,
                    ),
                )
            except ReservationError as exc:
                raise ToolError(exc.code) from None
            return JoinWaitlistOutput(entry_id=entry.id, status=entry.status)


class AnswerOffer(ToolBase):
    name = "reservas.answer_offer"
    description = (
        "The person answers a waitlist offer we sent them (yes or no). Resolves their open "
        "offer; never name one. result 'booked' means it is theirs; 'late_taken' means "
        "someone else took it first and they stay on the list."
    )
    input_model = AnswerOfferInput
    output_model = AnswerOfferOutput
    side_effects = ("mutates_db",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, AnswerOfferInput)
        customer_id = current_customer_or_refuse("responder a una oferta")
        async with tool_session() as session:
            ctx = await _ctx(session)
            conversation_id, agent_id = await _turn(session, customer_id, payload.conversation_id)
            answer = await waitlist.answer(
                session,
                ctx,
                customer_id=customer_id,
                accept=payload.accept,
                now=_now(),
                conversation_id=conversation_id,
                agent_id=agent_id,
                actor=Actor("customer"),
            )
            return AnswerOfferOutput(
                result=answer.result,
                booking=(
                    await _brief(session, ctx, await load_clock(session), answer.booking)
                    if answer.booking
                    else None
                ),
            )


RESERVAS_TOOLS: tuple[type[ToolBase], ...] = (
    Services,
    FindSlots,
    Create,
    ListMine,
    Reschedule,
    Cancel,
    ConfirmAttendance,
    JoinWaitlist,
    AnswerOffer,
)

__all__ = ["RESERVAS_TOOLS"]

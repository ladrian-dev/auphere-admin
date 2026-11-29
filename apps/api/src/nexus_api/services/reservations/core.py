"""Reservas — el dominio (spec 043). Lo llaman la API, las herramientas del
agente y el worker; ninguno decide reglas por su cuenta.

Todo corre en una sesión **ya acotada al cliente** (``tenant_scoped_session`` o
``lite_scope``): la RLS decide qué filas existen. Las escrituras que ocupan un
hueco toman un **candado de transacción** (por persona del equipo en Servicios,
por día en Aforo) y **revalidan** con el mismo motor que ofrece los huecos:
dos peticiones a la vez no se quedan la misma hora (CE-001).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import (
    Customer,
    Reservation,
    ReservationBlock,
    ReservationEvent,
    ReservationOffer,
    ReservationOutbox,
    ReservationService,
    ReservationServiceStaff,
    ReservationSettings,
    ReservationStaff,
    ReservationWaitlist,
    Tenant,
)
from nexus_api.db.models.reservation import LIVE_STATUSES
from nexus_api.services import ad_conversions, push_events
from nexus_api.services.business import hours as business_hours
from nexus_api.services.business import services_catalog
from nexus_api.services.business_hours import WEEKDAYS, parse_business_hours
from nexus_api.services.contacts import (
    PhoneBy,
    attach_phone,
    find_person,
    has_bsuid,
    phone_key,
    sendable_by_bsuid,
    whatsapp_phone,
)
from nexus_api.services.reservations import engine
from nexus_api.services.reservations.live import mark_changed

#: Moneda por mercado del negocio (los precios de Servicios no son consumo).
CURRENCY_BY_MARKET = services_catalog.CURRENCY_BY_MARKET
#: Ventana del «Llegó»: desde 30 min antes de la hora (diseño).
ARRIVE_EARLY = timedelta(minutes=30)
#: «Llega tarde» a partir de 15 min (diseño).
LATE_AFTER = timedelta(minutes=15)
#: «Pedir confirmación» no se repite antes de 30 min.
ASK_AGAIN_AFTER = timedelta(minutes=30)
#: Spec 064 (requisito 2): cuánto tiempo, desde su hora de fin, se puede corregir
#: una cita de Servicios que el sistema cerró como ``done``.
CORRECTION_WINDOW = timedelta(days=7)


class ReservationError(Exception):
    """Un no de negocio. La API lo traduce a ``{status, detail: {code, …}}``; la
    herramienta del agente, a ``refused``."""

    def __init__(self, http_status: int, code: str, **info: Any) -> None:
        super().__init__(code)
        self.http_status = http_status
        self.code = code
        self.info = info


def not_found() -> ReservationError:
    return ReservationError(404, "not_found")


@dataclass(frozen=True)
class Actor:
    kind: str  # agent | person | system | customer
    name: str | None = None


SYSTEM = Actor("system")


@dataclass
class Ctx:
    """Lo que hace falta saber del cliente para decidir: sus ajustes, su zona y
    su horario. El horario es el de la ficha (spec 047, research D15), con los
    turnos nocturnos y las fechas especiales; ``None``, sin horario."""

    tenant_id: uuid.UUID
    settings: ReservationSettings
    tz: ZoneInfo
    hours: business_hours.Hours | None
    currency: str
    business_name: str

    @property
    def mode(self) -> str:
        return self.settings.mode

    def day_ranges(self, day: date) -> list[tuple[time, time]]:
        """Las horas abiertas de ``day``: lo que queda del turno nocturno de la
        víspera, los turnos de ese día y su fecha especial, si la tiene. Un
        tramo que llega a medianoche acaba en ``business_hours.END_OF_DAY``."""
        if self.hours is None:
            return []
        return business_hours.day_ranges(self.hours, day)

    def local(self, at: datetime) -> datetime:
        return at.astimezone(self.tz)

    def at(self, day: date, t: time) -> datetime:
        return datetime.combine(day, t, tzinfo=self.tz)

    def today(self, now: datetime) -> date:
        return now.astimezone(self.tz).date()


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


async def load_ctx(session: AsyncSession, tenant_id: uuid.UUID) -> Ctx | None:
    settings = await session.get(ReservationSettings, tenant_id)
    if settings is None:
        return None
    tenant = await session.get(Tenant, tenant_id)
    hours = await business_hours.load_hours(session, tenant_id=tenant_id)
    return Ctx(
        tenant_id=tenant_id,
        settings=settings,
        tz=_zone(hours.timezone),
        hours=hours if hours.known else None,
        currency=await services_catalog.business_currency(session, tenant_id),
        business_name=tenant.name if tenant else "",
    )


async def lock(session: AsyncSession, key: str) -> None:
    """Candado de transacción: se suelta solo al terminar la transacción."""
    await session.execute(sa.text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": key})


def _staff_lock(ctx: Ctx, staff_id: uuid.UUID) -> str:
    return f"res:{ctx.tenant_id}:staff:{staff_id}"


def _day_lock(ctx: Ctx, day: date) -> str:
    return f"res:{ctx.tenant_id}:day:{day.isoformat()}"


# ── Servicios: equipo, servicios, huecos ────────────────────────────────────


async def active_staff(session: AsyncSession) -> list[ReservationStaff]:
    rows = await session.execute(
        sa.select(ReservationStaff)
        .where(ReservationStaff.archived_at.is_(None))
        .order_by(ReservationStaff.position, ReservationStaff.created_at)
    )
    return list(rows.scalars())


async def staff_for_service(
    session: AsyncSession, service: ReservationService
) -> list[ReservationStaff]:
    staff = await active_staff(session)
    if service.all_staff:
        return staff
    allowed = set(
        (
            await session.execute(
                sa.select(ReservationServiceStaff.staff_id).where(
                    ReservationServiceStaff.service_id == service.id
                )
            )
        ).scalars()
    )
    return [s for s in staff if s.id in allowed]


#: Lo que Ajustes avisa de un servicio y de una persona (spec 043, R14): nada de esto da
#: un error, da un cliente al que el agente no sabe atender.
NO_STAFF = "no_staff"
DOES_NOT_FIT = "does_not_fit"
NO_HOURS = "no_hours"


def staff_warnings(member: ReservationStaff) -> list[str]:
    """Tiene horario propio y no trabaja ningún día: no es lo mismo que no tener horario
    propio, que es trabajar el del negocio."""
    own = parse_business_hours(member.hours) if member.hours else None
    return [NO_HOURS] if own is not None and not any(own.values()) else []


async def service_warnings(
    session: AsyncSession, ctx: Ctx, service: ReservationService, *, today: date
) -> list[str]:
    """Por qué un servicio reservable no se podrá reservar. Se mira la semana que viene:
    las fechas especiales cuentan, pero un festivo no hace que un servicio «no quepa»."""
    able = await staff_for_service(session, service)
    if not able:
        return [NO_STAFF]
    if ctx.hours is None or not service.bookable or service.duration_minutes is None:
        return []
    duration = timedelta(minutes=service.duration_minutes)
    for member in able:
        for offset in range(7):
            day = today + timedelta(days=offset)
            for lo, hi in engine.intersect(ctx.day_ranges(day), staff_ranges(ctx, member, day)):
                start = datetime.combine(day, lo, tzinfo=ctx.tz)
                if engine.until(day, hi, ctx.tz) - start >= duration:
                    return []
    return [DOES_NOT_FIT]


def service_duration(service: ReservationService) -> timedelta:
    """Lo que ocupa un servicio. Uno que no se reserva (un producto, un menú,
    spec 047) no tiene duración ni huecos: pedirle uno es un no de negocio."""
    if not service.bookable or service.duration_minutes is None:
        raise ReservationError(409, "not_bookable")
    return timedelta(minutes=service.duration_minutes)


def staff_ranges(ctx: Ctx, member: ReservationStaff, day: date) -> list[tuple[time, time]]:
    own = parse_business_hours(member.hours) if member.hours else None
    if own is None:
        return ctx.day_ranges(day)
    return list(own[WEEKDAYS[day.weekday()]])


async def _busy_of_staff(
    session: AsyncSession,
    ctx: Ctx,
    staff_id: uuid.UUID,
    day: date,
    *,
    exclude: uuid.UUID | None = None,
) -> list[tuple[datetime, datetime]]:
    lo, hi = ctx.at(day, time(0, 0)), ctx.at(day, time(0, 0)) + timedelta(days=1)
    stmt = sa.select(Reservation.starts_at, Reservation.ends_at).where(
        Reservation.staff_id == staff_id,
        Reservation.status.in_(LIVE_STATUSES),
        Reservation.starts_at < hi,
        Reservation.ends_at > lo,
    )
    if exclude is not None:
        stmt = stmt.where(Reservation.id != exclude)
    busy = [(a, b) for a, b in (await session.execute(stmt)).all()]
    held = await session.execute(
        sa.select(ReservationOffer.starts_at, ReservationOffer.ends_at).where(
            ReservationOffer.staff_id == staff_id,
            ReservationOffer.status == "running",
            ReservationOffer.starts_at < hi,
            ReservationOffer.ends_at > lo,
        )
    )
    busy.extend((a, b) for a, b in held.all())
    busy.extend(await external_busy(session, staff_id, lo, hi))
    return busy


async def external_busy(
    session: AsyncSession, staff_id: uuid.UUID, lo: datetime, hi: datetime
) -> list[tuple[datetime, datetime]]:
    """El «ocupado» de un calendario externo (P3). Sin tabla, nada."""
    has_table = await session.scalar(sa.text("SELECT to_regclass('reservation_busy') IS NOT NULL"))
    if not has_table:
        return []
    rows = await session.execute(
        sa.text(
            "SELECT starts_at, ends_at FROM reservation_busy "
            "WHERE staff_id = :s AND starts_at < :hi AND ends_at > :lo"
        ),
        {"s": staff_id, "lo": lo, "hi": hi},
    )
    return [(a, b) for a, b in rows.all()]


async def services_free(
    session: AsyncSession,
    ctx: Ctx,
    *,
    day: date,
    service: ReservationService,
    staff_ids: Sequence[uuid.UUID] | None,
    not_before: datetime,
    exclude: uuid.UUID | None = None,
) -> dict[str, list[uuid.UUID]]:
    """``HH:MM`` local → personas libres a esa hora para ese servicio."""
    able = await staff_for_service(session, service)
    if staff_ids:
        able = [s for s in able if s.id in set(staff_ids)]
    step = timedelta(minutes=ctx.settings.slot_step_minutes or 30)
    duration = service_duration(service)
    out: dict[str, list[uuid.UUID]] = {}
    for member in able:
        busy = await _busy_of_staff(session, ctx, member.id, day, exclude=exclude)
        for at in engine.services_slots(
            day=day,
            tz=ctx.tz,
            business=ctx.day_ranges(day),
            staff=staff_ranges(ctx, member, day),
            duration=duration,
            step=step,
            busy=busy,
            not_before=not_before,
        ):
            out.setdefault(at.strftime("%H:%M"), []).append(member.id)
    return dict(sorted(out.items()))


# ── Aforo: el día ───────────────────────────────────────────────────────────


@dataclass
class CapacityDay:
    slots: list[engine.Slot]
    blocked: set[datetime]
    blocks: list[ReservationBlock]
    people: list[engine.Occupant]
    rules: engine.CapacityRules


def capacity_rules(ctx: Ctx) -> engine.CapacityRules:
    s = ctx.settings
    return engine.CapacityRules(
        seats=int(s.seats or 0),
        hold=int(s.walkin_hold or 0),
        stay=timedelta(minutes=int(s.stay_minutes or 90)),
        max_party=int(s.max_party or 1),
    )


async def capacity_day(session: AsyncSession, ctx: Ctx, day: date) -> CapacityDay:
    rules = capacity_rules(ctx)
    slots = engine.day_slots(ctx.settings.schedule, day, ctx.tz, ctx.day_ranges(day))
    blocks = list(
        (
            await session.execute(
                sa.select(ReservationBlock).where(
                    ReservationBlock.day == day, ReservationBlock.removed_at.is_(None)
                )
            )
        ).scalars()
    )
    blocked = {
        s.at
        for s in slots
        for b in blocks
        if b.from_time <= s.at.timetz().replace(tzinfo=None) <= b.until_time
    }
    lo = ctx.at(day, time(0, 0))
    hi = lo + timedelta(days=1)
    rows = await session.execute(
        sa.select(Reservation).where(
            Reservation.mode == "capacity",
            Reservation.status.in_(LIVE_STATUSES),
            Reservation.starts_at < hi,
            Reservation.ends_at > lo,
        )
    )
    people = [
        engine.Occupant(
            start=r.starts_at, end=r.ends_at, size=r.party_size, status=r.status, id=r.id
        )
        for r in rows.scalars()
    ]
    return CapacityDay(slots=slots, blocked=blocked, blocks=blocks, people=people, rules=rules)


# ── contactos ───────────────────────────────────────────────────────────────


#: Spec 086: las cifras de un teléfono viven en ``services.contacts``; el nombre de
#: antes se queda para quien ya lo llama.
phone_digits = phone_key


async def contact_customer(
    session: AsyncSession,
    ctx: Ctx,
    phone: str | None,
    name: str | None,
    *,
    by_person: bool = False,
) -> uuid.UUID | None:
    """El contacto del negocio con ese teléfono, o uno nuevo. Sin teléfono, nadie
    a quien escribir.

    Spec 086 (requisito 1): la persona se encuentra con la regla única
    (``find_person``): el teléfono, en sus formas, contra el teléfono guardado y el
    identificador de cada contacto. Un contacto nuevo guarda el teléfono como
    identificador y también como su teléfono (1.6).

    Spec 082 (5.5): un contacto nuevo con el nombre que escribió una persona del
    equipo queda ``name_by: "person"``, y el nombre de perfil de WhatsApp ya no lo
    cambia (``upsert_customer`` del worker). El del agente no se marca."""
    digits = phone_key(phone)
    if digits is None:
        return None
    found = await find_person(session, phone=digits)
    if found is not None:
        return found.id
    prefs = {"name_by": "person"} if by_person and name else {}
    cust = Customer(
        tenant_id=ctx.tenant_id, identifier=digits, phone=digits, name=name, preferences=prefs
    )
    session.add(cust)
    await session.flush()
    return cust.id


async def chosen_contact(session: AsyncSession, ctx: Ctx, customer_id: uuid.UUID) -> Customer:
    """Spec 086 (2.7): el contacto que se eligió, si es del cliente. Uno que no
    existe, uno de otro cliente y uno borrado entre tanto (la retención de Meta)
    responden lo mismo, ``contact_not_found``, antes de escribir nada: sin oráculo
    de enumeración (garantías 1 y 8). Antes, ``create_booking`` lo tomaba sin
    mirar y uno ajeno acababa en la violación de la FK compuesta (un 500).

    El contacto queda con candado de clave hasta el final de la transacción: un
    borrado a la vez espera a que la cita exista, en vez de romperla."""
    found: Customer | None = await session.scalar(
        sa.select(Customer)
        .where(Customer.id == customer_id, Customer.tenant_id == ctx.tenant_id)
        .with_for_update(read=True, key_share=True)
    )
    if found is None:
        raise ReservationError(404, "contact_not_found")
    return found


async def contact_reach(
    session: AsyncSession, contact: Customer, phone: str | None, *, required: bool
) -> str | None:
    """Spec 086 (2.4): el teléfono de WhatsApp del contacto elegido (sus cifras,
    con la regla de ``whatsapp_phone``), o ``None``. Sin él y sin uno escrito,
    ``phone_required`` si ``required``: en una cita y en la lista de espera; en una
    llegada sin cita, no, porque la persona ya está en el local. Tampoco a un
    contacto de WhatsApp al que se le escribe por su BSUID (``sendable_by_bsuid``):
    ya hay por dónde hablarle, y un teléfono escrito no se le guarda (/cso final).
    Solo lee."""
    reach = await whatsapp_phone(session, contact)
    if (
        required
        and reach is None
        and phone_key(phone) is None
        and not await sendable_by_bsuid(session, contact)
    ):
        raise ReservationError(422, "phone_required")
    return reach


async def keep_typed_phone(
    session: AsyncSession,
    contact: Customer,
    phone: str | None,
    reach: str | None,
    *,
    by: PhoneBy,
) -> tuple[str | None, bool]:
    """Spec 086 (2.5, 2.6, R4): el teléfono que lleva la cita o la entrada de un
    contacto elegido y si quedó **solo** en ella porque es de otro contacto.

    - Nada escrito: el del contacto, con «+», para poder avisarle.
    - El contacto ya tiene teléfono: si lo escribió alguien del equipo, va en la
      cita y el contacto no cambia, como hoy. Si se lo dictaron al agente, se
      ignora y la cita lleva el del contacto: el agente no desvía los avisos de
      quien ya tiene por dónde recibirlos, y al modelo no se le dice nada (/cso
      final).
    - El contacto tiene BSUID: el escrito va solo en la cita y el contacto no
      cambia (``attach_phone`` no se lo guarda: el envío dejaría de usar su BSUID).
      No es de otro contacto: el segundo valor es ``False``.
    - El contacto no tiene: el escrito se le guarda (``attach_phone``, con quién y
      cuándo), salvo que sea de otro contacto; entonces queda solo en la cita y el
      segundo valor es ``True``, para que la consola lo diga.

    Escribe en el contacto: se llama justo antes de guardar la cita, cuando ya no
    queda nada que la pueda rechazar."""
    if phone_key(phone) is None:
        return (f"+{reach}" if reach else (phone or None)), False
    if reach is not None:
        return (f"+{reach}" if by == "agent" else phone), False
    if has_bsuid(contact):
        return phone, False
    return phone, not await attach_phone(session, contact, phone, by=by)


async def agent_known_phone(session: AsyncSession, contact: Customer) -> str | None:
    """Spec 086 (4.4): el teléfono que el contacto ya dio en su última cita, para
    una cita del agente sin teléfono escrito y sin uno al que escribir.

    Cierra la sonda: dar un número al agente y reservar otra vez sin él respondería
    distinto si el número se le guardó (libre) o quedó solo en la cita (de otro). Con
    esto las dos reservan, y quien ya dio su teléfono no lo repite en cada cita.

    Solo el agente: la consola lo sigue pidiendo (2.4). Solo las citas de ese
    contacto (garantía 8), y nunca las cifras de su propio identificador, que el
    agente guardaba en la cita antes de la 086 (el id de Meta o el BSUID)."""
    if await whatsapp_phone(session, contact) is not None:
        return None
    own = phone_key(contact.identifier)
    rows = await session.scalars(
        sa.select(Reservation.contact_phone)
        .where(
            Reservation.tenant_id == contact.tenant_id,
            Reservation.customer_id == contact.id,
            Reservation.contact_phone.is_not(None),
        )
        .order_by(Reservation.created_at.desc(), Reservation.id.desc())
        .limit(20)
    )
    for raw in rows:
        digits = phone_key(raw)
        if digits is not None and digits != own:
            return raw
    return None


# ── historial, mensajes al cliente final, avisos al negocio ────────────────


def add_event(
    session: AsyncSession,
    res: Reservation,
    kind: str,
    actor: Actor,
    data: dict[str, Any] | None = None,
) -> None:
    # Spec 082 (1.4): toda escritura que deja historial avisa a la agenda abierta,
    # después del commit y sin datos (``reservations.live``).
    mark_changed(session, res.tenant_id)
    session.add(
        ReservationEvent(
            tenant_id=res.tenant_id,
            reservation_id=res.id,
            kind=kind,
            actor_kind=actor.kind,
            actor_name=actor.name,
            data=data or {},
        )
    )


async def enqueue_message(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    kind: str,
    dedupe_key: str,
    reservation_id: uuid.UUID | None = None,
    offer_id: uuid.UUID | None = None,
    waitlist_id: uuid.UUID | None = None,
) -> None:
    """Lo que hay que decirle al cliente final. Una vez por clave (outbox)."""
    from sqlalchemy.dialects.postgresql import insert

    await session.execute(
        insert(ReservationOutbox)
        .values(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            reservation_id=reservation_id,
            offer_id=offer_id,
            waitlist_id=waitlist_id,
            kind=kind,
            dedupe_key=dedupe_key[:160],
        )
        .on_conflict_do_nothing(constraint="uq_reservation_outbox_dedupe")
    )


async def notify_business(
    session: AsyncSession, res: Reservation, kind: str, dedupe_key: str
) -> None:
    await push_events.enqueue(
        session,
        tenant_id=res.tenant_id,
        kind=kind,
        dedupe_key=dedupe_key,
        reservation_id=res.id,
    )


# ── reservas ────────────────────────────────────────────────────────────────


@dataclass
class NewBooking:
    day: date
    at: time
    origin: str  # agent | person | waitlist | walkin
    channel: str  # whatsapp | phone | in_person
    contact_name: str | None = None
    contact_phone: str | None = None
    party_size: int = 1
    staff_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None
    any_staff: bool = False
    note: str | None = None
    join_waitlist: bool = False
    notify: bool = True
    idempotency_key: str | None = None
    customer_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    status: str | None = None
    #: Las reglas del agente: antelación mínima y máxima, máximo por grupo.
    as_agent: bool = False
    extra_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    #: Spec 086 (2.4 a 2.6): quién escribió el teléfono de un contacto elegido
    #: (``customer_id``). La consola, que es la app también (``person``), y
    #: ``reservas.create`` (``agent``, 4.4): pide teléfono si el contacto no tiene
    #: (salvo en una llegada sin cita) y le guarda el escrito. El agente, antes de
    #: pedirlo, usa el de la última cita del contacto (``agent_known_phone``); y a
    #: un contacto con teléfono le ignora el escrito (``keep_typed_phone``). Sin
    #: esto (una oferta aceptada) el ``customer_id`` solo se comprueba.
    phone_by: PhoneBy | None = None
    #: Lo escribe ``create_booking``: el teléfono escrito es de otro contacto y
    #: quedó solo en la cita (2.6).
    phone_kept_on_booking: bool = False


async def _service(session: AsyncSession, service_id: uuid.UUID | None) -> ReservationService:
    if service_id is None:
        raise ReservationError(422, "service_required")
    svc = await session.get(ReservationService, service_id)
    if svc is None or svc.archived_at is not None:
        raise ReservationError(404, "not_found")
    return svc


def _agent_window(ctx: Ctx, start: datetime, now: datetime) -> None:
    s = ctx.settings
    if start < now + timedelta(minutes=s.agent_min_notice_minutes):
        raise ReservationError(409, "too_soon")
    if start > now + timedelta(days=s.agent_max_days_ahead):
        raise ReservationError(409, "too_far")


async def create_booking(
    session: AsyncSession, ctx: Ctx, req: NewBooking, *, actor: Actor, now: datetime
) -> tuple[Reservation, bool]:
    """Crea la reserva o devuelve la que ya creó esa clave. ``(reserva, repetida)``."""
    if req.idempotency_key:
        prior = await session.scalar(
            sa.select(Reservation).where(Reservation.idempotency_key == req.idempotency_key)
        )
        if prior is not None:
            # Una clave nunca entrega la reserva de otra persona (/cso CSO-001).
            if req.customer_id is not None and prior.customer_id != req.customer_id:
                raise ReservationError(409, "idempotency_conflict")
            return prior, True
    if ctx.hours is None:
        raise ReservationError(409, "hours_missing")
    walkin = req.origin == "walkin"
    start = ctx.at(req.day, req.at)
    if req.as_agent:
        _agent_window(ctx, start, now)
    # Spec 086: el contacto elegido se comprueba antes de tomar ningún candado ni
    # escribir nada; su teléfono se le guarda abajo, con la cita ya decidida.
    picked = await chosen_contact(session, ctx, req.customer_id) if req.customer_id else None
    reach: str | None = None
    typed = req.contact_phone
    if picked is not None and req.phone_by is not None:
        if req.phone_by == "agent" and phone_key(typed) is None:
            typed = await agent_known_phone(session, picked) or typed
        reach = await contact_reach(session, picked, typed, required=not walkin)

    res = Reservation(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        mode=ctx.mode,
        origin=req.origin,
        channel=req.channel,
        created_by_kind=actor.kind,
        created_by_name=actor.name,
        contact_name=(req.contact_name or "").strip()[:120] or None,
        contact_phone=(typed or "").strip()[:32] or None,
        note=(req.note or "").strip()[:500] or None,
        idempotency_key=req.idempotency_key,
        conversation_id=req.conversation_id,
        agent_id=req.agent_id,
        version=1,
    )
    if ctx.mode == "services":
        svc = await _service(session, req.service_id)
        able = await staff_for_service(session, svc)
        if not able:
            raise ReservationError(409, NO_STAFF)
        candidates = [s.id for s in able if req.staff_id is None or s.id == req.staff_id]
        if req.staff_id is not None and not candidates:
            raise ReservationError(404, "not_found")
        not_before = now + (
            timedelta(minutes=ctx.settings.agent_min_notice_minutes)
            if req.as_agent
            else timedelta()
        )
        chosen: uuid.UUID | None = None
        for staff_id in candidates:
            await lock(session, _staff_lock(ctx, staff_id))
            free = await services_free(
                session, ctx, day=req.day, service=svc, staff_ids=[staff_id], not_before=not_before
            )
            if staff_id in free.get(req.at.strftime("%H:%M"), []):
                chosen = staff_id
                break
        if chosen is None:
            raise ReservationError(409, "slot_taken", first_fit=None)
        res.staff_id = chosen
        res.service_id = svc.id
        res.service_name = svc.name
        res.price_minor = svc.price_minor
        res.currency = svc.currency
        res.party_size = 1
        res.any_staff = req.any_staff or req.staff_id is None
        res.starts_at = start
        res.ends_at = start + service_duration(svc)
    else:
        n = max(1, int(req.party_size))
        rules = capacity_rules(ctx)
        if req.as_agent and n > rules.max_party:
            raise ReservationError(409, "too_large", max_party=rules.max_party)
        await lock(session, _day_lock(ctx, req.day))
        day = await capacity_day(session, ctx, req.day)
        fit = engine.capacity_fit(
            day.slots, day.blocked, day.people, rules, start, n, now=now, walkin=walkin
        )
        if not fit.fits:
            nxt = engine.first_fit(
                day.slots, day.blocked, day.people, rules, n, now=now, after=start, walkin=walkin
            )
            raise ReservationError(
                409,
                "slot_taken",
                why=fit.why,
                first_fit={"date": req.day.isoformat(), "time": nxt.strftime("%H:%M")}
                if nxt
                else None,
            )
        res.party_size = n
        res.starts_at = start
        res.ends_at = start + rules.stay

    if picked is not None:
        res.customer_id = picked.id
        if req.phone_by is not None:
            phone, req.phone_kept_on_booking = await keep_typed_phone(
                session, picked, res.contact_phone, reach, by=req.phone_by
            )
            res.contact_phone = (phone or "")[:32] or None
        res.contact_name = res.contact_name or ((picked.name or "").strip()[:120] or None)
    else:
        res.customer_id = await contact_customer(
            session,
            ctx,
            res.contact_phone,
            res.contact_name,
            by_person=req.origin in {"person", "walkin"},
        )
    if walkin:
        res.status = "arrived"
        res.arrived_at = now
    elif req.status is not None:
        res.status = req.status
    elif req.origin == "agent" and ctx.settings.confirm_enabled:
        res.status = "pending"
    else:
        res.status = "confirmed"
    session.add(res)
    await session.flush()

    add_event(session, res, "created", actor, {"channel": res.channel, "origin": res.origin})
    for kind, data in req.extra_events:
        add_event(session, res, kind, actor, data)
    if req.join_waitlist and ctx.mode == "services" and ctx.settings.waitlist_enabled:
        res.wants_earlier = True
        session.add(
            ReservationWaitlist(
                tenant_id=ctx.tenant_id,
                mode="services",
                status="waiting",
                customer_id=res.customer_id,
                contact_name=res.contact_name,
                contact_phone=res.contact_phone,
                service_id=res.service_id,
                staff_id=None if res.any_staff else res.staff_id,
                reservation_id=res.id,
                joined_by_kind="agent" if actor.kind == "agent" else "person",
                joined_by_name=actor.name,
            )
        )
        add_event(session, res, "waitlist_joined", actor)
    if req.origin == "person" and req.notify and res.contact_phone:
        await enqueue_message(
            session,
            tenant_id=ctx.tenant_id,
            kind="confirmation",
            dedupe_key=f"confirmation:{res.id}",
            reservation_id=res.id,
        )
    if req.origin == "agent":
        await notify_business(
            session, res, "reservas.agent_change", f"reservas.agent_change:{res.id}:1"
        )
        # Spec 076 (requisito 5.1): the result goes to the client's Meta ads if
        # the number measures them. Inside a savepoint: it never costs a booking.
        await session.flush()
        await ad_conversions.measure(session, "created", res)
    await session.flush()
    return res, False


async def get_booking(
    session: AsyncSession, booking_id: uuid.UUID, *, lock: bool = False
) -> Reservation:
    """La reserva por id. ``lock``: bajo candado de fila y releída, para
    comprobar la versión (``If-Match``) contra lo que de verdad hay."""
    res = await session.get(
        Reservation, booking_id, with_for_update=lock or None, populate_existing=lock
    )
    if res is None:
        raise not_found()
    return res


async def _fresh(session: AsyncSession, res: Reservation) -> None:
    """Relee la fila bajo candado antes de escribir en ella. Entre la lectura y
    la escritura otra transacción pudo cambiarla (el cron que libera, otra
    persona); sin esto, la escritura la pisaba: una confirmación resucitaba una
    reserva ya liberada y su sitio, ya ofrecido. El cron coge las filas con
    ``SKIP LOCKED``, así que lo que la API tiene cogido lo deja para la pasada
    siguiente."""
    await session.refresh(res, with_for_update=True)


def check_version(res: Reservation, expected: int | None) -> None:
    if expected is not None and res.version != expected:
        raise ReservationError(412, "stale", version=res.version)


def _bump(res: Reservation) -> None:
    res.version = (res.version or 1) + 1


def _local_hm(ctx: Ctx, at: datetime) -> dict[str, str]:
    loc = ctx.local(at)
    return {"date": loc.date().isoformat(), "start": loc.strftime("%H:%M")}


#: Delante de ``external_event_id``: el evento de Google ya no es el de esta reserva y
#: la pasada siguiente lo borra de donde vive y escribe el nuevo
#: (``calendar_sync``). Sin el prefijo, una reserva movida seguía bloqueando su hora
#: antigua en Google y dejaba libre la nueva (R10.3).
EVENT_MOVED = "moved "


def _event_no_longer_matches(res: Reservation) -> None:
    if res.external_event_id and not res.external_event_id.startswith(EVENT_MOVED):
        res.external_event_id = f"{EVENT_MOVED}{res.external_event_id}"


async def move_booking(
    session: AsyncSession,
    ctx: Ctx,
    res: Reservation,
    *,
    day: date,
    at: time,
    staff_id: uuid.UUID | None,
    party_size: int | None,
    notify: bool,
    actor: Actor,
    now: datetime,
    as_agent: bool = False,
    event: str = "moved",
) -> Reservation:
    await _fresh(session, res)
    if "move" not in allowed_actions(ctx, res, now):
        raise ReservationError(409, "invalid_transition", status=res.status)
    start = ctx.at(day, at)
    if as_agent:
        _agent_window(ctx, start, now)
    before = _local_hm(ctx, res.starts_at)
    was = (res.staff_id, res.starts_at, res.ends_at)
    if res.mode == "services":
        svc = await _service(session, res.service_id)
        target = staff_id or res.staff_id
        assert target is not None
        await lock(session, _staff_lock(ctx, target))
        not_before = now + (
            timedelta(minutes=ctx.settings.agent_min_notice_minutes) if as_agent else timedelta()
        )
        free = await services_free(
            session,
            ctx,
            day=day,
            service=svc,
            staff_ids=[target],
            not_before=not_before,
            exclude=res.id,
        )
        if target not in free.get(at.strftime("%H:%M"), []):
            raise ReservationError(409, "slot_taken", first_fit=None)
        res.staff_id = target
        res.starts_at = start
        res.ends_at = start + service_duration(svc)
    else:
        n = party_size or res.party_size
        rules = capacity_rules(ctx)
        if as_agent and n > rules.max_party:
            raise ReservationError(409, "too_large", max_party=rules.max_party)
        await lock(session, _day_lock(ctx, day))
        cap = await capacity_day(session, ctx, day)
        fit = engine.capacity_fit(
            cap.slots, cap.blocked, cap.people, rules, start, n, now=now, exclude=res.id
        )
        if not fit.fits:
            nxt = engine.first_fit(
                cap.slots, cap.blocked, cap.people, rules, n, now=now, after=start, exclude=res.id
            )
            raise ReservationError(
                409,
                "slot_taken",
                why=fit.why,
                first_fit={"date": day.isoformat(), "time": nxt.strftime("%H:%M")} if nxt else None,
            )
        res.party_size = n
        res.starts_at = start
        res.ends_at = start + rules.stay
    if (res.staff_id, res.starts_at, res.ends_at) != was:
        _event_no_longer_matches(res)
    if res.status != "pending":
        res.status = "confirmed"
    _bump(res)
    notified = bool(notify and res.contact_phone)
    add_event(
        session,
        res,
        event,
        actor,
        {"from": before, "to": _local_hm(ctx, res.starts_at), "notified": notified},
    )
    if notified:
        await enqueue_message(
            session,
            tenant_id=ctx.tenant_id,
            kind="moved",
            dedupe_key=f"moved:{res.id}:{res.version}",
            reservation_id=res.id,
        )
    if actor.kind == "agent":
        await notify_business(
            session, res, "reservas.agent_change", f"reservas.agent_change:{res.id}:{res.version}"
        )
    await session.flush()
    return res


async def cancel_booking(
    session: AsyncSession,
    ctx: Ctx,
    res: Reservation,
    *,
    by: str,
    actor: Actor,
    now: datetime,
    notify: bool = True,
    cause: str | None = None,
    check_allowed: bool = True,
) -> Reservation:
    await _fresh(session, res)
    if check_allowed and "cancel" not in allowed_actions(ctx, res, now):
        raise ReservationError(409, "invalid_transition", status=res.status)
    res.status = "cancelled"
    res.cancelled_at = now
    res.cancelled_by = by
    res.cancel_cause = cause
    _bump(res)
    notified = bool(notify and res.contact_phone and by != "customer")
    add_event(session, res, "cancelled", actor, {"by": by, "cause": cause, "notified": notified})
    if notified:
        await enqueue_message(
            session,
            tenant_id=ctx.tenant_id,
            kind="cancelled",
            dedupe_key=f"cancelled:{res.id}",
            reservation_id=res.id,
        )
    # Quien quería adelantar esta cita ya no espera nada.
    await session.execute(
        sa.update(ReservationWaitlist)
        .where(
            ReservationWaitlist.reservation_id == res.id,
            ReservationWaitlist.status.in_(("waiting", "offered")),
        )
        .values(status="removed")
    )
    if by != "business" and ctx.today(now) == ctx.local(res.starts_at).date():
        await notify_business(
            session, res, "reservas.cancelled_today", f"reservas.cancelled_today:{res.id}"
        )
    # Spec 076 (requisito 5.3): if Meta counted this booking, it hears it was
    # cancelled — whoever cancelled it. Inside a savepoint, like the creation.
    await session.flush()
    await ad_conversions.measure(session, "cancelled", res)
    await session.flush()
    return res


# ── transiciones de estado ──────────────────────────────────────────────────


def allowed_actions(ctx: Ctx, res: Reservation, now: datetime) -> list[str]:
    """Las acciones que la API acepta ahora mismo (``Booking.allowed``)."""
    out: list[str] = []
    today = ctx.today(now) == ctx.local(res.starts_at).date()
    future = res.starts_at > now
    open_ = res.status in ("pending", "confirmed")
    if res.status == "pending" and future:
        out.append("confirm")
    if open_ and future and res.origin != "walkin":
        out.extend(["move", "cancel"])
    if (
        res.status == "pending"
        and future
        and res.contact_phone
        and (
            res.confirmation_requested_at is None
            or now - res.confirmation_requested_at >= ASK_AGAIN_AFTER
        )
    ):
        out.append("request_confirmation")
    if res.mode == "capacity" and open_ and today and now >= res.starts_at - ARRIVE_EARLY:
        out.append("arrive")
    if open_ and today and now >= res.starts_at:
        out.append("noshow")
    if res.status in ("arrived", "noshow") and today and res.origin != "walkin":
        out.append("undo")
    # Spec 064 (2.1, 2.3, 2.5): lo que el sistema cerró solo se puede corregir, y
    # volver atrás, durante 7 días. Solo en Servicios: en Aforo ``done`` llega
    # después de que alguien marcara «Llegó».
    if res.mode == "services" and res.ends_at <= now <= res.ends_at + CORRECTION_WINDOW:
        if res.status == "done":
            out.append("noshow")
        elif res.status == "noshow" and "undo" not in out:
            out.append("undo")
    return out


async def transition(
    session: AsyncSession,
    ctx: Ctx,
    res: Reservation,
    action: str,
    *,
    actor: Actor,
    now: datetime,
) -> Reservation:
    await _fresh(session, res)
    if action not in allowed_actions(ctx, res, now):
        raise ReservationError(409, "invalid_transition", status=res.status)
    if action == "confirm":
        res.status = "confirmed"
        add_event(session, res, "confirmed", actor)
    elif action == "arrive":
        res.status = "arrived"
        res.arrived_at = now
        add_event(session, res, "arrived", actor)
    elif action == "noshow":
        res.status = "noshow"
        add_event(session, res, "noshow", actor)
    elif action == "undo":
        # Spec 064 (2.3): una cita de Servicios ya terminada vuelve a «Atendida»,
        # nunca a «Confirmada», y no espera al cron para cerrarse otra vez.
        over = res.mode == "services" and res.status == "noshow" and res.ends_at <= now
        res.status = "done" if over else "confirmed"
        res.arrived_at = None
        add_event(session, res, "undone", actor)
    elif action == "request_confirmation":
        res.confirmation_requested_at = now
        add_event(session, res, "confirmation_requested", actor)
        await enqueue_message(
            session,
            tenant_id=ctx.tenant_id,
            kind="ask_confirmation",
            dedupe_key=f"ask:{res.id}:{int(now.timestamp())}",
            reservation_id=res.id,
        )
    else:  # pragma: no cover - la lista de arriba es cerrada
        raise ReservationError(409, "invalid_transition", status=res.status)
    _bump(res)
    await session.flush()
    return res


def late_minutes(res: Reservation, now: datetime) -> int | None:
    if res.mode != "capacity" or res.status not in ("pending", "confirmed"):
        return None
    if res.starts_at + LATE_AFTER <= now < res.ends_at:
        return int((now - res.starts_at).total_seconds() // 60)
    return None


__all__ = [
    "CORRECTION_WINDOW",
    "EVENT_MOVED",
    "SYSTEM",
    "Actor",
    "CapacityDay",
    "Ctx",
    "NewBooking",
    "ReservationError",
    "add_event",
    "agent_known_phone",
    "allowed_actions",
    "cancel_booking",
    "capacity_day",
    "capacity_rules",
    "check_version",
    "chosen_contact",
    "contact_customer",
    "contact_reach",
    "create_booking",
    "enqueue_message",
    "get_booking",
    "keep_typed_phone",
    "late_minutes",
    "load_ctx",
    "lock",
    "move_booking",
    "not_found",
    "notify_business",
    "services_free",
    "staff_for_service",
    "transition",
]

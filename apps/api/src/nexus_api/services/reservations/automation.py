"""Reservas — lo que pasa solo (spec 043, Requisito 7).

Lo llaman los crons del worker (``reservations-cron``, ``reservation-offers-cron``
y ``reservation-outbox-cron``; ``contracts/worker-y-avisos.md``), siempre dentro
de la sesión **acotada al cliente** y con el ``now`` que les pasa el bucle: las
pruebas fijan el reloj. Aquí viven las reglas; en el worker, el bucle y el envío.

- **Pedir confirmación y recordar** a su hora (spec 091, research D11).
  Servicios: los dos avisos del negocio (``N h`` antes, horas reales) con su
  **franja sin avisos**, una sola vez por reserva, por aviso y por hora
  (``notice1:{id}:{epoch}``, ``notice2:{id}:{epoch}``). Aforo, como antes de la 091
  (5.13): uno, según ``confirm_when``, sin franja, una vez por reserva
  (``ask:{id}:auto``); solo la petición a mano y lo tarde lo frenan. ``notice_plan``
  decide cuándo sale cada uno y por qué no sale; los dos interruptores de siempre
  (``automatic_kind``), qué dice. Solo a quien tiene a quién escribirle. Cada
  decisión de no enviar queda en la cola (``skipped`` con su motivo), en el
  historial (``notice_skipped``) y en el log (``reservas.notice.skipped``). Lo que
  salió antes del despliegue (``ask:{id}:auto``, ``reminder:{id}``) cuenta como
  primer aviso.
- **Liberar** (Aforo): la que sigue sin confirmar 1 h antes **y a la que se le
  preguntó de verdad** (su petición salió). «Sin respuesta» exige una pregunta.
- **Terminar**: Servicios, ``pending``/``confirmed`` tras su fin; Aforo,
  ``arrived`` tras su estancia. La confirmada que nunca llegó no se toca.
- **Avisos al cliente final**: el texto y la plantilla de cada ``kind`` con sus
  variables (``nombre``, ``negocio``, ``cuando``, ``detalle``, ``minutos``) y la
  contabilidad de la fila del outbox: ``sent``, ``skipped`` con su razón (y
  ``notify_failed`` en el historial), reintentos con espera y tope de 3.

Cada transición automática **comprueba el estado dentro del candado**
(``FOR UPDATE SKIP LOCKED``): lo que otra transacción tiene cogido se deja para
la próxima pasada.

Un aviso llega tarde (``on_time``) si pasaron 15 min de su hora o, en Servicios, ya
es la franja sin avisos. Lo mira el cron al decidir y el remitente antes de cada
intento: ningún cambio de ajustes, cron parado ni reintento manda un aviso
atrasado o de noche (5.6, 5.14).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any, TypeVar

import sqlalchemy as sa
import structlog
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import (
    Conversation,
    Customer,
    Reservation,
    ReservationOffer,
    ReservationOfferCandidate,
    ReservationOutbox,
    ReservationService,
    ReservationSettings,
    ReservationStaff,
    ReservationWaitlist,
)
from nexus_api.db.models.reservation import LATE_AFTER, NOTICE_SKIP_REASONS, ReservationEvent
from nexus_api.services.business.clock import BusinessClock, load_clock, when_said
from nexus_api.services.contacts import whatsapp_phone
from nexus_api.services.reservations import waitlist
from nexus_api.services.reservations.core import (
    SYSTEM,
    Ctx,
    add_event,
    cancel_booking,
)
from nexus_api.services.reservations.templates import VARIABLES as TEMPLATE_CATALOG_VARIABLES

log = structlog.get_logger(__name__)
_T = TypeVar("_T")

#: Aforo con ``confirm_when = 24h``: 24 h antes. Y hasta dónde mira Aforo.
DAY_BEFORE = timedelta(hours=24)
#: Aforo ``3h``, y el suelo de ``same_day_12`` para lo que empieza temprano.
THREE_HOURS = timedelta(hours=3)
NOON = time(12, 0)
#: Aforo: «sin respuesta 1 h antes, se cancela».
RELEASE_BEFORE = timedelta(hours=1)
#: Reservas que una pasada mira como mucho por regla (las siguientes, en la
#: próxima pasada: cada minuto).
BATCH = 200
#: Spec 091 (5.5): a la cita le tiene que faltar al menos esto cuando sale un aviso.
MIN_LEAD = timedelta(hours=1)
#: Spec 091 (5.7): el primer aviso, movido al final de la franja, no sale a menos
#: de esto del segundo.
NEXT_TO_SECOND = timedelta(hours=2)
#: Spec 091 (5.8): una petición a mano desde esto antes de la hora del aviso (o
#: después) lo frena.
ASKED_BY_HAND_BEFORE = timedelta(hours=2)
#: Los eventos que cambian la hora de una reserva: moverla y aceptar un hueco de la
#: lista de espera (``move_booking(event="waitlist_accepted")``).
MOVE_EVENTS = ("moved", "waitlist_accepted")
#: Claves (o reservas) por consulta: el límite de parámetros de Postgres, lejos.
KEYS_PER_QUERY = 1000

#: La ventana de atención de WhatsApp: el cliente escribió en las últimas 24 h.
SERVICE_WINDOW = timedelta(hours=24)
OUTBOX_BATCH = 50
#: Espera antes del reintento n (1, 5, 15 min) y tope de intentos (data-model).
OUTBOX_BACKOFF: tuple[timedelta, ...] = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=15),
)
OUTBOX_MAX_ATTEMPTS = 3
TEMPLATE_LANGUAGE = "es"

#: Razones de ``skipped``. ``stale``: lo que se iba a decir ya no aplica (la
#: reserva se confirmó o se canceló antes de que saliera la pregunta); no es un
#: fallo de aviso y no deja ``notify_failed``. ``no_phone``: ni teléfono ni
#: contacto. ``no_channel``: el negocio no tiene un WhatsApp con el que escribir o,
#: desde la spec 086 (4.2), el contacto no tiene un WhatsApp al que escribirle (uno
#: de Instagram o Messenger sin teléfono).
SKIP_NO_PHONE = "no_phone"
SKIP_NO_TEMPLATE = "no_template"
SKIP_OPTED_OUT = "opted_out"
SKIP_NO_CHANNEL = "no_channel"
SKIP_STALE = "stale"
#: Spec 091 (5.14): un aviso que el remitente toma pasados sus 15 minutos o dentro
#: de la franja sin avisos. Es uno de ``NOTICE_SKIP_REASONS``: deja
#: ``notice_skipped``, no ``notify_failed``.
SKIP_LATE = "late"


# ── pedir confirmación y recordar ───────────────────────────────────────────


def automatic_kind(ctx: Ctx, res: Reservation) -> str | None:
    """``ask_confirmation``, ``reminder`` o nada. Si se pide confirmación, ese
    mensaje ya recuerda: no van los dos. Decide **qué** dice un aviso; cuándo sale,
    ``notice_plan`` (spec 091, 5.2)."""
    s = ctx.settings
    if s.confirm_enabled and res.status == "pending":
        return "ask_confirmation"
    if res.mode == "services" and s.reminder_enabled and res.status in ("pending", "confirmed"):
        return "reminder"
    return None


def automatic_key(kind: str, reservation_id: uuid.UUID) -> str:
    """La clave del aviso automático de antes de la spec 091 (uno por reserva y
    tipo). Aforo la sigue usando (5.13). En Servicios ya no se escribe: una fila con
    ella, en cualquier estado, cuenta como primer aviso hecho (5.12)."""
    if kind == "ask_confirmation":
        return f"ask:{reservation_id}:auto"
    return f"reminder:{reservation_id}"


def notice_key(notice: int, reservation_id: uuid.UUID, starts_at: datetime) -> str:
    """Servicios: una vez por reserva, por aviso y por hora (5.3, 5.9). Si la reserva
    se mueve, la hora nueva tiene sus propias claves."""
    return f"notice{notice}:{reservation_id}:{int(starts_at.timestamp())}"


# ── cuándo sale cada aviso (spec 091, research D11) ─────────────────────────


@dataclass(frozen=True)
class NoticePlan:
    """Un aviso de una reserva: su hora y, si no sale, por qué."""

    #: 1 o 2. En Aforo, siempre 1.
    notice: int
    #: ``starts_at - N h``, en horas reales (paso 1).
    due: datetime
    #: ``due`` o, si caía en la franja sin avisos, el final de la franja (paso 3).
    send_at: datetime
    #: ``None`` si sale; si no, uno de ``NOTICE_SKIP_REASONS``.
    why: str | None
    #: Cuándo se decide: a su hora o, si ya no cabe antes de la cita, 1 h antes de
    #: ella, mientras la reserva sigue viva y el historial puede decirlo.
    decide_at: datetime

    @property
    def will_send(self) -> bool:
        return self.why is None


@dataclass
class _Draft:
    notice: int
    due: datetime
    send_at: datetime
    #: Movido al final de la franja (paso 3).
    shifted: bool
    why: str | None = None


def in_quiet_window(at: datetime, clock: BusinessClock, settings: ReservationSettings) -> bool:
    """Dentro de la franja sin avisos del negocio. Con sus márgenes (de 18 a 23, de 5 a 11)
    siempre cruza la medianoche: ``hora >= desde o hora < hasta``, en horas en
    punto de su zona."""
    hour = clock.local(at).hour
    return hour >= settings.quiet_from_hour or hour < settings.quiet_until_hour


def _quiet_end(at: datetime, clock: BusinessClock, settings: ReservationSettings) -> datetime:
    """El final de la franja en la que cae ``at``: ese día si es de madrugada; el
    siguiente, si es de noche."""
    local = clock.local(at)
    day = local.date()
    if local.hour >= settings.quiet_until_hour:
        day += timedelta(days=1)
    end = datetime.combine(day, time(settings.quiet_until_hour), tzinfo=clock.zone)
    return end.astimezone(UTC)


def on_time(
    send_at: datetime, now: datetime, clock: BusinessClock, settings: ReservationSettings
) -> bool:
    """El paso 7: un aviso cuya hora ya llegó sale si no pasaron 15 min de ella y,
    en Servicios, si no es ya la franja sin avisos. ``send_at`` nunca cae en la
    franja, así que uno que llega a ella sin salir solo saldría a su final, horas
    tarde: no se espera. Antes de su hora no llega tarde. Lo usan el cron al decidir
    y el remitente antes de cada intento."""
    if now < send_at:
        return True
    if now > send_at + LATE_AFTER:
        return False
    return not (settings.mode == "services" and in_quiet_window(now, clock, settings))


def _capacity_due(settings: ReservationSettings, clock: BusinessClock, start: datetime) -> datetime:
    """Aforo, según ``confirm_when``: 24 h antes, 3 h antes, o el mismo día a las
    12:00 (3 h antes si empieza antes de las 15:00: no quedaría tiempo para
    responder antes de liberar)."""
    if settings.confirm_when == "3h":
        return start - THREE_HOURS
    if settings.confirm_when == "same_day_12":
        noon = datetime.combine(clock.local(start).date(), NOON, tzinfo=clock.zone)
        return min(noon.astimezone(UTC), start - THREE_HOURS)
    return start - DAY_BEFORE


def _notice_hours(settings: ReservationSettings) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    if settings.first_notice_enabled:
        out.append((1, settings.first_notice_hours))
    if settings.second_notice_enabled:
        out.append((2, settings.second_notice_hours))
    return out


def notice_plan(
    res: Reservation,
    settings: ReservationSettings,
    clock: BusinessClock,
    now: datetime,
    *,
    moved_at: datetime | None = None,
    asked_by_hand_at: datetime | None = None,
) -> tuple[NoticePlan, ...]:
    """Los avisos de ``res`` (research D11, pasos 1 a 7), puro.

    Servicios: los avisos encendidos del negocio, con su franja sin avisos.
    ``moved_at`` es la última vez que se movió (eventos ``MOVE_EVENTS``) y
    ``asked_by_hand_at``, la última petición de confirmación de una persona del
    equipo: los dos salen del historial.

    Aforo, como antes de la 091 salvo los pasos 6 y 7 (5.13): uno, el de
    ``confirm_when``, sin franja, y solo si la reserva ya estaba hecha a esa hora;
    si no, no hay aviso que decidir (ni fila ni historial). Moverla no cuenta.

    Lo que dice cada aviso no se decide aquí (``automatic_kind``)."""
    start = res.starts_at.astimezone(UTC)
    services = settings.mode == "services"
    if services:
        booked_at = res.created_at if moved_at is None else max(res.created_at, moved_at)
        dues = [(n, start - timedelta(hours=h)) for n, h in _notice_hours(settings)]
    else:
        capacity_due = _capacity_due(settings, clock, start)
        if res.created_at > capacity_due:
            return ()
        dues = [(1, capacity_due)]
    drafts: list[_Draft] = []
    for n, due in dues:
        # 3. La franja sin avisos (solo Servicios).
        shifted = services and in_quiet_window(due, clock, settings)
        draft = _Draft(n, due, _quiet_end(due, clock, settings) if shifted else due, shifted)
        if services:
            # 2. Hecha o movida después de su hora: quien reservó acaba de hablar con
            # el negocio. Se mide contra ``due``, no contra la hora movida.
            if booked_at > due:
                draft.why = "booked_after"
            # 4. Menos de 1 h a la cita cuando sale.
            elif start - draft.send_at < MIN_LEAD:
                draft.why = "night" if shifted else "under_one_hour"
        drafts.append(draft)

    def asked_by_hand(d: _Draft) -> bool:
        return asked_by_hand_at is not None and asked_by_hand_at >= d.send_at - ASKED_BY_HAND_BEFORE

    # 5. El primero, movido al final de la franja, pegado al segundo que sí sale.
    by_notice = {d.notice: d for d in drafts}
    first, second = by_notice.get(1), by_notice.get(2)
    if (
        first is not None
        and second is not None
        and first.shifted
        and first.why is None
        and second.why is None
        and not asked_by_hand(second)
        and second.send_at - first.send_at < NEXT_TO_SECOND
    ):
        first.why = "next_to_second"
    for d in drafts:
        # 6. El equipo ya lo pidió a mano (desde 2 h antes, o después).
        if d.why is None and asked_by_hand(d):
            d.why = "asked_by_hand"
        # 7. Su hora ya pasó: sale en sus 15 minutos y nunca dentro de la franja.
        if d.why is None and not on_time(d.send_at, now, clock, settings):
            d.why = "late"
    return tuple(
        NoticePlan(
            notice=d.notice,
            due=d.due,
            send_at=d.send_at,
            why=d.why,
            decide_at=min(d.send_at, start - MIN_LEAD),
        )
        for d in drafts
    )


async def enqueue_once(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    kind: str,
    dedupe_key: str,
    reservation_id: uuid.UUID | None = None,
    offer_id: uuid.UUID | None = None,
    waitlist_id: uuid.UUID | None = None,
    notice: int | None = None,
    for_starts_at: datetime | None = None,
    send_at: datetime | None = None,
    status: str = "pending",
    skip_reason: str | None = None,
) -> bool:
    """Como ``core.enqueue_message``, pero dice si la fila es nueva: el evento
    del historial va solo con la primera.

    Un aviso automático (spec 091) lleva ``notice``, ``for_starts_at`` y
    ``send_at``; una decisión de no enviarlo entra ya ``skipped`` con su
    ``skip_reason``: el remitente solo toma ``pending``, y la clave da la vez única."""
    inserted = await session.scalar(
        insert(ReservationOutbox)
        .values(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            reservation_id=reservation_id,
            offer_id=offer_id,
            waitlist_id=waitlist_id,
            kind=kind,
            dedupe_key=dedupe_key[:160],
            notice=notice,
            for_starts_at=for_starts_at,
            send_at=send_at,
            status=status,
            skip_reason=skip_reason,
        )
        .on_conflict_do_nothing(constraint="uq_reservation_outbox_dedupe")
        .returning(ReservationOutbox.id)
    )
    return inserted is not None


async def _lock(
    session: AsyncSession, reservation_id: uuid.UUID, statuses: tuple[str, ...]
) -> Reservation | None:
    """La reserva bajo candado, si sigue en uno de ``statuses``. Si otra
    transacción la tiene, ``None``: la próxima pasada la vuelve a mirar."""
    locked: Reservation | None = await session.scalar(
        sa.select(Reservation)
        .where(Reservation.id == reservation_id, Reservation.status.in_(statuses))
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    return locked


def _chunks(items: Sequence[_T], size: int = KEYS_PER_QUERY) -> Iterator[Sequence[_T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _keys_of(res: Reservation) -> tuple[str, ...]:
    """Las claves que pueden tener ya los avisos de ``res``: los dos de su hora y
    las dos sin hora (las de antes del despliegue; en Aforo, la suya)."""
    return (
        notice_key(1, res.id, res.starts_at),
        notice_key(2, res.id, res.starts_at),
        automatic_key("ask_confirmation", res.id),
        automatic_key("reminder", res.id),
    )


def _decided(res: Reservation, notice: int, taken: set[str]) -> bool:
    """Ese aviso ya tiene su fila. Lo que salió antes del despliegue cuenta como
    primer aviso, en cualquier estado (5.12); en Aforo, esa es su clave de siempre
    (5.13), así que movida no se vuelve a pedir."""
    if notice_key(notice, res.id, res.starts_at) in taken:
        return True
    return notice == 1 and bool(
        {automatic_key("ask_confirmation", res.id), automatic_key("reminder", res.id)} & taken
    )


async def _taken_keys(session: AsyncSession, candidates: Sequence[Reservation]) -> set[str]:
    keys = [k for res in candidates for k in _keys_of(res)]
    taken: set[str] = set()
    for chunk in _chunks(keys):
        taken.update(
            await session.scalars(
                sa.select(ReservationOutbox.dedupe_key).where(
                    ReservationOutbox.dedupe_key.in_(chunk)
                )
            )
        )
    return taken


async def _last_event(
    session: AsyncSession, ids: Sequence[uuid.UUID], *conditions: sa.ColumnElement[bool]
) -> dict[uuid.UUID, datetime]:
    """El último evento de cada reserva que cumple ``conditions`` (índice por
    reserva y fecha)."""
    out: dict[uuid.UUID, datetime] = {}
    for chunk in _chunks(ids):
        rows = await session.execute(
            sa.select(ReservationEvent.reservation_id, sa.func.max(ReservationEvent.created_at))
            .where(ReservationEvent.reservation_id.in_(chunk), *conditions)
            .group_by(ReservationEvent.reservation_id)
        )
        out.update({rid: at for rid, at in rows.tuples()})
    return out


def _history_notice(res: Reservation, notice: int | None) -> int | None:
    """Qué aviso dice el historial (5.10). Aforo tiene uno solo y su historial se lee
    como antes de la 091 (5.13): ninguno, y la consola dice «Aviso», no «Primer
    aviso»."""
    return notice if res.mode == "services" else None


def _notice_skipped(session: AsyncSession, res: Reservation, notice: int | None, why: str) -> None:
    """Un aviso que no sale, en el historial (5.10) y en el log: el negocio, la
    reserva, el aviso y el motivo. Nunca el teléfono, el nombre ni el texto."""
    add_event(
        session, res, "notice_skipped", SYSTEM, {"notice": _history_notice(res, notice), "why": why}
    )
    log.info(
        "reservas.notice.skipped",
        tenant_id=str(res.tenant_id),
        reservation_id=str(res.id),
        notice=notice,
        why=why,
    )


async def _decide(
    session: AsyncSession,
    ctx: Ctx,
    res: Reservation,
    plan: NoticePlan,
    kind: str,
    now: datetime,
) -> bool:
    """La fila del aviso: ``pending`` si sale, ``skipped`` con su motivo si no.
    Dice si se encoló un aviso que sale.

    Aforo, como antes de la 091 (5.13): la clave de siempre, una por reserva, así
    que movida no se vuelve a pedir. La fila lleva ``notice``, ``for_starts_at`` y
    ``send_at`` como en Servicios (0249 los quiere juntos, y ``send_at`` hace falta
    para llegar tarde, 5.14), pero su ``for_starts_at`` no la deja ``stale``: sale
    con la hora nueva (``_still_applies``)."""
    services = ctx.mode == "services"
    fresh = await enqueue_once(
        session,
        tenant_id=ctx.tenant_id,
        kind=kind,
        dedupe_key=(
            notice_key(plan.notice, res.id, res.starts_at)
            if services
            else automatic_key(kind, res.id)
        ),
        reservation_id=res.id,
        notice=plan.notice,
        for_starts_at=res.starts_at,
        send_at=plan.send_at,
        status="pending" if plan.will_send else "skipped",
        skip_reason=plan.why,
    )
    if not fresh:
        return False
    if plan.why is not None:
        _notice_skipped(session, res, plan.notice, plan.why)
        return False
    if kind == "ask_confirmation":
        res.confirmation_requested_at = now
        said = _history_notice(res, plan.notice)
        add_event(
            session,
            res,
            "confirmation_requested",
            SYSTEM,
            {"notice": said} if said is not None else None,
        )
    return True


async def request_confirmations(session: AsyncSession, ctx: Ctx, now: datetime) -> int:
    """(1) Decide los avisos cuya hora ya llegó: los encola (petición de
    confirmación o recordatorio) o deja escrito por qué no salen.

    Mira las reservas vivas de aquí a ``first_notice_hours`` (Aforo, 24 h), sin
    tope: las que ya tienen todo decidido no cuestan más que calcular su plan. La
    hora de cada aviso se recalcula en cada pasada con los ajustes de ahora: si el
    negocio mueve su franja, el aviso que espera se mueve con ella. Devuelve
    cuántos avisos encoló para salir."""
    s = ctx.settings
    horizon = timedelta(hours=s.first_notice_hours) if ctx.mode == "services" else DAY_BEFORE
    rows = await session.execute(
        sa.select(Reservation)
        .where(
            Reservation.status.in_(("pending", "confirmed")),
            Reservation.starts_at > now,
            Reservation.starts_at <= now + horizon,
            sa.or_(Reservation.contact_phone.is_not(None), Reservation.customer_id.is_not(None)),
        )
        .order_by(Reservation.starts_at)
        .execution_options(populate_existing=True)
    )
    candidates = list(rows.scalars().all())
    if not candidates:
        return 0
    clock = await load_clock(session)
    taken = await _taken_keys(session, candidates)
    # Las que tienen un aviso por decidir: su hora de decidir llegó y su clave no
    # tiene fila. Con los dos interruptores apagados no hay aviso que decidir.
    todo = [
        res
        for res in candidates
        if automatic_kind(ctx, res) is not None
        and any(
            now >= p.decide_at and not _decided(res, p.notice, taken)
            for p in notice_plan(res, s, clock, now)
        )
    ]
    if not todo:
        return 0
    ids = [res.id for res in todo]
    moved = await _last_event(session, ids, ReservationEvent.kind.in_(MOVE_EVENTS))
    asked = await _last_event(
        session,
        ids,
        ReservationEvent.kind == "confirmation_requested",
        ReservationEvent.actor_kind == "person",
    )
    queued = 0
    for res in todo:
        locked = await _lock(session, res.id, ("pending", "confirmed"))
        if locked is None:
            continue
        kind = automatic_kind(ctx, locked)
        if kind is None:
            continue
        plans = notice_plan(
            locked,
            s,
            clock,
            now,
            moved_at=moved.get(locked.id),
            asked_by_hand_at=asked.get(locked.id),
        )
        for plan in plans:
            if now < plan.decide_at or _decided(locked, plan.notice, taken):
                continue
            if await _decide(session, ctx, locked, plan, kind, now):
                queued += 1
    return queued


# ── liberar (Aforo) ─────────────────────────────────────────────────────────


async def release_unconfirmed(session: AsyncSession, ctx: Ctx, now: datetime) -> int:
    """(2) Aforo: cancela (fuente ``system``) la que sigue sin confirmar 1 h
    antes, si «liberar» está encendido y la pregunta le llegó a salir."""
    if ctx.mode != "capacity" or not ctx.settings.release_unconfirmed:
        return 0
    asked = (
        sa.select(ReservationOutbox.id)
        .where(
            ReservationOutbox.reservation_id == Reservation.id,
            ReservationOutbox.kind == "ask_confirmation",
            ReservationOutbox.status == "sent",
        )
        .exists()
    )
    rows = await session.execute(
        sa.select(Reservation)
        .where(
            Reservation.mode == "capacity",
            Reservation.status == "pending",
            Reservation.starts_at > now,
            Reservation.starts_at <= now + RELEASE_BEFORE,
            asked,
        )
        .order_by(Reservation.starts_at)
        .limit(BATCH)
        .with_for_update(skip_locked=True, of=Reservation)
        .execution_options(populate_existing=True)
    )
    released = 0
    for res in rows.scalars():
        await cancel_booking(
            session,
            ctx,
            res,
            by="system",
            actor=SYSTEM,
            now=now,
            notify=True,
            cause="release_unconfirmed",
            check_allowed=False,
        )
        add_event(session, res, "released", SYSTEM)
        released += 1
    return released


# ── terminar ────────────────────────────────────────────────────────────────


async def mark_done(session: AsyncSession, now: datetime) -> int:
    """(3) Servicios: ``pending``/``confirmed`` tras su fin. Aforo: ``arrived``
    tras su estancia. Cada una con su versión nueva y su evento."""
    rows = await session.execute(
        sa.select(Reservation)
        .where(
            Reservation.starts_at < now,
            Reservation.ends_at <= now,
            sa.or_(
                sa.and_(
                    Reservation.mode == "services",
                    Reservation.status.in_(("pending", "confirmed")),
                ),
                sa.and_(Reservation.mode == "capacity", Reservation.status == "arrived"),
            ),
        )
        .order_by(Reservation.ends_at)
        .limit(BATCH)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    done = 0
    for res in rows.scalars():
        res.status = "done"
        res.version = (res.version or 1) + 1
        add_event(session, res, "done", SYSTEM)
        done += 1
    return done


# ── ofertas de Aforo ────────────────────────────────────────────────────────


async def open_capacity_offers(session: AsyncSession, ctx: Ctx, now: datetime) -> int:
    """(5) Aforo: hoy y mañana, una oferta en cada franja donde alguien de la
    lista ya cabe (``waitlist.open_capacity`` decide; aquí solo se evita mirar
    días sin nadie esperando)."""
    if ctx.mode != "capacity" or not ctx.settings.waitlist_enabled:
        return 0
    today = ctx.today(now)
    opened = 0
    for day in (today, today + timedelta(days=1)):
        someone = await session.scalar(
            sa.select(ReservationWaitlist.id)
            .where(
                ReservationWaitlist.mode == "capacity",
                ReservationWaitlist.status == "waiting",
                ReservationWaitlist.desired_day == day,
            )
            .limit(1)
        )
        if someone is None:
            continue
        opened += len(await waitlist.open_capacity(session, ctx, day=day, now=now))
    return opened


@dataclass
class Tick:
    """Lo que hizo una pasada de ``reservations-cron`` en un cliente."""

    asked: int = 0
    released: int = 0
    done: int = 0
    expired: int = 0
    offers: int = 0

    def as_log(self) -> dict[str, int]:
        return {
            "asked": self.asked,
            "released": self.released,
            "done": self.done,
            "expired": self.expired,
            "offers": self.offers,
        }


async def tick(session: AsyncSession, ctx: Ctx, now: datetime, *, offers: bool = True) -> Tick:
    """Una pasada de ``reservations-cron`` en un cliente. ``offers`` = el
    cliente tiene el módulo: sin él, Reservas deja de ofrecer huecos (spec,
    «Desactivar el módulo»), pero lo comprometido sigue (recordatorios,
    liberar, terminar, caducar)."""
    out = Tick()
    out.released = await release_unconfirmed(session, ctx, now)
    out.asked = await request_confirmations(session, ctx, now)
    out.done = await mark_done(session, now)
    out.expired = await waitlist.expire(session, ctx, now)
    if offers:
        # Incluye el sitio que acaba de liberar (2): siempre es de hoy o de
        # mañana.
        out.offers = await open_capacity_offers(session, ctx, now)
    await session.flush()
    return out


# ── avisos al cliente final ─────────────────────────────────────────────────

#: La plantilla de cada aviso fuera de la ventana de 24 h. ``offer_lost`` no
#: tiene: va en la ventana (la persona acaba de escribir).
TEMPLATES: dict[str, str | None] = {
    "confirmation": "reserva_confirmada",
    "ask_confirmation": "reserva_pide_confirmacion",
    "reminder": "reserva_recordatorio",
    "moved": "reserva_cambiada",
    "cancelled": "reserva_cancelada",
    "offer": "reserva_hueco_libre",
    "offer_won": "reserva_confirmada",
    "offer_lost": None,
}
#: Las variables (BODY, con nombre) de cada plantilla: las de su texto, en su
#: orden. Salen del catálogo (``templates.py``, requisito 15.8): lo que se manda
#: con una plantilla es lo que se le pidió a Meta, ni una más ni una menos.
TEMPLATE_VARIABLES: Mapping[str, tuple[str, ...]] = TEMPLATE_CATALOG_VARIABLES
#: El mismo mensaje como texto, para dentro de la ventana: el texto de partida
#: de cada plantilla (``contracts/worker-y-avisos.md``; lo comprueba
#: ``tests/unit/test_reservations_templates_catalog.py``).
TEXTS: dict[str, str] = {
    "confirmation": (
        "Hola, {nombre}. Tu reserva en {negocio} quedó para {cuando} ({detalle}). "
        "Si necesitas cambiarla, escríbenos por aquí."
    ),
    "ask_confirmation": (
        "Hola, {nombre}. Te esperamos {cuando} en {negocio} ({detalle}). "
        "¿Nos confirmas que vienes? Responde SÍ o NO."
    ),
    "reminder": (
        "Hola, {nombre}. Te escribimos para recordarte tu reserva {cuando} en {negocio} "
        "({detalle}). Si no puedes venir, avísanos por aquí y la cambiamos."
    ),
    "moved": (
        "Hola, {nombre}. Te avisamos de que tu reserva en {negocio} cambió: ahora es "
        "{cuando} ({detalle}). Si esa hora no te viene bien, escríbenos por aquí."
    ),
    "cancelled": (
        "Hola, {nombre}. Tu reserva en {negocio} para {cuando} quedó cancelada. "
        "Si quieres otra hora, escríbenos por aquí."
    ),
    "offer": (
        "Hola, {nombre}. Mensaje automático de {negocio}: se liberó un hueco {cuando} "
        "({detalle}). ¿Lo quieres? Responde SÍ en los próximos {minutos} minutos y te "
        "lo reservamos."
    ),
    "offer_won": (
        "Hola, {nombre}. Tu reserva en {negocio} quedó para {cuando} ({detalle}). "
        "Si necesitas cambiarla, escríbenos por aquí."
    ),
    "offer_lost": (
        "Hola, {nombre}. El hueco de {cuando} ya lo tomó otra persona. Sigues en la "
        "lista de espera de {negocio}: si se libera otro, te avisamos."
    ),
}

#: «4 personas» con la palabra de cada tipo de negocio (singular, plural).
PARTY_WORDS: dict[str, tuple[str, str]] = {
    "restaurant": ("comensal", "comensales"),
    "bar": ("persona", "personas"),
    "classes": ("plaza", "plazas"),
    "tours": ("plaza", "plazas"),
    "rooms": ("persona", "personas"),
    "spa": ("plaza", "plazas"),
}


def when_text(clock: BusinessClock, at: datetime, *, now: datetime) -> str:
    """«hoy a las 4:00 p. m.», «mañana a las 16:00», «el viernes 4 a las…»: en la
    zona y el formato del negocio, con el día de ``now``, el momento de enviar
    (spec 091, 4.2). En español siempre, como los textos y las plantillas de los
    avisos: un negocio de idioma inglés no dice «Te esperamos today at…»."""
    return when_said(at, now=now, zone=clock.zone, clock=clock.clock, language="es")


def party_text(ctx: Ctx, n: int) -> str:
    one, many = PARTY_WORDS.get(ctx.settings.capacity_kind or "", ("persona", "personas"))
    return f"{n} {one if n == 1 else many}"


def render_text(kind: str, variables: dict[str, str]) -> str:
    text = TEXTS[kind].format(**variables)
    # «de el jueves» → «del jueves» (solo en texto libre: «El hueco de {cuando}»).
    return text.replace(" de el ", " del ")


def window_open(conversation: Conversation | None, now: datetime) -> bool:
    """La ventana de atención de WhatsApp: el cliente escribió hace < 24 h."""
    if conversation is None or conversation.last_inbound_at is None:
        return False
    return now - conversation.last_inbound_at < SERVICE_WINDOW


@dataclass
class Notice:
    """Un aviso listo para salir (o la razón por la que no sale)."""

    kind: str
    template: str | None
    variables: dict[str, str]
    text: str
    reservation: Reservation | None
    #: Teléfono del destinatario en dígitos (el ``from`` de Meta), o ``None``.
    phone: str | None
    customer_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    stale: bool = False
    #: Spec 091 (5.6, 5.14): un aviso automático que ya no está a tiempo
    #: (``on_time``): no sale, con ``late``.
    late: bool = False
    data: dict[str, Any] = field(default_factory=dict)

    def template_body(self) -> dict[str, str]:
        if self.template is None:
            return {}
        return {k: self.variables[k] for k in TEMPLATE_VARIABLES[self.template]}


async def _detail(
    session: AsyncSession,
    ctx: Ctx,
    *,
    mode: str,
    service_name: str | None,
    service_id: uuid.UUID | None,
    staff_id: uuid.UUID | None,
    party: int,
) -> str:
    if mode != "services":
        return party_text(ctx, party)
    if service_name is None and service_id is not None:
        svc = await session.get(ReservationService, service_id)
        service_name = svc.name if svc is not None else None
    staff = await session.get(ReservationStaff, staff_id) if staff_id is not None else None
    if service_name and staff is not None:
        return f"{service_name} con {staff.name}"
    return service_name or (staff.name if staff is not None else "tu cita")


def _still_applies(
    row: ReservationOutbox,
    res: Reservation | None,
    offer: ReservationOffer | None,
    candidate: ReservationOfferCandidate | None,
    now: datetime,
) -> bool:
    """Lo encolado sigue siendo verdad: no se pregunta a quien ya confirmó ni se
    recuerda una reserva cancelada, ni se ofrece un hueco que ya no se ofrece. Un
    aviso decidido para otra hora de la reserva tampoco (spec 091, 5.9): no saldría
    el aviso de la hora vieja con el texto de la nueva. Eso, en Servicios: en Aforo
    la petición es una por reserva y sale con la hora nueva, como antes (5.13)."""
    if row.kind in ("offer_lost",):
        return True
    if row.kind == "offer":
        return (
            offer is not None
            and offer.status == "running"
            and candidate is not None
            and candidate.status == "waiting"
        )
    if res is None:
        return False
    if (
        res.mode == "services"
        and row.for_starts_at is not None
        and row.for_starts_at != res.starts_at
    ):
        return False
    if row.kind == "cancelled":
        return res.status == "cancelled"
    if row.kind == "ask_confirmation":
        return res.status == "pending" and res.starts_at > now
    if row.kind == "offer_won":
        return res.status in ("pending", "confirmed")
    return res.status in ("pending", "confirmed") and res.starts_at > now


async def compose(session: AsyncSession, ctx: Ctx, row: ReservationOutbox, now: datetime) -> Notice:
    """El aviso de una fila del outbox: a quién, qué y con qué plantilla."""
    res = (
        await session.get(Reservation, row.reservation_id)
        if row.reservation_id is not None
        else None
    )
    entry = (
        await session.get(ReservationWaitlist, row.waitlist_id)
        if row.waitlist_id is not None
        else None
    )
    offer = await session.get(ReservationOffer, row.offer_id) if row.offer_id is not None else None
    candidate = (
        await session.get(ReservationOfferCandidate, (row.offer_id, row.waitlist_id))
        if row.offer_id is not None and row.waitlist_id is not None
        else None
    )
    template = TEMPLATES.get(row.kind)
    stale = not _still_applies(row, res, offer, candidate, now)
    clock = await load_clock(session)
    # Spec 091 (paso 7): antes de cada intento, también de los reintentos. Una fila
    # sin ``notice`` (de antes del despliegue, o un aviso que no es de los
    # automáticos) no pasa por esta regla.
    late = (
        not stale
        and row.notice is not None
        and row.send_at is not None
        and not on_time(row.send_at, now, clock, ctx.settings)
    )

    name: str | None
    if res is not None:
        name, phone, customer_id = res.contact_name, res.contact_phone, res.customer_id
        at: datetime | None = res.starts_at
        detail = await _detail(
            session,
            ctx,
            mode=res.mode,
            service_name=res.service_name,
            service_id=res.service_id,
            staff_id=res.staff_id,
            party=res.party_size,
        )
    elif entry is not None:
        name, phone, customer_id = entry.contact_name, entry.contact_phone, entry.customer_id
        at = offer.starts_at if offer is not None else None
        detail = await _detail(
            session,
            ctx,
            mode=entry.mode,
            service_name=None,
            # Lo que la persona pidió, en el hueco (y con quien) que se libera.
            service_id=entry.service_id or (offer.service_id if offer else None),
            staff_id=offer.staff_id if offer is not None else entry.staff_id,
            party=entry.party_size,
        )
    else:
        name = phone = None
        customer_id = None
        at = None
        detail = ""
        stale = True
    variables = {
        "nombre": (name or "").strip() or "cliente",
        "negocio": ctx.business_name,
        # Spec 091 (4.2): «hoy» y «mañana» se cuentan desde el envío, no desde
        # cuando se encoló; el reloj, el del negocio de la sesión.
        "cuando": when_text(clock, at, now=now) if at is not None else "",
        "detalle": detail,
        "minutos": str(offer.window_minutes) if offer is not None else "",
    }
    # Spec 086 (R3): el teléfono de la cita; si no, el del contacto, con la regla
    # única. Nunca el id de Meta de Instagram o Messenger, ni un BSUID: tampoco el
    # que una cita del agente de antes guardó como teléfono de la cita.
    customer = await session.get(Customer, customer_id) if customer_id is not None else None
    digits = await whatsapp_phone(session, customer, phone)
    return Notice(
        kind=row.kind,
        template=template,
        variables=variables,
        text=render_text(row.kind, variables) if not stale else "",
        reservation=res,
        phone=digits,
        customer_id=customer_id,
        conversation_id=res.conversation_id if res is not None else None,
        stale=stale,
        late=late,
    )


async def due_outbox(
    session: AsyncSession, now: datetime, *, limit: int = OUTBOX_BATCH
) -> list[ReservationOutbox]:
    """Lo pendiente que ya toca, bajo candado (``SKIP LOCKED``: dos réplicas no
    mandan la misma fila)."""
    rows = await session.execute(
        sa.select(ReservationOutbox)
        .where(ReservationOutbox.status == "pending", ReservationOutbox.next_attempt_at <= now)
        .order_by(ReservationOutbox.next_attempt_at, ReservationOutbox.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


def mark_sent(
    session: AsyncSession,
    row: ReservationOutbox,
    notice: Notice,
    *,
    message_id: uuid.UUID,
    via: str,
) -> None:
    row.status = "sent"
    row.message_id = message_id
    row.attempts = (row.attempts or 0) + 1
    row.last_error = None
    if notice.reservation is not None:
        kind = "reminder_sent" if row.kind == "reminder" else "notified"
        data: dict[str, Any] = {"kind": row.kind, "via": via}
        said = _history_notice(notice.reservation, row.notice)
        if said is not None:
            # Spec 091 (5.10): el historial dice qué aviso salió (en Servicios).
            data["notice"] = said
        add_event(session, notice.reservation, kind, SYSTEM, data)


def mark_skipped(
    session: AsyncSession,
    row: ReservationOutbox,
    reason: str,
    reservation: Reservation | None,
) -> None:
    """No sale, y la reserva lo dice en su historial: nunca se da por avisado a
    quien no lo fue. ``stale`` no es un fallo y no deja evento. Los motivos de la
    spec 091 (``NOTICE_SKIP_REASONS``) son decisiones, no fallos: dejan
    ``notice_skipped`` y su log; los de antes (sin teléfono, sin plantilla, con la
    baja), ``notify_failed``. ``attempts`` y ``last_error`` no se tocan: un
    reintento que llega tarde guarda el error que lo hizo reintentar."""
    row.status = "skipped"
    row.skip_reason = reason
    if reason == SKIP_STALE or reservation is None:
        return
    if reason in NOTICE_SKIP_REASONS:
        _notice_skipped(session, reservation, row.notice, reason)
        return
    add_event(session, reservation, "notify_failed", SYSTEM, {"kind": row.kind, "why": reason})


def error_text(exc: BaseException, limit: int = 300) -> str:
    """El error para el log y la fila, sin datos de nadie. El de SQLAlchemy lleva
    la sentencia y sus parámetros (teléfonos, nombres): de ese, solo los tipos."""
    if isinstance(exc, StatementError):
        orig = type(exc.orig).__name__ if exc.orig is not None else "-"
        return f"{type(exc).__name__}: {orig}"[:limit]
    return f"{type(exc).__name__}: {exc}"[:limit]


async def mark_error(
    session: AsyncSession, row: ReservationOutbox, error: BaseException, now: datetime
) -> None:
    """Un error al preparar el envío: reintento con espera; al tercero, ``failed``
    y ``notify_failed`` en el historial. Nunca se reintenta para siempre."""
    row.attempts = (row.attempts or 0) + 1
    row.last_error = error_text(error)
    if row.attempts >= OUTBOX_MAX_ATTEMPTS:
        row.status = "failed"
        if row.reservation_id is not None:
            res = await session.get(Reservation, row.reservation_id)
            if res is not None:
                add_event(
                    session, res, "notify_failed", SYSTEM, {"kind": row.kind, "why": "send_failed"}
                )
        return
    row.next_attempt_at = now + OUTBOX_BACKOFF[min(row.attempts, len(OUTBOX_BACKOFF)) - 1]


__all__ = [
    "OUTBOX_BACKOFF",
    "OUTBOX_MAX_ATTEMPTS",
    "SKIP_LATE",
    "SKIP_NO_CHANNEL",
    "SKIP_NO_PHONE",
    "SKIP_NO_TEMPLATE",
    "SKIP_OPTED_OUT",
    "SKIP_STALE",
    "TEMPLATES",
    "TEMPLATE_LANGUAGE",
    "TEMPLATE_VARIABLES",
    "TEXTS",
    "Notice",
    "NoticePlan",
    "Tick",
    "automatic_key",
    "automatic_kind",
    "compose",
    "due_outbox",
    "enqueue_once",
    "error_text",
    "in_quiet_window",
    "mark_done",
    "mark_error",
    "mark_sent",
    "mark_skipped",
    "notice_key",
    "notice_plan",
    "on_time",
    "open_capacity_offers",
    "party_text",
    "release_unconfirmed",
    "render_text",
    "request_confirmations",
    "tick",
    "when_text",
    "window_open",
]

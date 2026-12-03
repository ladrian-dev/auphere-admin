"""booking.* — relational facade over the appointments table.

Every booking mutation persists in the local ``appointments`` table and
``external_ref`` stays ``NULL``: there is no upstream delegate.

Spec 048 retired it. ``appointments`` is an agenda the business does not see;
new agents book with ``reservas.*`` and «Pasar a Reservas» moves a client and
its future appointments over. These tools run only for the versions that
still name them, until the final removal (spec 048, requisito 5).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from nexus_api.core.tenant_context import get_current_customer, require_current_tenant
from nexus_api.db.models import (
    Appointment,
    AppointmentStatus,
    Conversation,
)
from nexus_api.services.business import services_catalog
from nexus_api.services.business.clock import BusinessClock, load_clock
from nexus_api.services.reception import agent_for_conversation
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_mcp._customer import current_customer_or_refuse
from nexus_mcp._db import tool_session
from nexus_mcp.base import InputModel, OutputModel, ToolBase, ToolError
from nexus_mcp.servers.booking.availability import find_free_slots
from nexus_mcp.servers.booking.schemas import (
    AppointmentBrief,
    AvailableSlot,
    CancelAppointmentInput,
    CancelAppointmentOutput,
    CheckAvailabilityInput,
    CheckAvailabilityOutput,
    CreateAppointmentInput,
    CreateAppointmentOutput,
    GetAppointmentsInput,
    GetAppointmentsOutput,
    ModifyAppointmentInput,
    ModifyAppointmentOutput,
)
from nexus_mcp.servers.reservas.said import day_bounds, in_zone, said_at

log = structlog.get_logger(__name__)


def _to_brief(a: Appointment, clock: BusinessClock) -> AppointmentBrief:
    """Spec 091 (3.3): the instants in the business's zone, with their offset, and
    how the start is said; never UTC."""
    return AppointmentBrief(
        appointment_id=a.id,
        starts_at=clock.local(a.starts_at),
        ends_at=clock.local(a.ends_at),
        start_said=said_at(clock, a.starts_at),
        service_name=a.service_name,
        barber_id=a.barber_id,
        status=a.status.value,
        price_cents=a.price_cents,
        currency=a.currency,
    )


# ── de quién es este turno ───────────────────────────────────────────────────
#
# La agenda tiene dos ejes: el negocio y la persona. La RLS cubre el primero;
# el segundo, `nexus_mcp/_customer.py`. Ver `tests/isolation/test_35_*`.
#
# Y un tercero desde la spec 047 (requisito 11.4, garantía 9): un servicio del
# catálogo de la ficha que el agente del turno no ofrece no se busca ni se
# reserva. El agente es el que contesta en la conversación de la persona —el
# del número o, si Recepción la derivó, el de destino— (``agent_for_conversation``),
# nunca un argumento del modelo. Un nombre que no está
# en el catálogo (las citas de antes, de texto libre) sigue como siempre.


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


async def _sibling_service(session: AsyncSession, service_name: str) -> bool:
    """¿Es ``service_name`` un servicio del negocio que este agente no ofrece?"""
    catalog = [
        s for s in await services_catalog.list_services(session) if _same_name(s.name, service_name)
    ]
    if not catalog:
        return False
    agent_id = None
    customer_id = get_current_customer()
    if customer_id is not None:
        conv = await session.scalar(
            select(Conversation)
            .where(Conversation.customer_id == customer_id)
            .order_by(Conversation.last_message_at.desc().nulls_last())
            .limit(1)
        )
        # Spec 047 (requisito 53): el agente que contesta en la conversación,
        # el de destino si Recepción la derivó.
        if conv is not None:
            agent_id = await agent_for_conversation(session, conv)
    mine = {s.id for s in await services_catalog.services_for_agent(session, agent_id)}
    return not any(s.id in mine for s in catalog)


NOT_OFFERED = (
    "not_offered: you do not handle this service. Say so and hand the conversation "
    "to the team; do not offer times for it."
)


async def _own_appointment(
    session: AsyncSession, appointment_id: uuid.UUID, customer_id: uuid.UUID
) -> Appointment:
    """La cita de esta persona, o nada.

    Mismo mensaje para «no existe» y «es de otro»: distinguirlos confirmaría
    la existencia de una cita ajena a quien pregunta por su id.
    """
    appt = await session.get(Appointment, appointment_id)
    if appt is None or appt.customer_id != customer_id:
        raise ToolError(f"appointment {appointment_id} not found for this customer")
    return appt


def _agent_key(customer_id: uuid.UUID, key: str) -> str:
    """La clave que eligió el modelo, de esta persona.

    El modelo no conoce el id de la conversación, así que dos personas pueden
    mandar la misma clave («sabado-1000»). Sin esto, la segunda recibía la cita
    de la primera (/cso CSO-001, variante de `booking.*`). Cabe en la columna
    (120).
    """
    digest = hashlib.sha256(f"{customer_id}:{key}".encode()).hexdigest()
    return f"agent:{digest}"


def _replay(
    existing: Appointment, customer_id: uuid.UUID, clock: BusinessClock
) -> CreateAppointmentOutput:
    """La cita que ya creó esta clave, si es de esta persona.

    Con `_agent_key` dos personas no comparten clave; esto es la defensa por si
    una fila llega con la de otra: una clave nunca entrega la cita ajena.
    """
    if existing.customer_id != customer_id:
        raise ToolError("idempotency_conflict")
    return CreateAppointmentOutput(appointment=_to_brief(existing, clock), idempotent_replay=True)


# ── check_availability ───────────────────────────────────────────────────────


class CheckAvailability(ToolBase):
    name = "booking.check_availability"
    description = (
        "List free time slots on a given date for a service. Optionally restrict "
        "to a preferred barber. Returns slots aligned to 30-minute boundaries that "
        "fit the requested duration without colliding with existing appointments. "
        "Use the slots verbatim as the candidate times to offer the customer."
    )
    input_model = CheckAvailabilityInput
    output_model = CheckAvailabilityOutput
    side_effects = ("external_api",)

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, CheckAvailabilityInput)
        tenant_id = require_current_tenant()
        async with tool_session() as session:
            if await _sibling_service(session, payload.service_name):
                raise ToolError(NOT_OFFERED)
            clock = await load_clock(session)
            slots = await find_free_slots(
                session,
                tenant_id=tenant_id,
                on_date=payload.on_date,
                duration_min=payload.duration_min,
                barber_id=payload.barber_id,
            )
        # Spec 091 (3.3): the slots in the business's zone, never UTC.
        return CheckAvailabilityOutput(
            on_date=payload.on_date,
            service_name=payload.service_name,
            slots=[
                AvailableSlot(
                    starts_at=clock.local(s),
                    ends_at=clock.local(e),
                    start_said=said_at(clock, s),
                    barber_id=b,
                )
                for (s, e, b) in slots
            ],
        )


# ── create_appointment ───────────────────────────────────────────────────────


class CreateAppointment(ToolBase):
    name = "booking.create_appointment"
    description = (
        "Book an appointment for the person you are talking to. You cannot book "
        "on behalf of anyone else. Idempotent per person: a second call with the "
        "same ``idempotency_key`` returns their original row without creating a "
        "duplicate (required because the WhatsApp webhook may retry on transient "
        "errors). Derive a stable key from what is being booked — for example, "
        "``corte-2026-10-24T10:00``."
    )
    input_model = CreateAppointmentInput
    output_model = CreateAppointmentOutput
    side_effects = ("external_api", "mutates_db")

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, CreateAppointmentInput)
        tenant_id = require_current_tenant()
        customer_id = current_customer_or_refuse("reservar una cita")
        key = _agent_key(customer_id, payload.idempotency_key)

        async with tool_session() as session:
            # Spec 091 (3.4): a starts_at without offset is the business's hour.
            clock = await load_clock(session)
            starts_at = in_zone(payload.starts_at, clock)
            ends_at = starts_at + timedelta(minutes=payload.duration_min)
            # Idempotent path: replay if (tenant_id, key) is taken.
            stmt = select(Appointment).where(Appointment.idempotency_key == key)
            existing = (await session.execute(stmt)).scalar_one_or_none()
            if existing is not None:
                return _replay(existing, customer_id, clock)
            if await _sibling_service(session, payload.service_name):
                raise ToolError(NOT_OFFERED)

            row = Appointment(
                tenant_id=tenant_id,
                customer_id=customer_id,
                barber_id=payload.barber_id,
                service_name=payload.service_name,
                service_duration_min=payload.duration_min,
                starts_at=starts_at,
                ends_at=ends_at,
                price_cents=payload.price_cents,
                currency=payload.currency,
                status=AppointmentStatus.BOOKED,
                idempotency_key=key,
                external_ref=None,
                notes=payload.notes,
            )
            session.add(row)
            try:
                await session.flush()
            except IntegrityError:
                # Lost the race: a concurrent caller already inserted the
                # idempotent row. Re-select and return that one.
                await session.rollback()
                async with tool_session() as session2:
                    again = (
                        await session2.execute(
                            select(Appointment).where(Appointment.idempotency_key == key)
                        )
                    ).scalar_one_or_none()
                    if again is None:
                        raise ToolError(
                            "idempotency_key collision with no replay row — "
                            "transactional anomaly, refusing to retry"
                        ) from None
                    return _replay(again, customer_id, clock)
            await session.refresh(row)
            return CreateAppointmentOutput(
                appointment=_to_brief(row, clock), idempotent_replay=False
            )


# ── modify_appointment ───────────────────────────────────────────────────────


class ModifyAppointment(ToolBase):
    name = "booking.modify_appointment"
    description = (
        "Change time, duration, barber or service of an appointment belonging to "
        "the person you are talking to. All fields are optional — only the fields "
        "you pass are changed. Cancelled or completed appointments cannot be "
        "modified. An id that is not theirs reads as not found."
    )
    input_model = ModifyAppointmentInput
    output_model = ModifyAppointmentOutput
    side_effects = ("external_api", "mutates_db")

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, ModifyAppointmentInput)
        require_current_tenant()
        customer_id = current_customer_or_refuse("cambiar una cita")
        async with tool_session() as session:
            appt = await _own_appointment(session, payload.appointment_id, customer_id)
            if appt.status in (AppointmentStatus.CANCELLED, AppointmentStatus.COMPLETED):
                raise ToolError(f"appointment is {appt.status.value}; cannot be modified")
            clock = await load_clock(session)

            # No external delegate — local only. Agent should escalate
            # modify intents to the owner via operator.consult_owner per
            # ADR-018 when the booking originated outside our DB.
            changed = False
            if payload.new_starts_at is not None:
                # Spec 091 (3.4): without offset, the business's hour.
                appt.starts_at = in_zone(payload.new_starts_at, clock)
                changed = True
            if payload.new_duration_min is not None:
                appt.service_duration_min = payload.new_duration_min
                changed = True
            if (payload.new_starts_at is not None) or (payload.new_duration_min is not None):
                appt.ends_at = appt.starts_at + timedelta(minutes=appt.service_duration_min)
                changed = True
            if payload.new_barber_id is not None:
                appt.barber_id = payload.new_barber_id
                changed = True
            if payload.new_service_name is not None:
                appt.service_name = payload.new_service_name
                changed = True

            if changed:
                await session.flush()
                await session.refresh(appt)

        return ModifyAppointmentOutput(
            appointment=_to_brief(appt, clock),
            status="modified" if changed else "no_changes",
        )


# ── cancel_appointment ───────────────────────────────────────────────────────


class CancelAppointment(ToolBase):
    name = "booking.cancel_appointment"
    description = (
        "Cancel an appointment belonging to the person you are talking to; an id "
        "that is not theirs reads as not found. Applies the fee from the tenant's "
        "policies if the appointment is within the no-fee window. Idempotent: "
        "cancelling an already-cancelled appointment is a no-op (returns same fee)."
    )
    input_model = CancelAppointmentInput
    output_model = CancelAppointmentOutput
    side_effects = ("external_api", "mutates_db")

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, CancelAppointmentInput)
        require_current_tenant()
        customer_id = current_customer_or_refuse("cancelar una cita")
        async with tool_session() as session:
            appt = await _own_appointment(session, payload.appointment_id, customer_id)

            now = datetime.now(UTC)
            hours_to = (appt.starts_at - now).total_seconds() / 3600.0
            # Block D placeholder policy: <24h = 50% fee, otherwise 0%.
            # The real policy will be read from agent_config.policies in
            # Block F (it's per-tenant). The schema is stable.
            fee_pct = 0 if hours_to >= 24 else 50

            # No external delegate — local only. Agent should escalate
            # cancel intents to the owner via operator.consult_owner per
            # ADR-018 when the booking originated outside our DB.
            if appt.status != AppointmentStatus.CANCELLED:
                appt.status = AppointmentStatus.CANCELLED
                appt.cancellation_fee_pct = fee_pct
                if payload.reason:
                    existing = appt.notes or ""
                    appt.notes = f"{existing}\n[cancel] {payload.reason}".strip()
                await session.flush()

        return CancelAppointmentOutput(
            appointment_id=appt.id,
            status="cancelled",
            fee_pct=appt.cancellation_fee_pct,
        )


# ── get_appointments ─────────────────────────────────────────────────────────


class GetAppointments(ToolBase):
    name = "booking.get_appointments"
    description = (
        "List the appointments of the person you are talking to — never anyone "
        "else's, and there is no way to ask for another customer's. Optionally "
        "restrict to a date range. Default returns the 20 most recent. Use "
        "``only_upcoming=true`` for their future appointments (most useful for "
        "reschedule and cancellation flows)."
    )
    input_model = GetAppointmentsInput
    output_model = GetAppointmentsOutput

    async def run(self, payload: InputModel) -> OutputModel:
        assert isinstance(payload, GetAppointmentsInput)
        customer_id = get_current_customer()
        if customer_id is None:
            # Sin cliente resuelto no hay nada que enseñar. Devolver la agenda
            # del negocio sería la respuesta equivocada — mismo criterio que
            # ``billing.get_my_debt``.
            return GetAppointmentsOutput(appointments=[])
        async with tool_session() as session:
            clock = await load_clock(session)
            stmt = select(Appointment).where(Appointment.customer_id == customer_id)
            if payload.only_upcoming:
                stmt = stmt.where(Appointment.starts_at >= datetime.now(UTC))
            else:
                # Spec 091 (3.5): the days are the business's, not UTC's.
                if payload.from_date is not None:
                    lo, _ = day_bounds(clock, payload.from_date, payload.from_date)
                    stmt = stmt.where(Appointment.starts_at >= lo)
                if payload.to_date is not None:
                    _, hi = day_bounds(clock, payload.to_date, payload.to_date)
                    stmt = stmt.where(Appointment.starts_at < hi)
            stmt = stmt.order_by(desc(Appointment.starts_at)).limit(payload.limit)
            rows = (await session.execute(stmt)).scalars().all()
            briefs = [_to_brief(r, clock) for r in rows]
        return GetAppointmentsOutput(appointments=briefs)


BOOKING_TOOLS: tuple[type[ToolBase], ...] = (
    CheckAvailability,
    CreateAppointment,
    ModifyAppointment,
    CancelAppointment,
    GetAppointments,
)

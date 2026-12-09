"""Modelos de ``/console/lite/reservas/*`` — spec 043, ``contracts/lite-api.md``.

Tipados a propósito: la app genera sus tipos del OpenAPI (spec 031, D14), así
que un campo que cambia aquí rompe su ``tsc``, no el teléfono de nadie.
"""

from __future__ import annotations

import uuid
from datetime import date as Date  # noqa: N812 - hay campos que se llaman «date»
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
)

from nexus_api.api.console.schemas_business_sections import (
    HoursOut,
    PriceIn,
    PriceOut,
    ShiftIn,
)
from nexus_api.services.business import rules
from nexus_api.services.business.profile import ClockFormat
from nexus_api.services.reservations.settings import (
    FIRST_NOTICE_HOURS,
    QUIET_FROM_HOURS,
    QUIET_UNTIL_HOURS,
    SECOND_NOTICE_HOURS,
)

Mode = Literal["services", "capacity"]
Status = Literal["pending", "confirmed", "arrived", "done", "noshow", "cancelled"]
Action = Literal["confirm", "move", "cancel", "request_confirmation", "arrive", "noshow", "undo"]
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
#: RFC 5321: una dirección cabe en 254 caracteres (spec 056, 11.3).
EMAIL_MAX = 254
Email = Annotated[EmailStr, StringConstraints(max_length=EMAIL_MAX)]

#: Spec 056 (5.2): lo que tiene código propio lo comprueba ``rules`` (``422
#: {code, field}``); el esquema solo lo publica en el OpenAPI, con sus valores.
CATEGORY_RULE: dict[str, Any] = {"maxLength": rules.CATEGORY_MAX}
DURATION_RULE: dict[str, Any] = {
    "minimum": rules.DURATION_MIN,
    "maximum": rules.DURATION_MAX,
    "multipleOf": rules.DURATION_STEP,
}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── ajustes ─────────────────────────────────────────────────────────────────


class RangeOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str


class WaitlistSettings(BaseModel):
    enabled: bool
    lead_minutes: int


class AgentSettings(BaseModel):
    min_notice_minutes: int
    max_days_ahead: int


class ConfirmationSettings(BaseModel):
    enabled: bool
    when: Literal["24h", "same_day_12", "3h"]


class CapacitySettings(BaseModel):
    seats: int
    stay_minutes: int
    max_party: int
    walkin_hold: int
    schedule: dict[str, Any]


class NoticeSettings(BaseModel):
    """Spec 091 (5.1): un aviso automático, en horas antes de la cita. ``min`` y
    ``max`` los da el servidor."""

    enabled: bool
    hours: int
    min: int
    max: int


class QuietSettings(BaseModel):
    """Spec 091 (5.1, 5.6): la franja sin avisos, en horas en punto de la zona del
    negocio, con sus márgenes. No tiene ``enabled``: no se apaga."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    from_: int = Field(alias="from")
    until: int
    from_min: int
    from_max: int
    until_min: int
    until_max: int


class NoticesSettings(BaseModel):
    # Sin «NoticesOut»: ya lo usa ``lite/phones.py``, y el OpenAPI renombraría el suyo.
    first: NoticeSettings
    second: NoticeSettings
    quiet: QuietSettings


class LocationRef(BaseModel):
    id: uuid.UUID
    name: str


class LocationHoursOut(BaseModel):
    location: LocationRef
    has_own_hours: bool
    #: «Así lo dirá el agente» de su horario propio; ``None`` si usa el del negocio.
    label: str | None


class SettingsOut(BaseModel):
    mode: Mode
    capacity_kind: str | None
    timezone: str
    #: Spec 091 (1.4, D7): el formato de hora efectivo del negocio (el elegido en la
    #: ficha o el de su país). La consola y la app pintan las horas con él.
    clock: ClockFormat
    currency: str
    #: Spec 055: si ``currency`` se sabe de verdad; si no, el modal pide elegirla.
    currency_set: bool = True
    #: La proyección de antes (``{"monday": [{"from", "to"}]}``): la leen la app y
    #: los días cerrados de la agenda.
    business_hours: dict[str, list[dict[str, str]]] | None
    business_hours_label: str | None
    #: Spec 056 (5.1): el horario de la ficha, el que se edita (revisión, layout y
    #: días con ``overnight``).
    hours: HoursOut
    #: Las sedes y si tienen horario propio: se enseña, no se edita desde aquí.
    location_hours: list[LocationHoursOut]
    hours_missing: bool
    slot_step_minutes: int
    waitlist: WaitlistSettings
    agent: AgentSettings
    confirmation: ConfirmationSettings
    reminder_enabled: bool
    release_unconfirmed: bool
    capacity: CapacitySettings | None
    #: Spec 091 (5.1): solo en Servicios. En Aforo la clave no aparece: Aforo
    #: elige sus avisos con ``confirmation.when`` (5.13).
    notices: NoticesSettings | None = None
    version: int
    #: Spec 100 (9.1): el calendario del centro, en los dos modos. En la consola del
    #: partner ``calendar_name`` va nulo (097, 11.3).
    center_calendar: CalendarStatus = Field(default_factory=lambda: CalendarStatus(status="none"))

    # Sin anotación de vuelta a propósito: así el esquema de serialización (el
    # OpenAPI que genera los tipos de la app) sigue siendo el de los campos. No
    # se usa ``Field(exclude_if=...)`` porque llegó en pydantic 2.12 y el suelo
    # del proyecto es 2.9.
    @model_serializer(mode="wrap")
    def _drop_absent_notices(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        data = handler(self)
        if self.notices is None:
            data.pop("notices", None)
        return data


def _range_rule(margins: tuple[int, int]) -> dict[str, Any]:
    """Como ``DURATION_RULE``: los márgenes los comprueba ``apply_patch`` (422
    ``{code, field, message}``); el esquema solo los publica."""
    return {"minimum": margins[0], "maximum": margins[1]}


class NoticePatchIn(_In):
    enabled: bool | None = None
    hours: int | None = None


class FirstNoticePatchIn(NoticePatchIn):
    hours: int | None = Field(default=None, json_schema_extra=_range_rule(FIRST_NOTICE_HOURS))


class SecondNoticePatchIn(NoticePatchIn):
    hours: int | None = Field(default=None, json_schema_extra=_range_rule(SECOND_NOTICE_HOURS))


class QuietPatchIn(_In):
    """Sin ``enabled``: la franja no se apaga (``extra="forbid"`` → 422)."""

    #: ``from`` llega a ``apply_patch`` con su nombre del JSON.
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    from_: int | None = Field(
        default=None, alias="from", json_schema_extra=_range_rule(QUIET_FROM_HOURS)
    )
    until: int | None = Field(default=None, json_schema_extra=_range_rule(QUIET_UNTIL_HOURS))


class NoticesPatchIn(_In):
    """Spec 091 (5.1): cada subcampo es opcional; se cambia solo lo que viene."""

    first: FirstNoticePatchIn | None = None
    second: SecondNoticePatchIn | None = None
    quiet: QuietPatchIn | None = None


class SettingsPatchIn(_In):
    waitlist: dict[str, Any] | None = None
    agent: dict[str, Any] | None = None
    confirmation: dict[str, Any] | None = None
    reminder_enabled: bool | None = None
    release_unconfirmed: bool | None = None
    slot_step_minutes: int | None = None
    capacity: dict[str, Any] | None = None
    notices: NoticesPatchIn | None = None


class BusinessHoursPatchIn(_In):
    """Spec 056 (5.3): solo los días tocados, con la revisión de la sección que se
    leyó. Los que no llegan se quedan como estaban."""

    revision: int = Field(ge=0)
    days: dict[str, list[ShiftIn]] = Field(max_length=7)


# ── equipo y servicios ──────────────────────────────────────────────────────


class CalendarLinkInfo(BaseModel):
    expires_at: datetime
    #: ``console:<correo>`` (el partner) o ``client:<correo>`` (el cliente).
    created_by: str


class CalendarStatus(BaseModel):
    """El calendario de un profesional. ``pending``: se pidió la autorización y no ha
    terminado. ``needs_calendar``: conectado y sin calendario que usar. ``needs_reauth``:
    hay que volver a conectar. ``account`` es la cuenta que quedó conectada. ``last_error``
    es un código nuestro (``connection``, ``auth``, ``calendar_gone``, ``read``, ``write``,
    ``calendar_in_use``, ``no_calendar``, ``new_account_refused``), nunca el texto del proveedor."""

    status: Literal["none", "pending", "connected", "needs_calendar", "needs_reauth", "error"]
    calendar_name: str | None = None
    account: str | None = None
    last_sync_at: datetime | None = None
    #: Hay horas suyas que bloquea el Google del negocio, hasta que conecte el suyo.
    business_busy: bool = False
    last_error: str | None = None
    #: Spec 097 (7.3): el enlace vivo que se le mandó, si lo hay: cuándo caduca y
    #: quién lo pidió. El token no se vuelve a enseñar.
    link: CalendarLinkInfo | None = None


class StaffOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str | None
    hours: dict[str, list[dict[str, str]]] | None
    effective_hours: dict[str, list[dict[str, str]]] | None
    position: int
    archived: bool
    calendar: CalendarStatus
    #: ``no_hours``: tiene horario propio y no trabaja ningún día (R14.3).
    warnings: list[Literal["no_hours"]] = []


class StaffListOut(BaseModel):
    items: list[StaffOut]


class StaffIn(_In):
    name: str = Field(min_length=1, max_length=120)
    email: Email | None = None
    hours: dict[str, Any] | None = None


class StaffPatchIn(_In):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    email: Email | None = None
    hours: dict[str, Any] | None = None
    position: int | None = Field(default=None, ge=0, le=1000)


class MoneyOut(BaseModel):
    amount_minor: int
    currency: str


class ServiceOut(BaseModel):
    id: uuid.UUID
    name: str
    #: Spec 055: lo que lo agrupa; ``None`` es sin categoría.
    category: str | None = None
    duration_minutes: int
    #: Spec 056 (5.2): el de la ficha, ``{kind}`` o ``{kind: "amount", amount_minor}``.
    #: «Gratis» es ``free``, no un importe nulo.
    price: PriceOut
    #: La moneda del importe (ISO 4217, unidades menores).
    currency: str
    staff: Literal["all", "some"]
    staff_ids: list[uuid.UUID]
    position: int
    archived: bool
    #: ``no_staff``: no lo hace nadie en activo. ``does_not_fit``: no cabe en el horario de
    #: quienes lo hacen (R14.1 y R14.2).
    warnings: list[Literal["no_staff", "does_not_fit"]] = []


class ServiceListOut(BaseModel):
    items: list[ServiceOut]


class ServiceIn(_In):
    name: str = Field(min_length=rules.NAME_MIN, max_length=rules.NAME_MAX)
    duration_minutes: int = Field(json_schema_extra=DURATION_RULE)
    price: PriceIn = Field(default_factory=lambda: PriceIn(kind="none"))
    staff_ids: list[uuid.UUID] | None = None
    #: Spec 055: solo se usa si el negocio aún no tiene moneda de precios.
    price_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    category: str | None = Field(default=None, json_schema_extra=CATEGORY_RULE)


class ServicePatchIn(_In):
    """Lo que no llega no cambia. ``name`` solo se acepta si es el que ya tiene:
    desde Reservas no se renombra (``422 rename_not_allowed``, spec 056 D5)."""

    name: str | None = Field(default=None, min_length=rules.NAME_MIN, max_length=rules.NAME_MAX)
    duration_minutes: int | None = Field(default=None, json_schema_extra=DURATION_RULE)
    price: PriceIn | None = None
    staff_ids: list[uuid.UUID] | None = None
    all_staff: bool | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    price_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    category: str | None = Field(default=None, json_schema_extra=CATEGORY_RULE)


# ── reservas ────────────────────────────────────────────────────────────────


class LocalSpan(BaseModel):
    date: Date
    start: str
    end: str


class RefOut(BaseModel):
    id: uuid.UUID
    name: str


class BookingServiceOut(BaseModel):
    id: uuid.UUID
    name: str
    duration_minutes: int


class ContactOut(BaseModel):
    name: str | None
    phone: str | None
    conversation_id: uuid.UUID | None


class CreatedByOut(BaseModel):
    kind: Literal["agent", "person", "system", "customer"]
    name: str | None


class CancelledOut(BaseModel):
    at: datetime | None
    by: Literal["customer", "business", "system"] | None
    cause: str | None


class ClashLocal(BaseModel):
    start: str
    end: str


class ClashOut(BaseModel):
    source: Literal["google"]
    local: ClashLocal


class BookingOut(BaseModel):
    id: uuid.UUID
    mode: Mode
    status: Status
    starts_at: datetime
    ends_at: datetime
    local: LocalSpan
    party_size: int
    staff: RefOut | None
    service: BookingServiceOut | None
    price: MoneyOut | None
    contact: ContactOut
    origin: Literal["agent", "person", "waitlist", "walkin"]
    channel: Literal["whatsapp", "phone", "in_person"]
    created_by: CreatedByOut
    created_at: datetime
    note: str | None
    arrived_at: datetime | None
    cancelled: CancelledOut | None
    wants_earlier: bool
    any_staff: bool
    late_minutes: int | None
    clash: ClashOut | None
    allowed: list[Action]
    version: int
    #: Spec 086 (2.6): el teléfono escrito para el contacto elegido es de otro
    #: contacto y quedó solo en esta cita. Solo en la respuesta de crearla.
    phone_kept_on_booking: bool = False


class EventActor(BaseModel):
    kind: Literal["agent", "person", "system", "customer"]
    name: str | None


class EventOut(BaseModel):
    kind: str
    at: datetime
    actor: EventActor
    data: dict[str, Any]


class BookingDetailOut(BookingOut):
    events: list[EventOut]


class BookingListOut(BaseModel):
    items: list[BookingOut]
    closed_days: list[Date]
    truncated: bool


class ContactIn(_In):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    #: Spec 086 (2.2): el contacto elegido, de los del cliente. Pide el módulo de
    #: Bandeja (si no, 403). Uno que no existe o no es del cliente: 404
    #: ``contact_not_found``. Sin teléfono al que escribirle ni uno escrito: 422
    #: ``phone_required``.
    customer_id: uuid.UUID | None = None


class NewBookingIn(_In):
    date: Date
    time: str = Field(pattern=HHMM)
    staff_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None
    party_size: int = Field(default=1, ge=1, le=1000)
    contact: ContactIn
    note: str | None = Field(default=None, max_length=500)
    join_waitlist: bool = False
    notify: bool = True


class MoveIn(_In):
    """Lo que no cambia, se omite (la fecha y la hora, también)."""

    date: Date | None = None
    time: str | None = Field(default=None, pattern=HHMM)
    staff_id: uuid.UUID | None = None
    party_size: int | None = Field(default=None, ge=1, le=1000)
    note: str | None = Field(default=None, max_length=500)
    notify: bool = True


class CancelIn(_In):
    notify: bool = True
    offer_slot: bool = False


class OfferRefOut(BaseModel):
    id: uuid.UUID
    candidates: int


class CancelledBookingOut(BookingOut):
    offer: OfferRefOut | None


class CancelPreviewOut(BaseModel):
    can_offer: bool
    candidates: int
    why_not: Literal["waitlist_off", "too_soon", "nobody_fits", "not_services"] | None


class WalkinIn(_In):
    party_size: int = Field(ge=1, le=1000)
    name: str | None = Field(default=None, max_length=120)
    #: Spec 086: el contacto elegido (como en ``ContactIn``) y un teléfono, los dos
    #: opcionales. Aquí el teléfono nunca es obligatorio: la persona ya está en el
    #: local (2.4).
    customer_id: uuid.UUID | None = None
    phone: str | None = Field(default=None, max_length=32)


# ── huecos, ocupación, resumen ──────────────────────────────────────────────


class SlotOut(BaseModel):
    time: str
    staff_ids: list[uuid.UUID] | None = None
    shift: str | None = None
    fits: bool | None = None
    left: int | None = None
    why: str | None = None


class SlotsOut(BaseModel):
    date: Date
    closed: bool
    slots: list[SlotOut]
    first_fit: str | None = None


class BlockRefOut(BaseModel):
    id: uuid.UUID
    label: str


class OccupancySlotOut(BaseModel):
    time: str
    shift: str | None
    present: int
    arriving: int
    arrived: int
    pending: int
    blocked: BlockRefOut | None
    past: bool


class OccupancyDayOut(BaseModel):
    date: Date
    closed: bool
    slots: list[OccupancySlotOut]


class OccupancyOut(BaseModel):
    seats: int
    walkin_hold: int
    stay_minutes: int
    days: list[OccupancyDayOut]


class SummaryTodayOut(BaseModel):
    date: Date
    bookings: int
    confirmed: int
    pending: int
    next_at: datetime | None
    people: int | None
    inside_now: int | None
    arriving_next_hour: int | None
    #: Aforo: el aforo del negocio («dentro ahora: N de 64»). Servicios: ``None``.
    seats: int | None


class SummaryWeekOut(BaseModel):
    occupancy_pct: float | None
    agent_share_pct: float | None


class SummaryMonthOut(BaseModel):
    noshow_pct: float | None
    recovered: int | None


class SummaryWaitlistOut(BaseModel):
    waiting: int


class SummaryOut(BaseModel):
    mode: Mode
    today: SummaryTodayOut
    week: SummaryWeekOut | None
    month: SummaryMonthOut | None
    waitlist: SummaryWaitlistOut
    clashes: int
    upcoming: list[BookingOut]
    errors: list[str]


# ── bloqueos ────────────────────────────────────────────────────────────────


class BlockOut(BaseModel):
    id: uuid.UUID
    date: Date
    from_: str = Field(alias="from")
    until: str
    label: str
    created_by_name: str | None

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class BlockListOut(BaseModel):
    items: list[BlockOut]


class BlockIn(_In):
    date: Date
    from_: str = Field(alias="from", pattern=HHMM)
    until: str = Field(pattern=HHMM)
    label: str = Field(min_length=1, max_length=120)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class BlockCreatedOut(BaseModel):
    block: BlockOut
    overlapping_bookings: int


# ── lista de espera y ofertas ───────────────────────────────────────────────


class DesiredOut(BaseModel):
    date: Date | None
    time: str | None
    until: Date | None


class JoinedOut(BaseModel):
    kind: Literal["agent", "person", "in_person"]
    name: str | None
    at: datetime


class EntryOfferOut(BaseModel):
    id: uuid.UUID
    deadline_at: datetime | None


class WaitlistEntryOut(BaseModel):
    id: uuid.UUID
    status: Literal["waiting", "offered", "accepted", "removed", "expired"]
    contact: ContactOut
    party_size: int
    desired: DesiredOut
    service: BookingServiceOut | None
    staff: RefOut | None
    booking_id: uuid.UUID | None
    booking_local: LocalSpan | None = None
    joined: JoinedOut
    fits_now: bool | None
    offer: EntryOfferOut | None
    #: Spec 086 (2.6): como en ``BookingOut``.
    phone_kept_on_booking: bool = False


class WaitlistOut(BaseModel):
    enabled: bool
    items: list[WaitlistEntryOut]


class WaitlistIn(_In):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    party_size: int = Field(default=1, ge=1, le=1000)
    date: Date | None = None
    time: str | None = Field(default=None, pattern=HHMM)
    in_person: bool = False
    service_id: uuid.UUID | None = None
    staff_id: uuid.UUID | None = None
    until: Date | None = None
    #: Spec 086 (2.2): el contacto elegido, como en ``ContactIn``.
    customer_id: uuid.UUID | None = None


class CandidateOut(BaseModel):
    position: int
    waitlist_id: uuid.UUID
    name: str | None
    status: str
    deadline_at: datetime | None
    answered_at: datetime | None


class OfferSlotOut(BaseModel):
    local: LocalSpan
    staff: RefOut | None
    service: RefOut | None
    seats: int | None


class OfferOut(BaseModel):
    id: uuid.UUID
    status: Literal["running", "filled", "empty", "stopped"]
    slot: OfferSlotOut
    cancelled_by_name: str | None
    window_minutes: int
    candidates: list[CandidateOut]
    filled_booking_id: uuid.UUID | None
    created_at: datetime


class OfferListOut(BaseModel):
    items: list[OfferOut]


# ── calendarios (P3) ────────────────────────────────────────────────────────


class CalendarItemOut(BaseModel):
    """Un calendario de la cuenta de ese profesional. ``used_by``: quién del negocio lo
    usa ya; un calendario, un profesional (R12.4)."""

    id: str
    name: str
    primary: bool = False
    used_by: str | None = None


class StaffCalendarsOut(BaseModel):
    calendars: list[CalendarItemOut]


class CenterCalendarsOut(BaseModel):
    """Spec 100 (5.3, 6.1): los calendarios de la cuenta del centro en los que se puede
    escribir; ``used_by``, el profesional que ya lo usa."""

    items: list[CalendarItemOut]


class CenterCalendarIn(_In):
    """``null`` desconecta el calendario del centro."""

    calendar_id: str | None = Field(default=None, max_length=255)


class CalendarConnectIn(_In):
    """``share``: el enlace es para enviárselo al profesional, que no vuelve a la consola."""

    share: bool = False


class CalendarLinkOut(BaseModel):
    redirect_url: str


class CalendarShareOut(BaseModel):
    """Spec 097 (7.1): el enlace para mandar al profesional. Se enseña una vez, a
    quien lo pidió: solo se guarda su huella."""

    url: str
    expires_at: datetime


class StaffCalendarIn(_In):
    calendar_id: str | None = Field(default=None, max_length=255)

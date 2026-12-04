"""Spec 091, T019 — los textos del backend dicen la hora como el negocio.

Cada texto en 12 h (Venezuela) y en 24 h (España, igual que hoy). Requisitos
1.4 y 4.1 a 4.4.

- **Avisos** (``automation.when_text`` y ``compose``): «hoy a las…», «mañana a
  las…» o «el viernes 4 a las…», con el día **del envío** en la zona del negocio
  (4.2). Siempre en español: los textos y las plantillas de los avisos lo son, así
  que un negocio de idioma inglés dice «hoy a las 4:00 p. m.», no «today at…».
- **Plantillas**: la muestra de ``{{cuando}}`` que va a Meta lleva el formato del
  negocio que la pide (4.4); los cuerpos aprobados no cambian y admiten las tres
  formas (4.3).
- **Push al dueño**: la hora del negocio, en el idioma del teléfono.
- **Auditoría**: la hora del negocio si quien la lee sabe de qué negocio es; sin
  él, como hoy.
- **Lo que viaja como dato** (``local.start``/``end`` de una reserva, el
  ``moved`` del historial, el choque con Google) sigue en ``HH:MM`` de 24 h
  (research D3): la consola y la app 1.3.1 lo leen como número.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from nexus_api.api.console import audit_words
from nexus_api.core.tenant_context import tenant_context, tenant_scoped_session
from nexus_api.db.models import (
    ClientPushEvent,
    Reservation,
    ReservationOutbox,
    ReservationSettings,
    Tenant,
)
from nexus_api.db.models.business import BusinessProfile
from nexus_api.services import push_fanout, push_texts
from nexus_api.services.business.clock import BusinessClock
from nexus_api.services.reservations import automation, calendar, core, templates, views
from nexus_api.services.reservations.settings import apply_defaults

GOLDENS: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "091_goldens_24h.json").read_text(
        encoding="utf-8"
    )
)

CARACAS = ZoneInfo("America/Caracas")
MADRID = ZoneInfo("Europe/Madrid")
VE = BusinessClock.of("America/Caracas", country="VE")
ES = BusinessClock.of("Europe/Madrid", country="ES")


def _local(zone: ZoneInfo, day: int, hh: int, mm: int = 0) -> datetime:
    """Un instante de diciembre de 2026 a esa hora del negocio. El 2 es miércoles."""
    return datetime(2026, 12, day, hh, mm, tzinfo=zone)


# ── automation.when_text ────────────────────────────────────────────────────

#: Enviado el miércoles 2 a las 9:00 del negocio.
CASES = [
    # (día, hh, mm, en 12 h (VE), en 24 h (ES))
    (2, 16, 0, "hoy a las 4:00 p. m.", "hoy a las 16:00"),
    (3, 13, 15, "mañana a la 1:15 p. m.", "mañana a las 13:15"),
    (4, 10, 0, "el viernes 4 a las 10:00 a. m.", "el viernes 4 a las 10:00"),
    (4, 0, 30, "el viernes 4 a las 12:30 a. m.", "el viernes 4 a las 00:30"),
    (4, 12, 0, "el viernes 4 a las 12:00 p. m.", "el viernes 4 a las 12:00"),
]


@pytest.mark.parametrize(("day", "hh", "mm", "twelve", "_"), CASES)
def test_when_text_in_12h(day: int, hh: int, mm: int, twelve: str, _: str) -> None:
    now = _local(CARACAS, 2, 9)
    assert automation.when_text(VE, _local(CARACAS, day, hh, mm), now=now) == twelve


@pytest.mark.parametrize(("day", "hh", "mm", "_", "twentyfour"), CASES)
def test_when_text_in_24h(day: int, hh: int, mm: int, _: str, twentyfour: str) -> None:
    now = _local(MADRID, 2, 9)
    assert automation.when_text(ES, _local(MADRID, day, hh, mm), now=now) == twentyfour


@pytest.mark.parametrize("g", GOLDENS["when_text"], ids=lambda g: f"{g['zone']}-{g['at']}")
@pytest.mark.parametrize("country", ["ES", None])
def test_when_text_in_24h_on_another_day_is_todays(g: dict[str, Any], country: str | None) -> None:
    """Una cita que no es hoy ni mañana se dice como antes de la 091, byte a byte."""
    at = datetime.fromisoformat(g["at"])
    clock = BusinessClock.of(g["zone"], country=country)
    assert automation.when_text(clock, at, now=at - timedelta(days=3)) == g["out"]


def test_today_and_tomorrow_are_cut_in_the_business_zone() -> None:
    """A las 21:00 de Caracas ya es mañana en UTC: el día es el del negocio."""
    now = _local(CARACAS, 2, 21)
    assert automation.when_text(VE, _local(CARACAS, 2, 22), now=now) == "hoy a las 10:00 p. m."
    assert automation.when_text(VE, _local(CARACAS, 3, 8), now=now) == "mañana a las 8:00 a. m."


@pytest.mark.parametrize(
    ("zone", "country", "out"),
    [
        ("America/New_York", "US", "hoy a las 4:00 p. m."),
        ("Europe/London", "GB", "hoy a las 16:00"),
    ],
)
def test_the_notice_is_spanish_even_for_an_english_business(
    zone: str, country: str, out: str
) -> None:
    """Los textos y las plantillas de los avisos son en español: «Te esperamos
    today at 4:00 PM en…» no se lee. El formato sí es el del negocio."""
    clock = BusinessClock.of(zone, country=country)
    assert clock.language == "en"
    tz = ZoneInfo(zone)
    now = datetime(2026, 12, 2, 9, tzinfo=tz)
    assert automation.when_text(clock, datetime(2026, 12, 2, 16, tzinfo=tz), now=now) == out


# ── automation.compose: el texto se escribe al enviar ───────────────────────


@dataclass
class _Session:
    """Lo que ``compose`` lee, sin base: ``get`` por modelo e id."""

    rows: dict[tuple[type, Any], Any] = field(default_factory=dict)

    async def get(self, model: type, key: Any, **_: Any) -> Any:
        return self.rows.get((model, key))


def _ctx(tenant_id: uuid.UUID, tz: ZoneInfo) -> core.Ctx:
    settings = ReservationSettings()
    apply_defaults(settings, "services", None)
    return core.Ctx(
        tenant_id=tenant_id,
        settings=settings,
        tz=tz,
        hours=None,
        currency="USD",
        business_name="Barbería Centro",
    )


def _reminder(country: str, zone: str, starts_at: datetime) -> tuple[_Session, core.Ctx, Any]:
    tid = uuid.uuid4()
    res = Reservation(
        id=uuid.uuid4(),
        tenant_id=tid,
        mode="services",
        status="confirmed",
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=30),
        contact_name="Ana",
        contact_phone="+584121112233",
        service_name="Corte",
        party_size=1,
    )
    row = ReservationOutbox(id=uuid.uuid4(), tenant_id=tid, kind="reminder", reservation_id=res.id)
    session = _Session(
        {
            (Reservation, res.id): res,
            (Tenant, tid): Tenant(id=tid, name="Barbería Centro", slug="b", timezone=zone),
            (BusinessProfile, tid): BusinessProfile(
                tenant_id=tid, niche="Barbería", timezone=zone, country=country
            ),
        }
    )
    return session, _ctx(tid, ZoneInfo(zone)), row


@pytest.mark.parametrize(
    ("country", "zone", "out"),
    [
        ("VE", "America/Caracas", "hoy a las 4:00 p. m."),
        ("ES", "Europe/Madrid", "hoy a las 16:00"),
    ],
)
async def test_compose_says_today_in_the_business_format(country: str, zone: str, out: str) -> None:
    tz = ZoneInfo(zone)
    session, ctx, row = _reminder(country, zone, datetime(2026, 12, 2, 16, tzinfo=tz))
    with tenant_context(ctx.tenant_id):
        notice = await automation.compose(
            session,  # type: ignore[arg-type]
            ctx,
            row,
            datetime(2026, 12, 2, 9, tzinfo=tz),
        )
    assert notice.variables["cuando"] == out
    assert notice.template_body()["cuando"] == out
    assert notice.text == (
        f"Hola, Ana. Te escribimos para recordarte tu reserva {out} en Barbería Centro "
        "(Corte). Si no puedes venir, avísanos por aquí y la cambiamos."
    )


@pytest.mark.parametrize(
    ("country", "zone", "before", "after"),
    [
        ("VE", "America/Caracas", "mañana a las 10:00 a. m.", "hoy a las 10:00 a. m."),
        ("ES", "Europe/Madrid", "mañana a las 10:00", "hoy a las 10:00"),
    ],
)
async def test_compose_uses_the_day_of_sending(
    country: str, zone: str, before: str, after: str
) -> None:
    """4.2: preparado a las 23:59 y enviado a las 00:01 dice «hoy»: el día es el
    del momento de enviar, no el de cuando se preparó."""
    tz = ZoneInfo(zone)
    session, ctx, row = _reminder(country, zone, datetime(2026, 12, 3, 10, tzinfo=tz))
    with tenant_context(ctx.tenant_id):
        late = await automation.compose(
            session,  # type: ignore[arg-type]
            ctx,
            row,
            datetime(2026, 12, 2, 23, 59, tzinfo=tz),
        )
        sent = await automation.compose(
            session,  # type: ignore[arg-type]
            ctx,
            row,
            datetime(2026, 12, 3, 0, 1, tzinfo=tz),
        )
    assert late.variables["cuando"] == before
    assert sent.variables["cuando"] == after


# ── templates: la muestra que va a Meta (4.4) y los cuerpos aprobados (4.3) ──


def test_the_example_of_cuando_takes_the_business_format() -> None:
    assert templates.examples("12h")["cuando"] == "el jueves 23 a las 8:30 p. m."
    assert templates.examples("24h")["cuando"] == "el jueves 23 a las 20:30"


@pytest.mark.parametrize(
    ("clock", "cuando"),
    [("12h", "el jueves 23 a las 8:30 p. m."), ("24h", "el jueves 23 a las 20:30")],
)
def test_the_payload_carries_the_example_and_the_same_body(clock: Any, cuando: str) -> None:
    spec = templates.BY_NAME["reserva_recordatorio"]
    payload = spec.create_payload(clock)
    [body] = [c for c in payload["components"] if c["type"] == "BODY"]
    assert body["text"] == spec.body
    named = {e["param_name"]: e["example"] for e in body["example"]["body_text_named_params"]}
    assert named["cuando"] == cuando


def test_without_a_format_the_example_is_todays() -> None:
    spec = templates.BY_NAME["reserva_pide_confirmacion"]
    assert spec.create_payload() == spec.create_payload("24h")


@pytest.mark.parametrize(
    ("country", "zone", "cuando"),
    [
        ("VE", "America/Caracas", "el jueves 23 a las 8:30 p. m."),
        ("ES", "Europe/Madrid", "el jueves 23 a las 20:30"),
    ],
)
async def test_the_pass_asks_meta_with_the_business_example(
    db_session, console_world, country: str, zone: str, cuando: str
) -> None:
    """4.4, de punta a punta: la pasada del cron pide las seis con la muestra en
    el formato del negocio de la sesión."""
    from tests.conftest import make_reservas
    from tests.integration.reservas._meta_templates import FakeMeta, seed_creds
    from tests.integration.reservas._worker import scoped

    w = console_world["a"]
    tid = w["tenant_id"]
    await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=tid)
    await seed_creds(db_session, tid, waba_id="WABA_091")
    async with tenant_scoped_session(db_session, tid):
        db_session.add(
            BusinessProfile(tenant_id=tid, niche="Barbería", timezone=zone, country=country)
        )

    meta = FakeMeta()
    async with scoped(tid) as s:
        out = await templates.ensure_templates(s, client=meta)

    assert len(out.requested) == 6
    for sent in meta.created:
        [body] = [c for c in sent["components"] if c["type"] == "BODY"]
        assert body["text"] == templates.BY_NAME[sent["name"]].body
        named = {e["param_name"]: e["example"] for e in body["example"]["body_text_named_params"]}
        if "cuando" in named:
            assert named["cuando"] == cuando


FORMS = [
    "hoy a las 4:00 p. m.",
    "mañana a la 1:15 p. m.",
    "el viernes 4 a las 10:00 a. m.",
    "hoy a las 16:00",
    "el viernes 4 a las 10:00",
]


@pytest.mark.parametrize("cuando", FORMS)
def test_the_approved_bodies_take_the_three_forms(cuando: str) -> None:
    """4.3: sin plantillas nuevas. «Te esperamos {{cuando}} en…» y «…tu reserva
    {{cuando}} en…» se leen con «hoy», «mañana» y «el viernes 4»."""
    variables = {
        "nombre": "Ana",
        "negocio": "La Fonda",
        "cuando": cuando,
        "detalle": "Corte",
        "minutos": "15",
    }
    ask = automation.render_text("ask_confirmation", variables)
    remind = automation.render_text("reminder", variables)
    assert f"Te esperamos {cuando} en La Fonda (Corte)." in ask
    assert f"tu reserva {cuando} en La Fonda (Corte)." in remind
    assert " de el " not in automation.render_text("offer_lost", variables)


# ── push_texts.reservas: la hora del negocio, en el idioma del teléfono ─────

AT_16 = datetime(2026, 12, 4, 16, 0, tzinfo=CARACAS)
AT_13 = datetime(2026, 12, 4, 13, 0, tzinfo=CARACAS)


@pytest.mark.parametrize(
    ("kind", "at", "locale", "clock", "body"),
    [
        (
            "reservas.agent_change",
            AT_16,
            "es",
            "12h",
            "El agente reservó para el viernes 4 a las 4:00 p. m.",
        ),
        (
            "reservas.agent_change",
            AT_13,
            "es",
            "12h",
            "El agente reservó para el viernes 4 a la 1:00 p. m.",
        ),
        ("reservas.agent_change", AT_16, "en", "12h", "The agent booked Friday 4 at 4:00 PM"),
        (
            "reservas.agent_change",
            AT_13,
            "es",
            "24h",
            "El agente reservó para el viernes 4 a las 13:00",
        ),
        ("reservas.agent_change", AT_16, "en", "24h", "The agent booked Friday 4 at 16:00"),
        ("reservas.cancelled_today", AT_16, "es", "12h", "Se liberó la reserva de las 4:00 p. m."),
        ("reservas.cancelled_today", AT_13, "es", "12h", "Se liberó la reserva de la 1:00 p. m."),
        ("reservas.cancelled_today", AT_16, "en", "12h", "The 4:00 PM booking is free again"),
        ("reservas.cancelled_today", AT_13, "es", "24h", "Se liberó la reserva de las 13:00"),
        (
            "reservas.waitlist_accepted",
            AT_16,
            "es",
            "12h",
            "Alguien aceptó el hueco de las 4:00 p. m.",
        ),
        (
            "reservas.waitlist_accepted",
            AT_13,
            "es",
            "12h",
            "Alguien aceptó el hueco de la 1:00 p. m.",
        ),
        ("reservas.waitlist_accepted", AT_16, "en", "12h", "Someone took the 4:00 PM slot"),
        ("reservas.waitlist_accepted", AT_16, "es", "24h", "Alguien aceptó el hueco de las 16:00"),
    ],
)
def test_the_owner_push_says_the_business_hour(
    kind: str, at: datetime, locale: str, clock: Any, body: str
) -> None:
    text = push_texts.reservas(
        kind=kind, at=at, party=None, changed=False, locale=locale, clock=clock
    )
    assert text.body == body


def test_the_owner_push_without_a_format_is_todays() -> None:
    plain = push_texts.reservas(
        kind="reservas.agent_change", at=AT_13, party=4, changed=True, locale="es"
    )
    assert plain.body == "El agente reservó para el viernes 4 a las 13:00 · 4 personas"


# ── audit_words: la hora de la reserva en la auditoría ──────────────────────


def _when(lang: str, clock: BusinessClock | None, raw: str = "2026-12-04T20:00:00+00:00") -> str:
    values = audit_words.values(
        after={"starts_at": raw},
        before={},
        actor="Ana",
        client_name="Barbería Centro",
        lang=lang,
        names_by_ref={},
        connector_names={},
        partner_name=None,
        amount="",
        clock=clock,
    )
    return str(values["when"])


@pytest.mark.parametrize(
    ("lang", "clock", "out"),
    [
        ("es", VE, "04/12/2026 4:00 p. m."),
        ("en", VE, "2026-12-04 4:00 PM"),
        ("es", ES, "04/12/2026 21:00"),
        ("en", ES, "2026-12-04 21:00"),
    ],
)
def test_the_audit_says_the_business_hour(lang: str, clock: BusinessClock, out: str) -> None:
    """20:00 UTC son las 4:00 p. m. en Caracas y las 21:00 en Madrid."""
    assert _when(lang, clock) == out


def test_the_audit_without_the_business_is_todays() -> None:
    assert _when("es", None) == "04/12/2026 20:00"
    assert _when("en", None) == "2026-12-04 20:00"
    assert _when("es", VE, "nope") == _when("es", None, "nope")


# ── lo que viaja como dato sigue en 24 h (research D3) ──────────────────────


@dataclass
class _BusySession:
    """Lo que ``calendar.clashes_for`` lee: que la tabla existe y un «ocupado»."""

    busy: tuple[datetime, datetime]

    async def scalar(self, *_: Any, **__: Any) -> bool:
        return True

    async def execute(self, *_: Any, **__: Any) -> Any:
        busy = self.busy

        class _Result:
            def first(self) -> tuple[datetime, datetime]:
                return busy

        return _Result()


async def test_what_travels_as_data_stays_hhmm_in_a_12h_business() -> None:
    """``local.start``/``end``, el ``moved`` del historial y el choque con Google
    (``clash.local``) los lee la consola y la app como números (``toMinutes``): un
    «4:00 p. m.» ahí rompería la agenda. El formato lo pone quien lo pinta, con el
    ``clock`` de la API (D7)."""
    ctx = _ctx(uuid.uuid4(), CARACAS)
    at = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
    assert core._local_hm(ctx, at) == {"date": "2026-12-04", "start": "16:00"}
    assert views._hm(ctx.local(at)) == "16:00"

    res = Reservation(
        id=uuid.uuid4(),
        mode="services",
        status="confirmed",
        staff_id=uuid.uuid4(),
        starts_at=at,
        ends_at=at + timedelta(minutes=30),
    )
    busy = _BusySession((at - timedelta(minutes=30), at + timedelta(hours=1)))
    clashes = await calendar.clashes_for(busy, ctx, [res])  # type: ignore[arg-type]
    assert clashes == {res.id: {"source": "google", "local": {"start": "15:30", "end": "17:00"}}}


# ── push_fanout: el aviso de una reserva al dueño, con el reloj del negocio ──


@pytest.mark.parametrize(
    ("country", "zone", "hour"),
    [("VE", "America/Caracas", "4:00 p. m."), ("ES", "Europe/Madrid", "16:00")],
)
async def test_the_owner_push_of_a_booking_says_the_business_hour(
    db_session, console_world, country: str, zone: str, hour: str
) -> None:
    """El repartidor compone con el negocio del contexto: VE dice «4:00 p. m.»;
    ES, «16:00», como hoy."""
    from tests.conftest import future_day, make_reservas
    from tests.integration.reservas._worker import book, scoped

    w = console_world["a"]
    tid = w["tenant_id"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=tid)
    await db_session.execute(sa.update(Tenant).where(Tenant.id == tid).values(timezone=zone))
    await db_session.commit()
    async with tenant_scoped_session(db_session, tid):
        db_session.add(
            BusinessProfile(tenant_id=tid, niche="Barbería", timezone=zone, country=country)
        )
    day = future_day(3)
    rid = await book(tid, day=day, at="16:00", staff=shop["marcos"], service=shop["corte"])
    event = ClientPushEvent(
        tenant_id=tid,
        kind="reservas.agent_change",
        reservation_id=rid,
        dedupe_key=f"reservas.agent_change:{rid}:1",
    )
    async with scoped(tid) as s:
        notice = await push_fanout.compose(s, s, event, locale="es")
    assert notice is not None
    weekday = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")[
        day.weekday()
    ]
    assert notice.body == f"El agente reservó para el {weekday} {day.day} a las {hour}"


# ── la Auditoría de la consola, con el reloj de cada negocio ────────────────


async def test_the_console_audit_says_each_business_hour(client: Any, db_session: Any) -> None:
    """La lista del partner mezcla sus clientes: cada fila dice la hora en la zona
    y el formato de **su** negocio. 20:00 UTC son las 3:00 p. m. en Nueva York (US,
    12 h) y las 21:00 en Madrid (ES, 24 h)."""
    from nexus_api.api.console import audit as audit_module
    from nexus_api.db.models import AuditLog
    from tests.integration.wallet._wallet_world import money_world

    audit_module.reset_vocabulary_cache_for_tests()
    world = await money_world(db_session, roles=())
    zones = {world.es.tenant_id: "Europe/Madrid", world.us.tenant_id: "America/New_York"}
    for tid, zone in zones.items():
        await db_session.execute(sa.update(Tenant).where(Tenant.id == tid).values(timezone=zone))
    await db_session.commit()
    for tid in zones:
        async with tenant_scoped_session(db_session, tid):
            db_session.add(
                AuditLog(
                    tenant_id=tid,
                    actor="system:reservations",
                    action="async_booking.escalation",
                    target=f"tenant:{tid}",
                    after_json={"service": "Corte", "starts_at": "2026-12-04T20:00:00+00:00"},
                )
            )

    resp = await client.get("/console/audit?lang=es&group=false", headers=world.headers())
    assert resp.status_code == 200, resp.text
    said = {
        r["client_name"]: r["summary"]
        for r in resp.json()["items"]
        if r["action"] == "async_booking.escalation"
    }
    assert said["Cliente US"].endswith("Corte, 04/12/2026 3:00 p. m."), said
    assert said["Cliente ES"].endswith("Corte, 04/12/2026 21:00."), said

    csv = await client.get(
        "/console/audit/export.csv?lang=es&action=async_booking", headers=world.headers()
    )
    assert csv.status_code == 200, csv.text
    assert "Corte, 04/12/2026 3:00 p. m." in csv.text
    assert "Corte, 04/12/2026 21:00." in csv.text
    # «p. m.» cierra la frase con su propio punto: nunca «p. m..».
    assert "p. m.." not in csv.text

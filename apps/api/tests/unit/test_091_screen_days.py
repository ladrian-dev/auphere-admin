"""Spec 091, T048 — las pantallas cuentan el día del negocio (Historia 3, research D8).

Con el reloj fijo a las **01:30 UTC del martes 1 de diciembre de 2026**, que en
Caracas son las 21:30 del lunes 30 de noviembre y en Madrid las 02:30 del
martes 1:

- ``console_home.tenant_snapshots`` cuenta cada negocio en **su** zona cuando se
  le pide (``month_start=None``): los días de la tendencia y su mes. Quien pasa
  un inicio (el Inicio del partner) sigue con días UTC, coherentes con su «hoy»;
- el Inicio de la consola lite y de la app (``lite_home``) pinta la tendencia
  hasta el «hoy» del negocio;
- el Consumo lite (``lite/usage.py``) cuenta las conversaciones del mes del
  negocio, y su desglose por agente cuenta las mismas;
- el Panel del partner (``partner_panel``) pone cada conversación en el día de su
  negocio;
- la semana de mejoras (``improvement/suggestions``) va de lunes a lunes en la
  zona del negocio.

Una conversación a las 21:00 de Caracas cuenta en su día, no en el siguiente; una
a las 00:30 de Madrid, en el suyo, no en el anterior (la zona al este de UTC).

El presupuesto de pruebas del partner (``api/console/playground.py``,
``window.next_start``) sigue en UTC: suma a todos sus clientes.

_Requisitos: 6.1_
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Channel,
    ChannelStatus,
    ChannelType,
    Conversation,
    ConversationStatus,
    Customer,
    Tenant,
    TenantPlan,
    TenantStatus,
)
from nexus_api.services.console_home import tenant_snapshots
from tests.conftest import add_client_member, make_client_access

pytestmark = pytest.mark.asyncio

#: Martes 1 de diciembre de 2026, 01:30 UTC: lunes 30 de noviembre, 21:30 en Caracas.
NOW = datetime(2026, 12, 1, 1, 30, tzinfo=UTC)
#: 21:00 del lunes 30 de noviembre en Caracas.
CARACAS_EVENING = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
#: 00:30 del martes 1 de diciembre en Madrid; en UTC aún es lunes 30.
MADRID_PAST_MIDNIGHT = datetime(2026, 11, 30, 23, 30, tzinfo=UTC)
#: Mediados de noviembre: del mes de noviembre en todas partes.
MID_NOVEMBER = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)

NOV_30 = date(2026, 11, 30)
DEC_1 = date(2026, 12, 1)


# ── el mundo ────────────────────────────────────────────────────────────────


async def _tenant(db: AsyncSession, zone: str) -> uuid.UUID:
    tid = uuid.uuid4()
    db.add(
        Tenant(
            id=tid,
            name=f"Negocio {zone}",
            slug=f"n-{tid.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            timezone=zone,
        )
    )
    await db.commit()
    return tid


async def _set_zone(db: AsyncSession, tenant_id: uuid.UUID, zone: str) -> None:
    await db.execute(
        sa.update(Tenant).where(Tenant.id == tenant_id).values(timezone=zone),
    )
    await db.commit()


async def _conversations(tenant_id: uuid.UUID, *at: datetime) -> None:
    """Conversaciones de clientas, por un número de WhatsApp, empezadas en ``at``."""
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        channel = Channel(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            type=ChannelType.WHATSAPP,
            provider="meta",
            provider_identifier=f"+5821200{uuid.uuid4().int % 100000:05d}",
            config={"phone_number_id": "PN"},
            status=ChannelStatus.ACTIVE,
        )
        s.add(channel)
        await s.flush()
        for when in at:
            customer = Customer(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                identifier=f"58412{uuid.uuid4().int % 10**7:07d}",
            )
            s.add(customer)
            await s.flush()
            s.add(
                Conversation(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    customer_id=customer.id,
                    channel_id=channel.id,
                    status=ConversationStatus.OPEN,
                    last_inbound_at=when,
                    created_at=when,
                )
            )


# ── tenant_snapshots: cada negocio en su zona, si se pide ────────────────────


async def test_snapshots_cut_each_business_day_in_its_zone(db_session: AsyncSession) -> None:
    caracas = await _tenant(db_session, "America/Caracas")
    madrid = await _tenant(db_session, "Europe/Madrid")
    await _conversations(caracas, CARACAS_EVENING)
    await _conversations(madrid, MADRID_PAST_MIDNIGHT)

    snap = await tenant_snapshots([caracas, madrid], month_start=None, now=NOW)
    assert snap.failed == []
    ccs, mad = snap.snapshots[caracas], snap.snapshots[madrid]

    assert (ccs.zone, ccs.today) == ("America/Caracas", NOV_30)
    assert ccs.daily == {NOV_30: 1}, "21:00 in Caracas is Monday 30, not Tuesday 1"
    assert (mad.zone, mad.today) == ("Europe/Madrid", DEC_1)
    assert mad.daily == {DEC_1: 1}, "00:30 in Madrid is Tuesday 1, not Monday 30"


async def test_the_month_of_each_business_is_its_own(db_session: AsyncSession) -> None:
    """``month_start=None``: el mes de cada negocio. En Caracas aún es noviembre
    (las dos cuentan); en Madrid ya es diciembre (solo la de pasada la medianoche)."""
    caracas = await _tenant(db_session, "America/Caracas")
    madrid = await _tenant(db_session, "Europe/Madrid")
    await _conversations(caracas, CARACAS_EVENING, MID_NOVEMBER)
    await _conversations(madrid, MADRID_PAST_MIDNIGHT, MID_NOVEMBER)

    snap = await tenant_snapshots([caracas, madrid], month_start=None, now=NOW)
    assert snap.snapshots[caracas].conversations_month == 2
    assert snap.snapshots[madrid].conversations_month == 1


async def test_a_given_start_is_still_an_instant(db_session: AsyncSession) -> None:
    """Quien pasa un inicio (la lista de clientes, «últimos 7 días») cuenta desde
    ese instante, como hoy."""
    caracas = await _tenant(db_session, "America/Caracas")
    await _conversations(caracas, CARACAS_EVENING, MID_NOVEMBER)
    utc_month = NOW.replace(day=1, hour=0, minute=30)
    snap = await tenant_snapshots([caracas], month_start=utc_month, now=NOW)
    assert snap.snapshots[caracas].conversations_month == 1


async def test_a_given_start_keeps_the_days_in_utc(db_session: AsyncSession) -> None:
    """El Inicio del partner (``api/console/home.py``) pasa su inicio y pinta la
    tendencia con un «hoy» UTC común a todos sus negocios. Con días de Madrid y
    ese «hoy», la conversación de las 00:30 de Madrid caería fuera de la ventana
    hasta la medianoche UTC. Hasta que ese «hoy» sea el de cada negocio, quien
    pasa un inicio recibe los días en UTC, coherentes con su «hoy»."""
    madrid = await _tenant(db_session, "Europe/Madrid")
    await _conversations(madrid, MADRID_PAST_MIDNIGHT)
    snap = await tenant_snapshots([madrid], month_start=NOW - timedelta(days=7), now=NOW)
    mad = snap.snapshots[madrid]
    assert (mad.zone, mad.today) == ("UTC", DEC_1)
    assert mad.daily == {NOV_30: 1}


async def test_a_zone_that_does_not_exist_falls_back_to_utc(db_session: AsyncSession) -> None:
    """Una zona inválida en la base no tumba la lectura del negocio."""
    broken = await _tenant(db_session, "UTC")
    await db_session.execute(
        sa.text("UPDATE tenants SET timezone = 'Mars/Olympus' WHERE id = :t"), {"t": broken}
    )
    await db_session.commit()
    await _conversations(broken, CARACAS_EVENING)
    snap = await tenant_snapshots([broken], month_start=None, now=NOW)
    assert snap.failed == []
    assert snap.snapshots[broken].zone == "UTC"
    assert snap.snapshots[broken].daily == {DEC_1: 1}


# ── el Inicio de la consola lite y de la app ────────────────────────────────


async def test_lite_home_trend_ends_on_the_business_today(
    db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    from nexus_api.services.lite_home import lite_home

    w = console_world["a"]
    await _set_zone(db_session, w["tenant_id"], "America/Caracas")
    await _conversations(w["tenant_id"], CARACAS_EVENING)
    async with tenant_scoped_session(db_session, w["tenant_id"]):
        home = await lite_home(
            db_session,
            partner_id=w["partner_id"],
            tenant_id=w["tenant_id"],
            client_ref=w["ref"],
            client_name="Jemma",
            tenant_status=TenantStatus.ACTIVE,
            with_inbox=False,
            now=NOW,
        )
    assert home.conversations is not None
    days = home.conversations.daily
    assert days[-1].day == NOV_30, "today in Caracas is Monday 30"
    assert days[-1].count == 1
    assert home.conversations.last_7d == 1


# ── el Consumo lite ─────────────────────────────────────────────────────────


async def test_lite_usage_counts_the_business_month(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_api.api.console.lite import usage as lite_usage

    w = console_world["a"]
    await _set_zone(db_session, w["tenant_id"], "America/Caracas")
    await _conversations(w["tenant_id"], CARACAS_EVENING, MID_NOVEMBER)
    await make_client_access(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    member = await add_client_member(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"]
    )
    monkeypatch.setattr(lite_usage, "_now", lambda: NOW)

    body = (await client.get("/console/lite/usage/summary", headers=member["headers"]())).json()
    assert body["month"] is not None, body
    # En Caracas aún es noviembre: las dos. Con el mes UTC sería solo una.
    assert body["month"]["conversations"] == 2


# ── el Panel del partner ────────────────────────────────────────────────────


async def test_partner_panel_puts_each_conversation_on_its_business_day(
    db_session: AsyncSession,
) -> None:
    from nexus_api.services import partner_panel

    caracas = await _tenant(db_session, "America/Caracas")
    madrid = await _tenant(db_session, "Europe/Madrid")
    await _conversations(caracas, CARACAS_EVENING)
    await _conversations(madrid, MADRID_PAST_MIDNIGHT)
    since = datetime(2026, 11, 1, tzinfo=UTC)
    assert await partner_panel._daily(caracas, since) == {NOV_30: (1, 0)}
    assert await partner_panel._daily(madrid, since) == {DEC_1: (1, 0)}


# ── la semana de mejoras ────────────────────────────────────────────────────


def test_the_improvement_week_goes_monday_to_monday_in_the_business_zone() -> None:
    from nexus_api.services.improvement.suggestions import analyzed_week

    # Lunes 7 de diciembre, 01:30 UTC: en Caracas aún es domingo 6.
    monday_utc = datetime(2026, 12, 7, 1, 30, tzinfo=UTC)
    week, since, until = analyzed_week(monday_utc, "America/Caracas")
    assert week == date(2026, 11, 23)
    assert since == datetime(2026, 11, 23, 4, 0, tzinfo=UTC)
    assert until == datetime(2026, 11, 30, 4, 0, tzinfo=UTC)
    # En UTC ya es lunes: la semana es la siguiente.
    assert analyzed_week(monday_utc)[0] == date(2026, 11, 30)

    # Domingo 6, 23:30 UTC: en Madrid ya es lunes 7.
    sunday_utc = datetime(2026, 12, 6, 23, 30, tzinfo=UTC)
    week, since, until = analyzed_week(sunday_utc, "Europe/Madrid")
    assert week == date(2026, 11, 30)
    assert since == datetime(2026, 11, 29, 23, 0, tzinfo=UTC)
    assert until == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)
    assert analyzed_week(sunday_utc)[0] == date(2026, 11, 23)


async def test_due_agents_reads_each_business_week(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_api.services.improvement import suggestions

    caracas = await _tenant(db_session, "America/Caracas")
    partner = uuid.uuid4()
    asked: dict[uuid.UUID, date] = {}

    async def tenants() -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [(partner, caracas)]

    async def due_in_tenant(session: AsyncSession, week: date) -> list[uuid.UUID]:
        from nexus_api.core.tenant_context import require_current_tenant

        asked[require_current_tenant()] = week
        return []

    monkeypatch.setattr(suggestions, "_tenants", tenants)
    monkeypatch.setattr(suggestions, "_due_in_tenant", due_in_tenant)
    await suggestions.due_agents(now=datetime(2026, 12, 7, 1, 30, tzinfo=UTC))
    assert asked == {caracas: date(2026, 11, 23)}


# ── lo que no cambia ────────────────────────────────────────────────────────


def test_the_partner_test_budget_stays_in_utc() -> None:
    """Suma a todos los clientes del partner: no tiene zona de negocio."""
    from nexus_api.api.console.playground import month_window

    window = month_window(NOW)
    assert window.start == datetime(2026, 12, 1, tzinfo=UTC)
    assert window.next_start == datetime(2027, 1, 1, tzinfo=UTC)
    assert window.next_start - window.start == timedelta(days=31)


# ── el Inicio del partner: cada negocio en su día (CE-004) ───────────────────

#: Martes 1 de diciembre de 2026, 20:00 UTC: en Tokio ya es el miércoles 2, 05:00.
TOKYO_NEXT_DAY = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)


async def test_the_partner_home_draws_each_business_on_its_own_days(
    client: Any, console_world: Any, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el reloj a las 20:00 UTC del martes, en Tokio ya es miércoles. Una
    conversación a las 23:30 del martes en Tokio (14:30 UTC) es de **ayer** allí;
    otra a las 00:30 del miércoles (15:30 UTC) es de **hoy** allí, y no se pierde
    aunque en UTC todavía sea martes. El Inicio no las apila en el «hoy» UTC."""
    from nexus_api.api.console import home as home_module

    class _Fixed(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return TOKYO_NEXT_DAY.astimezone(tz) if tz else TOKYO_NEXT_DAY

    monkeypatch.setattr(home_module, "datetime", _Fixed)
    a = console_world["a"]
    await _set_zone(db_session, a["tenant_id"], "Asia/Tokyo")
    await _conversations(
        a["tenant_id"],
        datetime(2026, 12, 1, 14, 30, tzinfo=UTC),
        datetime(2026, 12, 1, 15, 30, tzinfo=UTC),
    )

    r = await client.get("/console/home", headers=a["headers"]())
    assert r.status_code == 200, r.text
    body = r.json()
    row = next(x for x in body["portfolio"] if x["external_client_ref"] == a["ref"])
    assert row["series_7d"][-2:] == [1, 1]
    assert body["conversations_trend"]["series"][-2:] == [1, 1]

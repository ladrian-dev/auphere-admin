"""Spec 091, T020 — ``clock`` al lado de la zona en la API (``contracts/api-fields.md``).

Toda respuesta que da la zona de **un** negocio da también su ``clock``, el
efectivo (el elegido en la ficha o, si no, el del país): el front nunca deduce el
formato del país (research D7). Es aditivo: ``timezone`` sigue siendo un texto
en todas, porque la app 1.3.1 ya publicada lo lee.

Una peluquería en Caracas (VE, 12 h) y otra en Madrid (ES, 24 h):

- ``LiteBusinessOut`` (``/console/lite/me``), con o sin Reservas, y su etiqueta
  de horario en el formato del negocio;
- ``SettingsOut`` de Reservas, sus etiquetas de horario y los 422 de la franja
  sin avisos, que dicen sus horas como el negocio;
- el detalle y las filas de la lista de clientes del partner (las dos consolas);
- ``Basics`` de la ficha (con ``clock_example``) y la frase del horario y de las
  sedes («Así lo dirá el agente»);
- la página y la vista previa de las programaciones, la sesión del Playground,
  el informe y el ``Tenant`` del panel (no las listas del panel, que mezclan
  negocios).

_Requisitos: 1.4, 1.5, 6.5_
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import Partner, Tenant
from tests.conftest import add_client_member, make_client_access, make_reservas
from tests.integration.business._business_world import (
    WEEKDAYS,
    Biz,
    new_business,
    read,
    seed_agent,
    shifts,
    write,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

WEEK = {"layout": "blocks", "days": {d: shifts(("09:00", "17:30")) for d in WEEKDAYS}}
SATURDAY = {"layout": "daily", "days": {"sat": shifts(("10:00", "14:00"))}}
LITE = "/console/lite"


async def _business(client: Any, db: AsyncSession, world: dict[str, Any], country: str) -> Biz:
    if country == "VE":
        biz = await new_business(
            client,
            db,
            world,
            name="Jemma's Hair Salón",
            country="VE",
            timezone="America/Caracas",
            price_currency="USD",
        )
    else:
        biz = await new_business(client, db, world, name="Barbería Cultor")
    await write(client, biz, "PUT", "/hours", WEEK, revision=0)
    return biz


async def _location_with_own_hours(client: Any, biz: Biz) -> str:
    created = await write(
        client, biz, "POST", "/locations", {"name": "Centro"}, revision=0, expect=201
    )
    await write(
        client,
        biz,
        "PUT",
        f"/hours?location_id={created['created_id']}",
        SATURDAY,
        revision=created["revision"],
    )
    return str(created["created_id"])


def _twelve(label: str | None) -> None:
    """Una etiqueta de horario en 12 h: «9:00 a. m.» y «5:30 p. m.», nunca «17:30»."""
    assert label is not None
    assert "p. m." in label and "17:30" not in label, label


def _twentyfour(label: str | None) -> None:
    assert label is not None
    assert "17:30" in label and "p. m." not in label, label


# ── consola lite y app ──────────────────────────────────────────────────────


async def test_lite_me_says_the_clock_even_without_reservas(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    """Caso límite «Sin Reservas»: el formato llega igual a la consola lite y a
    la app, y los ajustes de Reservas responden como hoy a quien no tiene el
    módulo."""
    a = console_world["a"]
    ve = await _business(client, db_session, console_world, "VE")
    await make_client_access(db_session, partner_id=a["partner_id"], tenant_id=ve.tenant_id)
    person = await add_client_member(db_session, partner_id=a["partner_id"], tenant_id=ve.tenant_id)

    me = await client.get(f"{LITE}/me", headers=person["headers"]())
    assert me.status_code == 200, me.text
    business = me.json()["business"]
    assert business["clock"] == "12h"
    assert isinstance(business["timezone"], str) and business["timezone"] == "America/Caracas"
    _twelve(business["hours_label"])

    settings = await client.get(f"{LITE}/reservas/settings", headers=person["headers"]())
    assert settings.status_code == 403, settings.text


async def test_lite_me_in_24h_is_todays(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    a = console_world["a"]
    es = await _business(client, db_session, console_world, "ES")
    await make_client_access(db_session, partner_id=a["partner_id"], tenant_id=es.tenant_id)
    person = await add_client_member(db_session, partner_id=a["partner_id"], tenant_id=es.tenant_id)
    business = (await client.get(f"{LITE}/me", headers=person["headers"]())).json()["business"]
    assert business["clock"] == "24h" and business["timezone"] == "Europe/Madrid"
    _twentyfour(business["hours_label"])


@pytest.mark.parametrize(
    ("country", "clock", "quiet_from", "quiet_until"),
    [
        (
            "VE",
            "12h",
            "La franja sin avisos empieza entre las 6:00 p. m. y las 11:00 p. m.",
            "La franja sin avisos termina entre las 5:00 a. m. y las 11:00 a. m.",
        ),
        (
            "ES",
            "24h",
            "La franja sin avisos empieza entre las 18:00 y las 23:00.",
            "La franja sin avisos termina entre las 05:00 y las 11:00.",
        ),
    ],
)
async def test_reservas_settings_say_the_clock_and_their_hours_in_it(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    country: str,
    clock: str,
    quiet_from: str,
    quiet_until: str,
) -> None:
    a = console_world["a"]
    biz = await _business(client, db_session, console_world, country)
    await _location_with_own_hours(client, biz)
    shop = await make_reservas(db_session, partner_id=a["partner_id"], tenant_id=biz.tenant_id)
    h = shop["headers"]

    got = await client.get(f"{LITE}/reservas/settings", headers=h())
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["clock"] == clock and isinstance(body["timezone"], str)
    (location,) = body["location_hours"]
    if clock == "12h":
        _twelve(body["business_hours_label"])
        _twelve(body["hours"]["label"])
        assert "10:00 a. m." in location["label"] and "2:00 p. m." in location["label"]
    else:
        _twentyfour(body["business_hours_label"])
        _twentyfour(body["hours"]["label"])
        assert "de 10:00 a 14:00" in location["label"]

    for quiet, field, message in (
        ({"from": 17}, "notices.quiet.from", quiet_from),
        ({"until": 12}, "notices.quiet.until", quiet_until),
    ):
        refused = await client.patch(
            f"{LITE}/reservas/settings", headers=h(), json={"notices": {"quiet": quiet}}
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"] == {"code": "invalid", "field": field, "message": message}

    ok = await client.patch(
        f"{LITE}/reservas/settings", headers=h(), json={"notices": {"quiet": {"from": 22}}}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["clock"] == clock


# ── consola del partner ─────────────────────────────────────────────────────


async def test_the_client_detail_and_both_lists_carry_the_clock(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    """La consola de hoy (lista v1) y la nueva (lista v2 y detalle). El cliente
    del mundo de pruebas no tiene ficha: sin país, 24 h."""
    a = console_world["a"]
    ve = await _business(client, db_session, console_world, "VE")
    es = await _business(client, db_session, console_world, "ES")
    want = {ve.ref: "12h", es.ref: "24h", a["ref"]: "24h"}

    v1 = await client.get("/console/clients", headers=a["headers"]())
    assert v1.status_code == 200, v1.text
    rows = {row["external_client_ref"]: row for row in v1.json()["items"]}
    assert {ref: rows[ref]["clock"] for ref in want} == want
    assert all(isinstance(row["timezone"], str) for row in rows.values())

    partner = await db_session.get(Partner, a["partner_id"])
    assert partner is not None
    partner.console_v2_enabled_at = datetime.now(UTC)
    await db_session.commit()

    v2 = await client.get("/console/clients", headers=a["headers"]())
    assert v2.status_code == 200, v2.text
    rows = {row["external_client_ref"]: row for row in v2.json()["items"]}
    assert {ref: rows[ref]["clock"] for ref in want} == want
    assert all(isinstance(row["timezone"], str) for row in rows.values())

    detail = await client.get(f"/console/clients/{ve.ref}", headers=a["headers"]())
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["clock"] == "12h" and body["timezone"] == "America/Caracas"
    assert (await client.get(f"/console/clients/{es.ref}", headers=a["headers"]())).json()[
        "clock"
    ] == "24h"


async def test_the_ficha_says_its_clock_and_its_phrases_in_it(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    ve = await _business(client, db_session, console_world, "VE")
    location = await _location_with_own_hours(client, ve)

    basics = await read(client, ve, "/basics")
    assert basics["clock"] == "12h" and basics["clock_example"] == "3:00 p. m."
    assert isinstance(basics["timezone"], str)

    # «Así lo dirá el agente»: el horario del negocio y el de cada sede.
    _twelve((await read(client, ve, "/hours"))["label"])
    own = (await read(client, ve, f"/hours?location_id={location}"))["label"]
    assert "10:00 a. m." in own and "2:00 p. m." in own
    (listed,) = (await read(client, ve, "/locations"))["items"]
    assert listed["label"] == own
    # La etiqueta guardada (``hours.legacy_projection``) se queda en 24 h a
    # propósito, también en un negocio de 12 h: es dato, no lo que se enseña.
    db_session.expire_all()
    tenant = await db_session.get(Tenant, ve.tenant_id)
    assert tenant is not None and tenant.business_hours is not None
    _twentyfour(tenant.business_hours["label"])

    es = await _business(client, db_session, console_world, "ES")
    _twentyfour((await read(client, es, "/hours"))["label"])


async def test_schedules_say_the_clock(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    routines_reachable: None,
) -> None:
    a = console_world["a"]
    ve = await _business(client, db_session, console_world, "VE")
    url = f"/console/clients/{ve.ref}/schedules"

    page = await client.get(url, headers=a["headers"]())
    assert page.status_code == 200, page.text
    assert page.json()["clock"] == "12h" and isinstance(page.json()["timezone"], str)

    preview = await client.post(
        f"{url}/preview",
        json={"cadence": "daily", "local_time": "15:00"},
        headers=a["headers"](),
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["clock"] == "12h" and preview.json()["timezone"] == "America/Caracas"


async def test_the_playground_session_says_the_clock(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> None:
    ve = await _business(client, db_session, console_world, "VE")
    agent_id, _cfg = await seed_agent(
        db_session, ve.tenant_id, name="Recepción", prompt="Eres Sofía, de Jemma."
    )
    url = f"/console/clients/{ve.ref}/agents/{agent_id}/playground/sessions"

    opened = await client.post(url, json={"version": "draft"}, headers=ve.headers())
    assert opened.status_code == 201, opened.text
    session = opened.json()
    assert session["clock"] == "12h" and session["timezone"] == "America/Caracas"

    again = await client.get(f"{url}/{session['session_id']}", headers=ve.headers())
    assert again.status_code == 200, again.text
    assert again.json()["clock"] == "12h"
    listed = await client.get(url, headers=ve.headers())
    assert [s["clock"] for s in listed.json()] == ["12h"]
    moved = await client.patch(
        f"{url}/{session['session_id']}",
        json={"now": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
        headers=ve.headers(),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["clock"] == "12h"


async def test_the_report_says_the_clock(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    ve = await _business(client, db_session, console_world, "VE")
    today = datetime.now(ZoneInfo("America/Caracas")).date()
    report = await client.get(
        f"/console/clients/{ve.ref}/report",
        params={"from": (today - timedelta(days=7)).isoformat(), "to": today.isoformat()},
        headers=ve.headers(),
    )
    assert report.status_code == 200, report.text
    assert report.json()["clock"] == "12h" and report.json()["timezone"] == "America/Caracas"


# ── panel de admin ──────────────────────────────────────────────────────────


async def test_the_admin_tenant_says_the_clock_but_not_the_mixed_list(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    admin_headers: dict[str, str],
) -> None:
    """Aclaración 4: la lista mezcla negocios y pinta en UTC; no lleva ``clock``."""
    ve = await _business(client, db_session, console_world, "VE")

    one = await client.get(f"/admin/tenants/{ve.tenant_id}", headers=admin_headers)
    assert one.status_code == 200, one.text
    assert one.json()["clock"] == "12h" and isinstance(one.json()["timezone"], str)

    edited = await client.put(
        f"/admin/tenants/{ve.tenant_id}", json={"name": "Jemma"}, headers=admin_headers
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["clock"] == "12h"

    listed = await client.get("/admin/tenants", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    assert all(row.get("clock") is None for row in listed.json())

    missing = await client.get(f"/admin/tenants/{uuid.uuid4()}", headers=admin_headers)
    assert missing.status_code == 404

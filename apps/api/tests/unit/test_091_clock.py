"""Spec 091, T003 — cómo se dice una hora ([contracts/clock.md]).

Una sola semántica con dos implementaciones (Python aquí, ``@nexus/ui``
``lib/clock.ts`` en el front) comprobadas contra **un** archivo de vectores,
``packages/ui/src/lib/clock-vectors.json``. Si una deriva de la otra, una de las
dos suites se pone en rojo.

En 24 h la salida es la de hoy, byte a byte: lo fijan además las salidas
capturadas del código sin tocar (``tests/fixtures/091_goldens_24h.json``, de
solo lectura).

_Requisitos: 1.1, 1.2, 1.3, 1.6, 4.2_
"""

from __future__ import annotations

import inspect
import json
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from nexus_api.core.errors import IsolationViolation
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import Tenant
from nexus_api.db.models.business import BusinessProfile
from nexus_api.services.business import clock
from nexus_api.services.business.clock import BusinessClock, load_clock
from nexus_api.services.business.profile import COUNTRIES, business_clock

REPO = Path(__file__).resolve().parents[4]
VECTORS: list[dict[str, Any]] = json.loads(
    (REPO / "packages" / "ui" / "src" / "lib" / "clock-vectors.json").read_text(encoding="utf-8")
)
GOLDENS: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "091_goldens_24h.json").read_text(
        encoding="utf-8"
    )
)

#: Los 23 países que CLDR 47 da en 12 h para su idioma principal (research D1).
TWELVE_HOUR = {
    "US",
    "CA",
    "MX",
    "GT",
    "SV",
    "HN",
    "NI",
    "CR",
    "PA",
    "CU",
    "DO",
    "PR",
    "CO",
    "VE",
    "EC",
    "PE",
    "BO",
    "CL",
    "AR",
    "UY",
    "PY",
    "GR",
    "CY",
}


def _at(raw: str) -> datetime:
    return datetime.fromisoformat(raw)


def _run(v: dict[str, Any]) -> str | None:
    fn = v["fn"]
    if fn == "time_said":
        hh, mm = v["args"]
        return clock.time_said(hh, mm, clock=v["clock"], language=v["language"])
    if fn == "range_said":
        start, end = v["args"]
        return clock.range_said(start, end, clock=v["clock"], language=v["language"])
    if fn == "day_said":
        return clock.day_said(
            _at(v["args"][0]), now=_at(v["now"]), zone=ZoneInfo(v["zone"]), language=v["language"]
        )
    if fn == "when_said":
        return clock.when_said(
            _at(v["args"][0]),
            now=_at(v["now"]),
            zone=ZoneInfo(v["zone"]),
            clock=v["clock"],
            language=v["language"],
        )
    if fn == "parse_time_said":
        return clock.parse_time_said(v["args"][0])
    raise AssertionError(f"función desconocida en los vectores: {fn}")


def _id(v: dict[str, Any]) -> str:
    return f"{v['fn']}-{v['clock']}-{v['language']}-{v['args']}-{v.get('now', '')}"


# ── los vectores compartidos ────────────────────────────────────────────────


def test_the_vectors_cover_every_function_of_the_contract() -> None:
    fns = {v["fn"] for v in VECTORS}
    assert fns == {"time_said", "range_said", "day_said", "when_said", "parse_time_said"}


@pytest.mark.parametrize("v", VECTORS, ids=_id)
def test_vector(v: dict[str, Any]) -> None:
    assert _run(v) == v["out"]


@pytest.mark.parametrize("v", [v for v in VECTORS if v["fn"] != "parse_time_said"], ids=_id)
def test_business_clock_says_the_same(v: dict[str, Any]) -> None:
    """Los métodos de :class:`BusinessClock` son las mismas funciones, no otra regla."""
    zone_name = v.get("zone") or "UTC"
    bc = BusinessClock(
        zone_name=zone_name,
        zone=ZoneInfo(zone_name),
        clock=v["clock"] or "24h",
        language=v["language"],
    )
    fn = v["fn"]
    if fn == "time_said":
        assert bc.time_said(*v["args"]) == v["out"]
    elif fn == "range_said":
        assert bc.range_said(*v["args"]) == v["out"]
    elif fn == "day_said":
        assert bc.day_said(_at(v["args"][0]), now=_at(v["now"])) == v["out"]
    else:
        assert bc.when_said(_at(v["args"][0]), now=_at(v["now"])) == v["out"]


def test_no_output_carries_a_narrow_or_no_break_space() -> None:
    """Viaja en variables de plantilla de Meta: espacios normales (U+0020) y nada más."""
    outs = [v["out"] for v in VECTORS if isinstance(v["out"], str) and v["fn"] != "parse_time_said"]
    assert outs
    for out in outs:
        assert "\u00a0" not in out and "\u202f" not in out, repr(out)
        assert re.fullmatch(r"[^\s]+( [^\s]+)*", out), repr(out)


def test_24h_fifteen_is_byte_for_byte_todays() -> None:
    said = clock.time_said(15, 0, clock="24h", language="es")
    assert said == "15:00"
    assert said.encode("utf-8") == b"15:00"


@pytest.mark.parametrize("fmt", [("12h", "es"), ("12h", "en"), ("24h", "es")])
def test_what_is_said_reads_back(fmt: tuple[str, str]) -> None:
    """Lo que se escribe se vuelve a leer: el ``TimeField`` acepta su propia salida."""
    c, lang = fmt
    for hh in range(24):
        for mm in range(60):
            said = clock.time_said(hh, mm, clock=c, language=lang)  # type: ignore[arg-type]
            assert clock.parse_time_said(said) == f"{hh:02d}:{mm:02d}", said


def test_out_of_range_times_are_refused() -> None:
    for hh, mm in ((25, 0), (24, 1), (-1, 0), (12, 60)):
        with pytest.raises(ValueError):
            clock.time_said(hh, mm, clock="24h", language="es")
    for start, end in (("9:00", "17:30"), ("09:00", "25:00"), ("0900", "17:30")):
        with pytest.raises(ValueError):
            clock.range_said(start, end, clock="24h", language="es")


def test_naive_instants_are_refused() -> None:
    """Un instante sin zona no tiene día ni hora del negocio."""
    with pytest.raises(ValueError):
        clock.when_said(
            datetime(2026, 12, 4, 15, 0),
            now=_at("2026-12-04T08:00:00Z"),
            zone=ZoneInfo("Europe/Madrid"),
            clock="24h",
            language="es",
        )


# ── 24 h: como hoy (las salidas capturadas antes de tocar nada) ─────────────

_JOIN = {"es": " y ", "en": " and "}
_NEXT_DAY = {"es": " del día siguiente", "en": " (next day)"}


@pytest.mark.parametrize(
    "g", GOLDENS["shifts_text"], ids=lambda g: f"{g['week']}-{g['locale']}-{g['shifts']}"
)
def test_24h_shift_fragments_match_todays_goldens(g: dict[str, Any]) -> None:
    """Cada turno de la frase de hoy sale igual de ``range_said`` en 24 h. La
    unión («y»), «del día siguiente» y la frase completa son de ``hours.py``
    (T022); aquí solo se fija cada tramo."""
    fragments = g["out"].split(_JOIN[g["locale"]])
    assert len(fragments) == len(g["shifts"])
    for fragment, (start, end) in zip(fragments, g["shifts"], strict=True):
        said = clock.range_said(start, end, clock="24h", language=g["locale"])
        assert fragment.removesuffix(_NEXT_DAY[g["locale"]]) == said


@pytest.mark.parametrize(
    "g",
    [*GOLDENS["phrase"], *GOLDENS["business_hours_label"]],
    ids=lambda g: f"{g['week']}-{g['locale']}",
)
def test_24h_times_in_todays_phrases_are_time_said(g: dict[str, Any]) -> None:
    out = g["out"]
    if out is None:
        return
    for token in re.findall(r"\b\d\d:\d\d\b", out):
        hh, mm = int(token[:2]), int(token[3:])
        assert clock.time_said(hh, mm, clock="24h", language=g["locale"]) == token
    words = ("de", "a") if g["locale"] == "es" else ("from", "to")
    pattern = rf"{words[0]} (\d\d:\d\d) {words[1]} (\d\d:\d\d)"
    for match in re.finditer(pattern, out):
        said = clock.range_said(match[1], match[2], clock="24h", language=g["locale"])
        assert match[0] == said


@pytest.mark.parametrize("g", GOLDENS["when_text"], ids=lambda g: f"{g['zone']}-{g['at']}")
def test_24h_when_on_another_day_matches_todays_when_text(g: dict[str, Any]) -> None:
    """«el viernes 4 a las 16:00» sigue igual cuando la cita no es hoy ni mañana;
    «hoy» y «mañana» son nuevos también en 24 h (4.2)."""
    at = _at(g["at"])
    said = clock.when_said(
        at, now=at - timedelta(days=3), zone=ZoneInfo(g["zone"]), clock="24h", language="es"
    )
    assert said == g["out"]


# ── el formato de cada país (T005) ──────────────────────────────────────────


def test_business_clock_by_country() -> None:
    assert business_clock("VE") == "12h"
    assert business_clock("AR") == "12h"
    assert business_clock("GR") == "12h"
    assert business_clock("ES") == "24h"
    assert business_clock("BR") == "24h"
    assert business_clock(None) == "24h"
    assert business_clock("XX") == "24h"


def test_the_chosen_format_wins() -> None:
    assert business_clock("VE", chosen="24h") == "24h"
    assert business_clock("ES", chosen="12h") == "12h"
    assert business_clock(None, chosen="12h") == "12h"


def test_exactly_the_23_cldr_countries_say_12h() -> None:
    assert {c for c, v in COUNTRIES.items() if v.clock == "12h"} == TWELVE_HOUR


def test_greece_and_cyprus_write_in_the_platform_language() -> None:
    """En 12 h por su país, pero «p. m.»: el idioma de la plataforma, no el griego."""
    for country in ("GR", "CY"):
        bc = BusinessClock.of("Europe/Athens", country=country)
        assert (bc.clock, bc.language) == ("12h", "es")
        assert bc.time_said(15, 0) == "3:00 p. m."
    us = BusinessClock.of("America/New_York", country="US")
    assert us.time_said(15, 0) == "3:00 PM"


def test_an_invalid_zone_falls_back_to_utc_without_db() -> None:
    bc = BusinessClock.of("Mars/Olympus_Mons", country="VE")
    assert bc.zone_name == "UTC"
    assert bc.zone == ZoneInfo("UTC")
    assert bc.clock == "12h"


# ── load_clock: el negocio del contexto ─────────────────────────────────────


def test_load_clock_takes_no_tenant_id() -> None:
    assert list(inspect.signature(load_clock).parameters) == ["session"]


async def _business(
    db_session: AsyncSession,
    *,
    timezone: str,
    country: str | None,
    **profile: Any,
) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    async with db_session.begin():
        db_session.add(
            Tenant(
                id=tenant_id,
                name="Reloj",
                slug=f"t-{tenant_id.hex[:10]}",
                timezone=timezone,
            )
        )
    async with tenant_scoped_session(db_session, tenant_id):
        db_session.add(
            BusinessProfile(
                tenant_id=tenant_id,
                niche="Barbería",
                timezone=timezone,
                country=country,
                **profile,
            )
        )
    return tenant_id


async def test_load_clock_reads_the_business_in_context(db_session: AsyncSession) -> None:
    ve = await _business(db_session, timezone="America/Caracas", country="VE")
    es = await _business(db_session, timezone="Europe/Madrid", country="ES")
    async with tenant_scoped_session(db_session, ve):
        got = await load_clock(db_session)
    assert got == BusinessClock(
        zone_name="America/Caracas", zone=ZoneInfo("America/Caracas"), clock="12h", language="es"
    )
    async with tenant_scoped_session(db_session, es):
        got = await load_clock(db_session)
    assert (got.zone_name, got.clock, got.language) == ("Europe/Madrid", "24h", "es")


async def test_load_clock_without_a_business_in_context_fails(db_session: AsyncSession) -> None:
    with pytest.raises(IsolationViolation):
        await load_clock(db_session)


async def test_an_invalid_zone_falls_back_to_utc_and_is_logged(db_session: AsyncSession) -> None:
    tid = await _business(db_session, timezone="Mars/Olympus_Mons", country="VE")
    with capture_logs() as logs:
        async with tenant_scoped_session(db_session, tid):
            got = await load_clock(db_session)
    assert (got.zone_name, got.zone, got.clock) == ("UTC", ZoneInfo("UTC"), "12h")
    hits = [e for e in logs if e.get("event") == "business.clock.unknown_timezone"]
    assert len(hits) == 1
    assert hits[0]["tenant_id"] == str(tid)
    assert hits[0]["timezone"] == "Mars/Olympus_Mons"


async def test_load_clock_uses_the_format_chosen_in_the_profile(db_session: AsyncSession) -> None:
    """1.6: la ficha manda sobre el país, en los dos sentidos."""
    ve = await _business(db_session, timezone="America/Caracas", country="VE", time_format="24h")
    es = await _business(db_session, timezone="Europe/Madrid", country="ES", time_format="12h")
    plain = await _business(db_session, timezone="Europe/Madrid", country="ES")
    async with tenant_scoped_session(db_session, ve):
        assert (await load_clock(db_session)).clock == "24h"
    async with tenant_scoped_session(db_session, es):
        assert (await load_clock(db_session)).clock == "12h"
    async with tenant_scoped_session(db_session, plain):
        assert (await load_clock(db_session)).clock == "24h"

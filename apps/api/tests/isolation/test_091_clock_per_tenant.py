"""Garantía 5 (rozada) — spec 091: el reloj del negocio es de cada negocio.

Tres negocios en el mismo proceso: A en VE («America/Caracas», 12 h por país), B en ES
(«Europe/Madrid», 24 h) y C en ES. Después B elige «12 h» en la ficha. Lo que se
comprueba, en ``load_clock``, en el ``AgentBundle`` del worker, en la nota de la hora,
en el prompt compilado y en ``reservas.find_slots``: ninguno lleva la zona, el formato
ni el horario de otro, aunque se compilen intercalados.

El ``BusinessClock`` sale del contexto (``require_current_tenant``): ninguna función
pública del reloj ni de ``said`` acepta un ``tenant_id`` del llamante.

_Requisitos: 1.1, 3.1, 3.3_
"""

from __future__ import annotations

import inspect
import re
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from nexus_mcp.servers.reservas import said as said_module
from nexus_mcp.servers.reservas import tools as reservas_tools
from nexus_worker.runtime.agent_loader import bundle_of
from nexus_worker.runtime.turn_clock import now_note
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_context, tenant_scoped_session
from nexus_api.db.models import AgentConfig, BusinessProfile, Tenant
from nexus_api.services.business import clock as clock_module
from nexus_api.services.business.clock import BusinessClock, load_clock
from tests.integration.business._business_world import (
    WEEKDAYS,
    Biz,
    active_prompt,
    if_match,
    new_business,
    read,
    seed_agent,
    shifts,
    write,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

# Cada negocio, un horario que ningún otro tiene: si uno se cuela en otro prompt, se ve.
HOURS = {
    "a": ("09:00", "17:30", "9:00 a. m.", "5:30 p. m."),
    "b": ("10:15", "19:45", "10:15 a. m.", "7:45 p. m."),
    "c": ("08:20", "16:40", "8:20 a. m.", "4:40 p. m."),
}
NOW = datetime(2026, 12, 3, 20, 30, tzinfo=UTC)  # 16:30 en Caracas, 21:30 en Madrid


async def _make(client: Any, db: AsyncSession, world: dict[str, Any], key: str) -> Biz:
    if key == "a":
        return await new_business(
            client,
            db,
            world,
            name="Jemma Salón",
            country="VE",
            timezone="America/Caracas",
            price_currency="USD",
        )
    return await new_business(client, db, world, name=f"Cultor {key.upper()}")


async def _put(client: Any, biz: Biz, body: dict[str, Any]) -> None:
    now = await read(client, biz, "/basics")
    resp = await client.put(
        f"{biz.url}/basics", json=body, headers={**biz.headers(), **if_match(now["revision"])}
    )
    assert resp.status_code == 200, resp.text


@pytest.fixture
async def world(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> dict[str, tuple[Biz, uuid.UUID]]:
    """Tres negocios con su horario propio y un agente vivo; el prompt ya lo lleva."""
    out: dict[str, tuple[Biz, uuid.UUID]] = {}
    for key in ("a", "b", "c"):
        biz = await _make(client, db_session, console_world, key)
        opens, closes, _, _ = HOURS[key]
        week = {"layout": "blocks", "days": {d: shifts((opens, closes)) for d in WEEKDAYS}}
        await write(client, biz, "PUT", "/hours", week, revision=0)
        _agent, cfg = await seed_agent(
            db_session, biz.tenant_id, name="Recepción", prompt="Eres Sofía."
        )
        await _put(client, biz, {"info": f"Desde 1998 ({key})"})
        out[key] = (biz, cfg)
    return out


async def _prompt(db: AsyncSession, world: dict[str, tuple[Biz, uuid.UUID]], key: str) -> str:
    biz, cfg = world[key]
    return await active_prompt(db, biz.tenant_id, cfg)


async def _clock(db: AsyncSession, biz: Biz) -> BusinessClock:
    with tenant_context(biz.tenant_id):
        async with tenant_scoped_session(db, biz.tenant_id):
            return await load_clock(db)


async def _bundle(db: AsyncSession, biz: Biz, cfg_id: uuid.UUID) -> Any:
    async with tenant_scoped_session(db, biz.tenant_id):
        cfg = await db.get(AgentConfig, cfg_id)
        assert cfg is not None
        return await bundle_of(db, biz.tenant_id, cfg)


def _only_its_own(
    prompt: str, own: str, world_keys: tuple[str, ...], clocks: dict[str, str]
) -> None:
    """El prompt de ``own`` lleva su horario en su formato y ninguna cifra de otro."""
    opens, closes, opens12, closes12 = HOURS[own]
    mine = (opens12, closes12) if clocks[own] == "12h" else (opens, closes)
    for hour in mine:
        assert hour in prompt, (own, hour)
    other_hours = {h for k in world_keys if k != own for h in HOURS[k][:2] + HOURS[k][2:]}
    assert not [h for h in other_hours if h in prompt], (own, prompt)
    if clocks[own] == "12h":
        for raw in (opens, closes):  # «10:15» dentro de «10:15 a. m.» no cuenta
            assert not re.search(rf"(?<![\d:]){raw}(?! [ap]\. m\.)", prompt), (own, raw)
    else:
        assert opens12 not in prompt and closes12 not in prompt


# ── dos negocios, dos relojes ───────────────────────────────────────────────


async def test_each_business_resolves_its_own_clock_bundle_note_and_prompt(
    client: Any, db_session: AsyncSession, world: dict[str, tuple[Biz, uuid.UUID]]
) -> None:
    a, _ = world["a"]
    b, _ = world["b"]
    c, _ = world["c"]

    clocks = {k: await _clock(db_session, world[k][0]) for k in "abc"}
    assert (clocks["a"].zone_name, clocks["a"].clock) == ("America/Caracas", "12h")
    assert (clocks["b"].zone_name, clocks["b"].clock) == ("Europe/Madrid", "24h")
    assert (clocks["c"].zone_name, clocks["c"].clock) == ("Europe/Madrid", "24h")

    # Compilar intercalado: una edición de la ficha de B entre dos de A y C.
    for biz, key in ((a, "a"), (b, "b"), (a, "a"), (c, "c"), (b, "b")):
        await _put(client, biz, {"info": f"Desde 1998 ({key}) otra vez"})
    fmt = {"a": "12h", "b": "24h", "c": "24h"}
    for key in "abc":
        _only_its_own(await _prompt(db_session, world, key), key, ("a", "b", "c"), fmt)

    # El AgentBundle de cada uno y la nota de la hora que sale de él.
    notes = {}
    for key in "abc":
        biz, cfg = world[key]
        bundle = await _bundle(db_session, biz, cfg)
        assert (bundle.timezone, bundle.clock) == (clocks[key].zone_name, clocks[key].clock)
        notes[key] = now_note(bundle.timezone, clock=bundle.clock, now=NOW)
    assert "America/Caracas" in notes["a"] and "4:30 p. m." in notes["a"]
    assert "Europe/Madrid" not in notes["a"] and "21:30" not in notes["a"]
    assert "Europe/Madrid" in notes["b"] and "21:30." in notes["b"]
    assert "America/Caracas" not in notes["b"] and "p. m." not in notes["b"]
    assert "12 horas" in notes["a"] and "12 horas" not in notes["b"]
    assert notes["b"] == notes["c"].replace("(c)", "(b)")


class _TenantSession:
    """Una sesión falsa que contesta ``Tenant`` y ``BusinessProfile`` del negocio en
    cuyo contexto se llama: el reloj sale de ``load_clock``, no de un argumento."""

    def __init__(self, rows: dict[uuid.UUID, tuple[str, str, str | None]]) -> None:
        self.rows = rows

    async def get(self, model: type, key: uuid.UUID) -> Any:
        zone, country, chosen = self.rows[key]
        if model is Tenant:
            return SimpleNamespace(timezone=zone)
        if model is BusinessProfile:
            return SimpleNamespace(timezone=zone, country=country, time_format=chosen)
        return None


class _Ctx:
    def __init__(self, zone: ZoneInfo) -> None:
        self.tz = zone
        self.mode = "capacity"
        self.hours = object()
        self.settings = SimpleNamespace(
            mode="capacity", max_party=None, agent_min_notice_minutes=0, agent_max_days_ahead=30
        )

    def day_ranges(self, _day: date) -> list[tuple[time, time]]:
        return [(time(9, 0), time(20, 0))]

    def local(self, at: datetime) -> datetime:
        return at.astimezone(self.tz)

    def at(self, day: date, t: time) -> datetime:
        return datetime.combine(day, t, tzinfo=self.tz)

    def today(self, now: datetime) -> date:
        return now.astimezone(self.tz).date()


async def _find_slots(
    monkeypatch: pytest.MonkeyPatch, tenant_id: uuid.UUID, rows: dict[uuid.UUID, Any]
) -> dict[str, Any]:
    session = _TenantSession(rows)

    @asynccontextmanager
    async def fake_tool_session() -> Any:
        yield session

    zone = ZoneInfo(rows[tenant_id][0])
    slots = [SimpleNamespace(at=datetime.combine(date(2026, 12, 4), time(15, 0), tzinfo=zone))]

    async def fake_ctx(_s: Any) -> _Ctx:
        return _Ctx(zone)

    async def fake_capacity_day(*_a: Any, **_kw: Any) -> Any:
        return SimpleNamespace(slots=slots, blocked=[], people=[], rules=None)

    monkeypatch.setattr(reservas_tools, "tool_session", fake_tool_session)
    monkeypatch.setattr(reservas_tools, "_ctx", fake_ctx)
    monkeypatch.setattr(reservas_tools, "_now", lambda: datetime(2026, 12, 3, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(reservas_tools, "capacity_day", fake_capacity_day)
    monkeypatch.setattr(
        reservas_tools, "capacity_fit", lambda *_a, **_kw: SimpleNamespace(fits=True, left=2)
    )
    monkeypatch.setattr(reservas_tools, "first_fit", lambda *_a, **_kw: slots[0].at)
    with tenant_context(tenant_id):
        env = await reservas_tools.FindSlots().invoke({"date": "2026-12-04", "party_size": 2})
    result: dict[str, Any] = env["result"]
    return result


async def test_find_slots_says_the_time_only_in_the_context_of_a_12h_business(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    rows = {a: ("America/Caracas", "VE", None), b: ("Europe/Madrid", "ES", None)}

    for _ in range(2):  # intercalado: B, A, B, A
        res_a = await _find_slots(monkeypatch, a, rows)
        res_b = await _find_slots(monkeypatch, b, rows)
        assert res_a["slots"][0]["said"] == "3:00 p. m."
        assert res_a["first_fit_said"] == "3:00 p. m."
        assert "said" not in res_b["slots"][0] and "first_fit_said" not in res_b
        assert res_b["slots"][0]["time"] == "15:00"


# ── el tercer caso: B elige «12 h» en la ficha ──────────────────────────────


async def test_choosing_12h_in_b_changes_nothing_in_a_or_in_another_spanish_business(
    client: Any, db_session: AsyncSession, world: dict[str, tuple[Biz, uuid.UUID]]
) -> None:
    a, a_cfg = world["a"]
    b, b_cfg = world["b"]
    c, c_cfg = world["c"]
    a_prompt = await _prompt(db_session, world, "a")
    c_prompt = await _prompt(db_session, world, "c")
    a_bundle = await _bundle(db_session, a, a_cfg)
    c_bundle = await _bundle(db_session, c, c_cfg)

    await _put(client, b, {"time_format": "12h"})

    clocks = {k: await _clock(db_session, world[k][0]) for k in "abc"}
    assert [clocks[k].clock for k in "abc"] == ["12h", "12h", "24h"]
    assert (clocks["b"].zone_name, clocks["c"].zone_name) == ("Europe/Madrid",) * 2
    # B dice su horario en 12 h; A y C, byte a byte lo que tenían.
    fmt = {"a": "12h", "b": "12h", "c": "24h"}
    for key in "abc":
        _only_its_own(await _prompt(db_session, world, key), key, ("a", "b", "c"), fmt)
    assert await _prompt(db_session, world, "a") == a_prompt
    assert await _prompt(db_session, world, "c") == c_prompt

    # Los AgentBundle: B pasa a 12 h con su zona; A y C no se mueven.
    b_bundle = await _bundle(db_session, b, b_cfg)
    assert (b_bundle.timezone, b_bundle.clock) == ("Europe/Madrid", "12h")
    for before, key in ((a_bundle, "a"), (c_bundle, "c")):
        after = await _bundle(db_session, world[key][0], world[key][1])
        assert (after.timezone, after.clock) == (before.timezone, before.clock)
        assert after.system_prompt == before.system_prompt
    assert c_bundle.clock == "24h"

    # La nota: B en 12 h con la hora de Madrid; C, la de siempre.
    note_b = now_note(b_bundle.timezone, clock=b_bundle.clock, now=NOW)
    note_c = now_note(c_bundle.timezone, clock=c_bundle.clock, now=NOW)
    assert "9:30 p. m." in note_b and "12 horas" in note_b
    assert "21:30." in note_c and "12 horas" not in note_c and "p. m." not in note_c


async def test_find_slots_follows_the_choice_of_each_business(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    b, c = uuid.uuid4(), uuid.uuid4()
    rows = {b: ("Europe/Madrid", "ES", "12h"), c: ("Europe/Madrid", "ES", None)}
    res_b = await _find_slots(monkeypatch, b, rows)
    res_c = await _find_slots(monkeypatch, c, rows)
    assert res_b["slots"][0]["said"] == "3:00 p. m."
    assert "said" not in res_c["slots"][0]


# ── el contexto manda, no el llamante ───────────────────────────────────────


def _public_callables() -> list[Any]:
    found: list[Any] = []
    for module in (clock_module, said_module):
        for name, obj in vars(module).items():
            if name.startswith("_") or getattr(obj, "__module__", None) != module.__name__:
                continue
            if inspect.isfunction(obj):
                found.append(obj)
            elif inspect.isclass(obj):
                found.extend(
                    m
                    for n, m in vars(obj).items()
                    if not n.startswith("_") and inspect.isfunction(m)
                )
    return found


async def test_no_public_function_takes_a_tenant_id_from_the_caller() -> None:
    funcs = _public_callables()
    assert len(funcs) > 10, funcs
    for fn in funcs:
        params = set(inspect.signature(fn).parameters)
        assert not params & {"tenant_id", "tenant", "tid"}, (fn.__qualname__, params)
    assert list(inspect.signature(load_clock).parameters) == ["session"]


async def test_load_clock_without_a_tenant_context_refuses(db_session: AsyncSession) -> None:
    with pytest.raises(Exception) as err:
        await load_clock(db_session)
    assert "tenant" in type(err.value).__name__.lower() or "tenant" in str(err.value).lower()

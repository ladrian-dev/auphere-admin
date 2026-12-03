"""Spec 091, T032 — el paso de despliegue único ``scripts/recompile_12h.py`` (research D13).

Al desplegar, ``business_profiles.time_format`` es ``NULL`` en todos los negocios:
los de los 23 países de 12 h pasan a decir sus horas en 12 h, pero el horario de su
prompt sigue compilado en 24 h hasta que algo lo recompile. Este paso lo hace, una
vez, como cualquier cambio de la ficha (``writes.py``: ``bump_content_rev`` +
``recompile_active_versions``):

- solo toca negocios cuyo formato efectivo es «12h» (país y ``time_format``);
- no crea ``agent_configs`` nuevas (sin versión nueva) ni marca pruebas como
  desactualizadas (sin pasada de pruebas), y avisa al worker;
- no cambia el prompt de uno en 24 h;
- la fila de compilación guardada es la del prompt nuevo: el insert es
  ``on_conflict_do_nothing``, y un ``content_rev`` repetido dejaría la vieja;
- ``--dry-run`` lista negocio, país, partner y agentes sin escribir, y marca los
  agentes cuyas instrucciones piden otro formato (la regla de T026). Es la lista
  que usa T078.

_Requisitos: 1.4, 3.1_
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import Agent, AgentConfig, AgentVersionCompilation, BusinessProfile
from nexus_api.services.business import compilation
from scripts import recompile_12h
from tests.integration.business._business_world import (
    WEEKDAYS,
    Biz,
    active_prompt,
    new_business,
    seed_agent,
    shifts,
    write,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

#: Las instrucciones de la v35 de Jemma, con la frase que pide 24 h.
JEMMA = (
    "Eres la recepcionista de Jemma's Hair Salón.\n"
    "Límites: no ofrezcas citas fuera del horario. Utiliza el formato de 24 horas.\n"
)
CULTOR = "Eres Sofía, de Barbería Cultor.\n"
WEEK = {"layout": "blocks", "days": {d: shifts(("09:00", "17:30")) for d in WEEKDAYS}}
PHRASE_24H = "Abrimos lunes a viernes de 09:00 a 17:30."
PHRASE_12H = "Abrimos lunes a viernes de 9:00 a. m. a 5:30 p. m."
#: Un agente con AgentSpec (el que hoy crea el constructor), con la frase en una regla.
SPEC: dict[str, Any] = {
    "schema_version": "1",
    "mode": "structured",
    "identity": {"name": "Ventas", "description": "Atiende las citas del salón."},
    "voice": {"languages": ["es"]},
    "instructions": {"sections": [{"title": "Qué haces", "body": "Das citas."}]},
    "rules": ["Utiliza el formato de 24 horas."],
    "services": {"mode": "all", "faqs": []},
    "escalation": {},
    "tools": [],
    "ai_disclosure": {"decided": False},
    "model_policy": {"kind": "pinned", "deployment": "nexus/current-binding"},
    "memory": {"scope": "shared"},
}


async def _set_time_format(db: AsyncSession, biz: Biz, value: str | None) -> None:
    async with tenant_scoped_session(db, biz.tenant_id):
        await db.execute(
            sa.update(BusinessProfile)
            .where(BusinessProfile.tenant_id == biz.tenant_id)
            .values(time_format=value)
        )


async def _content_rev(db: AsyncSession, biz: Biz) -> int:
    async with tenant_scoped_session(db, biz.tenant_id):
        rev = await db.scalar(
            sa.select(BusinessProfile.content_rev).execution_options(populate_existing=True)
        )
    return int(rev or 0)


async def _versions(db: AsyncSession, biz: Biz) -> int:
    async with tenant_scoped_session(db, biz.tenant_id):
        return int(await db.scalar(sa.select(sa.func.count()).select_from(AgentConfig)) or 0)


async def _compilations_at(db: AsyncSession, biz: Biz, rev: int) -> list[AgentVersionCompilation]:
    async with tenant_scoped_session(db, biz.tenant_id):
        rows = list(
            await db.scalars(
                sa.select(AgentVersionCompilation)
                .where(AgentVersionCompilation.business_rev == rev)
                .execution_options(populate_existing=True)
            )
        )
    assert rows, f"no compilation row at business_rev={rev}"
    return rows


async def _spec_agent(db: AsyncSession, biz: Biz) -> tuple[uuid.UUID, uuid.UUID]:
    """Un segundo agente, con AgentSpec; su prompt lo compila la escritura del horario."""
    agent_id, cfg_id = await seed_agent(db, biz.tenant_id, name="Ventas", prompt="x")
    async with tenant_scoped_session(db, biz.tenant_id):
        cfg = await db.get(AgentConfig, cfg_id)
        assert cfg is not None
        cfg.spec = SPEC
        await db.flush()
    return agent_id, cfg_id


async def _facts_clock(db: AsyncSession, biz: Biz, agent_id: uuid.UUID) -> str:
    """``Facts.clock`` tal como lo arma ``load_facts`` (lo lee la revisión)."""
    async with tenant_scoped_session(db, biz.tenant_id):
        agent = await db.get(Agent, agent_id, populate_existing=True)
        assert agent is not None
        return (await compilation.load_facts(db, agent)).clock


async def _business(
    client: Any,
    db: AsyncSession,
    world: dict[str, Any],
    *,
    name: str,
    country: str,
    timezone: str,
    currency: str,
    prompt: str,
    chosen: str | None = None,
    with_spec: bool = False,
) -> tuple[Biz, uuid.UUID, uuid.UUID]:
    """Un negocio con su horario y un agente con la versión activa compilada **como
    antes de desplegar**: en 24 h (con ``time_format="24h"`` mientras se compila) y
    luego con ``time_format`` en ``chosen``, sin recompilar, como queda tras la
    migración. ``with_spec``: además, un segundo agente con AgentSpec."""
    biz = await new_business(
        client,
        db,
        world,
        name=name,
        country=country,
        timezone=timezone,
        price_currency=currency,
    )
    await _set_time_format(db, biz, "24h")
    agent_id, cfg_id = await seed_agent(db, biz.tenant_id, name="Recepción", prompt=prompt)
    if with_spec:
        await _spec_agent(db, biz)
    await db.commit()
    await write(client, biz, "PUT", "/hours", WEEK, revision=0)
    await compilation.drain_invalidations()
    await _set_time_format(db, biz, chosen)
    return biz, agent_id, cfg_id


async def _drain(pubsub: Any) -> list[str]:
    out: list[str] = []
    for _ in range(20):
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if message is None:
            await asyncio.sleep(0.02)
            continue
        out.append(str(message["data"]))
    return out


async def test_the_deploy_step_recompiles_only_12h_businesses(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    test_engine: Any,
    fake_redis: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_api.services.testing import suites

    jemma, jemma_agent, jemma_cfg = await _business(
        client,
        db_session,
        console_world,
        name="Jemma's Hair Salón",
        country="VE",
        timezone="America/Caracas",
        currency="USD",
        prompt=JEMMA,
        with_spec=True,
    )
    async with tenant_scoped_session(db_session, jemma.tenant_id):
        ventas_agent, ventas_cfg = (
            (
                await db_session.execute(
                    sa.select(AgentConfig.agent_id, AgentConfig.id).where(
                        AgentConfig.spec.is_not(None)
                    )
                )
            )
            .tuples()
            .one()
        )
    cultor, cultor_agent, cultor_cfg = await _business(
        client,
        db_session,
        console_world,
        name="Barbería Cultor",
        country="ES",
        timezone="Europe/Madrid",
        currency="EUR",
        prompt=CULTOR,
    )
    # Un negocio de Argentina que eligió 24 h en su ficha: se queda en 24 h (1.6).
    chose, chose_agent, chose_cfg = await _business(
        client,
        db_session,
        console_world,
        name="Peluquería Palermo",
        country="AR",
        timezone="America/Argentina/Buenos_Aires",
        currency="USD",
        prompt=CULTOR,
        chosen="24h",
    )

    before = {
        b.ref: (
            await _content_rev(db_session, b),
            await active_prompt(db_session, b.tenant_id, cfg),
            await _versions(db_session, b),
        )
        for b, cfg in ((jemma, jemma_cfg), (cultor, cultor_cfg), (chose, chose_cfg))
    }
    for _rev, prompt, _n in before.values():
        assert PHRASE_24H in prompt, "every prompt starts compiled in 24 h"
    ventas_before = await active_prompt(db_session, jemma.tenant_id, ventas_cfg)
    assert PHRASE_24H in ventas_before and "Ventas" in ventas_before
    # ``Facts.clock`` es el formato efectivo: país y ``time_format`` (lo lee la revisión).
    assert await _facts_clock(db_session, jemma, jemma_agent) == "12h"
    assert await _facts_clock(db_session, cultor, cultor_agent) == "24h"
    assert await _facts_clock(db_session, chose, chose_agent) == "24h"

    stale_calls: list[str] = []

    async def no_stale(*_a: Any, **_k: Any) -> int:
        stale_calls.append("stale")
        return 0

    monkeypatch.setattr(suites, "mark_stale", no_stale)
    monkeypatch.setattr(suites, "mark_client_stale", no_stale)

    pubsub = fake_redis.pubsub()
    await pubsub.subscribe(compilation.INVALIDATE_CHANNEL)
    await pubsub.get_message(timeout=1)  # the subscribe confirmation
    factory = async_sessionmaker(bind=test_engine, expire_on_commit=False)

    # ── --dry-run: la lista, sin escribir ───────────────────────────────────
    report = await recompile_12h.run(factory, dry_run=True)
    assert report.dry_run is True and report.failed == []
    assert [b.tenant_id for b in report.businesses] == [jemma.tenant_id]
    (line,) = report.businesses
    assert line.country == "VE"
    assert line.name == "Jemma's Hair Salón"
    assert line.partner is not None
    legacy, structured = line.agents
    assert legacy.agent_id == jemma_agent and legacy.name == "Recepción"
    assert legacy.marks == ("Utiliza el formato de 24 horas",), "its prompt asks for 24 h"
    assert structured.agent_id == ventas_agent and structured.name == "Ventas"
    assert structured.marks == ("Utiliza el formato de 24 horas",), "its spec rule asks for 24 h"
    text = recompile_12h.render(report)
    assert (
        "Jemma's Hair Salón" in text and "VE" in text and "Utiliza el formato de 24 horas" in text
    )
    assert "Barbería Cultor" not in text and "Peluquería Palermo" not in text
    for b, cfg in ((jemma, jemma_cfg), (cultor, cultor_cfg), (chose, chose_cfg)):
        rev, prompt, n = before[b.ref]
        assert await _content_rev(db_session, b) == rev, "the dry run writes nothing"
        assert await active_prompt(db_session, b.tenant_id, cfg) == prompt
    assert await _drain(pubsub) == [], "the dry run tells the worker nothing"

    # ── de verdad ───────────────────────────────────────────────────────────
    report = await recompile_12h.run(factory, dry_run=False)
    assert report.dry_run is False and report.failed == []
    assert [b.tenant_id for b in report.businesses] == [jemma.tenant_id]

    rev_before, prompt_before, versions_before = before[jemma.ref]
    new_rev = await _content_rev(db_session, jemma)
    assert new_rev == rev_before + 1
    prompt = await active_prompt(db_session, jemma.tenant_id, jemma_cfg)
    assert prompt != prompt_before
    assert prompt.startswith(JEMMA), "the instructions go first, byte for byte"
    assert PHRASE_12H in prompt and PHRASE_24H not in prompt
    assert await _versions(db_session, jemma) == versions_before, "no new version"
    ventas = await active_prompt(db_session, jemma.tenant_id, ventas_cfg)
    assert PHRASE_12H in ventas and PHRASE_24H not in ventas, "the AgentSpec version too"
    rows = await _compilations_at(db_session, jemma, new_rev)
    assert {r.agent_config_id: r.prompt for r in rows} == {jemma_cfg: prompt, ventas_cfg: ventas}
    for row in rows:
        assert row.sha256 == hashlib.sha256(row.prompt.encode()).hexdigest()

    for b, cfg in ((cultor, cultor_cfg), (chose, chose_cfg)):
        rev, old, n = before[b.ref]
        assert await _content_rev(db_session, b) == rev, f"{b.ref}: a 24 h business is not touched"
        assert await active_prompt(db_session, b.tenant_id, cfg) == old
        assert await _versions(db_session, b) == n

    assert sorted(await _drain(pubsub)) == sorted(
        [f"{jemma.tenant_id}:{jemma_agent}", f"{jemma.tenant_id}:{ventas_agent}"]
    )
    assert stale_calls == [], "no agent test suite goes stale"
    await pubsub.aclose()


async def test_the_dry_run_works_before_the_migration(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    test_engine: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D13 corre ``--dry-run`` contra prod **antes** de fusionar, cuando la columna
    ``time_format`` aún no existe: la lista sale por el país solo. El paso de verdad
    se niega a correr sin la migración."""
    jemma, _agent, _cfg = await _business(
        client,
        db_session,
        console_world,
        name="Jemma's Hair Salón",
        country="VE",
        timezone="America/Caracas",
        currency="USD",
        prompt=JEMMA,
    )
    chose, _a, _c = await _business(
        client,
        db_session,
        console_world,
        name="Peluquería Palermo",
        country="AR",
        timezone="America/Argentina/Buenos_Aires",
        currency="USD",
        prompt=CULTOR,
        chosen="24h",
    )

    async def no_column(_session: AsyncSession) -> bool:
        return False

    monkeypatch.setattr(recompile_12h, "has_time_format", no_column)
    factory = async_sessionmaker(bind=test_engine, expire_on_commit=False)

    report = await recompile_12h.run(factory, dry_run=True)
    # Sin la columna nadie ha elegido nada: Argentina sale en 12 h, como al desplegar.
    assert {b.tenant_id for b in report.businesses} == {jemma.tenant_id, chose.tenant_id}

    with pytest.raises(recompile_12h.MigrationMissing):
        await recompile_12h.run(factory, dry_run=False)

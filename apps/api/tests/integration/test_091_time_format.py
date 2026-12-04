"""Spec 091, T075 — el formato de hora elegido en la ficha (``contracts/api-fields.md``
§La ficha; research D9).

- ``GET …/business/basics`` dice ``time_format`` («country», «12h» o «24h»), el
  formato del país (``country_clock``), el que manda (``clock``) y un ejemplo
  (``clock_example``).
- ``PUT …/basics`` con ``time_format``: «country» guarda ``NULL``; no mandarlo (o
  mandar ``null``) no cambia nada; otro valor da 422 ``field: "time_format"``.
- Elegir un formato, o cambiar de país, recompila el prompt de los agentes vivos
  sin versión nueva ni pasada de pruebas y, **después de confirmar**, avisa al
  worker (``PROMOTE_CHANNEL`` con el negocio) para que suelte su ``AgentBundle``
  (1.7). Un 412 no escribe ni avisa.
- ``set_business_clock`` solo escribe el negocio del contexto.
- Aislamiento (garantía 5): elegir «12 h» en A no cambia ``load_clock`` ni el
  prompt de B, en el mismo proceso.
- Quien no puede editar la ficha recibe lo mismo que hoy.

_Requisitos: 1.5, 1.6, 1.7_
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.admin.agent_configs import PROMOTE_CHANNEL
from nexus_api.core.errors import IsolationViolation
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import AgentConfig, BusinessProfile, Job
from nexus_api.services.business import compilation, profile_edits, writes
from nexus_api.services.business.clock import load_clock
from nexus_api.services.business.sections import Actor
from tests.conftest import add_console_member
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

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

WEEK = {"layout": "blocks", "days": {d: shifts(("09:00", "17:30")) for d in WEEKDAYS}}
ACTOR = Actor(kind="partner_member", id="user_tests", origin="console")


async def _ve(client: Any, db: AsyncSession, world: dict[str, Any]) -> Biz:
    return await new_business(
        client,
        db,
        world,
        name="Jemma's Hair Salón",
        country="VE",
        timezone="America/Caracas",
        price_currency="USD",
    )


async def _es(client: Any, db: AsyncSession, world: dict[str, Any], name: str = "Cultor") -> Biz:
    return await new_business(client, db, world, name=name)


async def _put(client: Any, biz: Biz, body: dict[str, Any], *, expect: int = 200) -> Any:
    now = await read(client, biz, "/basics")
    resp = await client.put(
        f"{biz.url}/basics", json=body, headers={**biz.headers(), **if_match(now["revision"])}
    )
    assert resp.status_code == expect, resp.text
    return resp


async def _stored(db: AsyncSession, biz: Biz) -> str | None:
    async with tenant_scoped_session(db, biz.tenant_id):
        profile = await db.get(BusinessProfile, biz.tenant_id, populate_existing=True)
        assert profile is not None
        return profile.time_format


async def _clock_of(db: AsyncSession, biz: Biz) -> str:
    async with tenant_scoped_session(db, biz.tenant_id):
        return (await load_clock(db)).clock


async def _count(db: AsyncSession, biz: Biz) -> tuple[int, int]:
    """Las versiones de agente y las pasadas de pruebas del negocio."""
    async with tenant_scoped_session(db, biz.tenant_id):
        configs = await db.scalar(sa.select(sa.func.count()).select_from(AgentConfig))
        passes = await db.scalar(
            sa.select(sa.func.count()).select_from(Job).where(Job.kind.in_(("tests", "publish")))
        )
    return int(configs or 0), int(passes or 0)


async def _agent_with_hours(client: Any, db: AsyncSession, biz: Biz) -> uuid.UUID:
    """Un agente vivo cuyo prompt ya lleva el horario de la ficha (de 9:00 a
    17:30): se siembra y una edición de la ficha lo recompila."""
    await write(client, biz, "PUT", "/hours", WEEK, revision=0)
    _agent, cfg = await seed_agent(db, biz.tenant_id, name="Recepción", prompt="Eres Sofía.")
    await _put(client, biz, {"info": "Desde 1998"})
    return cfg


async def _heard(pubsub: Any) -> list[str]:
    """Lo que llegó al canal del worker, después de esperar a lo que corre al confirmar."""
    await writes.drain_after_commit()
    out: list[str] = []
    while True:
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if message is None:
            return out
        out.append(str(message["data"]))


@pytest.fixture
async def promote(fake_redis: Any) -> Any:
    pubsub = fake_redis.pubsub()
    await pubsub.subscribe(PROMOTE_CHANNEL)
    await pubsub.get_message(timeout=1)  # la confirmación de la suscripción
    yield pubsub
    await pubsub.aclose()


@pytest.fixture
def recompiled(monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID]:
    """Los negocios cuyos agentes vivos se recompilaron (la función de verdad corre)."""
    calls: list[uuid.UUID] = []
    real = compilation.recompile_active_versions

    async def spy(session: AsyncSession, *, content_rev: int) -> None:
        from nexus_api.core.tenant_context import require_current_tenant

        calls.append(require_current_tenant())
        await real(session, content_rev=content_rev)

    monkeypatch.setattr(compilation, "recompile_active_versions", spy)
    return calls


# ── lo que dice la ficha ────────────────────────────────────────────────────


async def test_without_a_choice_the_country_says_it(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    ve = await read(client, await _ve(client, db_session, console_world), "/basics")
    assert (ve["time_format"], ve["country_clock"], ve["clock"], ve["clock_example"]) == (
        "country",
        "12h",
        "12h",
        "3:00 p. m.",
    )
    es = await read(client, await _es(client, db_session, console_world), "/basics")
    assert (es["time_format"], es["country_clock"], es["clock"], es["clock_example"]) == (
        "country",
        "24h",
        "24h",
        "15:00",
    )


# ── elegir ──────────────────────────────────────────────────────────────────


async def test_choosing_12h_in_spain_is_what_rules(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
) -> None:
    """Un negocio sin horario ni agentes: el prompt no cambia, y aun así el
    worker tiene que soltar el formato que guarda en su ``AgentBundle``."""
    es = await _es(client, db_session, console_world)
    before = await _count(db_session, es)

    out = (await _put(client, es, {"time_format": "12h"})).json()
    assert (out["time_format"], out["country_clock"], out["clock"], out["clock_example"]) == (
        "12h",
        "24h",
        "12h",
        "3:00 p. m.",
    )
    assert await _stored(db_session, es) == "12h"
    assert await _clock_of(db_session, es) == "12h"
    assert es.tenant_id in recompiled
    assert await _heard(promote) == [str(es.tenant_id)]
    assert await _count(db_session, es) == before, "no new version, no test pass"

    again = (await _put(client, es, {"time_format": "24h"})).json()
    assert (again["clock"], again["clock_example"]) == ("24h", "15:00")
    assert await _stored(db_session, es) == "24h"
    assert await _heard(promote) == [str(es.tenant_id)]


async def test_country_goes_back_to_null(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    ve = await _ve(client, db_session, console_world)
    await _put(client, ve, {"time_format": "24h"})
    assert await _stored(db_session, ve) == "24h"
    assert await _clock_of(db_session, ve) == "24h"

    out = (await _put(client, ve, {"time_format": "country"})).json()
    assert (out["time_format"], out["clock"], out["clock_example"]) == (
        "country",
        "12h",
        "3:00 p. m.",
    )
    assert await _stored(db_session, ve) is None
    assert await _clock_of(db_session, ve) == "12h"


async def test_not_sending_it_or_sending_null_changes_nothing(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    es = await _es(client, db_session, console_world)
    await _put(client, es, {"time_format": "12h"})
    revision = (await read(client, es, "/basics"))["revision"]

    out = (await _put(client, es, {"info": "Desde 1998"})).json()
    assert out["time_format"] == "12h" and out["info"] == "Desde 1998"
    nothing = (await _put(client, es, {"time_format": None})).json()
    assert nothing["time_format"] == "12h" and nothing["revision"] == revision + 1
    assert await _stored(db_session, es) == "12h"


@pytest.mark.parametrize("value", ["13h", "12H", "", "country "])
async def test_another_value_is_refused_on_its_field(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], value: Any
) -> None:
    es = await _es(client, db_session, console_world)
    resp = await _put(client, es, {"time_format": value}, expect=422)
    assert resp.json()["detail"] == {"code": "invalid_time_format", "field": "time_format"}
    assert await _stored(db_session, es) is None


async def test_a_stale_revision_writes_and_tells_nothing(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], promote: Any
) -> None:
    es = await _es(client, db_session, console_world)
    revision = (await read(client, es, "/basics"))["revision"]
    await _put(client, es, {"info": "Desde 1998"})
    await _heard(promote)

    resp = await client.put(
        f"{es.url}/basics",
        json={"time_format": "12h"},
        headers={**es.headers(), **if_match(revision)},
    )
    assert resp.status_code == 412, resp.text
    assert await _stored(db_session, es) is None
    assert await _heard(promote) == []


async def test_it_stays_in_the_history_and_undoes(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    """Como cualquier otro campo de los datos básicos: queda en el historial de la
    ficha, con su auditoría, y se deshace."""
    from nexus_api.db.models import AuditLog, BusinessChange
    from nexus_api.services.business import history

    es = await _es(client, db_session, console_world)
    await _put(client, es, {"time_format": "12h"})
    async with tenant_scoped_session(db_session, es.tenant_id):
        change = (
            await db_session.scalars(
                sa.select(BusinessChange)
                .where(BusinessChange.section == "basics")
                .order_by(BusinessChange.at.desc())
                .limit(1)
            )
        ).one()
        audited = await db_session.scalar(
            sa.select(sa.func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "business.section_updated")
        )
    assert change.before["business"]["time_format"] == "country"
    assert change.after["business"]["time_format"] == "12h"
    assert audited

    async with tenant_scoped_session(db_session, es.tenant_id):
        await history.undo(db_session, change.id, ctx=writes.WriteContext(actor=ACTOR))
    assert await _stored(db_session, es) is None


# ── recompilar y avisar ─────────────────────────────────────────────────────


async def test_changing_the_country_recompiles_and_tells_the_worker(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
) -> None:
    """1.7 sin esperar a US4: un país con otro formato y «Según el país»."""
    es = await _es(client, db_session, console_world)
    cfg = await _agent_with_hours(client, db_session, es)
    assert "17:30" in await active_prompt(db_session, es.tenant_id, cfg)
    before = await _count(db_session, es)
    await _heard(promote)
    recompiled.clear()

    out = (await _put(client, es, {"country": "VE"})).json()
    assert (out["clock"], out["country_clock"], out["time_format"]) == ("12h", "12h", "country")
    assert es.tenant_id in recompiled
    assert str(es.tenant_id) in await _heard(promote)
    prompt = await active_prompt(db_session, es.tenant_id, cfg)
    assert "5:30 p. m." in prompt and "17:30" not in prompt
    assert await _count(db_session, es) == before


async def test_the_worker_hears_only_after_commit(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], promote: Any
) -> None:
    es = await _es(client, db_session, console_world)
    await _heard(promote)

    async with tenant_scoped_session(db_session, es.tenant_id):
        assert await profile_edits.set_business_clock(db_session, es.tenant_id, "12h", actor=ACTOR)
        assert await _heard(promote) == [], "not before the commit"
    assert await _heard(promote) == [str(es.tenant_id)]

    with pytest.raises(RuntimeError):
        async with tenant_scoped_session(db_session, es.tenant_id):
            await profile_edits.set_business_clock(db_session, es.tenant_id, "24h", actor=ACTOR)
            raise RuntimeError("rollback")
    assert await _heard(promote) == [], "a rollback tells nothing"
    assert await _stored(db_session, es) == "12h"

    async with tenant_scoped_session(db_session, es.tenant_id):
        same = await profile_edits.set_business_clock(db_session, es.tenant_id, "12h", actor=ACTOR)
    assert same is False and await _heard(promote) == []


async def test_set_business_clock_writes_only_the_business_in_context(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    a = await _es(client, db_session, console_world, name="Cultor A")
    b = await _es(client, db_session, console_world, name="Cultor B")
    with pytest.raises(IsolationViolation):
        async with tenant_scoped_session(db_session, a.tenant_id):
            await profile_edits.set_business_clock(db_session, b.tenant_id, "12h", actor=ACTOR)
    assert await _stored(db_session, a) is None
    assert await _stored(db_session, b) is None


# ── aislamiento (garantía 5) ────────────────────────────────────────────────


async def test_choosing_12h_in_one_business_leaves_another_alone(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    a = await _es(client, db_session, console_world, name="Cultor A")
    b = await _es(client, db_session, console_world, name="Cultor B")
    prompts = {}
    for biz in (a, b):
        prompts[biz.tenant_id] = await _agent_with_hours(client, db_session, biz)
    b_before = await active_prompt(db_session, b.tenant_id, prompts[b.tenant_id])
    assert "17:30" in b_before

    await _put(client, a, {"time_format": "12h"})

    assert await _clock_of(db_session, a) == "12h"
    assert "5:30 p. m." in await active_prompt(db_session, a.tenant_id, prompts[a.tenant_id])
    assert await _clock_of(db_session, b) == "24h"
    assert await active_prompt(db_session, b.tenant_id, prompts[b.tenant_id]) == b_before
    assert (await read(client, b, "/basics"))["clock"] == "24h"


# ── permisos ────────────────────────────────────────────────────────────────


async def test_who_cannot_edit_the_ficha_gets_what_they_get_today(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    es = await _es(client, db_session, console_world)
    analyst = await add_console_member(
        db_session, partner_id=console_world["a"]["partner_id"], role="analyst"
    )
    revision = (await read(client, es, "/basics"))["revision"]
    for body in ({"info": "Desde 1998"}, {"time_format": "12h"}):
        resp = await client.put(
            f"{es.url}/basics", json=body, headers={**analyst["headers"](), **if_match(revision)}
        )
        assert resp.status_code == 403, resp.text
    assert await _stored(db_session, es) is None

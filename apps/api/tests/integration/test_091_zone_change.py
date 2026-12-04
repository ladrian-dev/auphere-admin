"""Spec 091, T061 — una sola zona por negocio (Historia 4, research D9).

Cambie desde donde cambie —el panel (``PUT /admin/tenants/{id}``), la ficha
(``update_basics``) o el alta de la consola—:

- ``tenants.timezone == business_profiles.timezone``, en la misma operación;
- se recompila el prompt activo de sus agentes (``recompile_active_versions``);
- el worker oye ``PROMOTE_CHANNEL`` con el negocio **solo después de confirmar**;
- las rutinas se recalculan en la zona nueva (spec 082, 3.7);
- un cambio de país sigue el mismo final.

Un negocio sin ficha (de antes de la 047, o recién dado de alta en el panel) solo
cambia la zona del negocio: no se le crea la ficha, que nacerá con esa zona.

_Requisitos: 7.1, 7.3_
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
from nexus_api.db.models import AgentConfig, BusinessProfile, Job, Partner, Tenant
from nexus_api.services.business import compilation, profile_edits, writes
from nexus_api.services.business.sections import Actor
from nexus_api.services.schedules import service as schedules_service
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
ACTOR = Actor(kind="operator", id="admin:tests", origin="admin")
CARACAS = "America/Caracas"


# ── ayudas ──────────────────────────────────────────────────────────────────


async def _zones(db: AsyncSession, tenant_id: uuid.UUID) -> tuple[str, str | None]:
    """``(tenants.timezone, business_profiles.timezone)``; ``None`` sin ficha."""
    async with tenant_scoped_session(db, tenant_id):
        tenant = await db.get(Tenant, tenant_id, populate_existing=True)
        profile = await db.get(BusinessProfile, tenant_id, populate_existing=True)
    assert tenant is not None
    return tenant.timezone, profile.timezone if profile is not None else None


async def _count(db: AsyncSession, tenant_id: uuid.UUID) -> tuple[int, int]:
    """Las versiones de agente y las pasadas de pruebas del negocio."""
    async with tenant_scoped_session(db, tenant_id):
        configs = await db.scalar(sa.select(sa.func.count()).select_from(AgentConfig))
        passes = await db.scalar(
            sa.select(sa.func.count()).select_from(Job).where(Job.kind.in_(("tests", "publish")))
        )
    return int(configs or 0), int(passes or 0)


async def _agent_with_hours(client: Any, db: AsyncSession, biz: Biz) -> uuid.UUID:
    """Un agente vivo cuyo prompt ya lleva el horario de la ficha."""
    await write(client, biz, "PUT", "/hours", WEEK, revision=0)
    _agent, cfg = await seed_agent(db, biz.tenant_id, name="Recepción", prompt="Eres Sofía.")
    now = await read(client, biz, "/basics")
    resp = await client.put(
        f"{biz.url}/basics",
        json={"info": "Desde 1998"},
        headers={**biz.headers(), **if_match(now["revision"])},
    )
    assert resp.status_code == 200, resp.text
    return cfg


async def _put_basics(client: Any, biz: Biz, body: dict[str, Any]) -> dict[str, Any]:
    now = await read(client, biz, "/basics")
    resp = await client.put(
        f"{biz.url}/basics", json=body, headers={**biz.headers(), **if_match(now["revision"])}
    )
    assert resp.status_code == 200, resp.text
    out: dict[str, Any] = resp.json()
    return out


async def _heard(pubsub: Any) -> list[str]:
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
    await pubsub.get_message(timeout=1)
    yield pubsub
    await pubsub.aclose()


@pytest.fixture
def recompiled(monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID]:
    """Los negocios cuyos agentes vivos se recompilaron (la función de verdad corre)."""
    from nexus_api.core.tenant_context import require_current_tenant

    calls: list[uuid.UUID] = []
    real = compilation.recompile_active_versions

    async def spy(session: AsyncSession, *, content_rev: int) -> None:
        calls.append(require_current_tenant())
        await real(session, content_rev=content_rev)

    monkeypatch.setattr(compilation, "recompile_active_versions", spy)
    return calls


@pytest.fixture
def routines(monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID]:
    """Los negocios cuyas rutinas se recalcularon (spec 082, 3.7)."""
    calls: list[uuid.UUID] = []
    real = schedules_service.recompute_for_tenant

    async def spy(session: AsyncSession, tenant_id: uuid.UUID) -> int:
        calls.append(tenant_id)
        return await real(session, tenant_id)

    monkeypatch.setattr(schedules_service, "recompute_for_tenant", spy)
    return calls


# ── desde el panel ──────────────────────────────────────────────────────────


async def test_from_the_admin_panel_the_ficha_and_the_prompt_follow(
    client: Any,
    admin_headers: dict[str, str],
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
    routines: list[uuid.UUID],
) -> None:
    """Escenario 4.1: hoy el panel solo escribía ``tenants.timezone``."""
    biz = await new_business(client, db_session, console_world, name="Jemma")
    cfg = await _agent_with_hours(client, db_session, biz)
    before = await _count(db_session, biz.tenant_id)
    await _heard(promote)
    recompiled.clear()

    resp = await client.put(
        f"/admin/tenants/{biz.tenant_id}", headers=admin_headers, json={"timezone": CARACAS}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["timezone"] == CARACAS
    assert await _zones(db_session, biz.tenant_id) == (CARACAS, CARACAS)
    assert biz.tenant_id in recompiled
    assert biz.tenant_id in routines
    # El negocio entero (su zona y su reloj en el AgentBundle) y, como el prompt
    # dice la zona, el agente recompilado.
    heard = await _heard(promote)
    assert str(biz.tenant_id) in heard
    assert f"{biz.tenant_id}:" in " ".join(heard)
    assert await _count(db_session, biz.tenant_id) == before, "no new version, no test pass"
    assert "17:30" in await active_prompt(db_session, biz.tenant_id, cfg)
    # La ficha también lo dice.
    assert (await read(client, biz, "/basics"))["timezone"] == CARACAS


async def test_the_admin_panel_heals_a_ficha_that_drifted(
    client: Any,
    admin_headers: dict[str, str],
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
) -> None:
    """Producción tiene fichas con otra zona (el panel escribía solo el negocio):
    volver a guardar la del negocio las iguala."""
    biz = await new_business(client, db_session, console_world, name="Cultor")
    async with tenant_scoped_session(db_session, biz.tenant_id):
        await db_session.execute(
            sa.update(BusinessProfile)
            .where(BusinessProfile.tenant_id == biz.tenant_id)
            .values(timezone="UTC")
        )
    assert await _zones(db_session, biz.tenant_id) == ("Europe/Madrid", "UTC")
    await _heard(promote)

    resp = await client.put(
        f"/admin/tenants/{biz.tenant_id}", headers=admin_headers, json={"timezone": "Europe/Madrid"}
    )
    assert resp.status_code == 200, resp.text
    assert await _zones(db_session, biz.tenant_id) == ("Europe/Madrid", "Europe/Madrid")
    assert await _heard(promote) == [str(biz.tenant_id)]


async def test_the_same_zone_twice_writes_and_tells_nothing(
    client: Any,
    admin_headers: dict[str, str],
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
) -> None:
    biz = await new_business(client, db_session, console_world, name="Cultor")
    await _heard(promote)
    recompiled.clear()
    resp = await client.put(
        f"/admin/tenants/{biz.tenant_id}", headers=admin_headers, json={"timezone": "Europe/Madrid"}
    )
    assert resp.status_code == 200, resp.text
    assert recompiled == []
    assert await _heard(promote) == []


async def test_a_business_without_a_ficha_changes_only_its_zone(
    client: Any,
    admin_headers: dict[str, str],
    db_session: AsyncSession,
    seed_tenants: dict[str, uuid.UUID],
    promote: Any,
    routines: list[uuid.UUID],
) -> None:
    """Sin ficha no se crea una (``ensure_profile`` copiaría el mercado al país y
    cambiaría su formato): la zona va al negocio y el worker suelta su reloj. La
    ficha, cuando nazca, nace con esa zona."""
    from nexus_api.services.business.section_write import ensure_profile

    tid = seed_tenants["a"]
    resp = await client.put(
        f"/admin/tenants/{tid}", headers=admin_headers, json={"timezone": CARACAS}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["clock"] == "24h"
    assert await _zones(db_session, tid) == (CARACAS, None)
    assert tid in routines
    assert await _heard(promote) == [str(tid)]

    async with tenant_scoped_session(db_session, tid):
        await ensure_profile(db_session)
    assert await _zones(db_session, tid) == (CARACAS, CARACAS)


async def test_the_admin_panel_refuses_an_empty_zone(
    client: Any, admin_headers: dict[str, str], db_session: AsyncSession, seed_tenants: Any
) -> None:
    tid = seed_tenants["a"]
    for body in ({"timezone": None}, {"timezone": "Mars/Olympus"}):
        resp = await client.put(f"/admin/tenants/{tid}", headers=admin_headers, json=body)
        assert resp.status_code == 422, resp.text
    assert (await _zones(db_session, tid))[0] == "UTC"


# ── desde la ficha ──────────────────────────────────────────────────────────


async def test_from_the_ficha_both_change_recompile_and_tell(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
    routines: list[uuid.UUID],
) -> None:
    biz = await new_business(client, db_session, console_world, name="Jemma")
    await _agent_with_hours(client, db_session, biz)
    before = await _count(db_session, biz.tenant_id)
    await _heard(promote)
    recompiled.clear()

    out = await _put_basics(client, biz, {"timezone": CARACAS})
    assert out["timezone"] == CARACAS
    assert await _zones(db_session, biz.tenant_id) == (CARACAS, CARACAS)
    assert biz.tenant_id in recompiled
    assert biz.tenant_id in routines
    assert str(biz.tenant_id) in await _heard(promote)
    assert await _count(db_session, biz.tenant_id) == before


async def test_from_the_v1_edit_the_ficha_and_the_prompt_follow(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
    routines: list[uuid.UUID],
) -> None:
    """Requisitos 7.1 y 7.3: la edición ``{name, timezone}`` de la consola de antes
    escribía solo ``tenants.timezone``; ahora pasa por el mismo escritor."""
    biz = await new_business(client, db_session, console_world, name="Jemma")
    cfg = await _agent_with_hours(client, db_session, biz)
    partner = await db_session.get(Partner, biz.partner_id)
    assert partner is not None
    partner.console_v2_enabled_at = None  # a partner still on the console of before
    await db_session.commit()
    before = await _count(db_session, biz.tenant_id)
    await _heard(promote)
    recompiled.clear()
    routines.clear()

    resp = await client.patch(
        f"/console/clients/{biz.ref}", headers=biz.headers(), json={"timezone": CARACAS}
    )
    assert resp.status_code == 200, resp.text
    assert await _zones(db_session, biz.tenant_id) == (CARACAS, CARACAS)
    assert biz.tenant_id in recompiled
    assert biz.tenant_id in routines
    assert str(biz.tenant_id) in await _heard(promote)
    assert await _count(db_session, biz.tenant_id) == before
    assert "17:30" in await active_prompt(db_session, biz.tenant_id, cfg)


async def test_a_country_change_follows_the_same_end(
    client: Any,
    db_session: AsyncSession,
    console_world: dict[str, Any],
    promote: Any,
    recompiled: list[uuid.UUID],
) -> None:
    biz = await new_business(client, db_session, console_world, name="Jemma")
    cfg = await _agent_with_hours(client, db_session, biz)
    await _heard(promote)
    recompiled.clear()

    await _put_basics(client, biz, {"country": "VE", "timezone": CARACAS})
    assert await _zones(db_session, biz.tenant_id) == (CARACAS, CARACAS)
    assert biz.tenant_id in recompiled
    assert str(biz.tenant_id) in await _heard(promote)
    assert "5:30 p. m." in await active_prompt(db_session, biz.tenant_id, cfg)


# ── desde el alta de la consola ─────────────────────────────────────────────


async def test_the_console_alta_is_born_with_one_zone(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    """El alta no cambia una zona: el negocio y su ficha nacen con la misma, en la
    misma transacción (inventario de T060)."""
    biz = await new_business(
        client, db_session, console_world, name="Jemma", country="VE", timezone=CARACAS
    )
    assert await _zones(db_session, biz.tenant_id) == (CARACAS, CARACAS)


# ── la función ──────────────────────────────────────────────────────────────


async def test_the_worker_hears_only_after_commit(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], promote: Any
) -> None:
    biz = await new_business(client, db_session, console_world, name="Cultor")
    await _heard(promote)

    async with tenant_scoped_session(db_session, biz.tenant_id):
        assert await profile_edits.set_business_zone(
            db_session, biz.tenant_id, CARACAS, actor=ACTOR
        )
        assert await _heard(promote) == [], "not before the commit"
    assert await _heard(promote) == [str(biz.tenant_id)]

    with pytest.raises(RuntimeError):
        async with tenant_scoped_session(db_session, biz.tenant_id):
            await profile_edits.set_business_zone(
                db_session, biz.tenant_id, "Europe/Madrid", actor=ACTOR
            )
            raise RuntimeError("rollback")
    assert await _heard(promote) == [], "a rollback tells nothing"
    assert await _zones(db_session, biz.tenant_id) == (CARACAS, CARACAS)


async def test_it_only_writes_the_business_in_context(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    a = await new_business(client, db_session, console_world, name="Uno")
    b = await new_business(client, db_session, console_world, name="Dos")
    with pytest.raises(IsolationViolation):
        async with tenant_scoped_session(db_session, a.tenant_id):
            await profile_edits.set_business_zone(db_session, b.tenant_id, CARACAS, actor=ACTOR)
    assert await _zones(db_session, b.tenant_id) == ("Europe/Madrid", "Europe/Madrid")


async def test_an_invalid_zone_is_refused_on_its_field(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any]
) -> None:
    biz = await new_business(client, db_session, console_world, name="Cultor")
    with pytest.raises(profile_edits.InvalidField) as exc:
        async with tenant_scoped_session(db_session, biz.tenant_id):
            await profile_edits.set_business_zone(
                db_session, biz.tenant_id, "europe/madrid", actor=ACTOR
            )
    assert (exc.value.field, exc.value.code) == ("timezone", "invalid_timezone")

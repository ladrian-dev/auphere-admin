"""Spec 088 T021 — lo que el origen usaba para llegar al cliente se cierra (4.4-4.6).

Sobre el mundo de ``tests/_move_088.py``, antes y después del traslado:

- **claves** (4.4): barriendo todas las rutas que dependen de
  ``require_tenant_key`` (sacadas del router), la clave viva y la rotada en
  gracia pasan antes y dan 401 después; cada una deja su ``tenant_key.revoke``;
  una clave que se crea después para el cliente sí pasa.
- **máquinas** (4.5): el enlace de la máquina de A queda cerrado; barriendo
  todas las rutas ``/device/*`` con su credencial, nada nombra al cliente; la
  presencia de la persona de A deja de ofrecer la máquina; una máquina de B se
  vincula con el cliente.
- **enlace de alta** (4.6, D13): su token responde como uno revocado.
- **Companion** (D15): una ejecución de A sobre el hilo viejo ligado al cliente,
  por las dos rutas que arrancan ejecuciones, no apunta consumo a su nombre.

Datos sintéticos: los cuerpos no llevan teléfonos ni correos.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog, DeviceClientLink, PartnerDevice, PartnerWallet
from nexus_api.db.models.companion import CompanionThread
from nexus_api.main import app
from nexus_api.services.device_presence import principal_presence
from tests._move_088 import MoveWorld, money_operator, move, move_world
from tests.conftest import console_headers

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]


def _depends_on(route: APIRoute, name: str) -> bool:
    stack = list(route.dependant.dependencies)
    while stack:
        dep = stack.pop()
        if name in getattr(dep.call, "__qualname__", ""):
            return True
        stack.extend(dep.dependencies)
    return False


def _routes_with(name: str) -> list[tuple[str, str]]:
    found = [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and _depends_on(route, name)
        for method in sorted(route.methods)
    ]
    assert found, f"ninguna ruta depende de {name}: el barrido no probaría nada"
    return found


def _path(path: str) -> str:
    return path.replace("{message_id}", str(uuid.uuid4()))


async def _statuses(client: Any, plaintext: str) -> dict[str, int]:
    """Lo que responde cada ruta de clave de cliente con esta clave. Un cuerpo
    vacío: pasar la credencial da 422 (o 404), no pasarla da 401."""
    out: dict[str, int] = {}
    for method, path in _routes_with("require_tenant_key"):
        resp = await client.request(
            method,
            _path(path),
            json={} if method != "GET" else None,
            headers={"Authorization": f"Bearer {plaintext}"},
        )
        out[f"{method} {path}"] = resp.status_code
    return out


async def _move(client: Any, world: MoveWorld, headers: dict[str, str]) -> None:
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text


# ── las claves (4.4) ───────────────────────────────────────────────────────


async def test_the_origins_keys_stop_and_a_new_one_works(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    for _key_id, plaintext in (world.live_key, world.grace_key):
        before = await _statuses(client, plaintext)
        assert 401 not in before.values(), before

    await _move(client, world, money)

    for _key_id, plaintext in (world.live_key, world.grace_key):
        after = await _statuses(client, plaintext)
        assert set(after.values()) == {401}, after
    revoked = (
        await db_session.scalars(
            sa.select(AuditLog.target).where(
                AuditLog.tenant_id == world.tenant_id, AuditLog.action == "tenant_key.revoke"
            )
        )
    ).all()
    await db_session.commit()
    assert sorted(revoked) == sorted(f"key:{k}" for k, _p in (world.live_key, world.grace_key))

    created = await client.post(f"/admin/tenants/{world.tenant_id}/api-keys", headers=money)
    assert created.status_code == 201, created.text
    assert created.json()["key"]["partner_id"] == str(world.dest.partner_id)
    fresh = await _statuses(client, created.json()["plaintext"])
    assert 401 not in fresh.values(), fresh


# ── las máquinas (4.5) ─────────────────────────────────────────────────────

#: Un cuerpo válido por ruta de la máquina; la que no está va con ``{}``.
_DEVICE_BODIES: dict[str, dict[str, Any] | None] = {
    "/device/poll": None,
    "/device/result": {"execution_id": str(uuid.uuid4()), "outcome": "completada"},
}


async def _device_texts(client: Any, world: MoveWorld) -> dict[str, tuple[int, str]]:
    """Cada ruta de la máquina de A con su credencial. ``/device/renew`` va la
    última: cambia la generación de la credencial."""
    bodies = {
        **_DEVICE_BODIES,
        "/device/links": {"client_ref": world.ref, "workdir": "/Users/origen/cliente"},
    }
    routes = sorted(
        _routes_with("require_device"), key=lambda mp: (mp[1] == "/device/renew", mp[1])
    )
    out: dict[str, tuple[int, str]] = {}
    for method, path in routes:
        body = bodies.get(path, {})
        resp = await client.request(
            method,
            path,
            json=body if method != "GET" else None,
            headers={"Authorization": f"Bearer {world.device_token}"},
        )
        out[f"{method} {path}"] = (resp.status_code, resp.text)
    return out


async def _presence(world: MoveWorld) -> str:
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(
            session, world.origin.partner_id, principal_id=world.origin.user_id
        )
        return await principal_presence(session)


async def test_the_origins_machine_no_longer_reaches_the_client(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    poll = await client.get(
        "/device/poll", headers={"Authorization": f"Bearer {world.device_token}"}
    )
    assert poll.status_code == 200 and world.ref in poll.text  # el control
    assert await _presence(world) == "presente"

    await _move(client, world, money)

    removed = await db_session.scalar(
        sa.select(DeviceClientLink.removed_at).where(DeviceClientLink.id == world.device_link_id)
    )
    await db_session.commit()
    assert removed is not None
    secrets = {
        "ref": world.ref,
        "tenant_id": str(world.tenant_id),
        "name": world.name,
        **{k: v for k, v in vars(world.marks).items()},
    }
    for route, (code, text) in (await _device_texts(client, world)).items():
        leaked = sorted(label for label, value in secrets.items() if value in text)
        assert not leaked, (route, code, leaked)
        if route == "POST /device/links":
            assert code == 404, (route, code, text)
    assert await _presence(world) == "ausente"

    # Una máquina de B se vincula con el cliente desde la consola de B.
    machine = PartnerDevice(
        id=uuid.uuid4(),
        partner_id=world.dest.partner_id,
        principal_id=world.dest.user_id,
        display_name="mac-del-destino",
        hostname="mac-del-destino.local",
        platform="macos",
        last_heartbeat_at=datetime.now(UTC),
    )
    db_session.add(machine)
    await db_session.commit()
    linked = await client.post(
        f"/console/workstation/devices/{machine.id}/clients",
        json={"client_ref": world.ref},
        headers=world.dest.headers(),
    )
    assert linked.status_code == 201, linked.text


# ── el enlace de alta (4.6, D13) ───────────────────────────────────────────


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


async def test_the_signup_link_answers_like_a_revoked_one(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    url = f"/console/channel-signup/{world.signup_token}"
    assert (await client.get(url, headers=_svc())).json()["state"] == "valid"

    await _move(client, world, money)

    info = await client.get(url, headers=_svc())
    assert info.status_code == 200 and info.json()["state"] == "revoked"
    assert info.json()["business_name"] is None
    used = await client.post(url, headers=_svc(), json={"code": "abc", "waba_id": "W-088"})
    assert used.status_code == 410, used.text
    assert used.json()["detail"]["code"] == "link_revoked"


# ── el Companion (D15) ─────────────────────────────────────────────────────


def _metering_provider(*, propose: str | None = None) -> Any:
    """Un proveedor en memoria que mide como el real (``collector``) y, con
    ``propose``, propone un cambio de prompt sobre esa referencia."""
    from nexus_worker.runtime.llm import InMemoryProvider, ToolCall

    def _answer(_call: Any) -> str:
        from nexus_worker.metering import collector

        collector.record_llm_usage(
            model="anthropic/claude-sonnet-4-6",
            task="build",
            provider="anthropic",
            usage={"prompt_tokens": 100, "completion_tokens": 20},
        )
        return "Hecho."

    rounds = {"n": 0}

    def _tools(_call: Any) -> list[Any]:
        rounds["n"] += 1
        if propose is None or rounds["n"] > 1:
            return []
        return [
            ToolCall(
                id="t0",
                name="console.propose_prompt",
                arguments={"client_ref": propose, "system_prompt": "Responde breve."},
            )
        ]

    return InMemoryProvider(responder=_answer, tool_caller=_tools)


async def _usage_rows(fake_redis: Any, tenant_id: uuid.UUID) -> int:
    from nexus_worker.metering.consumer import drain_once

    await drain_once(fake_redis, consumer_name="test-088")
    async with get_sessionmaker()() as session, session.begin():
        n = await session.scalar(
            sa.text("SELECT count(*) FROM usage_records WHERE tenant_id = :t"),
            {"t": str(tenant_id)},
        )
    return int(n or 0)


async def _closed(run_id: str, principal_id: str) -> None:
    from nexus_api.core.principal_context import apply_principal_to_session
    from nexus_api.db.models.companion import CompanionRun

    deadline = asyncio.get_running_loop().time() + 10
    while asyncio.get_running_loop().time() < deadline:
        async with get_sessionmaker()() as session, session.begin():
            await apply_principal_to_session(session, principal_id)
            run = await session.get(CompanionRun, uuid.UUID(run_id))
            if run is not None and run.status not in ("running", "awaiting_action"):
                return
        await asyncio.sleep(0.05)
    raise AssertionError("el run no se cerró a tiempo")


async def _pending_action(principal_id: str, after: datetime) -> Any:
    from nexus_api.core.principal_context import apply_principal_to_session
    from nexus_api.db.models.companion import CompanionAction

    deadline = asyncio.get_running_loop().time() + 10
    while asyncio.get_running_loop().time() < deadline:
        async with get_sessionmaker()() as session, session.begin():
            await apply_principal_to_session(session, principal_id)
            row = await session.scalar(
                sa.select(CompanionAction)
                .where(CompanionAction.proposed_at > after)
                .order_by(CompanionAction.proposed_at.desc())
                .limit(1)
            )
            if row is not None:
                return row
        await asyncio.sleep(0.05)
    raise AssertionError("la acción no se propuso a tiempo")


async def _turn(client: Any, world: MoveWorld) -> str:
    started = await client.post(
        f"/console/companion/threads/{world.thread_id}/runs",
        json={"prompt": "Revisa el cliente"},
        headers=world.origin.headers(),
    )
    assert started.status_code == 202, started.text
    run_id = str(started.json()["run_id"])
    return run_id


async def _proposal_then_resume(
    client: Any, world: MoveWorld, fake_redis: Any, *, between: Any
) -> tuple[int, int]:
    """Un turno que propone (y se aparca), ``between`` y la decisión: la
    ejecución de ``resume`` es la segunda ruta que arranca ejecuciones. Devuelve
    las filas del cliente antes y después de la reanudación."""
    from nexus_api.api.console import companion as companion_api

    since = datetime.now(UTC)
    companion_api.set_provider_for_tests(_metering_provider(propose=world.ref))
    run_id = await _turn(client, world)
    action = await _pending_action(world.origin.user_id, since)
    await asyncio.sleep(0.3)  # lo medido hasta aparcarse, ya en el flujo
    before = await _usage_rows(fake_redis, world.tenant_id)
    await between()
    companion_api.set_provider_for_tests(_metering_provider())
    resumed = await client.post(
        f"/console/companion/runs/{run_id}/resume",
        json={"action_id": str(action.id), "decision": "cancel"},
        headers=world.origin.headers(),
    )
    assert resumed.status_code in (200, 202), resumed.text
    await _closed(str(resumed.json().get("run_id", run_id)), world.origin.user_id)
    return before, await _usage_rows(fake_redis, world.tenant_id)


async def test_a_companion_run_of_the_origin_no_longer_meters_on_the_client(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str], fake_redis: Any
) -> None:
    from nexus_worker.metering import collector

    from nexus_api.api.console import companion as companion_api

    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    # El Companion gasta del pool del plan: el origen lo tiene entero.
    await db_session.execute(
        sa.update(PartnerWallet)
        .where(PartnerWallet.partner_id == world.origin.partner_id)
        .values(
            included_remaining=500_000, included_expires_at=datetime.now(UTC) + timedelta(days=30)
        )
    )
    # Las propuestas se hacen en modo construcción, como en la consola.
    await db_session.execute(
        sa.update(CompanionThread).where(CompanionThread.id == world.thread_id).values(mode="build")
    )
    await db_session.commit()
    await fake_redis.delete(collector.USAGE_STREAM)

    async def nothing() -> None:
        return None

    async def moved() -> None:
        await _move(client, world, money)

    try:
        # El control, antes del traslado: las dos rutas apuntan al cliente.
        companion_api.set_provider_for_tests(_metering_provider())
        before_turn = await _usage_rows(fake_redis, world.tenant_id)
        await _closed(await _turn(client, world), world.origin.user_id)
        after_turn = await _usage_rows(fake_redis, world.tenant_id)
        assert after_turn > before_turn, "el turno no midió: la prueba no probaría nada"
        parked, resumed = await _proposal_then_resume(client, world, fake_redis, between=nothing)
        assert resumed > parked, "la reanudación no midió: la prueba no probaría nada"

        # Tras el traslado, ni la reanudación ni un turno nuevo apuntan nada.
        parked, resumed = await _proposal_then_resume(client, world, fake_redis, between=moved)
        assert resumed == parked, "la reanudación de A midió sobre el cliente trasladado"
        companion_api.set_provider_for_tests(_metering_provider())
        await _closed(await _turn(client, world), world.origin.user_id)
        assert await _usage_rows(fake_redis, world.tenant_id) == resumed, (
            "un turno nuevo de A midió sobre el cliente trasladado"
        )
    finally:
        companion_api.reset_graph_cache_for_tests()

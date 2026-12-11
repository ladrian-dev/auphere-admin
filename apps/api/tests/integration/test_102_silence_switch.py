"""Spec 102 (requisito 4.6, D4, T039): el interruptor del silencio.

``GET/PUT /admin/platform/agent-silence`` pone la decisión de callar, para toda
la plataforma y sin desplegar, en ``off``, ``shadow`` u ``on``:

- leer pide el token de administración; cambiar, además, un operador habilitado
  con el permiso ``platform`` (spec 079): sin él, ``403 forbidden``; deshabilitado,
  ``400``, como en el resto de rutas de operador. En los dos casos no cambia nada;
- un modo que no existe da 422;
- el cambio queda en la auditoría, sin negocio (es de la plataforma);
- el worker lo lee con una caché de 300 s, y ``invalidate()`` lo ve al momento;
- sin la clave, el modo es ``off``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
import sqlalchemy as sa

from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog
from nexus_api.services import agent_silence
from tests.integration.models.test_agent_model_admin import _operator
from tests.integration.models.test_agent_respond_default import _audits, _operator_as

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

URL = "/admin/platform/agent-silence"


@pytest_asyncio.fixture(autouse=True)
async def _no_setting() -> AsyncIterator[None]:
    async def clear() -> None:
        async with get_sessionmaker()() as session, session.begin():
            await session.execute(
                sa.text("DELETE FROM platform_settings WHERE key = :k"),
                {"k": agent_silence.SETTING_KEY},
            )
        agent_silence.invalidate()

    await clear()
    yield
    await clear()


async def test_without_the_key_the_mode_is_off(client, admin_headers) -> None:
    resp = await client.get(URL, headers=admin_headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["mode"] == "off"
    assert await agent_silence.current_mode() == "off"


async def test_reading_needs_the_admin_token(client) -> None:
    assert (await client.get(URL)).status_code in (401, 403)


async def test_changing_needs_an_operator(client, admin_headers) -> None:
    resp = await client.put(URL, headers=admin_headers, json={"mode": "shadow"})

    # Como el resto de rutas de operador: sin ``X-Operator-Id``, 400.
    assert resp.status_code in (400, 401, 403), resp.text
    assert await agent_silence.current_mode() == "off"


async def test_an_operator_changes_the_mode_and_it_is_audited(
    client, admin_headers, db_session
) -> None:
    headers = await _operator(db_session, admin_headers)

    resp = await client.put(URL, headers=headers, json={"mode": "shadow"})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "shadow"
    assert body["set_by"].startswith("operator:")
    assert (await client.get(URL, headers=admin_headers)).json()["mode"] == "shadow"
    async with get_sessionmaker()() as session:
        row = (
            await session.execute(
                sa.select(AuditLog)
                .where(AuditLog.action == "admin.platform.agent_silence_mode")
                .order_by(AuditLog.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert row.tenant_id is None
    assert row.before_json == {"mode": "off"}
    assert row.after_json == {"mode": "shadow"}


AUDIT = "admin.platform.agent_silence_mode"


async def _still_off(client, admin_headers, audits: int) -> None:  # type: ignore[no-untyped-def]
    view = await client.get(URL, headers=admin_headers)
    assert view.status_code == 200, view.text
    assert (view.json()["mode"], view.json()["set_by"]) == ("off", None)
    assert await _audits(AUDIT) == audits


async def test_a_disabled_operator_cannot_change_it(client, admin_headers, db_session) -> None:
    headers = await _operator_as(db_session, admin_headers, disabled=True)
    audits = await _audits(AUDIT)

    resp = await client.put(URL, headers=headers, json={"mode": "on"})

    # Una cuenta deshabilitada no es un operador (spec 052, R6.3): 400, como sin él.
    assert resp.status_code == 400, resp.text
    await _still_off(client, admin_headers, audits)


@pytest.mark.parametrize("role", ["qa_operator", "viewer"])
async def test_only_platform_changes_it(client, admin_headers, db_session, role) -> None:
    headers = await _operator_as(db_session, admin_headers, role=role)
    audits = await _audits(AUDIT)

    resp = await client.put(URL, headers=headers, json={"mode": "on"})

    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "forbidden"
    await _still_off(client, admin_headers, audits)


@pytest.mark.parametrize("mode", ["silent", "ON", "", None])
async def test_an_unknown_mode_is_422(client, admin_headers, db_session, mode) -> None:
    headers = await _operator(db_session, admin_headers)

    resp = await client.put(URL, headers=headers, json={"mode": mode})

    assert resp.status_code == 422, resp.text


async def test_the_worker_sees_the_new_mode_after_invalidate(
    client, admin_headers, db_session
) -> None:
    headers = await _operator(db_session, admin_headers)
    assert await agent_silence.current_mode() == "off"  # queda en caché

    await client.put(URL, headers=headers, json={"mode": "on"})

    agent_silence.invalidate()
    assert await agent_silence.current_mode() == "on"


async def test_the_cache_lasts_300_seconds(monkeypatch) -> None:
    assert agent_silence.CACHE_TTL_S == 300
    assert await agent_silence.current_mode() == "off"
    async with get_sessionmaker()() as session, session.begin():
        await agent_silence.store_mode(session, "on", actor="test")

    assert await agent_silence.current_mode() == "off", "still cached"
    later = agent_silence._now() + 301
    monkeypatch.setattr(agent_silence, "_now", lambda: later)
    assert await agent_silence.current_mode() == "on"


async def test_an_unreadable_setting_means_off(monkeypatch) -> None:
    """Ante la duda, responder: si la base no contesta, el modo es ``off``."""

    def broken() -> object:
        raise RuntimeError("la base no contesta")

    monkeypatch.setattr(agent_silence, "get_sessionmaker", broken)
    agent_silence.invalidate()

    assert await agent_silence.current_mode() == "off"

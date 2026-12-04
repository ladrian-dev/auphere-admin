"""Spec 088, revisión independiente (F4): los enlaces de alta que cierra una reparación.

- Cada enlace que revoca ``repair()`` deja su línea de auditoría, la misma que
  ``revoke_link()`` (``channel.signup_link.revoked``, con el enlace y el motivo)
  firmada por el operador. Antes los revocaba sin rastro.
- La reparación lee los enlaces vivos con ``FOR UPDATE``: un enlace que alguien
  usa mientras la reparación espera no se revoca ni se cuenta. Antes lo leía sin
  bloqueo y, al despertar, revocaba un enlace ya usado y lo contaba en
  ``closed``.

Datos sintéticos.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import AuditLog
from nexus_api.db.models.channel_signup_link import ChannelSignupLink
from nexus_api.services.channel_signup_links import hash_token
from tests._move_088 import money_operator
from tests.isolation.test_088_repair_closes_origin import repair_world, save_billing

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _signup_link(db: AsyncSession, tenant_id: uuid.UUID) -> uuid.UUID:
    link = ChannelSignupLink(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        token_hash=hash_token(f"alta088s{uuid.uuid4().hex}"),
        channel="whatsapp",
        mode="cloud_api",
        created_by="partner:user_088s",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db.add(link)
    await db.commit()
    return link.id


async def _revocations(db: AsyncSession, tenant_id: uuid.UUID) -> list[Any]:
    rows = (
        await db.execute(
            sa.select(AuditLog.actor, AuditLog.target, AuditLog.before_json, AuditLog.after_json)
            .where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.action == "channel.signup_link.revoked",
            )
            .order_by(AuditLog.created_at)
        )
    ).all()
    await db.commit()
    return list(rows)


async def test_each_link_the_repair_revokes_leaves_its_audit_line(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await repair_world(db_session, "sa")
    second = await _signup_link(db_session, world.tenant_id)
    headers = await money_operator(db_session, admin_headers)

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 200, resp.text
    assert resp.json()["closed"]["signup_links"] == 2
    lines = await _revocations(db_session, world.tenant_id)
    assert sorted(row.after_json["link_id"] for row in lines) == sorted(
        [str(world.signup_link_id), str(second)]
    )
    for row in lines:
        assert row.actor.startswith("operator:")
        assert row.target == f"tenant:{world.tenant_id}"
        assert row.before_json is None
        assert row.after_json["reason"] == "client_repaired"


async def _waiting_on_a_lock(engine: Any) -> None:
    """Hasta que algún proceso de esta base espera un bloqueo de fila."""
    async with engine.connect() as conn:
        for _ in range(200):
            waiting = await conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
            if waiting:
                return
            await asyncio.sleep(0.05)
    raise AssertionError("la reparación nunca esperó al enlace")


async def test_a_link_used_while_the_repair_waits_is_not_revoked(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str], test_engine: Any
) -> None:
    world = await repair_world(db_session, "sw")
    headers = await money_operator(db_session, admin_headers)

    async with test_engine.connect() as holder:
        await holder.begin()
        # Quien lo usa (el alta del canal) lo tiene bloqueado.
        await holder.execute(
            sa.text("SELECT id FROM channel_signup_links WHERE id = :id FOR UPDATE"),
            {"id": str(world.signup_link_id)},
        )
        repairing = asyncio.create_task(save_billing(client, headers, world))
        await _waiting_on_a_lock(test_engine)
        await holder.execute(
            sa.text("UPDATE channel_signup_links SET consumed_at = now() WHERE id = :id"),
            {"id": str(world.signup_link_id)},
        )
        await holder.commit()
    resp = await asyncio.wait_for(repairing, timeout=30)

    assert resp.status_code == 200, resp.text
    assert resp.json()["closed"]["signup_links"] == 0
    link = (
        await db_session.execute(
            sa.select(ChannelSignupLink.consumed_at, ChannelSignupLink.revoked_at).where(
                ChannelSignupLink.id == world.signup_link_id
            )
        )
    ).one()
    await db_session.commit()
    assert link.consumed_at is not None
    assert link.revoked_at is None
    assert await _revocations(db_session, world.tenant_id) == []

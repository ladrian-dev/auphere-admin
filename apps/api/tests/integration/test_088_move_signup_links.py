"""Spec 088, revisión independiente: los enlaces de alta que cierra el traslado (4.6).

Como en la reparación (``test_088_repair_signup_links.py``):

- cada enlace que revoca el traslado deja su línea ``channel.signup_link.revoked``
  (el enlace y el motivo ``client_moved``), firmada por el operador;
- el traslado relee los enlaces vivos con ``FOR UPDATE`` bajo sus bloqueos. Un
  enlace que alguien usa mientras el traslado espera ya no está vivo al
  despertar: la huella cambia y es ``409 preview_stale``, sin escribir nada; la
  vista previa siguiente ya no lo cuenta. Antes lo leía sin bloqueo, la huella
  coincidía y revocaba un enlace ya usado, contándolo en ``closed``.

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
from tests._move_088 import links_of, money_operator, move, move_world, preview
from tests.integration.test_088_repair_signup_links import _waiting_on_a_lock

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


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


async def test_each_link_the_move_revokes_leaves_its_audit_line(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    second = ChannelSignupLink(
        id=uuid.uuid4(),
        tenant_id=world.tenant_id,
        token_hash=hash_token(f"alta088m{uuid.uuid4().hex}"),
        channel="whatsapp",
        mode="cloud_api",
        created_by="partner:user_088m",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db_session.add(second)
    await db_session.commit()
    headers = await money_operator(db_session, admin_headers)

    moved = await move(client, headers, world)

    assert moved.status_code == 200, moved.text
    assert moved.json()["closed"]["signup_links"] == 2
    lines = await _revocations(db_session, world.tenant_id)
    assert sorted(row.after_json["link_id"] for row in lines) == sorted(
        [str(world.signup_link_id), str(second.id)]
    )
    for row in lines:
        assert row.actor.startswith("operator:")
        assert row.target == f"tenant:{world.tenant_id}"
        assert row.before_json is None
        assert row.after_json["reason"] == "client_moved"


async def test_a_link_used_while_the_move_waits_is_not_revoked(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str], test_engine: Any
) -> None:
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    assert seen.json()["closes"]["signup_links"] == 1
    body = {
        "to_partner_id": str(world.dest.partner_id),
        "external_client_ref": seen.json()["ref"],
        "preview_hash": seen.json()["preview_hash"],
    }
    url = f"/admin/tenants/{world.tenant_id}/partner-move"

    async with test_engine.connect() as holder:
        await holder.begin()
        # Quien lo usa (el alta del canal) lo tiene bloqueado.
        await holder.execute(
            sa.text("SELECT id FROM channel_signup_links WHERE id = :id FOR UPDATE"),
            {"id": str(world.signup_link_id)},
        )
        moving = asyncio.create_task(client.post(url, json=body, headers=headers))
        await _waiting_on_a_lock(test_engine)
        await holder.execute(
            sa.text("UPDATE channel_signup_links SET consumed_at = now() WHERE id = :id"),
            {"id": str(world.signup_link_id)},
        )
        await holder.commit()
    resp = await asyncio.wait_for(moving, timeout=30)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {"code": "preview_stale"}
    assert await links_of(db_session, world.tenant_id) == [(world.origin.partner_id, world.ref)]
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

    # La vista previa de ahora ya no lo cuenta, y el traslado no lo toca.
    again = await move(client, headers, world)
    assert again.status_code == 200, again.text
    assert again.json()["closed"]["signup_links"] == 0

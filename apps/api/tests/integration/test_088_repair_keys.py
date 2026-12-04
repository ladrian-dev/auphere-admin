"""Spec 088, revisión independiente (F1): las claves del partner que sale.

- ``repair()`` revoca las claves de API ligadas al cliente cuyo partner no es el
  dueño que se queda, con su ``tenant_key.revoke``, y las cuenta en ``closed``.
  La clave del dueño sigue viva, y una clave del partner que sale sin cliente
  (``tenant_id`` vacío, la de su API de partner) no se toca: no es del cliente.
- ``partner_id_for_tenant`` responde el dueño de ``owner_of`` (el vínculo más
  antiguo), no el primero que devuelva la tabla: antes era un ``LIMIT 1`` sin
  ``ORDER BY``, y con dos vínculos podía cobrar o firmar claves para el que sale.

``tests/isolation/test_088_repair_closes_origin.py`` prueba lo mismo por las
rutas de clave de cliente, y ``test_088_move_as_production_role.py`` con el
usuario de Aurora. Datos sintéticos.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_keys import generate_api_key
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    ApiKeyScope,
    AuditLog,
    PartnerApiKey,
    Tenant,
    TenantPlan,
    TenantStatus,
)
from nexus_api.metering.wallet import partner_id_for_tenant
from nexus_api.services.client_ownership import owner_of
from tests._move_088 import make_side, money_operator
from tests.isolation.test_088_repair_closes_origin import repair_world, save_billing

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _partner_key(db: AsyncSession, partner_id: uuid.UUID) -> uuid.UUID:
    """Una clave del partner sin cliente: la de su API de partner."""
    secret = generate_api_key()
    key = PartnerApiKey(
        id=uuid.uuid4(),
        partner_id=partner_id,
        tenant_id=None,
        prefix_snippet=secret.prefix_snippet,
        key_hash=secret.key_hash,
        scopes=[ApiKeyScope.PROVISION.value],
    )
    db.add(key)
    await db.commit()
    return key.id


async def test_the_repair_revokes_the_leaving_partners_client_key_only(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await repair_world(db_session, "kr")
    partner_level = await _partner_key(db_session, world.leaving.partner_id)
    headers = await money_operator(db_session, admin_headers)

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 200, resp.text
    assert resp.json()["closed"] == {"api_keys": 1, "machines": 1, "signup_links": 1}
    revoked = dict(
        (
            await db_session.execute(
                sa.select(PartnerApiKey.id, PartnerApiKey.revoked_at).where(
                    PartnerApiKey.id.in_([world.key_id, world.leaving_key_id, partner_level])
                )
            )
        ).all()
    )
    audit = (
        await db_session.execute(
            sa.select(AuditLog.target, AuditLog.actor, AuditLog.after_json).where(
                AuditLog.tenant_id == world.tenant_id, AuditLog.action == "tenant_key.revoke"
            )
        )
    ).all()
    await db_session.commit()
    assert revoked[world.leaving_key_id] is not None
    assert revoked[world.key_id] is None  # el dueño que se queda
    assert revoked[partner_level] is None  # no es del cliente
    assert [row.target for row in audit] == [f"key:{world.leaving_key_id}"]
    assert audit[0].actor.startswith("operator:")
    assert audit[0].after_json["revoked_at"] is not None


async def _two_links_newer_first(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """Un cliente de A (``tenants.partner_id`` y el vínculo más antiguo) con un
    vínculo de B más nuevo **escrito antes** en la tabla, como un heredado de
    antes de la 0248. Sin ``ORDER BY``, la tabla devuelve primero el de B."""
    owner = await make_side(db, "pfa", bags=True)
    other = await make_side(db, "pfb", bags=True)
    tenant_id = uuid.uuid4()
    db.add(
        Tenant(
            id=tenant_id,
            name=f"Cliente pf {tenant_id.hex[:4]}",
            slug=f"pf088-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            partner_id=owner.partner_id,
        )
    )
    await db.commit()
    await db.execute(sa.text("SET LOCAL session_replication_role = replica"))
    for partner_id, ref, when in (
        (other.partner_id, f"b-{tenant_id.hex[:6]}", datetime(2026, 2, 1, tzinfo=UTC)),
        (owner.partner_id, f"a-{tenant_id.hex[:6]}", datetime(2026, 1, 1, tzinfo=UTC)),
    ):
        await db.execute(
            sa.text(
                "INSERT INTO partner_tenants (partner_id, external_client_ref, tenant_id, "
                "created_at) VALUES (:p, :r, :t, :w)"
            ),
            {"p": str(partner_id), "r": ref, "t": str(tenant_id), "w": when},
        )
    await db.commit()
    return tenant_id, owner.partner_id, other.partner_id


async def test_partner_id_for_tenant_answers_the_owner(db_session: AsyncSession) -> None:
    tenant_id, owner, other = await _two_links_newer_first(db_session)
    # El control: la tabla, sin orden, da primero el vínculo de B.
    first = await db_session.scalar(
        sa.text("SELECT partner_id FROM partner_tenants WHERE tenant_id = :t LIMIT 1"),
        {"t": str(tenant_id)},
    )
    await db_session.commit()
    assert first == other

    async with get_sessionmaker()() as session, session.begin():
        assert await owner_of(session, tenant_id) == owner
        assert await partner_id_for_tenant(session, tenant_id) == owner

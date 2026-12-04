"""Spec 088 T033 — la referencia libre del alta también mira el slug (D10).

Un cliente trasladado conserva su ``slug`` (``client_slug`` de su partner y su
referencia de entonces). Si su partner de antes vuelve a dar de alta un cliente
con el mismo nombre, la referencia propuesta ya no está en sus vínculos, pero su
slug sí está en ``tenants``: antes acababa en 500. Ahora ``_free_ref`` la salta.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Partner, PartnerTenant, Tenant, TenantPlan, TenantStatus
from nexus_api.services.partner_clients import client_slug
from nexus_api.services.tenant_lifecycle import _free_ref
from tests._move_088 import links_of, make_side, money_operator

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_the_origin_can_sign_up_the_same_name_after_a_move(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    origin = await make_side(db_session, "ida", bags=True)
    dest = await make_side(db_session, "vuelta", bags=True)
    money = await money_operator(db_session, admin_headers)

    first = await client.post(
        "/console/clients",
        json={"name": "Floristería Luna", "niche": "Floristería"},
        headers=origin.headers(),
    )
    assert first.status_code == 201, first.text
    assert first.json()["ref"] == "floristeria-luna"
    tenant_id = await db_session.scalar(
        sa.select(PartnerTenant.tenant_id).where(
            PartnerTenant.partner_id == origin.partner_id,
            PartnerTenant.external_client_ref == "floristeria-luna",
        )
    )
    await db_session.commit()
    assert tenant_id is not None

    url = f"/admin/tenants/{tenant_id}/partner-move"
    seen = await client.get(url, params={"to": str(dest.partner_id)}, headers=money)
    assert seen.status_code == 200, seen.text
    moved = await client.post(
        url,
        json={
            "to_partner_id": str(dest.partner_id),
            "external_client_ref": seen.json()["ref"],
            "preview_hash": seen.json()["preview_hash"],
        },
        headers=money,
    )
    assert moved.status_code == 200, moved.text
    assert await links_of(db_session, tenant_id) == [(dest.partner_id, "floristeria-luna")]

    again = await client.post(
        "/console/clients",
        json={"name": "Floristería Luna", "niche": "Floristería"},
        headers=origin.headers(),
    )
    assert again.status_code == 201, again.text
    assert again.json()["ref"] == "floristeria-luna-2"


async def test_free_ref_skips_a_slug_that_exists_and_keeps_the_old_call(
    db_session: AsyncSession,
) -> None:
    side = await make_side(db_session, "slug", bags=True)
    partner = await db_session.get(Partner, side.partner_id)
    assert partner is not None
    slug = partner.slug
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name="Taller Sur",
            slug=client_slug(slug, "taller-sur"),
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db_session.commit()

    async with get_sessionmaker()() as session, session.begin():
        assert await _free_ref(session, side.partner_id, "taller-sur", partner_slug=slug) == (
            "taller-sur-2"
        )
        # Sin el slug, como antes: solo mira los vínculos del partner.
        assert await _free_ref(session, side.partner_id, "taller-sur") == "taller-sur"
        assert (
            await session.scalar(sa.select(Tenant.id).where(Tenant.slug == client_slug(slug, "x")))
            is None
        )

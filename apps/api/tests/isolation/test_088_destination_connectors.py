"""Spec 088 T046 — garantía 2, rozada: los conectores siguen al destino (4.6, 6.2).

Lo que el cliente puede conectar lo decide su partner (060). Tras el traslado
manda el destino, en la llamada siguiente y sin caché que esperar:

- un conector que A permite y B tiene cerrado queda cerrado:
  ``unavailable_slugs_for_tenant`` lo incluye y ``ensure_connector_available``
  lanza ``ConnectorUnavailable``;
- al revés, uno que A cerraba y B permite se abre, y uno que los dos cierran
  sigue cerrado: el traslado no abre nada que el destino no permita.

Se lee en la sesión del cliente (``nexus_app``), como en el alta de un conector.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ConnectorPartnerAccess
from nexus_api.services.connectors.availability import (
    ConnectorUnavailable,
    ensure_connector_available,
    unavailable_slugs_for_tenant,
)
from tests._move_088 import money_operator, move, move_world

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]


def _closed(partner_id: uuid.UUID, slug: str) -> ConnectorPartnerAccess:
    return ConnectorPartnerAccess(
        partner_id=partner_id,
        connector_slug=slug,
        enabled=False,
        reason="pruebas 088",
        set_by="operator:tests@auphere.com",
    )


async def _unavailable(tenant_id: uuid.UUID) -> frozenset[str]:
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        return await unavailable_slugs_for_tenant(session, tenant_id)


async def _available(tenant_id: uuid.UUID, slug: str) -> bool:
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        try:
            await ensure_connector_available(session, tenant_id, slug)
        except ConnectorUnavailable:
            return False
    return True


async def test_what_the_destination_closes_is_closed_after_the_move(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    slug = world.connector_slug
    db_session.add(_closed(world.dest.partner_id, slug))
    await db_session.commit()
    assert slug not in await _unavailable(world.tenant_id)
    assert await _available(world.tenant_id, slug) is True

    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    assert slug in await _unavailable(world.tenant_id)
    assert await _available(world.tenant_id, slug) is False


async def test_the_reverse_opens_only_what_the_destination_allows(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    opened = world.connector_slug  # A lo cierra; B no dice nada (abierto por defecto)
    shut = f"conn088shut{world.tenant_id.hex[:8]}"  # los dos lo cierran
    db_session.add_all(
        [
            _closed(world.origin.partner_id, opened),
            _closed(world.origin.partner_id, shut),
            _closed(world.dest.partner_id, shut),
        ]
    )
    await db_session.commit()
    assert {opened, shut} <= await _unavailable(world.tenant_id)

    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    after = await _unavailable(world.tenant_id)
    assert opened not in after and shut in after
    assert await _available(world.tenant_id, opened) is True
    assert await _available(world.tenant_id, shut) is False

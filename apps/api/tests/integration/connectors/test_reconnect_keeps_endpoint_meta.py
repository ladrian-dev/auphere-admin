"""Spec 089, T035 — reconectar una clave no borra el dominio (requisitos 4.1 y 4.2).

Mouna perdió el servicio porque Amigable cambió de host y su ``base_url`` solo
existía en ``endpoint_meta``: el formulario de la consola no lo declara, así que
una reconexión para cambiar el token lo borraba y el cliente volvía al dominio
viejo. Desde la 089, al reconectar por ``bootstrap_api_key``:

- lo que el ``credentials_form`` del conector declara se sustituye por lo que
  trae la reconexión (como siempre);
- lo que no declara (``base_url`` en Amigable) se conserva.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Tenant, TenantPlan, TenantStatus
from nexus_api.services.connectors.service import bootstrap_api_key

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def _tenant(db_session: AsyncSession) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name="Cobranza de prueba",
            slug=f"reconexion-{tenant_id.hex[:8]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db_session.commit()
    return tenant_id


async def _connect(
    tenant_id: uuid.UUID, slug: str, secrets: dict[str, str], meta: dict[str, Any]
) -> dict[str, Any]:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        tenant = await s.get(Tenant, tenant_id)
        assert tenant is not None
        tc = await bootstrap_api_key(
            s,
            tenant=tenant,
            connector_slug=slug,
            secret_payload=secrets,
            endpoint_meta=meta,
            actor="test",
            auto_enable=False,
        )
        await s.commit()
        endpoint_meta: dict[str, Any] = dict(tc.credentials_ref["endpoint_meta"])
        return endpoint_meta


async def test_a_new_token_keeps_the_amigable_host(
    db_session: AsyncSession, seeded_catalog: None
) -> None:
    tenant_id = await _tenant(db_session)
    first = await _connect(
        tenant_id,
        "amigable_cobro",
        {"entity_id": "e-1", "token": "t-1"},
        {"business_uuid": "b-1", "base_url": "https://host-actual.example/api/v1"},
    )
    assert first["base_url"] == "https://host-actual.example/api/v1"

    again = await _connect(
        tenant_id, "amigable_cobro", {"entity_id": "e-1", "token": "t-2"}, {"business_uuid": "b-2"}
    )
    assert again == {"business_uuid": "b-2", "base_url": "https://host-actual.example/api/v1"}


async def test_what_the_reconnection_brings_wins(
    db_session: AsyncSession, seeded_catalog: None
) -> None:
    tenant_id = await _tenant(db_session)
    await _connect(
        tenant_id,
        "amigable_cobro",
        {"entity_id": "e-1", "token": "t-1"},
        {"business_uuid": "b-1", "base_url": "https://viejo.example/api/v1"},
    )
    again = await _connect(
        tenant_id,
        "amigable_cobro",
        {"entity_id": "e-1", "token": "t-2"},
        {"business_uuid": "b-1", "base_url": "https://nuevo.example/api/v1"},
    )
    assert again["base_url"] == "https://nuevo.example/api/v1"


async def test_an_empty_host_goes_back_to_the_default(
    db_session: AsyncSession, seeded_catalog: None
) -> None:
    """Un ``base_url`` conservado se quita reconectando con él vacío: el cliente
    de Amigable usa entonces su dominio por defecto (``base_url or DEFAULT``)."""
    tenant_id = await _tenant(db_session)
    await _connect(
        tenant_id,
        "amigable_cobro",
        {"entity_id": "e-1", "token": "t-1"},
        {"business_uuid": "b-1", "base_url": "https://otro.example/api/v1"},
    )
    again = await _connect(
        tenant_id,
        "amigable_cobro",
        {"entity_id": "e-1", "token": "t-2"},
        {"business_uuid": "b-1", "base_url": ""},
    )
    assert not again["base_url"]


async def test_a_declared_field_left_out_goes_as_today(
    db_session: AsyncSession, seeded_catalog: None
) -> None:
    """Quédate declara ``environment``: reconectar sin darlo lo quita, como antes."""
    tenant_id = await _tenant(db_session)
    first = await _connect(tenant_id, "quedate", {"api_key": "k-1"}, {"environment": "dev"})
    assert first == {"environment": "dev"}
    again = await _connect(tenant_id, "quedate", {"api_key": "k-2"}, {})
    assert again == {}

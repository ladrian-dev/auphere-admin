"""Spec 088 T024 — la vista previa del traslado (requisito 6, D6).

``GET /admin/tenants/{id}/partner-move?to=…`` no escribe nada y dice, antes de
confirmar, lo que viaja, lo que se cierra, si el agente seguirá respondiendo, lo
que el destino no permite (sin bloquear), quién emite el recibo, lo que se
repara y la referencia. Su huella cubre lo que decide el traslado y no lo que
cambia con cada turno.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_keys import generate_api_key
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    Channel,
    ChannelStatus,
    ChannelType,
    ClientInvitation,
    ConnectorPartnerAccess,
    Message,
    MessageDirection,
    MessageStatus,
    PartnerApiKey,
    Tenant,
)
from nexus_api.db.models.model_profile import ModelProfile
from nexus_api.db.models.partner_model_allowlist import PartnerModelAllowlist
from tests._move_088 import BAG, UNIT, give_bag, make_client, money_operator, move_world, preview
from tests.conftest import add_client_member, add_client_phone

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

#: Las tablas que el traslado escribe (data-model.md §2), y las de su dinero.
_WRITTEN = (
    "partner_tenants",
    "tenants",
    "client_access",
    "client_memberships",
    "client_invitations",
    "client_phones",
    "console_notifications",
    "console_notification_reads",
    "api_keys",
    "device_client_links",
    "channel_signup_links",
    "embed_audit_log",
    "audit_log",
    "client_wallets",
    "client_wallet_entries",
    "wallet_transfers",
    "usage_ledger",
    "partner_wallets",
    "partner_allocations",
)


async def _dump() -> dict[str, str | None]:
    """Una huella de cada tabla entera, como superusuario (sin RLS)."""
    async with get_sessionmaker()() as session, session.begin():
        return {
            table: await session.scalar(
                sa.text(f"SELECT md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {table} t")
            )
            for table in _WRITTEN
        }


async def test_the_preview_writes_nothing_and_says_everything(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    before = await _dump()

    seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    assert await _dump() == before  # 1.1: no escribe nada
    body = seen.json()

    assert body["tenant_id"] == str(world.tenant_id)
    assert body["tenant_name"] == world.name
    assert body["from_partner"] == {"id": str(world.origin.partner_id), "name": world.origin.name}
    assert body["to_partner"] == {"id": str(world.dest.partner_id), "name": world.dest.name}
    assert body["ref"] == body["ref_proposed"] == world.ref
    assert body["travels"] == {
        "conversations": 1,
        "contacts": 1,
        "agents": 1,
        "channels": 1,
        "connectors": 1,
    }
    # I23 (Luis, 2026-12-03): las personas del cliente ya no viajan; pierden el
    # acceso y el destino las vuelve a invitar.
    assert body["closes"] == {
        "api_keys": 2,
        "machines": 1,
        "signup_links": 1,
        "people": 1,
        "invitations": 1,
        "phones": 1,
        "bag_balance_micros": BAG,
        "bag_currency": "USD",
    }
    assert body["keeps_answering"] == {"answers": False, "reason": "needs_balance"}
    assert body["not_allowed"] == {"connectors": [], "models": [], "channel_betas": []}
    assert body["repairs"] == []
    assert body["receipt_by_destination"] is True  # 6.3
    assert body["blockers"] == []
    assert body["can_confirm"] is True
    assert isinstance(body["preview_hash"], str) and len(body["preview_hash"]) == 64


async def test_the_unlimited_switch_keeps_the_agent_answering(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """6.1: con el consumo ilimitado, «seguirá respondiendo»."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.execute(
        sa.update(Tenant).where(Tenant.id == world.tenant_id).values(unlimited_consumption=True)
    )
    await db_session.commit()
    body = (await preview(client, headers, world)).json()
    assert body["keeps_answering"] == {"answers": True, "reason": "unlimited"}
    assert body["closes"]["bag_balance_micros"] == 0


async def test_what_the_destination_does_not_allow_is_listed_and_does_not_block(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """6.2: un conector cerrado para el destino (060), un modelo fuera de su lista
    y una beta de canal que no tiene. Se listan; no bloquean."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    db_session.add(
        ConnectorPartnerAccess(
            partner_id=world.dest.partner_id,
            connector_slug=world.connector_slug,
            enabled=False,
            reason="pruebas 088",
            set_by="operator:tests@auphere.com",
        )
    )
    sol = await db_session.scalar(
        sa.select(ModelProfile.id).where(ModelProfile.model_id == "openai/gpt-5.6-sol")
    )
    assert sol is not None
    await db_session.execute(
        sa.update(Agent)
        .where(Agent.id == world.agent_id)
        .values(respond_model_profile_id=sol, respond_model_set_by="partner")
    )
    # Cada partner nace con la lista por defecto (disparador de ``partners``),
    # que incluye Sol: el destino la quita.
    await db_session.execute(
        sa.delete(PartnerModelAllowlist).where(
            PartnerModelAllowlist.partner_id == world.dest.partner_id,
            PartnerModelAllowlist.model_id == "openai/gpt-5.6-sol",
        )
    )
    db_session.add(
        Channel(
            id=uuid.uuid4(),
            tenant_id=world.tenant_id,
            type=ChannelType.INSTAGRAM,
            provider="meta_instagram",
            provider_identifier=f"ig-{uuid.uuid4().hex[:10]}",
            config={},
            status=ChannelStatus.ACTIVE,
        )
    )
    await db_session.commit()

    body = (await preview(client, headers, world)).json()
    assert body["not_allowed"] == {
        "connectors": [world.connector_slug],
        "models": [{"agent_name": world.marks.agent, "model_id": "openai/gpt-5.6-sol"}],
        "channel_betas": ["instagram"],
    }
    assert body["blockers"] == []
    assert body["can_confirm"] is True


async def test_the_ref_rules(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """3.5: se propone la del origen; ocupada en el destino, ``ref_taken``; una
    que no cumple la regla del alta, ``422 invalid_ref``; con otra libre, pasa."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await make_client(db_session, world.dest, ref=world.ref)

    taken = (await preview(client, headers, world)).json()
    assert taken["ref_proposed"] == world.ref
    assert {"code": "ref_taken"} in taken["blockers"]
    assert taken["can_confirm"] is False

    free = (await preview(client, headers, world, ref="otra-libre-088")).json()
    assert free["ref"] == "otra-libre-088" and free["ref_proposed"] == world.ref
    assert free["blockers"] == [] and free["can_confirm"] is True

    for bad in ("con espacios", "", "x" * 256, "tilde-ñ"):
        refused = await preview(client, headers, world, ref=bad)
        assert refused.status_code == 422, (bad, refused.text)
        assert refused.json()["detail"]["code"] == "invalid_ref"


async def test_the_hash_ignores_counts_and_balance_and_follows_keys(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """D6: lo que cambia con cada turno no entra en la huella; una clave sí."""
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    first = (await preview(client, headers, world)).json()

    await give_bag(world.origin.partner_id, world.tenant_id, 1 * UNIT)
    db_session.add(
        Message(
            tenant_id=world.tenant_id,
            conversation_id=world.conversation_id,
            direction=MessageDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            content="otro mensaje",
        )
    )
    await db_session.commit()
    second = (await preview(client, headers, world)).json()
    assert second["closes"]["bag_balance_micros"] == BAG + UNIT
    assert second["preview_hash"] == first["preview_hash"]

    fresh = generate_api_key()
    db_session.add(
        PartnerApiKey(
            id=uuid.uuid4(),
            partner_id=world.origin.partner_id,
            tenant_id=world.tenant_id,
            prefix_snippet=fresh.prefix_snippet,
            key_hash=fresh.key_hash,
            scopes=["messages_send"],
        )
    )
    await db_session.commit()
    third = (await preview(client, headers, world)).json()
    assert third["closes"]["api_keys"] == 3
    assert third["preview_hash"] != first["preview_hash"]


async def test_the_hash_follows_the_people_and_the_invitations(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """D6 con I23: una persona o una invitación nuevas cambian lo que se cierra,
    así que cambian la huella. Un teléfono más de una persona que ya se cierra,
    no: es la misma persona fuera."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    first = (await preview(client, headers, world)).json()

    await add_client_phone(db_session, membership_id=world.person["membership_id"])
    phone = (await preview(client, headers, world)).json()
    assert phone["closes"]["phones"] == first["closes"]["phones"] + 1
    assert phone["preview_hash"] == first["preview_hash"]

    await add_client_member(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    person = (await preview(client, headers, world)).json()
    assert person["closes"]["people"] == 2
    assert person["preview_hash"] != first["preview_hash"]

    db_session.add(
        ClientInvitation(
            id=uuid.uuid4(),
            partner_id=world.origin.partner_id,
            tenant_id=world.tenant_id,
            email=f"otra-{uuid.uuid4().hex[:6]}@cliente.test",
            token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            status="pending",
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    await db_session.commit()
    invited = (await preview(client, headers, world)).json()
    assert invited["closes"]["invitations"] == 2
    assert invited["preview_hash"] != person["preview_hash"]


async def test_the_preview_names_the_repair(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """2.4: un cliente con ``tenants.partner_id`` de otro partner que su vínculo."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.execute(
        sa.update(Tenant)
        .where(Tenant.id == world.tenant_id)
        .values(partner_id=world.dest.partner_id)
    )
    await db_session.commit()
    # El dueño es el vínculo (el origen): el destino sigue siendo otro partner.
    body = (await preview(client, headers, world)).json()
    assert body["repairs"] == ["links_disagree"]
    assert body["from_partner"]["id"] == str(world.origin.partner_id)


async def test_the_preview_errors(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    unknown = await client.get(
        f"/admin/tenants/{uuid.uuid4()}/partner-move",
        params={"to": str(world.dest.partner_id)},
        headers=headers,
    )
    assert unknown.status_code == 404 and unknown.json()["detail"]["code"] == "unknown_client"
    nowhere = await preview(client, headers, world, to=uuid.uuid4())
    assert nowhere.status_code == 404 and nowhere.json()["detail"]["code"] == "unknown_partner"

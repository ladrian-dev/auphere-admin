"""Spec 088 T022 — una sola respuesta a «¿de quién es este cliente?» (2.3, 3.2).

Tras un traslado, una asignación y una reparación, cada sitio que resuelve el
partner de un cliente da el mismo, el destino:

- ``partner_id_for_tenant`` (la medición del proxy y del wallet);
- ``availability.partners_of`` (la 060: qué conectores puede usar);
- ``_partner_for`` del consumidor de medición;
- ``manual_payments.partner_of`` (a quién se abona un pago a mano);
- la resolución del vínculo de ``channel_config.announce`` (a quién avisa);
- ``resolve_mapping`` de la consola: B llega con la referencia, A no;
- ``open_client``: el cliente está abierto para las personas de B, no de A.

Las personas que el cliente tenía no entran tras el traslado, ni por la web
(``client_memberships``) ni por la app (``client_phones``): «Todas fuera, se
reinvitan» (Luis, 2026-12-03; I23). El destino las vuelve a invitar.

Antes de reparar, las respuestas no coinciden: es el control de que la prueba
mira algo.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from nexus_worker.metering import consumer
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.console.deps import resolve_mapping
from nexus_api.core.client_auth import open_client
from nexus_api.core.console_auth import ConsolePrincipal
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ConsoleNotification, PartnerTenant, Tenant, TenantPlan, TenantStatus
from nexus_api.metering.wallet import partner_id_for_tenant
from nexus_api.services import channel_config, manual_payments
from nexus_api.services.connectors import availability
from tests._move_088 import Side, make_side, money_operator, move, move_world
from tests.conftest import add_client_member, make_client_access

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]


async def _answers(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Lo que responde cada sitio, en una sesión nueva y como superusuario."""
    async with get_sessionmaker()() as session, session.begin():
        proxy = await partner_id_for_tenant(session, tenant_id)
        connectors = await availability.partners_of(session, tenant_id)
        payments = await manual_payments.partner_of(session, tenant_id)
    metering = await consumer._partner_for(tenant_id)

    dedupe = f"t088-one-owner:{uuid.uuid4().hex}"
    await channel_config.announce(
        tenant_id=tenant_id, kind="channel.connected", data={}, dedupe_key=dedupe, email=False
    )
    async with get_sessionmaker()() as session, session.begin():
        noticed = await session.scalar(
            sa.select(ConsoleNotification.partner_id).where(
                ConsoleNotification.dedupe_key == dedupe
            )
        )
    return {
        "partner_id_for_tenant": proxy,
        "partners_of": connectors,
        "consumer": metering,
        "manual_payments": payments,
        "announce": noticed,
    }


def _all_say(answers: dict[str, Any], partner_id: uuid.UUID) -> list[str]:
    """Los sitios que dicen otra cosa que ``partner_id``."""
    expected = {
        "partner_id_for_tenant": partner_id,
        "partners_of": frozenset({partner_id}),
        "consumer": partner_id,
        "manual_payments": partner_id,
        "announce": partner_id,
    }
    return sorted(name for name, value in expected.items() if answers[name] != value)


async def _reaches(partner_id: uuid.UUID, ref: str) -> uuid.UUID | None:
    """``resolve_mapping`` con un principal de ``partner_id``: el cliente, o
    ``None`` si da el 404 opaco."""
    principal = cast(ConsolePrincipal, SimpleNamespace(partner=SimpleNamespace(id=partner_id)))
    async with get_sessionmaker()() as session:
        try:
            mapping = await resolve_mapping(session, principal, ref)
        except HTTPException as exc:
            assert exc.status_code == 404
            return None
    return mapping.tenant_id


async def _open_for(partner_id: uuid.UUID, tenant_id: uuid.UUID) -> bool:
    async with get_sessionmaker()() as session, session.begin():
        return await open_client(session, partner_id=partner_id, tenant_id=tenant_id) is not None


async def _bare_client(db_session: AsyncSession, *, partner_id: uuid.UUID | None) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name=f"Cliente suelto {tenant_id.hex[:4]}",
            slug=f"t088-one-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            partner_id=partner_id,
        )
    )
    await db_session.commit()
    return tenant_id


async def _ref_of(db_session: AsyncSession, tenant_id: uuid.UUID, partner_id: uuid.UUID) -> str:
    ref = await db_session.scalar(
        sa.select(PartnerTenant.external_client_ref).where(
            PartnerTenant.tenant_id == tenant_id, PartnerTenant.partner_id == partner_id
        )
    )
    await db_session.commit()
    assert ref is not None
    return ref


async def test_after_a_move_everyone_says_the_destination(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    origin, dest = world.origin.partner_id, world.dest.partner_id
    assert _all_say(await _answers(world.tenant_id), origin) == []  # antes, el origen

    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    assert _all_say(await _answers(world.tenant_id), dest) == []
    assert await _reaches(dest, world.ref) == world.tenant_id
    assert await _reaches(origin, world.ref) is None

    # ``open_client``: el cliente queda abierto para las personas del destino (las
    # que invite) y cerrado para las del origen.
    assert await _open_for(dest, world.tenant_id) is True
    assert await _open_for(origin, world.tenant_id) is False
    # Las personas que tenía, fuera por sus dos entradas, con los dos partners (I23).
    for partner_id in (dest, origin):
        web = await client.get("/console/lite/me", headers=world.person_web_headers(partner_id))
        assert web.status_code == 403, web.text
    app_ = await client.get("/console/lite/me", headers=world.phone["headers"]())
    assert app_.status_code == 403, app_.text
    assert app_.json()["detail"] == {"code": "phone_closed", "reason": "member_removed"}


@pytest.mark.parametrize("path", ["billing", "link"])
async def test_after_an_assignment_everyone_says_the_partner(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str], path: str
) -> None:
    """Un cliente sin partner, asignado desde Facturación o desde el partner."""
    dest = await make_side(db_session, f"asig-{path}", bags=True)
    tenant_id = await _bare_client(db_session, partner_id=None)
    headers = await money_operator(db_session, admin_headers)

    if path == "billing":
        resp = await client.put(
            f"/admin/tenants/{tenant_id}/billing",
            json={"partner_id": str(dest.partner_id)},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
    else:
        resp = await client.post(
            f"/admin/partners/{dest.partner_id}/tenants",
            json={"tenant_id": str(tenant_id), "external_client_ref": f"asig-{tenant_id.hex[:6]}"},
            headers=headers,
        )
        assert resp.status_code == 201, resp.text

    assert _all_say(await _answers(tenant_id), dest.partner_id) == []
    ref = await _ref_of(db_session, tenant_id, dest.partner_id)
    assert await _reaches(dest.partner_id, ref) == tenant_id


async def _repair(
    client: Any, headers: dict[str, str], tenant_id: uuid.UUID, owner: Side
) -> dict[str, Any]:
    resp = await client.put(
        f"/admin/tenants/{tenant_id}/billing",
        json={"partner_id": str(owner.partner_id)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return cast(dict[str, Any], resp.json())


async def test_after_repairing_links_disagree_everyone_says_the_owner(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """El vínculo es de B y ``tenants.partner_id`` dice A: el dueño es B."""
    other = await make_side(db_session, "rep-a", bags=True)
    owner = await make_side(db_session, "rep-b", bags=True)
    tenant_id = await _bare_client(db_session, partner_id=other.partner_id)
    ref = f"rep-{tenant_id.hex[:6]}"
    db_session.add(
        PartnerTenant(partner_id=owner.partner_id, external_client_ref=ref, tenant_id=tenant_id)
    )
    await db_session.commit()
    await make_client_access(db_session, partner_id=owner.partner_id, tenant_id=tenant_id)
    await add_client_member(db_session, partner_id=owner.partner_id, tenant_id=tenant_id)
    headers = await money_operator(db_session, admin_headers)

    assert "partners_of" in _all_say(await _answers(tenant_id), owner.partner_id)  # el control

    body = await _repair(client, headers, tenant_id, owner)
    assert body["repaired"] == ["links_disagree"]
    assert _all_say(await _answers(tenant_id), owner.partner_id) == []
    assert await _reaches(owner.partner_id, ref) == tenant_id
    assert await _reaches(other.partner_id, ref) is None
    assert await _open_for(owner.partner_id, tenant_id) is True


async def test_after_repairing_no_link_everyone_says_the_owner(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """``tenants.partner_id`` dice B y no hay vínculo: la reparación lo crea."""
    owner = await make_side(db_session, "rep-sin", bags=True)
    tenant_id = await _bare_client(db_session, partner_id=owner.partner_id)
    await make_client_access(db_session, partner_id=owner.partner_id, tenant_id=tenant_id)
    member = await add_client_member(db_session, partner_id=owner.partner_id, tenant_id=tenant_id)
    headers = await money_operator(db_session, admin_headers)

    before = _all_say(await _answers(tenant_id), owner.partner_id)
    assert {"consumer", "manual_payments", "announce"} <= set(before)  # el control
    assert await _open_for(owner.partner_id, tenant_id) is False

    body = await _repair(client, headers, tenant_id, owner)
    assert body["repaired"] == ["no_link"]
    assert _all_say(await _answers(tenant_id), owner.partner_id) == []
    assert await _reaches(owner.partner_id, body["external_client_ref"]) == tenant_id
    assert await _open_for(owner.partner_id, tenant_id) is True
    web = await client.get("/console/lite/me", headers=member["headers"]())
    assert web.status_code == 200, web.text

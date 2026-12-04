"""Spec 088 T025 — los endpoints del panel contra ``contracts/admin-api.md`` §1-§4.

- §1 y §2: la vista previa y la confirmación del traslado, con sus errores y el
  permiso ``money`` (1.5, D17).
- §3: ``PUT /admin/tenants/{id}/billing``, la tabla entera: asignar, reparar,
  ``partner_required``, ``move_requires_preview`` y ``unknown_partner``.
- El alta desde el panel (``POST /admin/tenants`` y después ``PUT billing``, como
  ``apps/admin/src/app/(dashboard)/tenants/new/actions.ts``) deja al cliente en
  la consola del partner (1.2).
- §4: ``POST /admin/partners/{pid}/tenants``: ``use_move`` o la asignación (1.4).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import (
    AuditLog,
    PartnerAllocation,
    PartnerTenant,
    Tenant,
    TenantPlan,
    TenantStatus,
)
from nexus_api.db.models.workflow import WorkflowPack
from tests._move_088 import (
    links_of,
    make_client,
    make_side,
    money_operator,
    move_world,
    preview,
)
from tests.integration.console._support_world import make_operator

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _direct_client(db_session: AsyncSession, *, name: str = "Barbería Directa") -> uuid.UUID:
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name=name,
            slug=f"d088-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
        )
    )
    await db_session.commit()
    return tenant_id


async def _headers(db_session: AsyncSession, admin: dict[str, str], role: str) -> dict[str, str]:
    operator = await make_operator(db_session, role=role)
    return {**admin, "X-Operator-Id": str(operator.id)}


def _code(resp: Any) -> str:
    detail = resp.json()["detail"]
    return str(detail["code"]) if isinstance(detail, dict) else str(detail)


# ── §1 y §2: el traslado ────────────────────────────────────────────────────


async def test_the_move_routes_answer_and_refuse_with_their_codes(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    url = f"/admin/tenants/{world.tenant_id}/partner-move"

    seen = await preview(client, money, world)
    assert seen.status_code == 200, seen.text
    good = {
        "to_partner_id": str(world.dest.partner_id),
        "external_client_ref": seen.json()["ref"],
        "preview_hash": seen.json()["preview_hash"],
    }

    # 1.5: sin ``money``, 403; sin operador, 400. En las dos rutas.
    viewer = await _headers(db_session, admin_headers, "qa_operator")
    assert (await preview(client, viewer, world)).status_code == 403
    assert (await client.post(url, json=good, headers=viewer)).status_code == 403
    assert (await preview(client, admin_headers, world)).status_code == 400
    assert (await client.post(url, json=good, headers=admin_headers)).status_code == 400

    # Los errores, cada uno con su código.
    unknown_client = await client.post(
        f"/admin/tenants/{uuid.uuid4()}/partner-move", json=good, headers=money
    )
    assert unknown_client.status_code == 404 and _code(unknown_client) == "unknown_client"
    unknown_partner = await client.post(
        url, json={**good, "to_partner_id": str(uuid.uuid4())}, headers=money
    )
    assert unknown_partner.status_code == 404 and _code(unknown_partner) == "unknown_partner"
    same = await client.post(
        url, json={**good, "to_partner_id": str(world.origin.partner_id)}, headers=money
    )
    assert same.status_code == 409 and _code(same) == "same_partner"
    invalid = await client.post(
        url, json={**good, "external_client_ref": "con espacios"}, headers=money
    )
    assert invalid.status_code == 422 and _code(invalid) == "invalid_ref"
    stale = await client.post(url, json={**good, "preview_hash": "0" * 64}, headers=money)
    assert stale.status_code == 409 and _code(stale) == "preview_stale"

    direct = await _direct_client(db_session)
    no_partner = await client.get(
        f"/admin/tenants/{direct}/partner-move",
        params={"to": str(world.dest.partner_id)},
        headers=money,
    )
    assert no_partner.status_code == 409 and _code(no_partner) == "no_partner"

    # ``move_blocked`` con sus rechazos: un paquete de flujos del origen (7.1).
    db_session.add(
        WorkflowPack(partner_id=world.origin.partner_id, client_ref=world.ref, yaml={"steps": []})
    )
    await db_session.commit()
    blocked_view = await preview(client, money, world)
    assert blocked_view.json()["blockers"] == [{"code": "workflow_packs"}]
    blocked = await client.post(
        url,
        json={**good, "preview_hash": blocked_view.json()["preview_hash"]},
        headers=money,
    )
    assert blocked.status_code == 409, blocked.text
    assert _code(blocked) == "move_blocked"
    assert blocked.json()["detail"]["blockers"] == [{"code": "workflow_packs"}]
    await db_session.execute(sa.delete(WorkflowPack))
    await db_session.commit()

    moved = await client.post(url, json=good, headers=money)
    assert moved.status_code == 200, moved.text
    out = moved.json()
    assert set(out) == {
        "tenant_id",
        "from_partner_id",
        "to_partner_id",
        "ref",
        "closed",
        "repaired",
        "moved_at",
    }
    assert set(out["closed"]) == {
        "api_keys",
        "machines",
        "signup_links",
        "people",
        "invitations",
        "phones",
        "bag_returned_micros",
        "bag_currency",
    }


# ── §3: Facturación ─────────────────────────────────────────────────────────


async def test_billing_assigns_a_partner_to_a_client_without_one(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """1.2: los dos registros, con la referencia dada o la propuesta. Un partner
    que aún cobra con asignaciones antiguas puede recibir clientes nuevos."""
    legacy = await make_side(db_session, "leg", bags=True)
    older, _ref, _name = await make_client(db_session, legacy)
    db_session.add(
        PartnerAllocation(partner_id=legacy.partner_id, tenant_id=older, cap=1, remaining=1)
    )
    await db_session.commit()
    money = await money_operator(db_session, admin_headers)

    proposed = await _direct_client(db_session, name="Barbería Cultor")
    resp = await client.put(
        f"/admin/tenants/{proposed}/billing",
        json={"partner_id": str(legacy.partner_id)},
        headers=money,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["partner_id"] == str(legacy.partner_id)
    assert resp.json()["external_client_ref"] == "barberia-cultor"
    assert resp.json()["repaired"] == []
    assert await links_of(db_session, proposed) == [(legacy.partner_id, "barberia-cultor")]

    given = await _direct_client(db_session, name="Barbería Cultor")
    resp = await client.put(
        f"/admin/tenants/{given}/billing",
        json={"partner_id": str(legacy.partner_id), "external_client_ref": "cultor-centro"},
        headers=money,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["external_client_ref"] == "cultor-centro"
    assert await links_of(db_session, given) == [(legacy.partner_id, "cultor-centro")]

    # La misma propuesta para un tercero con el mismo nombre: la siguiente libre.
    third = await _direct_client(db_session, name="Barbería Cultor")
    resp = await client.put(
        f"/admin/tenants/{third}/billing",
        json={"partner_id": str(legacy.partner_id)},
        headers=money,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["external_client_ref"] == "barberia-cultor-2"

    taken = await _direct_client(db_session)
    refused = await client.put(
        f"/admin/tenants/{taken}/billing",
        json={"partner_id": str(legacy.partner_id), "external_client_ref": "cultor-centro"},
        headers=money,
    )
    assert refused.status_code == 409, refused.text
    assert _code(refused) == "move_blocked"
    assert refused.json()["detail"]["blockers"] == [{"code": "ref_taken"}]

    bad = await client.put(
        f"/admin/tenants/{taken}/billing",
        json={"partner_id": str(legacy.partner_id), "external_client_ref": "con espacios"},
        headers=money,
    )
    assert bad.status_code == 422 and _code(bad) == "invalid_ref"


async def test_billing_with_the_same_partner_repairs_and_says_so(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """2.5: ``tenants.partner_id`` sin vínculo → guardar con el mismo partner
    crea el vínculo y lo dice; un cliente coherente no cambia."""
    side = await make_side(db_session, "rep", bags=True)
    tenant_id, ref, _name = await make_client(db_session, side, name="Taller Rojo")
    money = await money_operator(db_session, admin_headers)

    same = await client.put(
        f"/admin/tenants/{tenant_id}/billing",
        json={"partner_id": str(side.partner_id)},
        headers=money,
    )
    assert same.status_code == 200, same.text
    assert same.json()["repaired"] == []
    assert same.json()["external_client_ref"] == ref

    await db_session.execute(sa.delete(PartnerTenant).where(PartnerTenant.tenant_id == tenant_id))
    await db_session.commit()
    repaired = await client.put(
        f"/admin/tenants/{tenant_id}/billing",
        json={"partner_id": str(side.partner_id)},
        headers=money,
    )
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["repaired"] == ["no_link"]
    assert repaired.json()["external_client_ref"] == "taller-rojo"
    assert await links_of(db_session, tenant_id) == [(side.partner_id, "taller-rojo")]


async def test_billing_refuses_what_is_not_an_assignment(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    url = f"/admin/tenants/{world.tenant_id}/billing"

    detach = await client.put(url, json={"partner_id": None}, headers=money)
    assert detach.status_code == 409 and _code(detach) == "partner_required"  # 1.3
    other = await client.put(url, json={"partner_id": str(world.dest.partner_id)}, headers=money)
    assert other.status_code == 409 and _code(other) == "move_requires_preview"  # 1.1
    ghost = await client.put(url, json={"partner_id": str(uuid.uuid4())}, headers=money)
    assert ghost.status_code == 422 and _code(ghost) == "unknown_partner"
    assert await links_of(db_session, world.tenant_id) == [(world.origin.partner_id, world.ref)]

    # 1.5: cambiar la pertenencia sin ``money`` es 403; el plan, como siempre.
    direct = await _direct_client(db_session)
    viewer = await _headers(db_session, admin_headers, "viewer")
    forbidden = await client.put(
        f"/admin/tenants/{direct}/billing",
        json={"partner_id": str(world.dest.partner_id)},
        headers=viewer,
    )
    assert forbidden.status_code == 403, forbidden.text
    plan_only = await client.put(
        f"/admin/tenants/{direct}/billing",
        json={"price_override_cents": 1500},
        headers=admin_headers,
    )
    assert plan_only.status_code == 200, plan_only.text
    assert plan_only.json()["external_client_ref"] is None
    assert plan_only.json()["repaired"] == []


async def test_the_panels_sign_up_leaves_the_client_in_the_partners_console(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """1.2: el alta del panel (``POST /admin/tenants`` y ``PUT billing``) escribe los
    dos registros: el cliente aparece en la consola del partner."""
    side = await make_side(db_session, "alta", bags=True)
    money = await money_operator(db_session, admin_headers)
    created = await client.post(
        "/admin/tenants",
        json={"slug": f"alta-088-{uuid.uuid4().hex[:6]}", "name": "Clínica Norte"},
        headers=money,
    )
    assert created.status_code == 201, created.text
    tenant_id = uuid.UUID(created.json()["id"])
    billed = await client.put(
        f"/admin/tenants/{tenant_id}/billing",
        json={"partner_id": str(side.partner_id)},
        headers=money,
    )
    assert billed.status_code == 200, billed.text
    assert billed.json()["external_client_ref"] == "clinica-norte"

    listed = await client.get("/console/clients", headers=side.headers())
    assert listed.status_code == 200, listed.text
    assert "clinica-norte" in listed.text

    audit = await db_session.scalar(
        sa.select(AuditLog.actor).where(
            AuditLog.tenant_id == tenant_id, AuditLog.action == "tenant.billing_updated"
        )
    )
    await db_session.commit()
    assert audit is not None and audit.startswith("operator:")


# ── §4: la ficha del partner ────────────────────────────────────────────────


async def test_linking_from_the_partners_page(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """1.4: un cliente de otro partner → ``use_move``; uno sin partner → la
    asignación, con los dos registros."""
    world = await move_world(db_session, origin_bags=False)
    money = await money_operator(db_session, admin_headers)
    url = f"/admin/partners/{world.dest.partner_id}/tenants"

    refused = await client.post(
        url,
        json={"external_client_ref": "otra-ref", "tenant_id": str(world.tenant_id)},
        headers=money,
    )
    assert refused.status_code == 409 and _code(refused) == "use_move"
    assert await links_of(db_session, world.tenant_id) == [(world.origin.partner_id, world.ref)]

    direct = await _direct_client(db_session)
    linked = await client.post(
        url, json={"external_client_ref": "vinculado-088", "tenant_id": str(direct)}, headers=money
    )
    assert linked.status_code == 201, linked.text
    assert linked.json()["external_client_ref"] == "vinculado-088"
    tenant = await db_session.get(Tenant, direct, populate_existing=True)
    assert tenant is not None and tenant.partner_id == world.dest.partner_id
    await db_session.commit()
    assert await links_of(db_session, direct) == [(world.dest.partner_id, "vinculado-088")]

    viewer = await _headers(db_session, admin_headers, "viewer")
    other = await _direct_client(db_session)
    forbidden = await client.post(
        url, json={"external_client_ref": "x-088", "tenant_id": str(other)}, headers=viewer
    )
    assert forbidden.status_code == 403

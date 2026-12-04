"""Spec 088 T060 — lo que no se puede trasladar se dice antes (historia 3).

Un caso por código de ``data-model.md`` §3. En cada uno: la vista previa lo
lista con ``can_confirm: false``, la confirmación da ``409 move_blocked`` con el
código, y ninguna tabla que el traslado escribe cambia (6.4).

La asignación (1.2) solo aplica ``ref_taken``, ``destination_full``,
``destination_inactive`` y ``client_archived``: un partner con asignaciones
antiguas puede recibir un cliente nuevo.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import Partner, PartnerAllocation, Tenant, TenantPlan, TenantStatus
from nexus_api.db.models.workflow import WorkflowPack
from tests._move_088 import MoveWorld, make_client, make_side, money_operator, move_world, preview
from tests.integration.test_088_preview import _dump

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Setup = Callable[[AsyncSession, MoveWorld], Awaitable[None]]


async def _workflow_pack(db: AsyncSession, world: MoveWorld) -> None:
    db.add(WorkflowPack(partner_id=world.origin.partner_id, client_ref=world.ref, yaml={}))


async def _legacy_destination(db: AsyncSession, world: MoveWorld) -> None:
    other, _r, _n = await make_client(db, world.dest)
    db.add(PartnerAllocation(partner_id=world.dest.partner_id, tenant_id=other, cap=1, remaining=1))


async def _ref_taken(db: AsyncSession, world: MoveWorld) -> None:
    await make_client(db, world.dest, ref=world.ref)


async def _destination_full(db: AsyncSession, world: MoveWorld) -> None:
    await make_client(db, world.dest)
    await db.execute(
        sa.update(Partner).where(Partner.id == world.dest.partner_id).values(max_clients=1)
    )


async def _membership_from_partner_wallet(db: AsyncSession, world: MoveWorld) -> None:
    await db.execute(
        sa.text(
            "INSERT INTO service_memberships (tenant_id, payer, amount_cents, status) "
            "VALUES (:t, 'partner_wallet', 2500, 'past_due')"
        ),
        {"t": str(world.tenant_id)},
    )


async def _destination_inactive(db: AsyncSession, world: MoveWorld) -> None:
    await db.execute(
        sa.update(Partner).where(Partner.id == world.dest.partner_id).values(status="suspended")
    )


async def _client_archived(db: AsyncSession, world: MoveWorld) -> None:
    await db.execute(
        sa.update(Tenant).where(Tenant.id == world.tenant_id).values(status=TenantStatus.ARCHIVED)
    )


CASES: dict[str, Setup] = {
    "workflow_packs": _workflow_pack,
    "destination_legacy_billing": _legacy_destination,
    "ref_taken": _ref_taken,
    "destination_full": _destination_full,
    "membership_from_partner_wallet": _membership_from_partner_wallet,
    "destination_inactive": _destination_inactive,
    "client_archived": _client_archived,
}


@pytest.mark.parametrize("code", list(CASES))
async def test_each_blocker_is_said_before_and_changes_nothing(
    code: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    await CASES[code](db_session, world)
    await db_session.commit()

    seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["blockers"] == [{"code": code}], body["blockers"]
    assert body["can_confirm"] is False

    before = await _dump()
    refused = await client.post(
        f"/admin/tenants/{world.tenant_id}/partner-move",
        json={
            "to_partner_id": str(world.dest.partner_id),
            "external_client_ref": body["ref"],
            "preview_hash": body["preview_hash"],
        },
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "move_blocked"
    assert refused.json()["detail"]["blockers"] == [{"code": code}]
    assert await _dump() == before


async def test_a_membership_that_is_canceled_or_paid_by_card_does_not_block(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.execute(
        sa.text(
            "INSERT INTO service_memberships (tenant_id, payer, amount_cents, status) "
            "VALUES (:t, 'partner_wallet', 2500, 'canceled')"
        ),
        {"t": str(world.tenant_id)},
    )
    await db_session.commit()
    assert (await preview(client, headers, world)).json()["blockers"] == []


async def _direct(db: AsyncSession, *, archived: bool = False) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    db.add(
        Tenant(
            id=tenant_id,
            name="Floristería Sur",
            slug=f"b088-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ARCHIVED if archived else TenantStatus.ACTIVE,
        )
    )
    await db.commit()
    return tenant_id


async def test_an_assignment_only_applies_its_four_blockers(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """1.2: a un partner con asignaciones antiguas se le puede asignar un cliente;
    a uno suspendido, lleno o con la referencia ocupada, no; un archivado, tampoco."""
    headers = await money_operator(db_session, admin_headers)
    legacy = await make_side(db_session, "legacy", bags=True)
    older, older_ref, _n = await make_client(db_session, legacy)
    db_session.add(
        PartnerAllocation(partner_id=legacy.partner_id, tenant_id=older, cap=1, remaining=1)
    )
    await db_session.commit()

    async def assign(tenant_id: uuid.UUID, partner_id: uuid.UUID, **extra: str) -> Any:
        return await client.put(
            f"/admin/tenants/{tenant_id}/billing",
            json={"partner_id": str(partner_id), **extra},
            headers=headers,
        )

    ok = await assign(await _direct(db_session), legacy.partner_id)
    assert ok.status_code == 200, ok.text

    taken = await assign(
        await _direct(db_session), legacy.partner_id, external_client_ref=older_ref
    )
    assert taken.status_code == 409 and taken.json()["detail"]["blockers"] == [
        {"code": "ref_taken"}
    ]

    archived = await assign(await _direct(db_session, archived=True), legacy.partner_id)
    assert archived.status_code == 409
    assert archived.json()["detail"]["blockers"] == [{"code": "client_archived"}]

    await db_session.execute(
        sa.update(Partner).where(Partner.id == legacy.partner_id).values(max_clients=2)
    )
    await db_session.commit()
    full = await assign(await _direct(db_session), legacy.partner_id)
    assert full.status_code == 409
    assert full.json()["detail"]["blockers"] == [{"code": "destination_full"}]

    await db_session.execute(
        sa.update(Partner)
        .where(Partner.id == legacy.partner_id)
        .values(status="suspended", max_clients=100)
    )
    await db_session.commit()
    inactive = await assign(await _direct(db_session), legacy.partner_id)
    assert inactive.status_code == 409
    assert inactive.json()["detail"]["blockers"] == [{"code": "destination_inactive"}]

"""Spec 088, revisión independiente (F3): la reparación no deja nada colgando.

Guardar Facturación con el dueño (2.5) borra el vínculo de B y deja el resto del
cliente como estaba. Si B tenía la bolsa del cliente, su acceso a la consola
(``client_access``) o personas suyas, la reparación los dejaba en B: nadie del
cliente entraba (``open_client`` daba ``None`` para los dos) y la bolsa seguía
siendo de B. Eso es un traslado, no una reparación.

Ahora la reparación se rechaza con ``409 repair_requires_move`` y un motivo por
lo que cuelga de otro partner (``other_partner_bag``,
``other_partner_client_access``, ``other_partner_people``), sin escribir nada.
Las personas cuentan con cualquier estado (activas o retiradas, invitaciones de
cualquier estado, teléfonos vivos o cerrados): el traslado reescribe todas sus
filas, y una fila que nombra a otro partner es algo colgando.

``test_088_move_as_production_role.py`` repite el rechazo con el usuario de
Aurora: tres de esas tablas tienen la RLS forzada por cliente. Datos sintéticos:
ni teléfonos ni correos reales.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import (
    ClientAccess,
    ClientInvitation,
    ClientMembership,
    ClientWallet,
    EmbedAuditLog,
)
from tests._move_088 import BAG, give_bag, money_operator
from tests.conftest import add_client_phone
from tests.isolation.test_088_repair_closes_origin import (
    RepairWorld,
    repair_state,
    repair_world,
    save_billing,
)

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]

#: Lo que la reparación dejó como estaba: nada cerrado, los dos vínculos.
UNTOUCHED = {
    "signup_link_revoked": False,
    "leaving_machine_removed": False,
    "owner_machine_removed": False,
    "key_alive": True,
    "leaving_key_alive": True,
    "key_audit": [],
    "links": ["leaving", "owner"],
    "repaired_audit_closed": [],
}


async def _membership(
    db: AsyncSession, world: RepairWorld, partner_id: uuid.UUID, *, status: str = "active"
) -> uuid.UUID:
    member = ClientMembership(
        id=uuid.uuid4(),
        partner_id=partner_id,
        tenant_id=world.tenant_id,
        user_id=f"user_rm_{uuid.uuid4().hex[:10]}",
        email=f"persona-{uuid.uuid4().hex[:8]}@cliente.test",
        display_name="Persona 088",
        status=status,
        invited_by="console:owner@agencia.test",
    )
    db.add(member)
    await db.commit()
    return member.id


async def _invitation(
    db: AsyncSession, world: RepairWorld, partner_id: uuid.UUID, *, status: str
) -> None:
    db.add(
        ClientInvitation(
            id=uuid.uuid4(),
            partner_id=partner_id,
            tenant_id=world.tenant_id,
            email=f"invitada-{uuid.uuid4().hex[:8]}@cliente.test",
            token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            status=status,
            invited_by="console:owner@agencia.test",
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    await db.commit()


async def _access(db: AsyncSession, world: RepairWorld, partner_id: uuid.UUID) -> None:
    db.add(
        ClientAccess(
            tenant_id=world.tenant_id, partner_id=partner_id, enabled=True, modules=["inbox"]
        )
    )
    await db.commit()


async def _bag_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    """La bolsa que B dejó, de cuando el cliente también era suyo. Escrita a mano:
    hoy la cartera solo deja crearla al dueño (``owned_today``)."""
    db.add(
        ClientWallet(
            tenant_id=world.tenant_id,
            partner_id=world.leaving.partner_id,
            currency="USD",
            balance_micros=BAG,
            month=datetime.now(UTC).date().replace(day=1),
            month_base_micros=BAG,
        )
    )
    await db.commit()


async def _access_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    await _access(db, world, world.leaving.partner_id)


async def _active_person_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    await _membership(db, world, world.leaving.partner_id)


async def _removed_person_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    await _membership(db, world, world.leaving.partner_id, status="revoked")


async def _pending_invitation_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    await _invitation(db, world, world.leaving.partner_id, status="pending")


async def _old_invitation_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    await _invitation(db, world, world.leaving.partner_id, status="revoked")


async def _phone_of_leaving(db: AsyncSession, world: RepairWorld) -> None:
    """Solo el teléfono nombra a B: su persona ya es del dueño."""
    member = await _membership(db, world, world.leaving.partner_id)
    await add_client_phone(db, membership_id=member)
    await db.execute(
        sa.update(ClientMembership)
        .where(ClientMembership.id == member)
        .values(partner_id=world.owner.partner_id)
    )
    await db.commit()


Seed = Callable[[AsyncSession, RepairWorld], Awaitable[None]]

CASES: list[tuple[str, Seed, str]] = [
    ("bag", _bag_of_leaving, "other_partner_bag"),
    ("access", _access_of_leaving, "other_partner_client_access"),
    ("active_person", _active_person_of_leaving, "other_partner_people"),
    ("removed_person", _removed_person_of_leaving, "other_partner_people"),
    ("pending_invitation", _pending_invitation_of_leaving, "other_partner_people"),
    ("old_invitation", _old_invitation_of_leaving, "other_partner_people"),
    ("phone", _phone_of_leaving, "other_partner_people"),
]


@pytest.mark.parametrize(("label", "seed", "blocker"), CASES, ids=[c[0] for c in CASES])
async def test_a_repair_with_something_of_the_leaving_partner_is_a_move(
    label: str,
    seed: Seed,
    blocker: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    world = await repair_world(db_session, f"rm{label[:6]}")
    await seed(db_session, world)
    headers = await money_operator(db_session, admin_headers)

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {
        "code": "repair_requires_move",
        "blockers": [{"code": blocker}],
    }
    # Nada escrito: ni vínculos, ni claves, ni enlaces, ni máquinas.
    assert await repair_state(db_session, world) == UNTOUCHED


async def test_everything_of_the_leaving_partner_is_listed(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await repair_world(db_session, "rmall")
    await _bag_of_leaving(db_session, world)
    await _access_of_leaving(db_session, world)
    await _active_person_of_leaving(db_session, world)
    headers = await money_operator(db_session, admin_headers)

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {
        "code": "repair_requires_move",
        "blockers": [
            {"code": "other_partner_bag"},
            {"code": "other_partner_client_access"},
            {"code": "other_partner_people"},
        ],
    }
    assert await repair_state(db_session, world) == UNTOUCHED


async def test_the_owners_own_things_do_not_stop_the_repair(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """El control: la bolsa, el acceso y las personas del dueño que se queda."""
    world = await repair_world(db_session, "rmown")
    await give_bag(world.owner.partner_id, world.tenant_id, BAG)
    await _access(db_session, world, world.owner.partner_id)
    await _membership(db_session, world, world.owner.partner_id)
    headers = await money_operator(db_session, admin_headers)

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 200, resp.text
    assert resp.json()["repaired"] == ["links_disagree"]
    repaired = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(EmbedAuditLog)
        .where(EmbedAuditLog.tenant_id == world.tenant_id, EmbedAuditLog.event == "tenant.repaired")
    )
    await db_session.commit()
    assert repaired == 1


async def test_the_partners_page_answers_the_same_refusal(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """La ficha del partner (``POST /admin/partners/{id}/tenants``) completa el
    vínculo de un cliente que el partner tiene solo por ``tenants.partner_id``
    con la misma reparación: con algo de otro partner colgando, el mismo
    rechazo y nada escrito."""
    world = await repair_world(db_session, "rmpage", shape="no_link")
    await _access_of_leaving(db_session, world)
    headers = await money_operator(db_session, admin_headers)

    resp = await client.post(
        f"/admin/partners/{world.owner.partner_id}/tenants",
        json={
            "external_client_ref": f"rmp-{world.tenant_id.hex[:6]}",
            "tenant_id": str(world.tenant_id),
        },
        headers=headers,
    )

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {
        "code": "repair_requires_move",
        "blockers": [{"code": "other_partner_client_access"}],
    }
    state = await repair_state(db_session, world)
    assert state["links"] == []
    assert state["leaving_key_alive"] is True
    assert state["repaired_audit_closed"] == []

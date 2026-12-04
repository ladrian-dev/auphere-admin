"""Spec 088 T097 — la reparación cierra lo del partner cuyo vínculo borra (LOW 2 de ``/cso``).

Un cliente heredado vinculado a A (el vínculo más antiguo, el dueño) y a B. B
generó un enlace de alta de canal y enlazó una máquina suya. El operador guarda
Facturación con A (2.5): ``repair()`` borra el vínculo de B y, como el traslado
(D13, 4.5):

- el enlace de alta vivo del cliente queda revocado: su token responde como uno
  revocado. La tabla no lleva partner: se revocan todos los del cliente;
- el enlace de la máquina de B queda con ``removed_at``; el de una máquina de A,
  el dueño que se queda, sigue vivo (el control de que no lo cierra todo);
- la clave de API de B ligada al cliente queda revocada (responde 401 en cada
  ruta de clave de cliente), con su ``tenant_key.revoke``; la de A, el dueño que
  se queda, sigue viva (revisión independiente, F1). Una clave ligada al cliente
  de un partner que no es el dueño se revoca siempre que la reparación escribe,
  también si no borra ningún vínculo.

Lo cerrado se cuenta en la respuesta de ``PUT billing`` (``closed``) y en
``tenant.repaired``. Una reparación que no borra ningún vínculo (completa uno que
falta o corrige ``tenants.partner_id``) no cierra máquinas ni enlaces de alta.

``test_088_move_as_production_role.py`` repite el caso con el usuario de Aurora.
Datos sintéticos: ni teléfonos ni correos reales.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_keys import generate_api_key
from nexus_api.db.models import (
    ApiKeyScope,
    AuditLog,
    DeviceClientLink,
    EmbedAuditLog,
    PartnerApiKey,
    PartnerDevice,
    Tenant,
    TenantPlan,
    TenantStatus,
)
from nexus_api.db.models.channel_signup_link import ChannelSignupLink
from nexus_api.services.channel_signup_links import hash_token
from tests._move_088 import Side, make_client, make_side, money_operator
from tests.conftest import console_headers

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]

NOTHING_CLOSED = {"api_keys": 0, "machines": 0, "signup_links": 0}
#: Solo la clave de B: lo que cierra una reparación que no borra ningún vínculo.
ONLY_THE_KEY = {"api_keys": 1, "machines": 0, "signup_links": 0}
#: Todo lo que B dejó: lo que cierra la reparación que borra su vínculo.
ALL_CLOSED = {"api_keys": 1, "machines": 1, "signup_links": 1}


@dataclass
class RepairWorld:
    """Un cliente de A con lo que B dejó enlazado, y su llave."""

    owner: Side
    leaving: Side
    tenant_id: uuid.UUID
    signup_link_id: uuid.UUID
    signup_token: str
    #: La máquina de B enlazada al cliente: se cierra si B sale.
    leaving_machine_link_id: uuid.UUID
    #: La máquina de A enlazada al cliente: nunca se cierra.
    owner_machine_link_id: uuid.UUID
    key_id: uuid.UUID
    key_plaintext: str
    #: La clave de B ligada al cliente: se revoca, B ya no es su dueño.
    leaving_key_id: uuid.UUID
    leaving_key_plaintext: str


async def _bare_client(db: AsyncSession, partner_id: uuid.UUID) -> uuid.UUID:
    """Un cliente con ``tenants.partner_id`` y sin vínculo."""
    tenant_id = uuid.uuid4()
    db.add(
        Tenant(
            id=tenant_id,
            name=f"Cliente reparado {tenant_id.hex[:4]}",
            slug=f"r088-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            partner_id=partner_id,
        )
    )
    await db.commit()
    return tenant_id


async def _legacy_link(
    db: AsyncSession, partner_id: uuid.UUID, tenant_id: uuid.UUID, ref: str
) -> None:
    """Un vínculo de otro partner como los de antes de la 0248: saltándose el
    disparador (D18), un segundo más nuevo que el del dueño."""
    await db.execute(sa.text("SET LOCAL session_replication_role = replica"))
    await db.execute(
        sa.text(
            "INSERT INTO partner_tenants (partner_id, external_client_ref, tenant_id, created_at) "
            "VALUES (:p, :r, :t, now() + interval '1 second')"
        ),
        {"p": str(partner_id), "r": ref, "t": str(tenant_id)},
    )
    await db.commit()


async def _machine_link(db: AsyncSession, side: Side, tenant_id: uuid.UUID) -> uuid.UUID:
    device = PartnerDevice(
        id=uuid.uuid4(),
        partner_id=side.partner_id,
        principal_id=side.user_id,
        display_name=f"mac-{side.slug[:12]}",
        hostname=f"mac-{side.slug[:12]}.local",
        platform="macos",
        last_heartbeat_at=datetime.now(UTC),
    )
    db.add(device)
    await db.flush()
    link = DeviceClientLink(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        device_id=device.id,
        workdir=f"/Users/{side.slug[:12]}/cliente",
        created_by=side.user_id,
    )
    db.add(link)
    await db.commit()
    return link.id


async def repair_world(db: AsyncSession, label: str, *, shape: str = "two_links") -> RepairWorld:
    """El cliente de A, con un enlace de alta vivo, una máquina de B y otra de A
    enlazadas, una clave viva de A y otra de B, las dos ligadas al cliente.

    ``shape``:
    - ``two_links``: vínculos de A (el más antiguo) y de B; la reparación borra
      el de B;
    - ``no_link``: solo ``tenants.partner_id = A``; la reparación crea el vínculo;
    - ``tenant_names_other``: el vínculo de A y ``tenants.partner_id = B``; la
      reparación corrige ``tenants`` y no borra ningún vínculo.
    """
    owner = await make_side(db, f"{label}a", bags=True)
    leaving = await make_side(db, f"{label}b", bags=True)
    if shape == "two_links":
        tenant_id, _ref, _name = await make_client(db, owner)
        await _legacy_link(db, leaving.partner_id, tenant_id, f"en-b-{tenant_id.hex[:6]}")
    elif shape == "no_link":
        tenant_id = await _bare_client(db, owner.partner_id)
    elif shape == "tenant_names_other":
        tenant_id, _ref, _name = await make_client(db, owner)
        await db.execute(
            sa.update(Tenant).where(Tenant.id == tenant_id).values(partner_id=leaving.partner_id)
        )
        await db.commit()
    else:
        raise AssertionError(shape)

    token = f"alta088r{uuid.uuid4().hex}"
    signup = ChannelSignupLink(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        token_hash=hash_token(token),
        channel="whatsapp",
        mode="cloud_api",
        created_by=f"partner:{leaving.user_id}",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    key = generate_api_key()
    api_key = PartnerApiKey(
        id=uuid.uuid4(),
        partner_id=owner.partner_id,
        tenant_id=tenant_id,
        prefix_snippet=key.prefix_snippet,
        key_hash=key.key_hash,
        scopes=[ApiKeyScope.MESSAGES_SEND.value],
    )
    leaving_secret = generate_api_key()
    leaving_key = PartnerApiKey(
        id=uuid.uuid4(),
        partner_id=leaving.partner_id,
        tenant_id=tenant_id,
        prefix_snippet=leaving_secret.prefix_snippet,
        key_hash=leaving_secret.key_hash,
        scopes=[ApiKeyScope.MESSAGES_SEND.value],
    )
    db.add_all([signup, api_key, leaving_key])
    await db.commit()
    return RepairWorld(
        owner=owner,
        leaving=leaving,
        tenant_id=tenant_id,
        signup_link_id=signup.id,
        signup_token=token,
        leaving_machine_link_id=await _machine_link(db, leaving, tenant_id),
        owner_machine_link_id=await _machine_link(db, owner, tenant_id),
        key_id=api_key.id,
        key_plaintext=key.plaintext,
        leaving_key_id=leaving_key.id,
        leaving_key_plaintext=leaving_secret.plaintext,
    )


async def save_billing(client: Any, headers: dict[str, str], world: RepairWorld) -> Any:
    """Facturación con el dueño: la reparación de 2.5."""
    return await client.put(
        f"/admin/tenants/{world.tenant_id}/billing",
        json={"partner_id": str(world.owner.partner_id)},
        headers=headers,
    )


async def repair_state(db: AsyncSession, world: RepairWorld) -> dict[str, Any]:
    """Lo que quedó cerrado y lo que no, comparable entre dos mundos."""
    signup = await db.scalar(
        sa.select(ChannelSignupLink.revoked_at).where(ChannelSignupLink.id == world.signup_link_id)
    )
    machines = dict(
        (
            await db.execute(
                sa.select(DeviceClientLink.id, DeviceClientLink.removed_at).where(
                    DeviceClientLink.tenant_id == world.tenant_id
                )
            )
        ).all()
    )
    keys = {
        row.id: (row.revoked_at, row.grace_expires_at)
        for row in await db.execute(
            sa.select(
                PartnerApiKey.id, PartnerApiKey.revoked_at, PartnerApiKey.grace_expires_at
            ).where(PartnerApiKey.id.in_([world.key_id, world.leaving_key_id]))
        )
    }
    revoked_keys = (
        await db.scalars(
            sa.select(AuditLog.target).where(
                AuditLog.tenant_id == world.tenant_id, AuditLog.action == "tenant_key.revoke"
            )
        )
    ).all()
    links = (
        await db.scalars(
            sa.text("SELECT partner_id FROM partner_tenants WHERE tenant_id = :t"),
            {"t": str(world.tenant_id)},
        )
    ).all()
    audit = (
        await db.scalars(
            sa.select(EmbedAuditLog.payload).where(
                EmbedAuditLog.tenant_id == world.tenant_id,
                EmbedAuditLog.event == "tenant.repaired",
            )
        )
    ).all()
    await db.commit()
    who = {world.owner.partner_id: "owner", world.leaving.partner_id: "leaving"}
    return {
        "signup_link_revoked": signup is not None,
        "leaving_machine_removed": machines[world.leaving_machine_link_id] is not None,
        "owner_machine_removed": machines[world.owner_machine_link_id] is not None,
        "key_alive": keys[world.key_id] == (None, None),
        "leaving_key_alive": keys[world.leaving_key_id] == (None, None),
        "key_audit": sorted(
            "leaving" if target == f"key:{world.leaving_key_id}" else target
            for target in revoked_keys
        ),
        "links": sorted(who[p] for p in links),
        "repaired_audit_closed": [entry.get("closed") for entry in audit],
    }


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


async def test_repairing_closes_what_the_leaving_partner_left(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await repair_world(db_session, "rc")
    headers = await money_operator(db_session, admin_headers)
    url = f"/console/channel-signup/{world.signup_token}"
    assert (await client.get(url, headers=_svc())).json()["state"] == "valid"  # el control

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 200, resp.text
    assert resp.json()["repaired"] == ["links_disagree"]
    assert await repair_state(db_session, world) == {
        "signup_link_revoked": True,
        "leaving_machine_removed": True,
        "owner_machine_removed": False,
        "key_alive": True,
        "leaving_key_alive": False,
        "key_audit": ["leaving"],
        "links": ["owner"],
        "repaired_audit_closed": [ALL_CLOSED],
    }
    assert resp.json()["closed"] == ALL_CLOSED
    # El token responde como un enlace revocado (D13, 4.6).
    info = await client.get(url, headers=_svc())
    assert info.status_code == 200 and info.json()["state"] == "revoked"
    assert info.json()["business_name"] is None
    used = await client.post(url, headers=_svc(), json={"code": "abc", "waba_id": "W-088R"})
    assert used.status_code == 410, used.text
    assert used.json()["detail"]["code"] == "link_revoked"


async def test_repairing_revokes_the_leaving_partners_key_and_keeps_the_owners(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """F1 de la revisión independiente: la clave de B ligada al cliente
    respondía en cada ruta de clave de cliente después de que B dejara de ser
    de nadie del cliente. Ahora da 401 en todas; la del dueño sigue pasando."""
    from tests.isolation.test_088_origin_credentials import _statuses

    world = await repair_world(db_session, "rk")
    headers = await money_operator(db_session, admin_headers)
    for plaintext in (world.key_plaintext, world.leaving_key_plaintext):
        before = await _statuses(client, plaintext)
        assert 401 not in before.values(), before

    resp = await save_billing(client, headers, world)
    assert resp.status_code == 200, resp.text
    assert resp.json()["repaired"] == ["links_disagree"]
    assert resp.json()["closed"]["api_keys"] == 1

    owners = await _statuses(client, world.key_plaintext)
    assert 401 not in owners.values(), owners
    leaving = await _statuses(client, world.leaving_key_plaintext)
    assert set(leaving.values()) == {401}, leaving
    state = await repair_state(db_session, world)
    assert (state["key_alive"], state["leaving_key_alive"]) == (True, False)
    assert state["key_audit"] == ["leaving"]


@pytest.mark.parametrize(
    ("shape", "repaired"),
    [("no_link", ["no_link"]), ("tenant_names_other", ["links_disagree"])],
)
async def test_a_repair_that_drops_no_link_closes_nothing(
    shape: str,
    repaired: list[str],
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    """Sin vínculo que borrar no sale ningún partner por la consola: la
    reparación completa un registro o corrige ``tenants.partner_id`` y no cierra
    máquinas ni enlaces de alta. La clave de B ligada al cliente sí se revoca: B
    no es el dueño (F1)."""
    world = await repair_world(db_session, f"rn{shape[:2]}", shape=shape)
    headers = await money_operator(db_session, admin_headers)

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 200, resp.text
    assert resp.json()["repaired"] == repaired
    assert resp.json()["closed"] == ONLY_THE_KEY
    assert await repair_state(db_session, world) == {
        "signup_link_revoked": False,
        "leaving_machine_removed": False,
        "owner_machine_removed": False,
        "key_alive": True,
        "leaving_key_alive": False,
        "key_audit": ["leaving"],
        "links": ["owner"],
        "repaired_audit_closed": [ONLY_THE_KEY],
    }
    url = f"/console/channel-signup/{world.signup_token}"
    assert (await client.get(url, headers=_svc())).json()["state"] == "valid"

"""Spec 088 T023 — el traslado entero, por la API del panel.

Los dos casos de la historia 1 sobre el mundo de ``tests/_move_088.py``:

- **origen con bolsas** y saldo en la bolsa del cliente (el partner A' de la spec);
- **origen con asignaciones antiguas** y sin bolsa (el partner A, el caso de Mouna).

En los dos se traslada a un destino que cobra de bolsas y se comprueba lo que
viaja (3.x), lo que vuelve al origen o se cierra (4.x), el todo o nada (2.1,
2.2), un solo partner (2.3, 2.4) y la huella de la vista previa (D6).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.core.tenant_context import declare_tenant, tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    AuditLog,
    ClientWallet,
    ConsoleAccount,
    ConsoleNotification,
    PartnerAllocation,
    PartnerApiKey,
    PartnerMembership,
    PartnerTenant,
    PartnerWallet,
    Tenant,
)
from nexus_api.services import client_access, console_identity
from nexus_api.services.wallet import ledger
from nexus_api.services.wallet.bags import WalletError, gate_facts
from tests._move_088 import (
    BAG,
    PASSWORD,
    UNIT,
    MoveWorld,
    add_real_person,
    links_of,
    make_side,
    money_operator,
    move,
    move_world,
    preview,
    session_alive,
)
from tests.conftest import console_headers, phone_headers

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _svc() -> dict[str, str]:
    """El token de servicio de la BFF de la consola (aceptar una invitación)."""
    return console_headers(user_id="console-bff", partner_id=None, service=True)


#: Tablas de cliente cuyo recuento cambia con el traslado, y por qué: la
#: auditoría del traslado y de las claves, los dos asientos de ``embed_audit_log``,
#: el asiento ``lower`` de la bolsa y el ``bag_return`` del libro del origen.
_GROWS = {"audit_log", "embed_audit_log", "client_wallet_entries", "usage_ledger"}


async def _counts(tenant_id: uuid.UUID) -> dict[str, int]:
    """Filas del cliente en **cada** tabla con ``tenant_id`` (como superusuario)."""
    async with get_sessionmaker()() as session, session.begin():
        tables = (
            await session.execute(
                sa.text(
                    "SELECT c.table_schema, c.table_name FROM information_schema.columns c "
                    "JOIN information_schema.tables t ON t.table_schema = c.table_schema "
                    "AND t.table_name = c.table_name AND t.table_type = 'BASE TABLE' "
                    "WHERE c.column_name = 'tenant_id' "
                    "AND c.table_schema IN ('public', 'companion', 'langgraph', 'qa')"
                )
            )
        ).all()
        out: dict[str, int] = {}
        for schema, table in tables:
            n = await session.scalar(
                sa.text(f'SELECT count(*) FROM "{schema}"."{table}" WHERE tenant_id = :t'),
                {"t": str(tenant_id)},
            )
            out[f"{schema}.{table}" if schema != "public" else table] = int(n or 0)
    return out


async def _purchased(partner_id: uuid.UUID) -> int:
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, partner_id)
        value = await session.scalar(
            sa.select(PartnerWallet.purchased_remaining).where(
                PartnerWallet.partner_id == partner_id
            )
        )
    return int(value or 0)


async def _bag(tenant_id: uuid.UUID) -> ClientWallet | None:
    async with get_sessionmaker()() as session, session.begin():
        found: ClientWallet | None = await session.scalar(
            sa.select(ClientWallet).where(ClientWallet.tenant_id == tenant_id)
        )
    return found


async def _audit(tenant_id: uuid.UUID, action: str) -> list[AuditLog]:
    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        rows = (
            await session.scalars(
                sa.select(AuditLog).where(
                    AuditLog.tenant_id == tenant_id, AuditLog.action == action
                )
            )
        ).all()
    return list(rows)


async def _snapshot(world: MoveWorld) -> dict[str, Any]:
    """Lo que el traslado cambia, para ver que un fallo no deja nada a medias."""
    async with get_sessionmaker()() as session, session.begin():
        tenant = await session.get(Tenant, world.tenant_id)
        keys = (
            await session.execute(
                sa.select(PartnerApiKey.id, PartnerApiKey.revoked_at).where(
                    PartnerApiKey.tenant_id == world.tenant_id
                )
            )
        ).all()
        people = (
            await session.execute(
                sa.text(
                    "SELECT (SELECT array_agg(partner_id::text ORDER BY partner_id) "
                    "FROM client_access WHERE tenant_id = :t), "
                    "(SELECT array_agg(partner_id::text || ':' || status ORDER BY id) "
                    "FROM client_memberships WHERE tenant_id = :t), "
                    "(SELECT array_agg(partner_id::text || ':' || status ORDER BY id) "
                    "FROM client_invitations WHERE tenant_id = :t), "
                    "(SELECT array_agg(partner_id::text || ':' || (revoked_at IS NULL)::text "
                    "ORDER BY id) FROM client_phones WHERE tenant_id = :t), "
                    "(SELECT array_agg(removed_at IS NULL) FROM device_client_links "
                    "WHERE tenant_id = :t), "
                    "(SELECT array_agg(revoked_at IS NULL) FROM channel_signup_links "
                    "WHERE tenant_id = :t)"
                ),
                {"t": str(world.tenant_id)},
            )
        ).one()
        notices = (
            await session.execute(
                sa.select(
                    ConsoleNotification.id,
                    ConsoleNotification.partner_id,
                    ConsoleNotification.external_client_ref,
                    ConsoleNotification.handled_at,
                    ConsoleNotification.dedupe_key,
                ).where(ConsoleNotification.partner_id == world.origin.partner_id)
            )
        ).all()
        bag = await session.scalar(
            sa.select(ClientWallet).where(ClientWallet.tenant_id == world.tenant_id)
        )
    assert tenant is not None
    return {
        "tenant_partner": tenant.partner_id,
        "links": sorted(await links_of_now(world.tenant_id)),
        "keys": sorted((str(k), r) for k, r in keys),
        "people": tuple(people),
        "notices": sorted((str(n[0]), str(n[1]), n[2], n[3], n[4]) for n in notices),
        "bag": None if bag is None else (bag.partner_id, bag.balance_micros, bag.revision),
        "origin_purchased": await _purchased(world.origin.partner_id),
    }


async def links_of_now(tenant_id: uuid.UUID) -> list[tuple[str, str]]:
    async with get_sessionmaker()() as session, session.begin():
        rows = (
            await session.execute(
                sa.select(PartnerTenant.partner_id, PartnerTenant.external_client_ref).where(
                    PartnerTenant.tenant_id == tenant_id
                )
            )
        ).all()
    return [(str(p), r) for p, r in rows]


# ── los dos casos de la historia ───────────────────────────────────────────


@pytest.mark.parametrize("origin_bags", [True, False], ids=["origen-con-bolsas", "origen-mouna"])
async def test_the_move_carries_the_client_whole(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str], origin_bags: bool
) -> None:
    world = await move_world(db_session, origin_bags=origin_bags)
    headers = await money_operator(db_session, admin_headers)
    before = await _counts(world.tenant_id)
    origin_purchased = await _purchased(world.origin.partner_id)
    allocation_before = await _allocation(world.origin.partner_id, world.tenant_id)

    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    body = moved.json()
    assert body["from_partner_id"] == str(world.origin.partner_id)
    assert body["to_partner_id"] == str(world.dest.partner_id)
    assert body["ref"] == world.ref  # 3.5: la del origen
    assert body["closed"]["api_keys"] == 2
    assert body["closed"]["machines"] == 1
    assert body["closed"]["signup_links"] == 1
    assert body["closed"]["bag_returned_micros"] == (BAG if origin_bags else 0)
    assert body["repaired"] == []

    # 3.1: nada del cliente cambia de recuento, salvo los asientos del traslado.
    after = await _counts(world.tenant_id)
    changed = {t for t in before.keys() | after.keys() if before.get(t) != after.get(t)}
    assert changed <= _GROWS, {t: (before.get(t), after.get(t)) for t in changed - _GROWS}
    for table in ("conversations", "messages", "customers", "agents", "channels"):
        assert after[table] == before[table] >= 1, table
    assert after["tenant_connectors"] == before["tenant_connectors"] == 1

    # 2.3: un solo partner, el destino, en los dos registros.
    assert await links_of(db_session, world.tenant_id) == [(world.dest.partner_id, world.ref)]
    tenant = await db_session.get(Tenant, world.tenant_id)
    assert tenant is not None and tenant.partner_id == world.dest.partner_id
    assert tenant.unlimited_consumption is False  # 3.6: no se toca
    await db_session.commit()

    # 1.6: la auditoría del cliente y la de los dos partners.
    [audit] = await _audit(world.tenant_id, "tenant.partner_moved")
    assert audit.actor.startswith("operator:")
    after_json = audit.after_json or {}
    assert after_json["from_partner_id"] == str(world.origin.partner_id)
    assert after_json["to_partner_id"] == str(world.dest.partner_id)
    assert after_json["from_ref"] == world.ref and after_json["to_ref"] == world.ref
    assert after_json["closed"]["api_keys"] == 2
    assert after_json["repaired"] == []
    events = (
        await db_session.execute(
            sa.text(
                "SELECT event, partner_id FROM embed_audit_log WHERE tenant_id = :t "
                "AND event LIKE 'client.moved_%' ORDER BY event"
            ),
            {"t": str(world.tenant_id)},
        )
    ).all()
    await db_session.commit()
    assert [(e, p) for e, p in events] == [
        ("client.moved_in", world.dest.partner_id),
        ("client.moved_out", world.origin.partner_id),
    ]

    # 4.2: la asignación antigua del origen queda igual y el destino no tiene.
    assert await _allocation(world.origin.partner_id, world.tenant_id) == allocation_before
    assert await _allocation(world.dest.partner_id, world.tenant_id) is None

    # 4.1 / 3.4: el saldo vuelve al origen; la bolsa queda en el destino a cero.
    bag = await _bag(world.tenant_id)
    if origin_bags:
        assert await _purchased(world.origin.partner_id) == origin_purchased + BAG
        assert bag is not None
        assert bag.partner_id == world.dest.partner_id
        assert bag.balance_micros == 0
        assert bag.refill_up_to_micros is None
        assert bag.month_base_micros == 0 and bag.month_spent_micros == 0
        assert bag.low_alerted_month is None and bag.empty_alerted_on is None
        assert bag.not_enough_alerted_month is None
        returned = (
            await db_session.execute(
                sa.text(
                    "SELECT count(*) FROM usage_ledger WHERE partner_id = :p AND tenant_id = :t "
                    "AND kind = 'bag_return'"
                ),
                {"p": str(world.origin.partner_id), "t": str(world.tenant_id)},
            )
        ).scalar_one()
        await db_session.commit()
        assert returned == 1
        for side in (world.origin, world.dest):
            async with get_sessionmaker()() as session, session.begin():
                await apply_partner_to_session(session, side.partner_id)
                check = await ledger.reconcile(session, side.partner_id)
            assert check.ok, check.differences
    else:
        assert bag is None, "el traslado no crea una bolsa (D3)"
        assert await _purchased(world.origin.partner_id) == origin_purchased


async def _allocation(partner_id: uuid.UUID, tenant_id: uuid.UUID) -> tuple[int, int] | None:
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, partner_id)
        row = (
            await session.execute(
                sa.select(PartnerAllocation.cap, PartnerAllocation.remaining).where(
                    PartnerAllocation.partner_id == partner_id,
                    PartnerAllocation.tenant_id == tenant_id,
                )
            )
        ).first()
    return None if row is None else (int(row[0]), int(row[1]))


async def test_without_a_bag_the_destination_assigns_and_the_gate_reads_it(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Escenario 5: el caso de Mouna. Sin bolsa no se crea ninguna; el destino
    asigna desde su consola y la puerta del turno lee esa bolsa."""
    from nexus_worker.streams.wallet_renewal_cron import sweep_once

    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200
    assert await _bag(world.tenant_id) is None

    # El cron de renovación siembra por ``tenants.partner_id``: tampoco en el destino.
    await sweep_once(get_sessionmaker())
    assert await _allocation(world.dest.partner_id, world.tenant_id) is None

    assigned = await client.post(
        f"/console/clients/{world.ref}/bag/assign",
        json={"amount": {"amount_micros": 5 * UNIT, "currency": "USD"}},
        headers=world.dest.headers(),
    )
    assert assigned.status_code in (200, 201), assigned.text
    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, world.dest.partner_id)
        with_bags, balance = await gate_facts(session, world.dest.partner_id, world.tenant_id)
    assert with_bags is True
    assert balance == 5 * UNIT


async def _people_state(tenant_id: uuid.UUID) -> dict[str, list[tuple[str, ...]]]:
    """Las filas de las personas del cliente: de qué partner y en qué estado."""
    async with get_sessionmaker()() as session, session.begin():
        await declare_tenant(session, tenant_id)
        rows = {
            "members": await session.execute(
                sa.text(
                    "SELECT partner_id::text, status FROM client_memberships "
                    "WHERE tenant_id = :t ORDER BY id"
                ),
                {"t": str(tenant_id)},
            ),
            "invitations": await session.execute(
                sa.text(
                    "SELECT partner_id::text, status FROM client_invitations "
                    "WHERE tenant_id = :t ORDER BY id"
                ),
                {"t": str(tenant_id)},
            ),
            "phones": await session.execute(
                sa.text(
                    "SELECT partner_id::text, coalesce(revoked_reason, 'live') FROM client_phones "
                    "WHERE tenant_id = :t ORDER BY id"
                ),
                {"t": str(tenant_id)},
            ),
        }
        return {name: [tuple(r) for r in result.all()] for name, result in rows.items()}


async def test_after_the_move_nobody_of_the_client_comes_in(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """3.2 y 3.3 enmendados (Luis, 2026-12-03, I23): «Todas fuera, se reinvitan».

    Ninguna persona del cliente entra tras el traslado, ni por la web ni por la
    app; su sesión web deja de valer y la invitación pendiente ya no se acepta.
    La vista previa y la confirmación lo cuentan."""
    world = await move_world(db_session, origin_bags=True)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    headers = await money_operator(db_session, admin_headers)
    assert await session_alive(person.session_token)  # el control: antes, dentro
    assert (
        await client.get("/console/lite/me", headers=person.web_headers(world.origin.partner_id))
    ).status_code == 200

    seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    closes = seen.json()["closes"]
    assert (closes["people"], closes["invitations"], closes["phones"]) == (2, 1, 2)
    assert not {"people", "phones", "invitations"} & set(seen.json()["travels"])

    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    closed = moved.json()["closed"]
    assert (closed["people"], closed["invitations"], closed["phones"]) == (2, 1, 2)
    [audit] = await _audit(world.tenant_id, "tenant.partner_moved")
    assert (audit.after_json or {})["closed"] == closed

    # Las filas siguen (ningún dato se pierde), del destino y cerradas.
    dest = str(world.dest.partner_id)
    state = await _people_state(world.tenant_id)
    assert state["members"] == sorted([(dest, "revoked")] * 2)
    assert state["invitations"] == [(dest, "revoked")]
    assert state["phones"] == [(dest, "member_removed")] * 2

    # La web: ni con el partner de destino ni con el de origen.
    for who in (world.dest.partner_id, world.origin.partner_id):
        for headers_ in (world.person_web_headers(who), person.web_headers(who)):
            me = await client.get("/console/lite/me", headers=headers_)
            assert me.status_code in (401, 403), me.text
    # Su sesión ya no vale, y entrar de nuevo lleva a «sin acceso».
    assert await session_alive(person.session_token) is False
    async with get_sessionmaker()() as session, session.begin():
        account = await session.get(ConsoleAccount, person.account_id)
        assert account is not None
        view = await console_identity.load_principal_view(session, account)
    assert view.access == console_identity.ACCESS_SUSPENDED

    # La app: los teléfonos están cerrados y un inicio de sesión nuevo no entra.
    for token in (world.phone["access_token"], person.phone["access_token"]):
        app_me = await client.get("/console/lite/me", headers=phone_headers(token))
        assert app_me.status_code == 403, app_me.text
        assert app_me.json()["detail"] == {"code": "phone_closed", "reason": "member_removed"}
    sign_in = await client.post(
        "/app/sign-in/password",
        json={
            "email": person.email,
            "password": PASSWORD,
            "platform": "ios",
            "app_version": "1.0.0",
            "install_id": uuid.uuid4().hex,
            "display_name": "iPhone",
            "locale": "es",
        },
    )
    assert sign_in.status_code == 403, sign_in.text

    # La invitación pendiente ya no se acepta.
    async with get_sessionmaker()() as session, session.begin():
        assert await client_access.pending_invitation(session, world.invitation_token) is None
    accept = await client.post(
        f"/console/invitations/{world.invitation_token}/accept",
        headers=_svc(),
        json={"password": PASSWORD},
    )
    assert accept.status_code == 404, accept.text


async def test_the_destination_invites_them_again_by_the_usual_route(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """«Se reinvitan»: el destino invita a la misma persona por
    ``POST /console/clients/{ref}/client-members``; al aceptar con su cuenta de
    siempre entra (la misma membresía, ahora activa) y ve el historial de avisos
    de audiencia cliente. Su teléfono viejo sigue cerrado: vuelve a entrar en la app."""
    world = await move_world(db_session, origin_bags=False)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200

    invited = await client.post(
        f"/console/clients/{world.ref}/client-members",
        json={"email": person.email, "name": "Persona 088"},
        headers=world.dest.headers(),
    )
    assert invited.status_code == 201, invited.text
    token = invited.json()["accept_path"].rsplit("/", 1)[-1]
    accepted = await client.post(
        f"/console/invitations/{token}/accept", headers=_svc(), json={"password": PASSWORD}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["membership_id"] == str(person.membership_id)
    assert accepted.json()["partner"]["slug"] == world.dest.slug

    me = await client.get("/console/lite/me", headers=person.web_headers(world.dest.partner_id))
    assert me.status_code == 200, me.text
    stale = await client.get(
        "/console/lite/me", headers=person.web_headers(world.origin.partner_id)
    )
    assert stale.status_code == 403, stale.text
    bell = await client.get(
        "/console/lite/notifications", headers=person.web_headers(world.dest.partner_id)
    )
    assert bell.status_code == 200, bell.text
    assert str(world.client_notice_id) in {i["id"] for i in bell.json()["items"]}

    phone = await client.get(
        "/console/lite/me", headers=phone_headers(person.phone["access_token"])
    )
    assert phone.status_code == 403, phone.text
    state = await _people_state(world.tenant_id)
    assert (str(world.dest.partner_id), "active") in state["members"]

    # La invitación pendiente que el traslado anuló: el destino invita al mismo
    # correo por la misma ruta, y la nueva sí se acepta.
    again = await client.post(
        f"/console/clients/{world.ref}/client-members",
        json={"email": world.invitation_email, "name": "Invitada 088"},
        headers=world.dest.headers(),
    )
    assert again.status_code == 201, again.text
    fresh = again.json()["accept_path"].rsplit("/", 1)[-1]
    joined = await client.post(
        f"/console/invitations/{fresh}/accept", headers=_svc(), json={"password": PASSWORD}
    )
    assert joined.status_code == 200, joined.text
    assert joined.json()["partner"]["slug"] == world.dest.slug


async def test_a_person_who_is_also_a_partner_member_keeps_the_partner_session(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Un principal con dos papeles (persona del cliente y miembro de un partner;
    la invariante lo impide hoy, pero los datos pueden traerlo): el traslado cierra
    su acceso de persona del cliente, no su sesión del partner."""
    world = await move_world(db_session, origin_bags=False)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    third = await make_side(db_session, "dos-papeles", bags=True)
    db_session.add(
        PartnerMembership(
            id=uuid.uuid4(),
            partner_id=third.partner_id,
            user_id=person.user_id,
            email=person.email,
            role="admin",
            status="active",
        )
    )
    await db_session.commit()
    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    assert moved.json()["closed"]["people"] == 2

    assert await session_alive(person.session_token) is True
    lite = await client.get("/console/lite/me", headers=person.web_headers(world.dest.partner_id))
    assert lite.status_code == 403, lite.text
    app_me = await client.get(
        "/console/lite/me", headers=phone_headers(person.phone["access_token"])
    )
    assert app_me.status_code == 403, app_me.text
    console = await client.get(
        "/console/clients",
        headers=console_headers(user_id=person.user_id, partner_id=third.partner_id),
    )
    assert console.status_code == 200, console.text


async def test_a_given_ref_is_the_one_in_the_destination(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """3.5: con ``ref``, la referencia del destino es la que escribe el operador."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world, ref="nuevo-nombre-088")
    assert moved.status_code == 200, moved.text
    assert moved.json()["ref"] == "nuevo-nombre-088"
    assert await links_of(db_session, world.tenant_id) == [
        (world.dest.partner_id, "nuevo-nombre-088")
    ]
    bell_ref = await db_session.scalar(
        sa.select(ConsoleNotification.external_client_ref).where(
            ConsoleNotification.id == world.client_notice_id
        )
    )
    await db_session.commit()
    assert bell_ref == "nuevo-nombre-088"


async def test_the_origins_waiting_notice_is_handled(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """D16: el aviso ``inbox.waiting`` del origen queda atendido y en el origen."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200
    row = (
        await db_session.execute(
            sa.select(
                ConsoleNotification.partner_id,
                ConsoleNotification.external_client_ref,
                ConsoleNotification.handled_at,
            ).where(ConsoleNotification.id == world.waiting_notice_id)
        )
    ).one()
    await db_session.commit()
    assert row.partner_id == world.origin.partner_id
    assert row.external_client_ref == world.ref
    assert row.handled_at is not None


async def test_a_client_of_two_partners_ends_with_one(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """2.3 y 2.4: vínculos con A y con B → queda solo el de B (y su referencia),
    y la vista previa nombra la reparación."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.execute(sa.text("SET LOCAL session_replication_role = replica"))
    await db_session.execute(
        sa.text(
            "INSERT INTO partner_tenants (partner_id, external_client_ref, tenant_id, created_at) "
            "VALUES (:p, 'ya-en-b', :t, now())"
        ),
        {"p": str(world.dest.partner_id), "t": str(world.tenant_id)},
    )
    await db_session.commit()

    seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    assert "links_disagree" in seen.json()["repairs"]
    assert seen.json()["ref_proposed"] == "ya-en-b"

    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text
    assert moved.json()["repaired"] == ["links_disagree"]
    assert await links_of(db_session, world.tenant_id) == [(world.dest.partner_id, "ya-en-b")]


async def test_a_client_with_a_partner_and_no_link_ends_with_the_link(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """2.4: ``tenants.partner_id`` sin vínculo → el traslado deja el vínculo."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.execute(
        sa.delete(PartnerTenant).where(PartnerTenant.tenant_id == world.tenant_id)
    )
    await db_session.commit()

    seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    assert seen.json()["repairs"] == ["no_link"]
    moved = await move(client, headers, world, ref="sin-vinculo-088")
    assert moved.status_code == 200, moved.text
    assert await links_of(db_session, world.tenant_id) == [
        (world.dest.partner_id, "sin-vinculo-088")
    ]


async def test_back_and_forth_returns_the_balance_every_time(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """D3: A→B→A→B devuelve el saldo las tres veces; la clave de ``lower()`` no se
    repite (si se repitiera, devolvería el traspaso viejo en silencio)."""
    from tests._move_088 import give_bag

    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    sides = [world.origin, world.dest]
    for step in range(3):
        here, there = sides[step % 2], sides[(step + 1) % 2]
        purchased = await _purchased(here.partner_id)
        moved = await move(client, headers, world, to=there.partner_id)
        assert moved.status_code == 200, (step, moved.text)
        returned = 3 * UNIT if step else BAG
        assert moved.json()["closed"]["bag_returned_micros"] == returned
        assert await _purchased(here.partner_id) == purchased + returned
        await give_bag(there.partner_id, world.tenant_id, 3 * UNIT)


async def test_a_failure_in_the_last_step_leaves_everything_as_it_was(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.1 y 2.2: la bolsa va la última; si falla, nada de lo anterior queda, y
    el error llega con su código."""
    from nexus_api.services import client_ownership

    world = await move_world(db_session, origin_bags=True)
    person = await add_real_person(
        db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
    )
    headers = await money_operator(db_session, admin_headers)
    before = await _snapshot(world)

    async def broken(*_a: Any, **_k: Any) -> None:
        raise WalletError("forced_failure", 409)

    monkeypatch.setattr(client_ownership, "hand_over", broken)
    moved = await move(client, headers, world)
    assert moved.status_code == 409, moved.text
    assert moved.json()["detail"]["code"] == "forced_failure"
    assert await _snapshot(world) == before
    assert await _audit(world.tenant_id, "tenant.partner_moved") == []
    # Las personas, como estaban: su sesión sigue y entran con el origen.
    assert await session_alive(person.session_token) is True
    me = await client.get("/console/lite/me", headers=person.web_headers(world.origin.partner_id))
    assert me.status_code == 200, me.text


async def test_a_stale_preview_changes_nothing(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """D6: entre la vista y la confirmación aparece una clave → ``preview_stale``."""
    from nexus_api.core.partner_keys import generate_api_key

    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    seen = (await preview(client, headers, world)).json()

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
    before = await _snapshot(world)

    stale = await client.post(
        f"/admin/tenants/{world.tenant_id}/partner-move",
        json={
            "to_partner_id": str(world.dest.partner_id),
            "external_client_ref": seen["ref"],
            "preview_hash": seen["preview_hash"],
        },
        headers=headers,
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "preview_stale"
    assert await _snapshot(world) == before


async def test_the_unlimited_switch_travels_as_it_is(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """3.6: el consumo ilimitado no cambia, y la vista previa lo dice."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    await db_session.execute(
        sa.update(Tenant).where(Tenant.id == world.tenant_id).values(unlimited_consumption=True)
    )
    await db_session.commit()
    seen = await preview(client, headers, world)
    assert seen.json()["keeps_answering"] == {"answers": True, "reason": "unlimited"}
    assert (await move(client, headers, world)).status_code == 200
    tenant = await db_session.get(Tenant, world.tenant_id, populate_existing=True)
    assert tenant is not None and tenant.unlimited_consumption is True
    await db_session.commit()


async def test_an_app_phone_is_closed_by_the_move(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """3.2 enmendado, por la app con sus cabeceras tal cual: el teléfono queda
    cerrado con el motivo de quitar a una persona, y la app lo explica."""
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    assert (await move(client, headers, world)).status_code == 200
    phones = await client.get(
        "/console/lite/phones", headers=phone_headers(world.phone["access_token"])
    )
    assert phones.status_code == 403, phones.text
    assert phones.json()["detail"] == {"code": "phone_closed", "reason": "member_removed"}
    refreshed = await client.post(
        "/app/phones/refresh", json={"refresh_token": world.phone["refresh_token"]}
    )
    assert refreshed.status_code in (401, 403), refreshed.text


async def test_moving_needs_a_destination_that_exists_and_differs(
    client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    world = await move_world(db_session, origin_bags=False)
    headers = await money_operator(db_session, admin_headers)
    other = await make_side(db_session, "c", bags=True)
    assert (await preview(client, headers, world, to=other.partner_id)).status_code == 200
    same = await preview(client, headers, world, to=world.origin.partner_id)
    assert same.status_code == 409 and same.json()["detail"]["code"] == "same_partner"

"""Spec 088 — el traslado con el usuario de base de datos de producción.

En local el usuario de conexión (``nexus``) es superusuario y se salta la RLS.
En Aurora el usuario de conexión es el **dueño** de las tablas, sin
``SUPERUSER`` ni ``BYPASSRLS``:

- en las tablas con ``FORCE ROW LEVEL SECURITY`` sus políticas le aplican: una
  lectura sin ``app.tenant_id`` o ``app.partner_id`` ve cero filas, sin error,
  y una escritura que no pasa el ``WITH CHECK`` falla;
- en las que tienen RLS sin ``FORCE`` (``embed_audit_log``, ``tenant_payments``)
  el dueño se la salta.

Las demás pruebas de la 088 corren como superusuario y no lo ven. Esta imita el
usuario de Aurora con un rol ``NOSUPERUSER NOBYPASSRLS INHERIT`` miembro de
``nexus``: por herencia cuenta como dueño para la RLS y llega a ``nexus_app``
por la cadena de pertenencia (:func:`test_the_role_is_auroras_owner` lo
comprueba). Cada conexión del motor de la aplicación hace ``SET ROLE`` a ese rol
al abrirse, a nivel de sesión y fuera de toda transacción (un rollback no la
devuelve a superusuario), y cada vez que se toma del pool se anota quién es: al
salir, todas fueron ese rol. Así corren las rutas reales del panel.

Con el mundo de ``tests/_move_088.py``, la vista previa, el traslado (con bolsa
y sin ella), la asignación, la reparación y los siete rechazos dan **lo mismo**
que como superusuario. Los oráculos leen por ``db_session``, otro motor, como
superusuario.

Tras ``/cso``: la reparación que borra el vínculo de otro partner cierra lo
mismo con este rol (T097), y el relleno de ``tenant_payments.partner_id`` de la
0248 lee el libro forzado con este rol (T098). Y con la decisión de Luis del
2026-12-03 (I23, T099), el traslado deja fuera a las personas del cliente igual
con este rol: membresías, invitaciones, teléfonos (``FORCE`` por tenant) y
sesiones web. Tras la revisión del 2026-12-04, el relleno mensual de los topes
y lo que queda por asignar dejan fuera al trasladado igual con este rol.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.db import base as db_base
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    DeviceClientLink,
    PartnerAllocation,
    PartnerDevice,
    Tenant,
    TenantPlan,
    TenantStatus,
)
from nexus_api.db.models.model_profile import ModelProfile
from nexus_api.db.models.workflow import WorkflowPack
from nexus_api.metering.wallet import channel_turn_opens, ensure_owner
from nexus_api.services.client_ownership import OwnerChanged, owner_of
from tests._move_088 import (
    BAG,
    MoveWorld,
    Side,
    add_real_person,
    make_client,
    make_side,
    money_operator,
    move,
    move_world,
    preview,
)
from tests.conftest import TEST_DB_URL
from tests.integration.test_088_blockers import CASES
from tests.integration.test_088_migration import (
    _client,
    _link,
    _migration,
    _partner,
    _seed_credit,
    _seed_payment,
)
from tests.integration.test_088_preview import _dump
from tests.isolation.test_088_one_owner import _answers
from tests.isolation.test_088_repair_closes_origin import repair_state, repair_world, save_billing

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]

#: El usuario de Aurora: dueño de las tablas por herencia, sin saltarse la RLS.
PROD_ROLE: Final = "nexus_aurora_like"


@pytest_asyncio.fixture
async def production_role(test_engine: Any) -> str:
    """El rol, creado si falta. Es del clúster, no de la base: solo se toca si
    falta o no es como debe, para que dos ejecuciones a la vez no choquen."""
    ready = sa.text(
        "SELECT count(*) FROM pg_roles r "
        "JOIN pg_auth_members m ON m.member = r.oid AND m.inherit_option "
        "JOIN pg_roles g ON g.oid = m.roleid AND g.rolname = 'nexus' "
        "WHERE r.rolname = :role AND NOT r.rolsuper AND NOT r.rolbypassrls AND r.rolinherit"
    )
    async with test_engine.begin() as conn:
        if await conn.scalar(ready, {"role": PROD_ROLE}) == 1:
            return PROD_ROLE
        await conn.execute(
            sa.text(
                "DO $$ BEGIN "
                f"CREATE ROLE {PROD_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS INHERIT; "
                "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
            )
        )
        await conn.execute(
            sa.text(f"ALTER ROLE {PROD_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS INHERIT")
        )
        await conn.execute(sa.text(f"GRANT nexus TO {PROD_ROLE} WITH INHERIT TRUE"))
        assert await conn.scalar(ready, {"role": PROD_ROLE}) == 1
    return PROD_ROLE


@asynccontextmanager
async def as_production() -> AsyncIterator[None]:
    """Todo lo que use el motor de la aplicación, como el usuario de Aurora.

    El ``SET ROLE`` va por la conexión cruda de asyncpg, fuera de toda
    transacción: es de sesión y ningún rollback lo deshace. ``SET LOCAL ROLE
    nexus_app`` (``apply_*_to_session``) vuelve a este rol al acabar la
    transacción, como en Aurora vuelve al usuario de conexión."""
    await db_base.dispose_engine()
    engine = db_base.get_engine().sync_engine
    seen: list[tuple[str, str]] = []

    def on_connect(dbapi_conn: Any, _record: Any) -> None:
        dbapi_conn.run_async(lambda raw: raw.execute(f"SET ROLE {PROD_ROLE}"))

    def on_checkout(dbapi_conn: Any, _record: Any, _proxy: Any) -> None:
        row = dbapi_conn.run_async(
            lambda raw: raw.fetchrow(
                "SELECT current_user AS who, current_setting('is_superuser') AS su"
            )
        )
        seen.append((str(row["who"]), str(row["su"])))

    event.listen(engine, "connect", on_connect)
    event.listen(engine, "checkout", on_checkout)
    try:
        yield
    finally:
        event.remove(engine, "checkout", on_checkout)
        event.remove(engine, "connect", on_connect)
        await db_base.dispose_engine()
    assert seen, "nada pasó por el motor de la aplicación"
    assert set(seen) == {(PROD_ROLE, "off")}, set(seen)


# ── la imitación ────────────────────────────────────────────────────────────


async def test_the_role_is_auroras_owner(production_role: str, db_session: AsyncSession) -> None:
    """El rol no se salta una tabla forzada (``workflow_packs``) y sí una que no lo
    está (``embed_audit_log``); el GUC del partner le abre la forzada sin cambiar
    de rol, y llega a ``nexus_app`` por ``nexus``."""
    side = await make_side(db_session, "rol", bags=True)
    tenant_id, ref, _name = await make_client(db_session, side)
    pack = WorkflowPack(partner_id=side.partner_id, client_ref=ref, yaml={})
    db_session.add(pack)
    await db_session.execute(
        sa.text(
            "INSERT INTO embed_audit_log (partner_id, tenant_id, event, payload) "
            "VALUES (:p, :t, 'tests.088.role', '{}'::jsonb)"
        ),
        {"p": str(side.partner_id), "t": str(tenant_id)},
    )
    await db_session.commit()
    packs = sa.text("SELECT count(*) FROM workflow_packs WHERE id = :id")
    audit = sa.text("SELECT count(*) FROM embed_audit_log WHERE tenant_id = :t")

    # Como superusuario, las dos se ven sin contexto.
    assert await db_session.scalar(packs, {"id": pack.id}) == 1
    assert await db_session.scalar(audit, {"t": str(tenant_id)}) == 1
    await db_session.commit()

    async with as_production(), get_sessionmaker()() as session, session.begin():
        who = (
            await session.execute(
                sa.text(
                    "SELECT current_user, rolsuper, rolbypassrls, "
                    "pg_has_role(current_user, 'nexus', 'USAGE'), "
                    "pg_has_role(current_user, 'nexus_app', 'MEMBER') "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
        assert tuple(who) == (PROD_ROLE, False, False, True, True)
        # FORCE: sin app.partner_id no ve nada, y sin error.
        assert await session.scalar(packs, {"id": pack.id}) == 0
        # Sin FORCE: el dueño (por herencia) se la salta.
        assert await session.scalar(audit, {"t": str(tenant_id)}) == 1
        # El GUC basta, sin bajar de rol.
        await session.execute(
            sa.text("SELECT set_config('app.partner_id', :p, true)"), {"p": str(side.partner_id)}
        )
        assert await session.scalar(packs, {"id": pack.id}) == 1
        assert await session.scalar(sa.text("SELECT current_user")) == PROD_ROLE


# ── la vista previa ─────────────────────────────────────────────────────────


async def _dest_machine(db: AsyncSession, world: MoveWorld) -> uuid.UUID:
    """Una máquina del destino ya enlazada al cliente: el traslado no la cierra
    (4.5 cierra las que no son del destino)."""
    device = PartnerDevice(
        id=uuid.uuid4(),
        partner_id=world.dest.partner_id,
        principal_id=world.dest.user_id,
        display_name="mac-del-destino",
        hostname="mac-del-destino.local",
        platform="macos",
    )
    db.add(device)
    await db.flush()
    link = DeviceClientLink(
        id=uuid.uuid4(),
        tenant_id=world.tenant_id,
        device_id=device.id,
        workdir="/Users/destino/cliente",
        created_by=world.dest.user_id,
    )
    db.add(link)
    await db.commit()
    return link.id


async def test_the_preview_says_the_same(
    production_role: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Toda la respuesta, huella incluida. El agente tiene un modelo elegido por el
    partner que el destino sí permite: sin leer su lista, saldría como no permitido.
    Y el cliente tiene una máquina del origen y otra del destino: solo la primera
    se cierra."""
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    await _dest_machine(db_session, world)
    sol = await db_session.scalar(
        sa.select(ModelProfile.id).where(ModelProfile.model_id == "openai/gpt-5.6-sol")
    )
    assert sol is not None
    await db_session.execute(
        sa.update(Agent)
        .where(Agent.id == world.agent_id)
        .values(respond_model_profile_id=sol, respond_model_set_by="partner")
    )
    await db_session.commit()

    as_superuser = await preview(client, headers, world)
    assert as_superuser.status_code == 200, as_superuser.text
    expected = as_superuser.json()
    # Que la comparación mire algo: lo que el mundo tiene.
    assert all(n >= 1 for n in expected["travels"].values()), expected["travels"]
    assert expected["closes"]["api_keys"] == 2
    assert expected["closes"]["machines"] == 1
    assert expected["closes"]["signup_links"] == 1
    # I23: las personas del cliente, su invitación y su teléfono se cierran.
    assert (
        expected["closes"]["people"],
        expected["closes"]["invitations"],
        expected["closes"]["phones"],
    ) == (1, 1, 1)
    assert expected["closes"]["bag_balance_micros"] == BAG
    assert expected["not_allowed"]["models"] == []
    assert expected["blockers"] == []

    async with as_production():
        seen = await preview(client, headers, world)
    assert seen.status_code == 200, seen.text
    assert seen.json() == expected


async def _pack_on_a_dropped_link(db: AsyncSession, world: MoveWorld) -> None:
    """7.1 con el borrado: el cliente ya tiene un vínculo con el destino, que se
    queda, y el flujo cuelga del vínculo del origen, que el traslado borraría y
    con él, en cascada (``ON DELETE CASCADE``), el flujo. En ``CASES`` el vínculo
    del origen se reescribe, y sin el rechazo la FK falla en vez de borrar."""
    await db.execute(sa.text("SET LOCAL session_replication_role = replica"))
    await db.execute(
        sa.text(
            "INSERT INTO partner_tenants (partner_id, external_client_ref, tenant_id, created_at) "
            "VALUES (:p, 'ya-en-el-destino', :t, now() + interval '1 second')"
        ),
        {"p": str(world.dest.partner_id), "t": str(world.tenant_id)},
    )
    await db.commit()
    db.add(WorkflowPack(partner_id=world.origin.partner_id, client_ref=world.ref, yaml={}))


#: Los siete de data-model.md §3, y el 7.1 cuando el vínculo se borra.
REFUSALS = {
    **{code: (setup, code) for code, setup in CASES.items()},
    "workflow_packs_dropped_link": (_pack_on_a_dropped_link, "workflow_packs"),
}


@pytest.mark.parametrize("case", list(REFUSALS))
async def test_each_refusal_is_the_same(
    case: str,
    production_role: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    """Los rechazos: la vista previa los dice y la confirmación no escribe nada,
    tampoco en ``workflow_packs`` (7.1: borrar un vínculo se llevaría sus flujos
    en cascada)."""
    setup, code = REFUSALS[case]
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    await setup(db_session, world)
    await db_session.commit()

    expected = (await preview(client, headers, world)).json()
    assert expected["blockers"] == [{"code": code}]
    before = await _dump()
    packs = await _packs(db_session)

    async with as_production():
        seen = await preview(client, headers, world)
        assert seen.status_code == 200, seen.text
        body = seen.json()
        refused = await client.post(
            f"/admin/tenants/{world.tenant_id}/partner-move",
            json={
                "to_partner_id": str(world.dest.partner_id),
                "external_client_ref": body["ref"],
                "preview_hash": body["preview_hash"],
            },
            headers=headers,
        )
    # Primero lo que se perdería: los flujos.
    assert await _packs(db_session) == packs
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == {"code": "move_blocked", "blockers": [{"code": code}]}
    assert body == expected
    assert await _dump() == before


# ── el traslado ─────────────────────────────────────────────────────────────


async def _rows(db: AsyncSession, sql: str, **params: Any) -> list[Any]:
    rows = (await db.execute(sa.text(sql), params)).all()
    await db.commit()
    return list(rows)


async def _packs(db: AsyncSession) -> list[tuple[str, str]]:
    rows = await _rows(db, "SELECT partner_id::text, client_ref FROM workflow_packs")
    return sorted((p, r) for p, r in rows)


async def _purchased(db: AsyncSession, partner_id: uuid.UUID) -> int:
    rows = await _rows(
        db, "SELECT purchased_remaining FROM partner_wallets WHERE partner_id = :p", p=partner_id
    )
    return int(rows[0][0])


async def _state(db: AsyncSession, world: MoveWorld, purchased: dict[str, int]) -> dict[str, Any]:
    """Lo que el traslado dejó, con los partners por su papel (origen, destino) y
    las referencias por si son la del cliente: comparable entre dos mundos."""
    who = {world.origin.partner_id: "origin", world.dest.partner_id: "dest", None: None}
    t = world.tenant_id

    def by_role(rows: list[Any]) -> list[tuple[Any, ...]]:
        return sorted(tuple(who.get(v, v) for v in row) for row in rows)

    [tenant] = await _rows(db, "SELECT partner_id FROM tenants WHERE id = :t", t=t)
    links = await _rows(
        db,
        "SELECT partner_id, external_client_ref = :ref FROM partner_tenants WHERE tenant_id = :t",
        t=t,
        ref=world.ref,
    )
    # De quién es cada fila y en qué estado: una lectura que viera cero filas bajo
    # la RLS forzada (``client_phones``) dejaría las personas dentro sin error.
    people = {
        table: by_role(
            await _rows(db, f"SELECT partner_id, {state} FROM {table} WHERE tenant_id = :t", t=t)
        )
        for table, state in (
            ("client_access", "enabled"),
            ("client_memberships", "status"),
            ("client_invitations", "status"),
            ("client_phones", "coalesce(revoked_reason, 'live')"),
        )
    }
    [[sessions]] = await _rows(
        db,
        "SELECT count(*) FROM console_auth.principal_sessions s "
        "JOIN client_memberships m ON m.user_id = s.principal_id::text WHERE m.tenant_id = :t",
        t=t,
    )
    keys = await _rows(
        db,
        "SELECT id = :live, revoked_at IS NOT NULL, grace_expires_at IS NULL "
        "FROM api_keys WHERE tenant_id = :t",
        t=t,
        live=world.live_key[0],
    )
    [closed] = await _rows(
        db,
        "SELECT (SELECT removed_at IS NOT NULL FROM device_client_links WHERE id = :d), "
        "(SELECT revoked_at IS NOT NULL FROM channel_signup_links WHERE id = :s), "
        "(SELECT handled_at IS NOT NULL FROM console_notifications WHERE id = :w)",
        d=world.device_link_id,
        s=world.signup_link_id,
        w=world.waiting_notice_id,
    )
    [notice] = await _rows(
        db,
        "SELECT partner_id, external_client_ref = :ref, "
        "(SELECT count(*) FROM console_notification_reads WHERE notification_id = :n) "
        "FROM console_notifications WHERE id = :n",
        n=world.client_notice_id,
        ref=world.ref,
    )
    [[dest_machines]] = await _rows(
        db,
        "SELECT count(*) FROM device_client_links l "
        "JOIN partner_devices d ON d.id = l.device_id "
        "WHERE l.tenant_id = :t AND l.removed_at IS NULL AND d.partner_id = :dest",
        t=t,
        dest=world.dest.partner_id,
    )
    bag = await _rows(
        db,
        "SELECT partner_id, balance_micros, refill_up_to_micros, month_base_micros, "
        "month_spent_micros FROM client_wallets WHERE tenant_id = :t",
        t=t,
    )
    audit = await _rows(db, "SELECT action FROM audit_log WHERE tenant_id = :t", t=t)
    embed = await _rows(
        db, "SELECT event, partner_id FROM embed_audit_log WHERE tenant_id = :t", t=t
    )
    ledger = await _rows(
        db, "SELECT partner_id, kind, bucket FROM usage_ledger WHERE tenant_id = :t", t=t
    )
    entries = await _rows(
        db, "SELECT partner_id, kind FROM client_wallet_entries WHERE tenant_id = :t", t=t
    )
    transfers = await _rows(
        db,
        "SELECT partner_id, kind FROM wallet_transfers "
        "WHERE from_tenant_id = :t OR to_tenant_id = :t",
        t=t,
    )
    return {
        "tenant_partner": who[tenant[0]],
        "links": by_role(links),
        "people": people,
        "sessions": int(sessions),
        "keys": sorted(tuple(k) for k in keys),
        "machine_link_removed": closed[0],
        "dest_machines_live": int(dest_machines),
        "signup_link_revoked": closed[1],
        "waiting_handled": closed[2],
        "client_notice": (who[notice[0]], notice[1], int(notice[2])),
        "bag": by_role(bag),
        "purchased_delta": {
            "origin": await _purchased(db, world.origin.partner_id) - purchased["origin"],
            "dest": await _purchased(db, world.dest.partner_id) - purchased["dest"],
        },
        "audit": sorted(a for (a,) in audit),
        "embed": by_role(embed),
        "ledger": by_role(ledger),
        "entries": by_role(entries),
        "transfers": by_role(transfers),
    }


def _outcome(body: dict[str, Any], world: MoveWorld) -> dict[str, Any]:
    who = {str(world.origin.partner_id): "origin", str(world.dest.partner_id): "dest"}
    return {
        "from": who[body["from_partner_id"]],
        "to": who[body["to_partner_id"]],
        "ref_is_the_clients": body["ref"] == world.ref,
        "closed": body["closed"],
        "repaired": body["repaired"],
    }


@pytest.mark.parametrize("origin_bags", [True, False], ids=["con-bolsa", "sin-bolsa"])
async def test_the_move_does_the_same(
    origin_bags: bool,
    production_role: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    """Dos mundos iguales: uno se traslada como superusuario y el otro como el
    usuario de Aurora. Respuesta, filas escritas, saldo devuelto y auditoría."""
    as_superuser = await move_world(db_session, origin_bags=origin_bags)
    as_aurora = await move_world(db_session, origin_bags=origin_bags)
    for world in (as_superuser, as_aurora):
        await _dest_machine(db_session, world)
        # Una persona con cuenta y sesión abierta: el traslado la cierra (I23).
        await add_real_person(
            db_session, partner_id=world.origin.partner_id, tenant_id=world.tenant_id
        )
    before = await _state(db_session, as_aurora, {"origin": 0, "dest": 0})
    assert before["sessions"] == 1
    headers = await money_operator(db_session, admin_headers)
    purchased = {
        id(w): {
            "origin": await _purchased(db_session, w.origin.partner_id),
            "dest": await _purchased(db_session, w.dest.partner_id),
        }
        for w in (as_superuser, as_aurora)
    }

    expected = await move(client, headers, as_superuser)
    assert expected.status_code == 200, expected.text
    async with as_production():
        seen = await move(client, headers, as_aurora)
    assert seen.status_code == 200, seen.text

    assert _outcome(seen.json(), as_aurora) == _outcome(expected.json(), as_superuser)
    after = await _state(db_session, as_superuser, purchased[id(as_superuser)])
    assert await _state(db_session, as_aurora, purchased[id(as_aurora)]) == after

    # Que la comparación mire algo.
    closed = expected.json()["closed"]
    assert (closed["api_keys"], closed["machines"], closed["signup_links"]) == (2, 1, 1)
    assert (closed["people"], closed["invitations"], closed["phones"]) == (2, 1, 2)
    assert after["people"]["client_memberships"] == [("dest", "revoked")] * 2
    assert after["people"]["client_invitations"] == [("dest", "revoked")]
    assert after["people"]["client_phones"] == [("dest", "member_removed")] * 2
    assert after["sessions"] == 0
    assert closed["bag_returned_micros"] == (BAG if origin_bags else 0)
    assert after["links"] == [("dest", True)]
    assert after["machine_link_removed"] is True
    assert after["dest_machines_live"] == 1
    assert after["purchased_delta"] == {"origin": BAG if origin_bags else 0, "dest": 0}
    assert after["audit"].count("tenant.partner_moved") == 1


# ── la asignación y la reparación ───────────────────────────────────────────


@dataclass
class _OwnerCases:
    """Los clientes de un partner para asignar y reparar (1.2, 1.4, 2.5)."""

    side: Side
    #: Sin partner: se asigna desde Facturación.
    by_billing: uuid.UUID
    #: Sin partner: se vincula desde la ficha del partner.
    by_link: uuid.UUID
    #: Con ``tenants.partner_id`` y sin vínculo (``no_link``).
    no_link: uuid.UUID
    #: Con su vínculo y otro de un tercero con un flujo colgando (7.1).
    with_pack: uuid.UUID
    third: Side


async def _direct(db: AsyncSession, name: str, partner_id: uuid.UUID | None = None) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    db.add(
        Tenant(
            id=tenant_id,
            name=name,
            slug=f"p088-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            partner_id=partner_id,
        )
    )
    await db.commit()
    return tenant_id


async def _owner_cases(db: AsyncSession, label: str) -> _OwnerCases:
    side = await make_side(db, label, bags=True)
    third = await make_side(db, f"{label}x", bags=True)
    with_pack, _ref, _name = await make_client(
        db, side, ref="floristeria-norte", name="Floristería Norte"
    )
    # Un segundo vínculo, posterior (el dueño sigue siendo ``side``), con un flujo.
    await db.execute(sa.text("SET LOCAL session_replication_role = replica"))
    await db.execute(
        sa.text(
            "INSERT INTO partner_tenants (partner_id, external_client_ref, tenant_id, created_at) "
            "VALUES (:p, 'en-el-tercero', :t, now() + interval '1 second')"
        ),
        {"p": str(third.partner_id), "t": str(with_pack)},
    )
    await db.commit()
    db.add(WorkflowPack(partner_id=third.partner_id, client_ref="en-el-tercero", yaml={}))
    await db.commit()
    return _OwnerCases(
        side=side,
        by_billing=await _direct(db, "Barbería Cultor"),
        by_link=await _direct(db, "Taller Azul"),
        no_link=await _direct(db, "Taller Rojo", partner_id=side.partner_id),
        with_pack=with_pack,
        third=third,
    )


async def _settle(client: Any, headers: dict[str, str], cases: _OwnerCases) -> dict[str, Any]:
    """Las cuatro llamadas del panel: lo que responden, sin ids."""
    pid = str(cases.side.partner_id)

    def said(resp: Any) -> tuple[int, Any]:
        body = resp.json()
        if resp.status_code >= 400:
            return resp.status_code, body["detail"]
        return resp.status_code, {
            "partner": body.get("partner_id") == pid,
            "ref": body.get("external_client_ref"),
            "repaired": body.get("repaired"),
        }

    billing = await client.put(
        f"/admin/tenants/{cases.by_billing}/billing", json={"partner_id": pid}, headers=headers
    )
    linked = await client.post(
        f"/admin/partners/{pid}/tenants",
        json={"external_client_ref": "taller-azul-088", "tenant_id": str(cases.by_link)},
        headers=headers,
    )
    repaired = await client.put(
        f"/admin/tenants/{cases.no_link}/billing", json={"partner_id": pid}, headers=headers
    )
    blocked = await client.put(
        f"/admin/tenants/{cases.with_pack}/billing", json={"partner_id": pid}, headers=headers
    )
    return {
        "billing": said(billing),
        "link": said(linked),
        "repair": said(repaired),
        "blocked": said(blocked),
    }


async def _owner_state(db: AsyncSession, cases: _OwnerCases) -> dict[str, Any]:
    who = {cases.side.partner_id: "side", cases.third.partner_id: "third", None: None}
    out: dict[str, Any] = {}
    for name in ("by_billing", "by_link", "no_link", "with_pack"):
        t = getattr(cases, name)
        [tenant] = await _rows(db, "SELECT partner_id FROM tenants WHERE id = :t", t=t)
        links = await _rows(
            db,
            "SELECT partner_id, external_client_ref FROM partner_tenants WHERE tenant_id = :t",
            t=t,
        )
        embed = await _rows(
            db, "SELECT event, partner_id FROM embed_audit_log WHERE tenant_id = :t", t=t
        )
        audit = await _rows(db, "SELECT action FROM audit_log WHERE tenant_id = :t", t=t)
        out[name] = {
            "tenant_partner": who[tenant[0]],
            "links": sorted((who[p], r) for p, r in links),
            "embed": sorted((e, who[p]) for e, p in embed),
            "audit": sorted(a for (a,) in audit),
        }
    out["packs"] = await _rows(
        db,
        "SELECT client_ref FROM workflow_packs WHERE partner_id = :p",
        p=cases.third.partner_id,
    )
    out["packs"] = [r for (r,) in out["packs"]]
    return out


async def test_assigning_and_repairing_do_the_same(
    production_role: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Facturación (``PUT billing``) y la ficha del partner (``POST .../tenants``):
    asignar, vincular, reparar ``no_link`` y el rechazo ``workflow_packs`` de una
    reparación que borraría el vínculo de un tercero."""
    headers = await money_operator(db_session, admin_headers)
    as_superuser = await _owner_cases(db_session, "su")
    as_aurora = await _owner_cases(db_session, "au")

    expected = await _settle(client, headers, as_superuser)
    async with as_production():
        seen = await _settle(client, headers, as_aurora)
    assert seen == expected

    after = await _owner_state(db_session, as_superuser)
    assert await _owner_state(db_session, as_aurora) == after

    # Que la comparación mire algo.
    assert expected["billing"] == (200, {"partner": True, "ref": "barberia-cultor", "repaired": []})
    assert expected["link"][0] == 201
    assert expected["repair"] == (
        200,
        {"partner": True, "ref": "taller-rojo", "repaired": ["no_link"]},
    )
    assert expected["blocked"] == (
        409,
        {"code": "move_blocked", "blockers": [{"code": "workflow_packs"}]},
    )
    assert after["packs"] == ["en-el-tercero"]
    assert after["with_pack"]["links"] == [
        ("side", "floristeria-norte"),
        ("third", "en-el-tercero"),
    ]


async def test_the_repair_closes_the_same(
    production_role: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """T097 (LOW 2 de ``/cso``): guardar Facturación con el dueño borra el vínculo
    de B, revoca el enlace de alta del cliente y cierra la máquina de B; la de A y
    la clave de A siguen vivas, y la clave de B ligada al cliente queda revocada
    (F1 de la revisión independiente). La máquina de B se lee con B declarado
    (``partner_devices`` es forzada): si esa lectura no viera nada, la reparación
    no cerraría ninguna máquina, y sin error."""
    headers = await money_operator(db_session, admin_headers)
    as_superuser = await repair_world(db_session, "rsu")
    as_aurora = await repair_world(db_session, "rau")

    def said(resp: Any) -> tuple[int, Any]:
        body = resp.json()
        return resp.status_code, {
            "owner": body.get("partner_id"),
            "repaired": body.get("repaired"),
            "closed": body.get("closed"),
        }

    expected = await save_billing(client, headers, as_superuser)
    async with as_production():
        seen = await save_billing(client, headers, as_aurora)
    assert seen.status_code == 200, seen.text

    status, out = said(seen)
    assert out.pop("owner") == str(as_aurora.owner.partner_id)
    expected_status, expected_out = said(expected)
    assert expected_out.pop("owner") == str(as_superuser.owner.partner_id)
    assert (status, out) == (expected_status, expected_out)
    after = await repair_state(db_session, as_superuser)
    assert await repair_state(db_session, as_aurora) == after

    # Que la comparación mire algo, y la máquina de B explícita.
    closed = {"api_keys": 1, "machines": 1, "signup_links": 1}
    assert out == {"repaired": ["links_disagree"], "closed": closed}
    assert after == {
        "signup_link_revoked": True,
        "leaving_machine_removed": True,
        "owner_machine_removed": False,
        "key_alive": True,
        "leaving_key_alive": False,
        "key_audit": ["leaving"],
        "links": ["owner"],
        "repaired_audit_closed": [closed],
    }


async def test_the_repair_refuses_the_same(
    production_role: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """F3 de la revisión independiente: la bolsa, el acceso y el teléfono de B
    viven en tablas con la RLS forzada por cliente. La reparación los busca con
    el cliente declarado; sin él, el usuario de Aurora no vería ninguno y la
    reparación pasaría sin decir nada."""
    from tests.isolation.test_088_repair_needs_move import (
        UNTOUCHED,
        _access_of_leaving,
        _bag_of_leaving,
        _phone_of_leaving,
    )

    headers = await money_operator(db_session, admin_headers)
    worlds = {}
    for label in ("rpsu", "rpau"):
        world = await repair_world(db_session, label)
        await _bag_of_leaving(db_session, world)
        await _access_of_leaving(db_session, world)
        await _phone_of_leaving(db_session, world)
        worlds[label] = world

    expected = await save_billing(client, headers, worlds["rpsu"])
    async with as_production():
        seen = await save_billing(client, headers, worlds["rpau"])

    assert (seen.status_code, seen.json()) == (expected.status_code, expected.json())
    assert seen.status_code == 409, seen.text
    assert seen.json()["detail"] == {
        "code": "repair_requires_move",
        "blockers": [
            {"code": "other_partner_bag"},
            {"code": "other_partner_client_access"},
            {"code": "other_partner_people"},
        ],
    }
    assert await repair_state(db_session, worlds["rpau"]) == UNTOUCHED


# ── el cobro: el dueño se lee de tablas sin RLS ─────────────────────────────


async def test_the_charges_find_the_same_owner(
    production_role: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Tras un traslado, cada sitio que resuelve a quién cobrar (``owner_of``,
    ``ensure_owner``, ``partner_id_for_tenant``, el consumidor de medición, los
    pagos a mano, los avisos) y la puerta del turno responden lo mismo como el
    usuario de Aurora: ``partner_tenants`` y ``tenants`` no tienen RLS."""
    world = await move_world(db_session, origin_bags=True)
    headers = await money_operator(db_session, admin_headers)
    moved = await move(client, headers, world)
    assert moved.status_code == 200, moved.text

    expected = await _answers(world.tenant_id)
    expected_opens = await channel_turn_opens(world.tenant_id, honor_unlimited=False)
    async with as_production():
        seen = await _answers(world.tenant_id)
        opens = await channel_turn_opens(world.tenant_id, honor_unlimited=False)
        async with get_sessionmaker()() as session, session.begin():
            owner = await owner_of(session, world.tenant_id)
            await ensure_owner(session, world.tenant_id, world.dest.partner_id)
            with pytest.raises(OwnerChanged):
                await ensure_owner(session, world.tenant_id, world.origin.partner_id)
    assert seen == expected
    assert opens == expected_opens
    assert owner == world.dest.partner_id
    assert expected["partner_id_for_tenant"] == world.dest.partner_id


# ── la 0248: el relleno de los pagos sale del libro ─────────────────────────


async def test_the_backfill_reads_the_ledger_as_auroras_owner(
    production_role: str, db_session: AsyncSession
) -> None:
    """T098 (LOW 3 de ``/cso``): la 0248 corre como el usuario de conexión, en
    Aurora dueño de ``usage_ledger`` sin ``BYPASSRLS``, y el libro tiene ``FORCE
    ROW LEVEL SECURITY`` por ``app.partner_id``. Un ``UPDATE … FROM usage_ledger``
    sin contexto no vería ningún asiento y todo pago caería al vínculo más
    antiguo. El SQL del relleno, ejecutado en head con este rol y deshecho al
    final, encuentra el asiento de B (el vínculo más nuevo) y deja el GUC vacío.
    La subida y bajada de Alembic, como superusuario, está en
    ``tests/integration/test_088_migration.py``."""
    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            a, b = await _partner(conn), await _partner(conn)
            two = await _client(conn, a)
            await _link(conn, a, two, "two-a", datetime(2026, 1, 1, tzinfo=UTC))
            await conn.execute(sa.text("SET LOCAL session_replication_role = replica"))
            await _link(conn, b, two, "two-b", datetime(2026, 2, 1, tzinfo=UTC))
        credited = await _seed_payment(two)
        uncredited = await _seed_payment(two, month=11)
        await _seed_credit(b, credited)

        backfill = _migration().PAYMENTS_BACKFILL
        async with engine.connect() as conn:
            await conn.begin()
            await conn.execute(sa.text(f"SET LOCAL ROLE {production_role}"))
            # The control: unnamed, the role does not see the entry.
            seen = await conn.scalar(
                sa.text("SELECT count(*) FROM usage_ledger WHERE idempotency_key = :k"),
                {"k": f"tenant_payment:{credited}"},
            )
            assert seen == 0
            for statement in backfill:
                await conn.execute(sa.text(statement))
            rows = dict(
                (r[0], r[1])
                for r in await conn.execute(
                    sa.text("SELECT id, partner_id FROM tenant_payments WHERE id = ANY (:ids)"),
                    {"ids": [credited, uncredited]},
                )
            )
            left = await conn.scalar(sa.text("SELECT current_setting('app.partner_id', true)"))
            await conn.rollback()
    finally:
        await engine.dispose()
    assert rows == {credited: b, uncredited: a}
    assert left == ""


async def test_the_monthly_refill_and_the_reserve_do_the_same(
    production_role: str, client: Any, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    """Revisión del 2026-12-04: ``replenish_allocations`` (el cron) y
    ``allocatable_for`` leen ``partner_allocations`` (``FORCE`` por partner) y
    filtran por los clientes que el partner tiene hoy. Con este rol rellenan y
    cuentan lo mismo: la fila del trasladado se queda en el origen sin rellenar
    ni borrar, la del cliente que se queda se rellena. Si la lectura de las
    filas no viera nada, el cron no rellenaría a nadie, y sin error."""
    from nexus_api.metering.wallet import allocatable_for, replenish_allocations
    from tests.integration.test_088_bags_owner import (
        KEPT,
        account_of,
        allocation_of,
        moved_legacy_world,
    )

    last_month = (datetime.now(UTC).date().replace(day=1) - timedelta(days=1)).replace(day=1)

    async def refill(world: MoveWorld, kept_id: uuid.UUID) -> dict[str, Any]:
        origin = world.origin.partner_id
        new_id, _ref, _name = await make_client(db_session, world.origin)
        async with get_sessionmaker()() as session, session.begin():
            await apply_partner_to_session(session, origin)
            refilled = await replenish_allocations(session, partner_id=origin)
            left = await allocatable_for(session, origin, new_id)
        return {
            "refilled": refilled,
            "moved": await allocation_of(db_session, origin, world.tenant_id),
            "kept": await allocation_of(db_session, origin, kept_id),
            "unallocated": await account_of(db_session, origin) - left,
        }

    worlds = []
    for _ in range(2):
        world, kept_id, _kept_ref = await moved_legacy_world(client, db_session, admin_headers)
        await db_session.execute(
            sa.update(PartnerAllocation)
            .where(PartnerAllocation.partner_id == world.origin.partner_id)
            .values(remaining=0, period_month=last_month)
        )
        await db_session.commit()
        worlds.append((world, kept_id))

    expected = await refill(*worlds[0])
    async with as_production():
        seen = await refill(*worlds[1])

    moved_cap = expected["moved"]
    assert seen == expected
    # Que la comparación mire algo.
    assert expected["refilled"] == 1
    assert moved_cap is not None and moved_cap[1] == 0
    assert expected["kept"] == (KEPT, KEPT)
    assert expected["unallocated"] == KEPT

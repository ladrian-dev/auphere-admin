"""Spec 088, revisión independiente: el orden de los bloqueos y los errores pasajeros.

**El orden.** Un cobro en vuelo lee el dueño con ``owner_of`` y después escribe
filas que apuntan al cliente (la clave foránea toma ``FOR KEY SHARE`` de
``tenants``). El traslado y la reparación (``_lock_client``) toman el bloqueo
consultivo, ``tenants ... FOR UPDATE`` y después los vínculos. Si ``owner_of``
bloqueaba el vínculo antes que ``tenants``, los dos se esperaban en cruz:
interbloqueo (``40P01``). Ahora ``owner_of`` toma primero ``tenants`` y después el
vínculo, el mismo orden: el que llega segundo espera al primero.

**El partner.** El traslado bloquea las filas de ``partners`` al principio y la
cuenta del origen al final (``lower()``). Un cobro de otro cliente del mismo
partner bloquea esa cuenta y escribe su asiento, cuya clave foránea toma ``FOR
KEY SHARE`` de ``partners``. Con ``FOR UPDATE`` los dos se esperaban en cruz;
``_lock_partners`` toma ahora ``FOR NO KEY UPDATE``, que sigue ordenando dos
traslados entre sí y no choca con esa clave foránea.

**Los errores.** Lo que todavía puede pasar (un interbloqueo con otra cosa, un
fallo de serialización, el BCE sin cambio del día) llega al panel con su
``detail.code`` y 503, no como un 500: ``client_busy`` y ``fx_unavailable``. Lo
mismo en Facturación y en la ficha del partner (``POST
/admin/partners/{id}/tenants``), que también repara. Las pruebas hacen que
Postgres lance el estado de verdad.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog
from nexus_api.metering.wallet import debit_wallet
from nexus_api.services import client_ownership
from nexus_api.services.client_ownership import _lock_client, _lock_partners, owner_of
from nexus_api.services.wallet import fx
from tests._move_088 import make_client, make_side, money_operator
from tests.isolation.test_088_repair_closes_origin import repair_world, save_billing

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


# ── el orden ────────────────────────────────────────────────────────────────


async def test_a_charge_that_read_the_owner_and_a_move_do_not_deadlock(
    db_session: AsyncSession,
) -> None:
    side = await make_side(db_session, "lo", bags=True)
    tenant_id, _ref, _name = await make_client(db_session, side)
    sm = get_sessionmaker()
    async with sm() as charge, sm() as mover:
        await charge.begin()
        await mover.begin()
        for session in (charge, mover):
            await session.execute(sa.text("SET LOCAL deadlock_timeout = '200ms'"))
        # El cobro: el dueño, retenido hasta el final de su transacción.
        assert await owner_of(charge, tenant_id) == side.partner_id
        # El traslado: su bloqueo consultivo, el cliente y sus vínculos.
        moving = asyncio.create_task(_lock_client(mover, tenant_id))
        await asyncio.sleep(0.5)
        # El cobro escribe su fila del cliente (FK a tenants) y termina.
        charge.add(
            AuditLog(tenant_id=tenant_id, actor="tests:088", action="tests.charge", target="lock")
        )
        await asyncio.wait_for(charge.flush(), timeout=10)
        await charge.commit()
        locked = await asyncio.wait_for(moving, timeout=10)
        assert locked is not None
        await mover.rollback()


async def test_owner_of_waits_for_a_move_and_reads_the_new_owner(
    db_session: AsyncSession,
) -> None:
    """Lo que dice su docstring: un traslado en vuelo que borra el vínculo y
    cambia ``tenants.partner_id``; quien pregunta después espera y lee el nuevo."""
    origin = await make_side(db_session, "loa", bags=True)
    dest = await make_side(db_session, "lob", bags=True)
    tenant_id, _ref, _name = await make_client(db_session, origin)
    sm = get_sessionmaker()
    async with sm() as mover, sm() as charge:
        await mover.begin()
        await _lock_client(mover, tenant_id)
        await mover.execute(
            sa.text("DELETE FROM partner_tenants WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
        await mover.execute(
            sa.text("UPDATE tenants SET partner_id = :p WHERE id = :t"),
            {"p": str(dest.partner_id), "t": str(tenant_id)},
        )
        await charge.begin()
        asking = asyncio.create_task(owner_of(charge, tenant_id))
        await asyncio.sleep(0.3)
        assert not asking.done()
        await mover.commit()
        assert await asyncio.wait_for(asking, timeout=10) == dest.partner_id
        await charge.rollback()


async def test_a_charge_of_another_client_of_the_partner_and_a_move_do_not_deadlock(
    db_session: AsyncSession,
) -> None:
    """El traslado de X, con sus bloqueos hasta los partners; a la vez, un cobro
    de verdad (``debit_wallet``) de C, otro cliente del mismo partner, y después
    el traslado pide la cuenta del partner, como ``lower()``."""
    side = await make_side(db_session, "lp", bags=True)
    moving_id, _ref, _name = await make_client(db_session, side)
    other_id, _ref, _name = await make_client(db_session, side)
    sm = get_sessionmaker()
    async with sm() as mover:
        await mover.begin()
        await mover.execute(sa.text("SET LOCAL deadlock_timeout = '200ms'"))
        await _lock_client(mover, moving_id)
        await _lock_partners(mover, (side.partner_id,))
        charging = asyncio.create_task(
            debit_wallet(
                partner_id=side.partner_id,
                qty=1_000,
                idempotency_key=f"t088-lp:{uuid.uuid4().hex}",
                tenant_id=other_id,
                expected_partner=side.partner_id,
            )
        )
        await asyncio.sleep(0.5)
        await asyncio.wait_for(
            mover.execute(
                sa.text("SELECT 1 FROM partner_wallets WHERE partner_id = :p FOR UPDATE"),
                {"p": str(side.partner_id)},
            ),
            timeout=10,
        )
        await mover.rollback()
    charged = await asyncio.wait_for(charging, timeout=10)
    assert charged.spent == 1_000


# ── los errores pasajeros ───────────────────────────────────────────────────


def _postgres_raises(sqlstate: str) -> Any:
    """Un servicio que, en la sesión de la ruta, hace a Postgres lanzar ``sqlstate``."""

    async def fake(session: AsyncSession, **_kw: Any) -> Any:
        await session.execute(
            sa.text(
                "DO $$ BEGIN RAISE EXCEPTION 'tests 088' USING ERRCODE = '" + sqlstate + "'; END $$"
            )
        )
        raise AssertionError("Postgres no lanzó")

    return fake


def _fx_fails() -> Any:
    """El final del traslado (``lower()``) sin cambio del BCE para hoy."""

    async def fake(session: AsyncSession, **_kw: Any) -> Any:
        raise fx.FxUnavailable("sin cambio EUR/USD hoy")

    return fake


async def _move_call(
    client: Any, headers: dict[str, str], tenant_id: uuid.UUID, to: uuid.UUID, verb: str
) -> Any:
    url = f"/admin/tenants/{tenant_id}/partner-move"
    if verb == "GET":
        return await client.get(url, params={"to": str(to)}, headers=headers)
    return await client.post(
        url, json={"to_partner_id": str(to), "preview_hash": "x" * 64}, headers=headers
    )


TRANSIENT = [("40P01", "client_busy"), ("40001", "client_busy")]


@pytest.mark.parametrize(("sqlstate", "code"), TRANSIENT)
@pytest.mark.parametrize(("verb", "service"), [("GET", "preview_move"), ("POST", "move_client")])
async def test_a_transient_error_in_the_move_is_a_coded_503(
    sqlstate: str,
    code: str,
    verb: str,
    service: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = await make_side(db_session, f"e{sqlstate[-2:]}{verb[0]}", bags=True)
    dest = await make_side(db_session, f"f{sqlstate[-2:]}{verb[0]}", bags=True)
    tenant_id, _ref, _name = await make_client(db_session, origin)
    headers = await money_operator(db_session, admin_headers)
    monkeypatch.setattr(client_ownership, service, _postgres_raises(sqlstate))

    resp = await _move_call(client, headers, tenant_id, dest.partner_id, verb)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"] == {"code": code}


async def test_no_fx_rate_at_the_end_of_the_move_is_a_coded_503(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = await make_side(db_session, "fxa", bags=True)
    dest = await make_side(db_session, "fxb", bags=True)
    tenant_id, _ref, _name = await make_client(db_session, origin)
    headers = await money_operator(db_session, admin_headers)
    monkeypatch.setattr(client_ownership, "move_client", _fx_fails())

    resp = await _move_call(client, headers, tenant_id, dest.partner_id, "POST")

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"] == {"code": "fx_unavailable"}


@pytest.mark.parametrize(("sqlstate", "code"), TRANSIENT)
async def test_a_transient_error_in_the_repair_is_a_coded_503(
    sqlstate: str,
    code: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = await repair_world(db_session, f"re{sqlstate[-2:]}")
    headers = await money_operator(db_session, admin_headers)
    monkeypatch.setattr(client_ownership, "repair", _postgres_raises(sqlstate))

    resp = await save_billing(client, headers, world)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"] == {"code": code}


async def test_any_other_database_error_is_not_swallowed(
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El control: solo lo pasajero se traduce; lo demás sigue siendo un fallo."""
    world = await repair_world(db_session, "rother")
    headers = await money_operator(db_session, admin_headers)
    monkeypatch.setattr(client_ownership, "repair", _postgres_raises("23505"))

    with pytest.raises(DBAPIError):
        await save_billing(client, headers, world)


async def _partner_page_world(db: AsyncSession, label: str) -> tuple[Any, uuid.UUID]:
    """Un cliente con ``tenants.partner_id`` y sin vínculo: la ficha del partner
    lo completa con ``repair()``."""
    world = await repair_world(db, label, shape="no_link")
    return world, world.owner.partner_id


async def _link_from_partner_page(client: Any, headers: dict[str, str], world: Any) -> Any:
    return await client.post(
        f"/admin/partners/{world.owner.partner_id}/tenants",
        json={
            "external_client_ref": f"pp-{world.tenant_id.hex[:6]}",
            "tenant_id": str(world.tenant_id),
        },
        headers=headers,
    )


@pytest.mark.parametrize(("sqlstate", "code"), TRANSIENT)
async def test_a_transient_error_in_the_partners_page_is_a_coded_503(
    sqlstate: str,
    code: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, _owner = await _partner_page_world(db_session, f"pp{sqlstate[-2:]}")
    headers = await money_operator(db_session, admin_headers)
    monkeypatch.setattr(client_ownership, "repair", _postgres_raises(sqlstate))

    resp = await _link_from_partner_page(client, headers, world)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"] == {"code": code}


@pytest.mark.parametrize("where", ["partners_page", "billing"])
async def test_no_fx_rate_in_a_repair_is_a_coded_503(
    where: str,
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hoy la reparación no convierte moneda; si alguna vez lo hace, el panel
    recibe el mismo código que el traslado."""
    world, _owner = await _partner_page_world(db_session, f"fx{where[:4]}")
    headers = await money_operator(db_session, admin_headers)
    monkeypatch.setattr(client_ownership, "repair", _fx_fails())

    if where == "billing":
        resp = await save_billing(client, headers, world)
    else:
        resp = await _link_from_partner_page(client, headers, world)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"] == {"code": "fx_unavailable"}

"""Spec 097 (T006) — what ``services/reservations/configure`` writes, with base.

- Disconnecting and archiving audit with the actor they are given, the
  partner's (``console:<correo>``) or the client's (``client:<correo>``), and
  say which account it was (requisitos 9.1, 10.1 and 10.2).
- Archiving a professional puts away their live calendar link (2.3).
- The retry of a creation is remembered under the new key, not the lite's.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.api.console.lite.reservas_schemas import StaffIn
from nexus_api.api.deps import get_redis
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog
from nexus_api.services import channel_signup_links as links
from nexus_api.services.reservations import calendar_sync, configure
from tests.conftest import make_reservas
from tests.integration.reservas._calendars import connected

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

PARTNER = configure.Who.partner(email="ana@partner.example", user_id="user_ana", name="Ana")
CLIENT = configure.Who.client(
    email="lucia@negocio.example", user_id="user_lucia", name="Lucía", from_app=False
)


@pytest.fixture
async def shop(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    return await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], with_access=False
    )


async def _audit(db_session: Any, action: str) -> list[AuditLog]:
    db_session.expire_all()
    return list(
        (
            await db_session.scalars(
                sa.select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at)
            )
        ).all()
    )


@pytest.mark.parametrize("who", [PARTNER, CLIENT], ids=["partner", "client"])
async def test_disconnecting_audits_who_did_it_and_which_account(
    db_session: Any, shop: dict[str, Any], who: configure.Who
) -> None:
    await connected(
        shop["tenant_id"], shop["lucia"], calendar_id="lucia@gmail.com", account="lucia@gmail.com"
    )
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        ctx = await configure.load(s, shop["tenant_id"])
        await configure.calendar_disconnect(s, ctx, who, shop["lucia"])
    [row] = await _audit(db_session, "reservations.calendar_disconnected")
    assert row.actor == who.audit
    assert row.target == f"reservation_staff:{shop['lucia']}"
    assert row.after_json == {"staff": "Lucía", "account": "lucia@gmail.com"}


async def test_archiving_audits_the_partner_disconnects_and_puts_the_link_away(
    db_session: Any, shop: dict[str, Any]
) -> None:
    await connected(
        shop["tenant_id"],
        shop["marcos"],
        calendar_id="marcos@gmail.com",
        account="marcos@gmail.com",
    )
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        minted = await links.mint_calendar_link(
            s, tenant_id=shop["tenant_id"], staff_id=shop["marcos"], actor=CLIENT.audit
        )
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        ctx = await configure.load(s, shop["tenant_id"])
        await configure.archive_staff(s, ctx, PARTNER, shop["marcos"], now=datetime.now(UTC))
        assert (await calendar_sync.staff_calendar(s, shop["marcos"])).status == (  # type: ignore[union-attr]
            calendar_sync.DISCONNECTING
        )
    [archived] = await _audit(db_session, "reservations.staff_archived")
    assert archived.actor == PARTNER.audit and archived.after_json == {"staff": "Marcos"}
    [gone] = await _audit(db_session, "reservations.calendar_disconnected")
    assert gone.actor == PARTNER.audit and gone.after_json["account"] == "marcos@gmail.com"
    [revoked] = await _audit(db_session, "reservations.calendar_link_revoked")
    assert revoked.actor == PARTNER.audit and revoked.after_json["link_id"] == str(minted.link.id)


async def test_a_retried_creation_is_remembered_under_the_new_key(
    db_session: Any, shop: dict[str, Any]
) -> None:
    redis = get_redis()
    key = f"k-{uuid.uuid4().hex}"
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        ctx = await configure.load(s, shop["tenant_id"])
        first = await configure.create_staff(s, redis, ctx, PARTNER, StaffIn(name="Nora"), key)
        again = await configure.create_staff(s, redis, ctx, PARTNER, StaffIn(name="Nora"), key)
    assert first.id == again.id
    assert await redis.get(configure.idem_key(shop["tenant_id"], "staff", key)) is not None
    assert await redis.get(f"lite:idem:{shop['tenant_id']}:staff:{key}") is None
    [made] = await _audit(db_session, "reservations.staff_created")
    assert made.actor == PARTNER.audit and made.after_json == {"staff": "Nora"}

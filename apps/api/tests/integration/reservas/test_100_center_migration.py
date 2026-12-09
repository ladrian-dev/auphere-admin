"""Spec 100 (T013): what migration 0252 leaves in the database.

- the two new tables, with forced RLS;
- a centre link never carries a professional nor an agent, and a client has at
  most one live centre link;
- the 0251 rule for staff links is untouched;
- one calendar is never both a professional's and the centre's, in either order
  (043, 12.4 amended), except while the other side is being disconnected.

That 0252 also goes down is checked by ``test_migrations_roundtrip`` with the rest.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from tests.conftest import make_reservas
from tests.integration.reservas._calendars import center_connected, connected

pytestmark = pytest.mark.asyncio


async def _run(tenant: uuid.UUID, sql: str, **params: Any) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant):
        return await session.execute(sa.text(sql), params)


async def _scalar(tenant_id: uuid.UUID, sql: str, **params: Any) -> Any:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        return await session.scalar(sa.text(sql), params)


async def _link(tenant_id: uuid.UUID, **extra: Any) -> None:
    columns = {
        "id": uuid.uuid4(),
        "tenant_id": tenant_id,
        "token_hash": hashlib.sha256(secrets.token_bytes(16)).hexdigest(),
        "channel": "calendar_center",
        "mode": "google_calendar",
        "created_by": "console:test@example.com",
        "expires_at": datetime.now(UTC) + timedelta(days=7),
        **extra,
    }
    names = ", ".join(columns)
    values = ", ".join(f":{k}" for k in columns)
    await _run(
        tenant_id, f"INSERT INTO channel_signup_links ({names}) VALUES ({values})", **columns
    )


async def test_both_tables_have_forced_rls(db_session: Any) -> None:
    rows = (
        await db_session.execute(
            sa.text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname IN ('reservation_center_calendar', 'reservation_center_events')"
            )
        )
    ).all()
    assert sorted(rows) == [
        ("reservation_center_calendar", True, True),
        ("reservation_center_events", True, True),
    ]


async def test_a_center_link_carries_no_professional_and_one_lives_per_client(
    db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    # 0251's rule already refuses it (centre is not «calendar», yet it has a professional);
    # 0252's own CHECK is the second wall, and also refuses an agent.
    with pytest.raises(IntegrityError, match=r"ck_channel_signup_links_(center|calendar_staff)"):
        await _link(w["tenant_id"], staff_id=shop["lucia"])
    await _link(w["tenant_id"])
    with pytest.raises(IntegrityError, match="uq_channel_signup_links_one_live_center"):
        await _link(w["tenant_id"])
    # 0251 untouched: a staff link without its professional is still refused.
    with pytest.raises(IntegrityError, match="ck_channel_signup_links_calendar_staff"):
        await _link(w["tenant_id"], channel="calendar")


async def test_one_calendar_is_never_both_a_professionals_and_the_centres(
    db_session: Any, console_world: dict[str, Any]
) -> None:
    w = console_world["a"]
    shop = await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    # Centre first, then a professional picks it.
    await center_connected(w["tenant_id"], calendar_id="shared")
    with pytest.raises(IntegrityError, match="uq_reservation_calendar_owner"):
        await connected(w["tenant_id"], shop["lucia"], calendar_id="shared")
    # A professional first, then the centre picks it.
    await connected(w["tenant_id"], shop["marcos"], calendar_id="marcos-cal")
    with pytest.raises(IntegrityError, match="uq_reservation_calendar_owner"):
        await _run(
            w["tenant_id"], "UPDATE reservation_center_calendar SET calendar_id = 'marcos-cal'"
        )
    # While the other side is being disconnected, the calendar is free again.
    await _run(
        w["tenant_id"],
        "UPDATE reservation_staff_calendars SET connection_status = 'disconnecting' "
        "WHERE staff_id = :s",
        s=shop["marcos"],
    )
    await _run(w["tenant_id"], "UPDATE reservation_center_calendar SET calendar_id = 'marcos-cal'")
    assert (
        await _scalar(w["tenant_id"], "SELECT calendar_id FROM reservation_center_calendar")
        == "marcos-cal"
    )


async def test_another_clients_calendar_with_the_same_id_is_not_a_clash(
    db_session: Any, console_world: dict[str, Any]
) -> None:
    a, b = console_world["a"], console_world["b"]
    shop_b = await make_reservas(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    await center_connected(a["tenant_id"], calendar_id="primary-ish")
    await connected(b["tenant_id"], shop_b["lucia"], calendar_id="primary-ish")
    assert (
        await _scalar(
            b["tenant_id"],
            "SELECT count(*) FROM reservation_staff_calendars WHERE calendar_id = 'primary-ish'",
        )
        == 1
    )

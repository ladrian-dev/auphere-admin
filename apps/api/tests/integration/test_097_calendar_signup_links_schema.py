"""Spec 097 (T002) — the owner link learns to be a professional's calendar link.

The link table of specs 040 and 085 gains the ``calendar`` destination
(migration 0251, data-model.md). What the database itself must refuse, written
as raw SQL so nothing in the model can hide it:

- a ``calendar`` link names its professional and no agent;
- a channel link (WhatsApp, Instagram, Messenger) names no professional;
- ``google_calendar`` is the calendar's mode, and only its;
- one live link per professional (a used or revoked one does not count).

The composite key that keeps the professional inside the link's client is
isolation guarantee 1 and lives in ``tests/isolation/test_097_reservas_partner_scope.py``.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from tests.conftest import make_reservas

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

_INSERT = sa.text(
    "INSERT INTO channel_signup_links (id, tenant_id, token_hash, channel, mode, created_by, "
    "expires_at, staff_id, agent_id, consumed_at, revoked_at) VALUES (:id, :tenant, :hash, "
    ":channel, :mode, 'console:test@example.com', :expires, :staff, :agent, :consumed, :revoked)"
)


async def _insert(db_session: Any, tenant_id: uuid.UUID, **kw: Any) -> None:
    values = {
        "id": uuid.uuid4(),
        "tenant": tenant_id,
        "hash": secrets.token_hex(32),
        "channel": "calendar",
        "mode": "google_calendar",
        "expires": datetime.now(UTC) + timedelta(days=7),
        "staff": None,
        "agent": None,
        "consumed": None,
        "revoked": None,
        **kw,
    }
    async with db_session.begin_nested():
        await db_session.execute(_INSERT, values)


async def _refused(db_session: Any, tenant_id: uuid.UUID, **kw: Any) -> None:
    with pytest.raises(IntegrityError):
        await _insert(db_session, tenant_id, **kw)


@pytest.fixture
async def shop(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    return await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], with_access=False
    )


async def test_a_calendar_link_names_its_professional(
    db_session: Any, shop: dict[str, Any]
) -> None:
    await _insert(db_session, shop["tenant_id"], staff=shop["lucia"])
    await _refused(db_session, shop["tenant_id"], staff=None)


async def test_a_calendar_link_is_for_no_agent(db_session: Any, shop: dict[str, Any]) -> None:
    await _refused(db_session, shop["tenant_id"], staff=shop["lucia"], agent=uuid.uuid4())


async def test_a_channel_link_names_no_professional(db_session: Any, shop: dict[str, Any]) -> None:
    await _insert(db_session, shop["tenant_id"], channel="whatsapp", mode="cloud_api")
    await _refused(
        db_session, shop["tenant_id"], channel="whatsapp", mode="cloud_api", staff=shop["lucia"]
    )
    await _refused(
        db_session, shop["tenant_id"], channel="instagram", mode="meta_login", staff=shop["lucia"]
    )


async def test_google_calendar_is_the_calendars_mode_and_only_its(
    db_session: Any, shop: dict[str, Any]
) -> None:
    await _refused(db_session, shop["tenant_id"], channel="whatsapp", mode="google_calendar")
    await _refused(
        db_session, shop["tenant_id"], channel="calendar", mode="cloud_api", staff=shop["lucia"]
    )
    await _refused(
        db_session, shop["tenant_id"], channel="calendar", mode="meta_login", staff=shop["lucia"]
    )


async def test_one_live_link_per_professional(db_session: Any, shop: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    # A used and a revoked one stay behind without getting in the way.
    await _insert(db_session, shop["tenant_id"], staff=shop["lucia"], consumed=now)
    await _insert(db_session, shop["tenant_id"], staff=shop["lucia"], revoked=now)
    await _insert(db_session, shop["tenant_id"], staff=shop["lucia"])
    await _refused(db_session, shop["tenant_id"], staff=shop["lucia"])
    # Another professional of the same client has a live one of their own.
    await _insert(db_session, shop["tenant_id"], staff=shop["marcos"])

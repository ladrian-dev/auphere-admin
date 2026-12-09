"""Spec 097 (T004) — the calendar link in ``services/channel_signup_links``.

A calendar link is the owner link of specs 040 and 085 with a new
destination: one professional's Google Calendar (data-model.md). One live
link per professional; the channel links (WhatsApp, Instagram, Messenger)
and the calendar ones never put each other away.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog, ChannelSignupLink
from nexus_api.services import channel_signup_links as links
from tests.conftest import make_reservas
from tests.integration.reservas._calendars import connected, set_state

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

ACTOR = "console:owner-a@example.com"


@pytest.fixture
async def shop(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    return await make_reservas(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"], with_access=False
    )


async def _mint_calendar(tenant_id: uuid.UUID, staff_id: uuid.UUID) -> links.MintedLink:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        return await links.mint_calendar_link(
            s, tenant_id=tenant_id, staff_id=staff_id, actor=ACTOR
        )


async def _mint_whatsapp(tenant_id: uuid.UUID) -> links.MintedLink:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        return await links.mint_link(s, tenant_id=tenant_id, mode="cloud_api", actor=ACTOR)


async def _row(db_session: Any, link_id: uuid.UUID) -> ChannelSignupLink:
    db_session.expire_all()
    row = await db_session.get(ChannelSignupLink, link_id)
    assert row is not None
    return row


async def test_a_calendar_link_is_for_one_professional_and_shown_once(
    db_session: Any, shop: dict[str, Any]
) -> None:
    minted = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    assert minted.url.endswith(f"/connect/calendar/{minted.token}")
    row = await _row(db_session, minted.link.id)
    assert (row.channel, row.mode, row.staff_id) == ("calendar", "google_calendar", shop["lucia"])
    assert row.agent_id is None and row.channel_id is None
    assert row.token_hash == links.hash_token(minted.token) != minted.token
    assert row.expires_at - datetime.now(UTC) > timedelta(days=6, hours=23)
    created = (
        await db_session.scalars(
            sa.select(AuditLog).where(AuditLog.action == "reservations.calendar_link_created")
        )
    ).all()
    assert [(a.actor, a.target, a.after_json["staff"]) for a in created] == [
        (ACTOR, f"reservation_staff:{shop['lucia']}", "Lucía")
    ]


async def test_a_new_calendar_link_puts_away_the_live_and_the_expired_of_that_professional(
    db_session: Any, shop: dict[str, Any]
) -> None:
    first = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    # An expired one that nobody put away still holds the one-live index.
    await db_session.execute(
        sa.update(ChannelSignupLink)
        .where(ChannelSignupLink.id == first.link.id)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db_session.commit()
    second = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    third = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    marcos = await _mint_calendar(shop["tenant_id"], shop["marcos"])
    whatsapp = await _mint_whatsapp(shop["tenant_id"])

    assert (await _row(db_session, first.link.id)).revoked_at is not None
    assert (await _row(db_session, second.link.id)).revoked_at is not None
    assert links.link_state(await _row(db_session, third.link.id)) == "valid"
    # Another professional's link and the client's WhatsApp link stay alive.
    assert links.link_state(await _row(db_session, marcos.link.id)) == "valid"
    assert links.link_state(await _row(db_session, whatsapp.link.id)) == "valid"


async def test_a_channel_link_leaves_the_calendar_ones_alone(
    db_session: Any, shop: dict[str, Any]
) -> None:
    calendar = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    await _mint_whatsapp(shop["tenant_id"])
    await _mint_whatsapp(shop["tenant_id"])
    assert links.link_state(await _row(db_session, calendar.link.id)) == "valid"


async def test_the_channel_links_list_does_not_bring_the_calendar_ones(
    db_session: Any, shop: dict[str, Any]
) -> None:
    await _mint_calendar(shop["tenant_id"], shop["lucia"])
    whatsapp = await _mint_whatsapp(shop["tenant_id"])
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        listed = await links.recent_links(s, shop["tenant_id"])
    assert [r.id for r in listed] == [whatsapp.link.id]


async def test_consuming_and_revoking_touch_only_the_professional_given(
    db_session: Any, shop: dict[str, Any]
) -> None:
    lucia = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    marcos = await _mint_calendar(shop["tenant_id"], shop["marcos"])
    # T045: the link is *used* only when it started the connection that came in.
    await connected(
        shop["tenant_id"], shop["lucia"], calendar_id="cal-l", account="lucia@gmail.com"
    )
    await set_state(shop["tenant_id"], shop["lucia"], connection_started_by=f"link:{lucia.link.id}")
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        used = await links.consume_staff_link(
            s, tenant_id=shop["tenant_id"], staff_id=shop["lucia"], account="lucia@gmail.com"
        )
    assert used is not None and used.id == lucia.link.id
    assert links.link_state(await _row(db_session, lucia.link.id)) == "used"
    assert links.link_state(await _row(db_session, marcos.link.id)) == "valid"
    audit = (
        await db_session.scalars(
            sa.select(AuditLog).where(AuditLog.action == "reservations.calendar_link_used")
        )
    ).one()
    assert audit.actor == f"link:{lucia.link.id}"
    assert audit.target == f"reservation_staff:{shop['lucia']}"
    assert audit.after_json == {"staff": "Lucía", "account": "lucia@gmail.com"}

    # Nothing left to consume: a second call is a no-op, not an error.
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        again = await links.consume_staff_link(
            s, tenant_id=shop["tenant_id"], staff_id=shop["lucia"], account="lucia@gmail.com"
        )
        revoked = await links.revoke_staff_links(
            s, tenant_id=shop["tenant_id"], staff_id=shop["marcos"], actor=ACTOR
        )
    assert again is None and revoked == 1
    assert links.link_state(await _row(db_session, marcos.link.id)) == "revoked"
    assert links.link_state(await _row(db_session, lucia.link.id)) == "used"


async def test_a_link_another_way_closed_is_revoked_and_names_who_connected(
    db_session: Any, shop: dict[str, Any]
) -> None:
    """T045 (10.2): connected without the link (the client's «Ir a Google», or a row
    from before spec 097): the link stops working as revoked, never as used."""
    minted = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    await connected(shop["tenant_id"], shop["lucia"], calendar_id="cal-l", account="d@gmail.com")
    await set_state(shop["tenant_id"], shop["lucia"], connection_started_by="client:ana@cultor.cl")
    marcos = await _mint_calendar(shop["tenant_id"], shop["marcos"])
    await connected(shop["tenant_id"], shop["marcos"], calendar_id="cal-m", account="m@gmail.com")
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        for staff_id, account in ((shop["lucia"], "d@gmail.com"), (shop["marcos"], "m@gmail.com")):
            await links.consume_staff_link(
                s, tenant_id=shop["tenant_id"], staff_id=staff_id, account=account
            )
    assert links.link_state(await _row(db_session, minted.link.id)) == "revoked"
    assert links.link_state(await _row(db_session, marcos.link.id)) == "revoked"
    closed = (
        await db_session.scalars(
            sa.select(AuditLog)
            .where(AuditLog.action == "reservations.calendar_link_closed")
            .order_by(AuditLog.target)
        )
    ).all()
    assert {(a.actor, a.after_json["account"]) for a in closed} == {
        ("client:ana@cultor.cl", "d@gmail.com"),
        ("system:reservas_calendar", "m@gmail.com"),
    }
    assert not (
        await db_session.scalars(
            sa.select(AuditLog).where(AuditLog.action == "reservations.calendar_link_used")
        )
    ).all()


async def test_the_live_link_of_a_professional_is_found_and_an_expired_one_is_not(
    db_session: Any, shop: dict[str, Any]
) -> None:
    minted = await _mint_calendar(shop["tenant_id"], shop["lucia"])
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        live = await links.live_staff_links(s, shop["tenant_id"])
    assert set(live) == {shop["lucia"]} and live[shop["lucia"]].id == minted.link.id
    await db_session.execute(
        sa.update(ChannelSignupLink).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    async with get_sessionmaker()() as s, tenant_scoped_session(s, shop["tenant_id"]):
        assert await links.live_staff_links(s, shop["tenant_id"]) == {}

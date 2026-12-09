"""``/console/channel-signup/{token}`` — the owner connects a channel from a link.

WhatsApp since spec 040; Instagram and Messenger since spec 085.

The business owner has no account: the link's token is what authorizes the
signup. It is single use, expires and can be revoked
(``services/channel_signup_links``), and each token has its own small rate
limit. Like every other ``/console/*`` route the API never answers it
without a credential: the console's server calls it with its **service**
token (``require_console_service``), the same way it serves invitations and
password resets — the API surface stays closed to the internet.

``GET`` tells the page who the link is for, which channel it connects and
how to open Meta's popup. ``POST`` takes what Meta's Embedded Signup returned
and connects the number under the client's own tenant scope.

Spec 085: ``POST …/meta-social`` takes the single-use code of Facebook Login
for Business and runs the console's own Instagram / Messenger connection;
``POST …/meta-social/complete`` connects the account the owner picked, only
for the link that began the choice. Neither takes nor returns a tenant.

Spec 097: a ``calendar`` link is for one professional of the client to connect
their own Google Calendar. ``POST …/calendar/start`` creates the provider's
authorization for that professional and comes back to the console's page;
``POST …/calendar/refresh`` looks at how the row stands (the link is used once it
is connected with a calendar); ``PUT …/calendar`` picks one of that account's
calendars. They never take a professional or a tenant: the link decides both, and
the audit says ``link:{id}``.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from nexus_channels.meta_social import MetaSocialConnectError
from nexus_channels.whatsapp_meta import SignupIngressPayload
from nexus_channels.whatsapp_meta.exceptions import MetaAPIError
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.deps import get_redis
from nexus_api.config import get_settings
from nexus_api.core.console_auth import ConsoleService, require_console_service
from nexus_api.core.rate_limit import allow
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import ChannelSignupLink, Partner, ReservationStaff, Tenant
from nexus_api.services import meta_social_service
from nexus_api.services.channel_signup_links import (
    CALENDAR,
    CALENDAR_CENTER,
    META_SOCIAL_CHANNELS,
    SocialLinkOutcome,
    announce_connected,
    complete_meta_social_with_link,
    connect_meta_social_with_link,
    connect_with_link,
    consume_center_link,
    consume_staff_link,
    find_link,
    hash_token,
    link_state,
    require_valid,
)
from nexus_api.services.reservations import center_calendar, configure
from nexus_api.services.reservations.calendar import staff_calendar_status
from nexus_api.services.reservations.calendar_sync import staff_calendar

from .lite.reservas_schemas import CalendarItemOut
from .meta_social import AccountOut, CompleteIn, ConnectIn

router = APIRouter(prefix="/channel-signup")

#: Calls per minute and token: the page needs two or three.
_PER_MINUTE = 10


class LinkCalendarOut(BaseModel):
    """Spec 097: how the professional's calendar stands. The account and the calendar
    only once it is connected."""

    status: str
    account: str | None = None
    calendar_name: str | None = None


class LinkInfoOut(BaseModel):
    state: str
    business_name: str | None = None
    #: Spec 085: ``whatsapp``, ``instagram`` or ``messenger``.
    channel: str | None = None
    mode: str | None = None
    expires_at: datetime | None = None
    meta_app_id: str | None = None
    meta_config_id: str | None = None
    meta_graph_version: str | None = None
    meta_signup_version: str | None = None
    #: Spec 085 (081): Instagram's configuration with the linked Facebook Page,
    #: when the environment has it. The owner chooses between the two.
    meta_page_config_id: str | None = None
    #: Spec 097, a calendar link: who it is for and how their calendar stands.
    staff_name: str | None = None
    calendar: LinkCalendarOut | None = None


class CalendarStartOut(BaseModel):
    redirect_url: str


class CalendarRefreshOut(LinkCalendarOut):
    #: With ``needs_calendar``: that account's calendars, to pick one.
    calendars: list[CalendarItemOut] | None = None


class CalendarChoiceIn(BaseModel):
    """``null`` is not here: the page does not disconnect."""

    model_config = ConfigDict(extra="forbid")
    calendar_id: str = Field(min_length=1, max_length=256)


class LinkSignupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=2048)
    waba_id: str = Field(min_length=1, max_length=64)
    phone_number_id: str | None = Field(default=None, max_length=64)
    business_id: str | None = Field(default=None, max_length=64)


class LinkSignupOut(BaseModel):
    status: str
    channel_id: uuid.UUID
    display_phone_number: str | None
    business_name: str


class LinkSocialOut(BaseModel):
    """Spec 085 (R7): what the owner's page needs, and nothing else."""

    status: Literal["connected", "choose"]
    #: ``@username`` or the Page's name, once connected.
    display_name: str | None = None
    business_name: str | None = None
    nonce: str | None = None
    accounts: list[AccountOut] = Field(default_factory=list)


async def _limit(redis: Redis, token: str) -> None:
    if not await allow(
        redis,
        key=f"rl:public_signup:{hash_token(token)[:24]}",
        per_minute=_PER_MINUTE,
        surface="public_signup",
    ):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="slow_down")


async def _locked(session: AsyncSession, link_id: uuid.UUID) -> ChannelSignupLink | None:
    found: ChannelSignupLink | None = await session.scalar(
        select(ChannelSignupLink).where(ChannelSignupLink.id == link_id).with_for_update()
    )
    return found


@router.get("/{token}", response_model=LinkInfoOut)
async def link_info(
    token: str,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> LinkInfoOut:
    await _limit(redis, token)
    async with get_sessionmaker()() as s, s.begin():
        link = await find_link(s, token)
        state = link_state(link)
        if link is not None and link.channel == CALENDAR and state in ("valid", "used"):
            return await _calendar_info(link, state)
        if link is not None and link.channel == CALENDAR_CENTER and state in ("valid", "used"):
            return await _center_info(link, state)
        if state != "valid" or link is None:
            # The page says why; it never says whose link it was.
            return LinkInfoOut(state=state)
        tenant_id = link.tenant_id
        channel = link.channel
        mode = link.mode
        expires_at = link.expires_at
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        tenant = await s.get(Tenant, tenant_id)
        name = tenant.name if tenant else None
        partner = await s.get(Partner, tenant.partner_id) if tenant and tenant.partner_id else None
    if channel in META_SOCIAL_CHANNELS:
        # Spec 085: the console's own offer for that partner (spec 049, 081).
        # A channel the partner does not have: as if the link did not exist.
        offer = meta_social_service.offer(partner)
        entry = next((c for c in offer["channels"] if c["kind"] == channel), None)
        if entry is None:
            return LinkInfoOut(state="unknown")
        return LinkInfoOut(
            state="valid",
            business_name=name,
            channel=channel,
            mode=mode,
            expires_at=expires_at,
            meta_app_id=offer["app_id"] or None,
            meta_config_id=entry["config_id"] or None,
            meta_page_config_id=entry["page_config_id"],
            meta_graph_version=offer["graph_version"],
        )
    settings = get_settings()
    return LinkInfoOut(
        state="valid",
        business_name=name,
        channel=channel,
        mode=mode,
        expires_at=expires_at,
        meta_app_id=settings.meta_app_id or None,
        meta_config_id=(
            settings.meta_config_id_wa_coexistence
            if mode == "coexistence"
            # Spec 047 (D12): la beta «WhatsApp login» tiene su propia
            # configuración de ES cuando Meta la da; hasta entonces, la de Cloud API.
            else (settings.meta_config_id_wa_login or settings.meta_config_id_wa_cloud_api)
            if mode == "whatsapp_login"
            else settings.meta_config_id_wa_cloud_api
        )
        or None,
        meta_graph_version=settings.meta_graph_api_version,
        meta_signup_version=settings.meta_embedded_signup_version,
    )


@router.post("/{token}", response_model=LinkSignupOut, status_code=status.HTTP_201_CREATED)
async def link_signup(
    token: str,
    body: LinkSignupIn,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> LinkSignupOut:
    await _limit(redis, token)
    async with get_sessionmaker()() as s, s.begin():
        link = require_valid(await find_link(s, token))
        tenant_id = link.tenant_id
        link_id = link.id
        if link.channel != "whatsapp":
            # Spec 085: an Instagram or Messenger link never runs a WhatsApp
            # signup, and stays valid for its own page.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail={"code": "link_channel_mismatch"}
            )
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        # Read again inside the transaction that consumes it, locked, so two
        # tabs posting at once cannot both connect.
        link = require_valid(await _locked(s, link_id))
        result = await connect_with_link(
            s,
            redis,
            link=link,
            payload=SignupIngressPayload(
                code=body.code,
                waba_id=body.waba_id,
                phone_number_id=body.phone_number_id,
                business_id=body.business_id,
                mode=link.mode,
            ),
        )
        tenant = await s.get(Tenant, tenant_id)
        out = LinkSignupOut(
            status="connected",
            channel_id=result.channel_id,
            display_phone_number=result.display_phone_number,
            business_name=tenant.name if tenant else "",
        )
        agent_id = link.agent_id
    # Spec 047 (31.1): committed; now the partner hears about it.
    await announce_connected(tenant_id=tenant_id, channel_id=out.channel_id, agent_id=agent_id)
    return out


# ── Spec 097: a professional's calendar ──────────────────────────────────────


def _calendar_of(found: dict[str, Any] | None) -> LinkCalendarOut:
    status_ = str((found or {}).get("status", "none"))
    if status_ != "connected" or found is None:
        return LinkCalendarOut(status=status_)
    return LinkCalendarOut(
        status=status_, account=found.get("account"), calendar_name=found.get("calendar_name")
    )


async def _calendar_now(
    s: AsyncSession, staff_id: uuid.UUID, link_id: uuid.UUID
) -> LinkCalendarOut:
    """How the professional's calendar stands, **as this link sees it**.

    Spec 097 (T045, decision 4): a link speaks only of the connection it started.
    An account someone else authorized (the client's «Ir a Google») is not the
    link's: without a calendar it reads as nothing connected, so the page offers
    «Conectar con Google» and never lists that account's calendars; connected, it
    says so without the account."""
    now = _calendar_of((await staff_calendar_status(s)).get(staff_id))
    if now.status not in ("needs_calendar", "connected"):
        return now
    row = await staff_calendar(s, staff_id)
    if row is not None and row.started_by == f"link:{link_id}":
        return now
    if now.status == "needs_calendar":
        return LinkCalendarOut(status="none")
    return LinkCalendarOut(status="connected")


async def _calendar_info(link: ChannelSignupLink, state: str) -> LinkInfoOut:
    """A valid link says who it is for and how their calendar stands. A used one says
    only how it was left (the account that came in and its calendar), so the page can
    say «done»: no business and no name."""
    assert link.staff_id is not None
    tenant_id, staff_id = link.tenant_id, link.staff_id
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        calendar = await _calendar_now(s, staff_id, link.id)
        if state == "used":
            return LinkInfoOut(state=state, channel=CALENDAR, calendar=calendar)
        tenant = await s.get(Tenant, tenant_id)
        member = await s.get(ReservationStaff, staff_id)
        return LinkInfoOut(
            state=state,
            business_name=tenant.name if tenant else None,
            channel=CALENDAR,
            mode=link.mode,
            expires_at=link.expires_at,
            staff_name=member.name if member else None,
            calendar=calendar,
        )


async def _calendar_link(token: str, redis: Redis) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID | None]:
    """``(tenant, link, staff)`` of a valid calendar link, or the link's 404/410: nothing
    reaches the provider with a link that is not valid (13.3). Spec 100: the centre's
    link has no professional, ``None``."""
    await _limit(redis, token)
    async with get_sessionmaker()() as s, s.begin():
        link = require_valid(await find_link(s, token))
        if link.channel == CALENDAR_CENTER:
            return link.tenant_id, link.id, None
        if link.channel != CALENDAR or link.staff_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail={"code": "link_channel_mismatch"}
            )
        return link.tenant_id, link.id, link.staff_id


async def _use(
    s: AsyncSession, tenant_id: uuid.UUID, staff_id: uuid.UUID, now: LinkCalendarOut
) -> None:
    """Connected with a calendar: the link is used, with the account that came in. The
    provider's pass may have done it already; then nothing is left to use."""
    if now.status == "connected":
        await consume_staff_link(s, tenant_id=tenant_id, staff_id=staff_id, account=now.account)


@router.post("/{token}/calendar/start", response_model=CalendarStartOut)
async def calendar_start(
    token: str,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> CalendarStartOut:
    """«Conectar con Google»: the provider's authorization for the link's professional,
    coming back to the page. It does not use the link: the pass or the page do, once
    connected."""
    tenant_id, link_id, staff_id = await _calendar_link(token, redis)
    back = f"{get_settings().console_base_url.rstrip('/')}/connect/calendar?vuelta=1"
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        require_valid(await _locked(s, link_id))
        ctx = await configure.load(s, tenant_id)
        if staff_id is None:
            redirect_url = await configure.center_connect(
                s, ctx, f"link:{link_id}", callback_url=back
            )
        else:
            redirect_url = await configure.connect(
                s, ctx, f"link:{link_id}", staff_id, callback_url=back
            )
    return CalendarStartOut(redirect_url=redirect_url)


@router.post("/{token}/calendar/refresh", response_model=CalendarRefreshOut)
async def calendar_refresh(
    token: str,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> CalendarRefreshOut:
    """Back from Google: the professional's pass, now, and how it stands. Connected, the
    link is used; with no calendar to use yet, that account's calendars to pick one."""
    tenant_id, link_id, staff_id = await _calendar_link(token, redis)
    if staff_id is None:
        return await _center_refresh(tenant_id, link_id)
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        require_valid(await _locked(s, link_id))
        ctx = await configure.load(s, tenant_id)
        await configure.sync_one(s, ctx, staff_id, timeout=configure.REFRESH_TIMEOUT_SECONDS)
        now = await _calendar_now(s, staff_id, link_id)
        await _use(s, tenant_id, staff_id, now)
        calendars = (
            (await configure.calendar_options(s, ctx, staff_id)).calendars
            if now.status == "needs_calendar"
            else None
        )
    return CalendarRefreshOut(**now.model_dump(), calendars=calendars)


@router.put("/{token}/calendar", response_model=LinkCalendarOut)
async def calendar_choose(
    token: str,
    body: CalendarChoiceIn,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> LinkCalendarOut:
    """One of that account's calendars (043, 12.4 and 12.5). The link is used. Only
    for the account this link brought (T045, decision 4): any other is chosen by
    the client, never through a link the partner may hold."""
    tenant_id, link_id, staff_id = await _calendar_link(token, redis)
    if staff_id is None:
        return await _center_choose(tenant_id, link_id, body.calendar_id)
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        require_valid(await _locked(s, link_id))
        row = await staff_calendar(s, staff_id)
        if row is None or row.started_by != f"link:{link_id}":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "calendar_not_started_here"},
            )
        ctx = await configure.load(s, tenant_id)
        await configure.choose(s, ctx, f"link:{link_id}", staff_id, body.calendar_id)
        now = await _calendar_now(s, staff_id, link_id)
        await _use(s, tenant_id, staff_id, now)
    return now


# ── Spec 100: the all-bookings calendar ──────────────────────────────────────


async def _center_now(s: AsyncSession, link_id: uuid.UUID) -> LinkCalendarOut:
    """How the centre stands, **as this link sees it** (097, T045): another connection
    without a calendar reads as nothing; connected, without its account. The one this
    link started shows the account that came in, also while choosing (5.3)."""
    row = await center_calendar.center_row(s)
    found = center_calendar.center_status(row, None, with_calendar_name=True)
    status_ = str(found["status"])
    if row is None or status_ not in ("needs_calendar", "connected"):
        return LinkCalendarOut(status=status_)
    if row.started_by != f"link:{link_id}":
        return LinkCalendarOut(status="none" if status_ == "needs_calendar" else "connected")
    return LinkCalendarOut(
        status=status_,
        account=found.get("account"),
        calendar_name=found.get("calendar_name") if status_ == "connected" else None,
    )


async def _center_info(link: ChannelSignupLink, state: str) -> LinkInfoOut:
    """Like ``_calendar_info``, without a professional: the business and how it stands;
    used, only how it was left."""
    tenant_id = link.tenant_id
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        calendar = await _center_now(s, link.id)
        if state == "used":
            return LinkInfoOut(state=state, channel=CALENDAR_CENTER, calendar=calendar)
        tenant = await s.get(Tenant, tenant_id)
        return LinkInfoOut(
            state=state,
            business_name=tenant.name if tenant else None,
            channel=CALENDAR_CENTER,
            mode=link.mode,
            expires_at=link.expires_at,
            calendar=calendar,
        )


async def _center_refresh(tenant_id: uuid.UUID, link_id: uuid.UUID) -> CalendarRefreshOut:
    """Back from Google: the centre's part of the pass, now. Choosing is the owner's,
    never the primary by itself (5.3): the calendars of the connection this link started,
    each with the professional that uses it."""
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        require_valid(await _locked(s, link_id))
        ctx = await configure.load(s, tenant_id)
        await configure.center_sync(s, ctx, timeout=configure.REFRESH_TIMEOUT_SECONDS)
        now = await _center_now(s, link_id)
        if now.status == "connected":
            await consume_center_link(s, tenant_id=tenant_id, account=now.account)
        calendars = (
            (await configure.center_options(s, ctx)).items
            if now.status == "needs_calendar"
            else None
        )
    return CalendarRefreshOut(**now.model_dump(), calendars=calendars)


async def _center_choose(
    tenant_id: uuid.UUID, link_id: uuid.UUID, calendar_id: str
) -> LinkCalendarOut:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        require_valid(await _locked(s, link_id))
        ctx = await configure.load(s, tenant_id)
        await configure.center_choose(
            s, ctx, f"link:{link_id}", calendar_id, started_by=f"link:{link_id}"
        )
        return await _center_now(s, link_id)


# ── Spec 085: Instagram and Messenger ────────────────────────────────────────

_SocialRun = Callable[[AsyncSession, ChannelSignupLink], Awaitable[SocialLinkOutcome]]


async def _social(token: str, redis: Redis, run: _SocialRun) -> LinkSocialOut:
    """The link decides the client; the connection runs under that client's
    tenant scope, with the link locked like WhatsApp's. A refusal or Meta not
    answering rolls everything back and leaves the link valid (5.5)."""
    await _limit(redis, token)
    async with get_sessionmaker()() as s, s.begin():
        link = require_valid(await find_link(s, token))
        tenant_id, link_id = link.tenant_id, link.id
    try:
        async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
            link = require_valid(await _locked(s, link_id))
            outcome = await run(s, link)
            tenant = await s.get(Tenant, tenant_id)
            business_name = tenant.name if tenant else None
    except MetaSocialConnectError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.reason, "help": meta_social_service.REASON_HELP.get(exc.reason)},
        ) from None
    except MetaAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Meta did not answer"
        ) from exc
    if outcome.status == "choose":
        return LinkSocialOut(
            status="choose",
            nonce=outcome.nonce,
            accounts=[
                AccountOut(id=a.id, name=a.name, username=a.username, picture_url=a.picture_url)
                for a in outcome.accounts
            ],
        )
    assert outcome.channel_id is not None
    # Committed; now the partner hears about it, as with WhatsApp (5.3).
    await announce_connected(
        tenant_id=tenant_id, channel_id=outcome.channel_id, agent_id=outcome.agent_id
    )
    return LinkSocialOut(
        status="connected", display_name=outcome.display_name, business_name=business_name
    )


@router.post("/{token}/meta-social", response_model=LinkSocialOut)
async def link_meta_social(
    token: str,
    body: ConnectIn,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> LinkSocialOut:
    """Spec 085: the code from Facebook Login for Business, on the owner's device."""

    async def run(s: AsyncSession, link: ChannelSignupLink) -> SocialLinkOutcome:
        return await connect_meta_social_with_link(s, redis, link=link, code=body.code)

    return await _social(token, redis, run)


@router.post("/{token}/meta-social/complete", response_model=LinkSocialOut)
async def link_meta_social_complete(
    token: str,
    body: CompleteIn,
    _svc: ConsoleService = Depends(require_console_service()),
    redis: Redis = Depends(get_redis),
) -> LinkSocialOut:
    """Spec 085 (4.3, 7.3): the account the owner picked. Only the link that
    began the choice completes it; anything else is ``pending_expired`` and
    the link stays valid (4.4)."""

    async def run(s: AsyncSession, link: ChannelSignupLink) -> SocialLinkOutcome:
        return await complete_meta_social_with_link(
            s, redis, link=link, nonce=body.nonce, account_id=body.account_id
        )

    return await _social(token, redis, run)

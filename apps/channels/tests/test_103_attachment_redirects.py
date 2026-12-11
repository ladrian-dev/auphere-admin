"""Inbound media downloads never follow a redirect off Meta (spec 102 D13; spec 103
D8; ``/cso`` of 2026-12-11, approved by the owner on 2026-12-11).

The Meta downloads — Instagram and Messenger attachments, a story's file and a
person's profile picture — checked the host of the **first** URL only and then
followed every redirect. A redirect to the cloud metadata address, to a private
host or to another scheme was requested, and its body was stored and shown in
the inbox. Now every hop goes through the same rule (``https``, a Meta host, no
user, the default port) and there are at most three of them.

The WhatsApp download asks the URL that Graph returned, with the token. It never
followed redirects, but it kept the body of a 3xx as if it were the file. Now a
3xx is an error, and a URL that is not ``https`` is never asked for at all.

Below the URL check, the production client connects only to public addresses on
80/443 (``PublicTransport``, pinned in
``apps/api/tests/unit/test_103_download_transport.py``).
"""

from __future__ import annotations

import uuid

import httpx
import pytest
import respx

from nexus_channels.meta_social.adapter import MetaSocialChannelAdapter, SendContext
from nexus_channels.meta_social.graph import MetaSocialClient
from nexus_channels.meta_social.webhook_adapter import PROVIDER_INSTAGRAM
from nexus_channels.whatsapp_meta.exceptions import MetaAPIError
from nexus_channels.whatsapp_meta.meta_client import MetaClient

TENANT = uuid.uuid4()
CHANNEL = uuid.uuid4()
START = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1&signature=abc"


def _client(routes: dict[str, httpx.Response]) -> tuple[MetaSocialClient, list[str]]:
    """A client whose network is ``routes``; every URL it asks for is recorded."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return routes.get(str(request.url), httpx.Response(200, content=b"LEAKED"))

    return MetaSocialClient("secret", transport=httpx.MockTransport(handler)), seen


def _redirect(location: str) -> httpx.Response:
    return httpx.Response(302, headers={"location": location})


@pytest.mark.parametrize(
    "target",
    [
        "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/internal",
        "https://localhost/admin",
        "https://litellm.nexus.internal:4000/v1/models",
        "http://scontent.xx.fbcdn.net/v/x.jpg",
        "ftp://scontent.xx.fbcdn.net/x.jpg",
        "file:///etc/passwd",
        "https://user:pw@scontent.xx.fbcdn.net/x.jpg",
        "https://scontent.xx.fbcdn.net:8443/x.jpg",
        "https://fbcdn.net.evil.example/x.jpg",
    ],
)
async def test_a_redirect_off_meta_is_cut_and_never_requested(target: str) -> None:
    client, seen = _client({START: _redirect(target)})
    with pytest.raises(ValueError):
        await client.download_attachment(START, max_bytes=1_000)
    assert seen == [START]
    await client.close()


async def test_a_redirect_between_meta_hosts_still_downloads() -> None:
    cdn = "https://scontent.xx.fbcdn.net/v/t1/story.mp4?oh=sig"
    client, seen = _client(
        {
            START: _redirect(cdn),
            cdn: httpx.Response(200, content=b"VIDEO", headers={"content-type": "video/mp4"}),
        }
    )
    assert await client.download_attachment(START, max_bytes=1_000) == (b"VIDEO", "video/mp4")
    assert seen == [START, cdn]
    await client.close()


async def test_a_relative_redirect_stays_on_the_same_meta_host() -> None:
    nxt = "https://lookaside.fbsbx.com/v/2.jpg"
    client, seen = _client(
        {
            START: _redirect("/v/2.jpg"),
            nxt: httpx.Response(200, content=b"JPG", headers={"content-type": "image/jpeg"}),
        }
    )
    assert await client.download_attachment(START, max_bytes=1_000) == (b"JPG", "image/jpeg")
    assert seen == [START, nxt]
    await client.close()


async def test_more_than_three_redirects_are_cut() -> None:
    hops = [START] + [f"https://scontent-{i}.xx.fbcdn.net/x.jpg" for i in range(1, 6)]
    routes = {hops[i]: _redirect(hops[i + 1]) for i in range(len(hops) - 1)}
    client, seen = _client(routes)
    with pytest.raises(ValueError):
        await client.download_attachment(START, max_bytes=1_000)
    assert seen == hops[:4]  # the first request and three redirects, never a fourth
    await client.close()


async def test_a_redirect_without_a_location_is_an_error() -> None:
    client, seen = _client({START: httpx.Response(302)})
    with pytest.raises(ValueError):
        await client.download_attachment(START, max_bytes=1_000)
    assert seen == [START]
    await client.close()


async def test_a_profile_picture_that_redirects_off_meta_keeps_the_name_only() -> None:
    """The profile picture goes through the same download: a redirect to the
    metadata address leaves the name, no picture, and the address is never asked."""
    pic = "https://scontent.xx.fbcdn.net/p.png"
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url) == pic:
            return _redirect("http://169.254.169.254/latest/meta-data/")
        if request.url.path.endswith("/IGSID_1"):
            return httpx.Response(200, json={"name": "Ana", "profile_pic": pic})
        return httpx.Response(200, content=b"LEAKED", headers={"content-type": "image/png"})

    client = MetaSocialClient("secret", transport=httpx.MockTransport(handler))

    async def loader(*, tenant_id: uuid.UUID, channel_id: uuid.UUID) -> SendContext:
        return SendContext(account_id="ACC", token="TOKEN")

    adapter = MetaSocialChannelAdapter(client, provider=PROVIDER_INSTAGRAM, context_loader=loader)
    found = await adapter.fetch_profile(recipient="IGSID_1", tenant_id=TENANT, channel_id=CHANNEL)
    assert found is not None
    assert (found.name, found.picture) == ("Ana", None)
    assert not any("169.254.169.254" in url for url in seen)
    await client.close()


# ── WhatsApp ────────────────────────────────────────────────────────────


async def test_whatsapp_never_follows_a_redirect_nor_keeps_its_body() -> None:
    cdn = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=media-1"
    async with respx.mock(assert_all_called=False) as mock:
        mock.get(cdn).respond(
            302, headers={"location": "http://169.254.169.254/latest/meta-data/"}, content=b"moved"
        )
        metadata = mock.get(url__startswith="http://169.254.169.254").respond(200, content=b"x")
        async with MetaClient("app-secret-demo") as client:
            with pytest.raises(MetaAPIError):
                await client.download_media(url=cdn, access_token="EAA-demo")
        assert not metadata.called


async def test_whatsapp_never_sends_the_token_to_a_url_that_is_not_https() -> None:
    plain = "http://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=media-1"
    async with respx.mock(assert_all_called=False) as mock:
        route = mock.get(plain).respond(200, content=b"x")
        async with MetaClient("app-secret-demo") as client:
            with pytest.raises(MetaAPIError):
                await client.download_media(url=plain, access_token="EAA-demo")
        assert not route.called

"""The Meta media downloads go through the public-only transport (spec 102 D13;
``/cso`` of 2026-12-11, approved by the owner on 2026-12-11).

``apps/channels/tests/test_103_attachment_redirects.py`` pins the URL rule on
every redirect hop: ``https``, a Meta host, no user and the default port. This
file pins what sits below it. A Meta name whose DNS answers a private address
(rebinding, or a poisoned resolver) is refused where the socket opens, by
``PublicTransport``. It also pins that every Instagram and Messenger client the
API and the worker build has that transport for its downloads.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import httpcore
import httpx
import pytest
from nexus_channels.meta_social.graph import MetaSocialClient

from nexus_api.config import get_settings
from nexus_api.core.public_http import PublicNetworkBackend, PublicTransport
from nexus_api.services import meta_social_service

ROOT = Path(__file__).resolve().parents[4]


class _NoNetwork(httpcore.AsyncNetworkBackend):
    """The network below the guard: it records any connection it is asked for."""

    def __init__(self) -> None:
        self.connected: list[tuple[str, int]] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connected.append((host, port))
        raise httpcore.ConnectError("test network: no connections")

    async def sleep(self, seconds: float) -> None:
        return None


async def test_a_meta_name_that_resolves_to_a_private_address_is_never_reached() -> None:
    network = _NoNetwork()

    async def private_dns(host: str, port: int) -> list[str]:
        return ["169.254.169.254"]

    client = MetaSocialClient(
        "secret",
        download_transport=PublicTransport(
            backend=PublicNetworkBackend(resolve=private_dns, inner=network)
        ),
    )
    with pytest.raises(httpx.ConnectError):
        await client.download_attachment("https://scontent.xx.fbcdn.net/x.jpg", max_bytes=1_000)
    assert network.connected == []
    await client.close()


def test_the_shared_client_downloads_through_the_public_transport() -> None:
    client = meta_social_service.new_client(get_settings())
    assert isinstance(client.download_transport, PublicTransport)


def test_no_instagram_or_messenger_client_is_built_anywhere_else() -> None:
    """The API and the worker build it only through ``new_client``: a second
    ``MetaSocialClient(...)`` would download with the default transport."""
    built = re.compile(r"\bMetaSocialClient\(")
    found = [
        str(path.relative_to(ROOT))
        for base in ("apps/api/src", "apps/worker/src")
        for path in sorted((ROOT / base).rglob("*.py"))
        if built.search(path.read_text(encoding="utf-8"))
    ]
    assert found == ["apps/api/src/nexus_api/services/meta_social_service.py"]

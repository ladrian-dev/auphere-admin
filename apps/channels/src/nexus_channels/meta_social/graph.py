"""Graph API calls for Instagram (Unified Login) and Messenger.

Both go through ``graph.facebook.com`` with the business integration
system-user token the Facebook Login for Business configuration issues —
Instagram User tokens and ``graph.instagram.com`` do not work with Unified
Login. The HTTP primitives, ``appsecret_proof``, retries and error mapping
are :class:`MetaClient`'s; this class only adds the endpoints.

Endpoints (Meta docs, 2026-10):

- ``GET /oauth/access_token`` — code → system-user token (inherited).
- ``GET /me?fields=client_business_id`` — the client's business portfolio.
- ``GET /me/assigned_instagram_accounts`` — the Instagram accounts the
  business granted. ``/me`` with this token is the system user, not the
  account.
- ``GET /me/accounts`` — the Pages granted, each with its Page token and
  its linked ``instagram_business_account``.
- ``GET /debug_token`` — ``granular_scopes``: the assets picked per
  permission, when Meta fills them in.
- ``GET /{business_id}/instagram_accounts`` and ``/owned_instagram_accounts``
  — the accounts of the client's portfolio. Last resort when the token
  carries the ``instagram_*`` permissions without saying which account
  (staging, 2026-10-31).
- ``POST|GET|DELETE /{id}/subscribed_apps`` — webhooks per account or Page.
- ``POST /{id}/messages`` — Send API (``{IG_ID}`` or ``{PAGE_ID}``).
- ``POST /{comment_id}/replies`` — public reply to an Instagram comment;
  ``POST /{comment_id}/comments`` on a Page's post.
- ``GET /{IGSID|PSID}`` — the person's name and picture (Business Asset
  User Profile Access).
"""

from __future__ import annotations

from typing import Any, Final

import httpx

from nexus_channels.whatsapp_meta.meta_client import MetaClient

META_SOCIAL_GRAPH_VERSION: Final = "v26.0"

#: Fields subscribed per Instagram account. ``messages`` carries the echoes
#: (``is_echo``); there is no separate echoes field on Instagram.
INSTAGRAM_FIELDS: Final = (
    "messages",
    "messaging_postbacks",
    "messaging_seen",
    "message_reactions",
    "messaging_referral",
    "comments",
    "mentions",
)
#: Fields subscribed per Page. ``messaging_policy_enforcement`` is required
#: by Messenger's App Review checklist.
MESSENGER_FIELDS: Final = (
    "messages",
    "messaging_postbacks",
    "message_reads",
    "message_reactions",
    "messaging_referrals",
    "message_echoes",
    "messaging_policy_enforcement",
)
#: Asked for on top of ``MESSENGER_FIELDS``, never instead of them:
#:
#: - the Page's posts (``feed``), where its comments arrive. Meta refuses it
#:   without the Page-content permissions, and a Page that can only message must
#:   still connect and stay healthy (owner, 2026-10-31: the agent answers Page
#:   comments too);
#: - the customer's edits (``message_edits``, spec 102, T011a). The field must
#:   also be on in the app's dashboard: if Meta refuses it, the Page connects
#:   without edits rather than not at all.
MESSENGER_OPTIONAL_FIELDS: Final = ("feed", "message_edits")
#: Asked for on top of ``INSTAGRAM_FIELDS``: the customer's edits
#: (``message_edit``, spec 102, T011a), on the same terms as Messenger's.
INSTAGRAM_OPTIONAL_FIELDS: Final = ("message_edit",)

#: Hosts Meta serves message attachments from. Anything else is refused, so
#: a crafted payload cannot make the worker fetch an arbitrary URL.
ATTACHMENT_HOST_SUFFIXES: Final = (".fbcdn.net", ".cdninstagram.com", ".fbsbx.com")

#: Spec 102 D13 (``/cso`` of 2026-12-11): the redirects a download follows, each
#: one checked with :func:`attachment_url_allowed` before it is asked for.
ATTACHMENT_MAX_REDIRECTS: Final = 3


def attachment_url_allowed(url: httpx.URL) -> bool:
    """``https``, a Meta host, no user and the default port: the rule for the first
    URL of a download and for every redirect after it."""
    host = url.host or ""
    return (
        url.scheme == "https"
        and host.endswith(ATTACHMENT_HOST_SUFFIXES)
        and not url.userinfo
        and url.port in (None, 443)
    )


def graph_base_url(version: str = META_SOCIAL_GRAPH_VERSION) -> str:
    return f"https://graph.facebook.com/{version}"


class MetaSocialClient(MetaClient):
    """One per process; owns an httpx pool, like :class:`MetaClient`."""

    def __init__(
        self,
        app_secret: str,
        *,
        version: str = META_SOCIAL_GRAPH_VERSION,
        require_appsecret_proof: bool = True,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        download_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            app_secret,
            require_appsecret_proof=require_appsecret_proof,
            timeout=timeout,
            base_url=graph_base_url(version),
            transport=transport,
        )
        # Spec 102 D13: the downloads follow no redirect on their own (each hop is
        # checked in ``download_attachment``) and read no proxy from the
        # environment, which would mount a transport that checks nothing. The
        # API and the worker pass ``PublicTransport`` here
        # (``meta_social_service.new_client``); tests pass a mock.
        self._download_transport = download_transport or transport
        self._download = httpx.AsyncClient(
            timeout=30.0,
            transport=self._download_transport,
            follow_redirects=False,
            trust_env=False,
        )

    @property
    def download_transport(self) -> httpx.AsyncBaseTransport | None:
        """The transport the downloads go through (``None``: httpx's own)."""
        return self._download_transport

    async def close(self) -> None:
        await self._download.aclose()
        await super().close()

    # ── identity of what was granted ─────────────────────────────────────

    async def client_business_id(self, *, access_token: str) -> str | None:
        data = await self._get(
            "/me", access_token=access_token, params={"fields": "client_business_id"}
        )
        value = data.get("client_business_id")
        return str(value) if value else None

    async def assigned_instagram_accounts(self, *, access_token: str) -> list[dict[str, Any]]:
        data = await self._get(
            "/me/assigned_instagram_accounts",
            access_token=access_token,
            params={"fields": "id,username", "limit": 50},
        )
        return [a for a in data.get("data") or [] if isinstance(a, dict) and a.get("id")]

    async def granted_targets(self, *, access_token: str, app_id: str) -> dict[str, list[str]]:
        """What the business picked in the login, per permission: the
        ``granular_scopes`` of ``GET /debug_token``, read with the app token.

        ``{"instagram_basic": ["1784…"], "pages_show_list": ["1050…"]}``.
        """
        data = await self.debug_token(
            input_token=access_token, admin_access_token=f"{app_id}|{self._app_secret}"
        )
        out: dict[str, list[str]] = {}
        for g in (data.get("data") or {}).get("granular_scopes") or []:
            if isinstance(g, dict) and g.get("scope"):
                out[str(g["scope"])] = [str(t) for t in g.get("target_ids") or []]
        return out

    async def business_instagram_accounts(
        self, *, business_id: str, edge: str, access_token: str
    ) -> list[dict[str, Any]]:
        """``GET /{business_id}/instagram_accounts`` (the accounts the portfolio
        can use) or ``/owned_instagram_accounts`` (the ones it owns)."""
        data = await self._get(
            f"/{business_id}/{edge}",
            access_token=access_token,
            params={"fields": "id,username", "limit": 50},
        )
        return [a for a in data.get("data") or [] if isinstance(a, dict) and a.get("id")]

    async def pages(self, *, access_token: str) -> list[dict[str, Any]]:
        data = await self._get(
            "/me/accounts",
            access_token=access_token,
            params={
                "fields": "id,name,access_token,tasks,picture{url},instagram_business_account",
                "limit": 50,
            },
        )
        return [p for p in data.get("data") or [] if isinstance(p, dict) and p.get("id")]

    async def page_access_token(self, *, page_id: str, access_token: str) -> str | None:
        data = await self._get(
            f"/{page_id}", access_token=access_token, params={"fields": "access_token"}
        )
        token = data.get("access_token")
        return str(token) if token else None

    async def account_profile(
        self, *, object_id: str, access_token: str, fields: str
    ) -> dict[str, Any]:
        return await self._get(
            f"/{object_id}", access_token=access_token, params={"fields": fields}
        )

    # ── webhooks per account / Page ──────────────────────────────────────

    async def subscribe(
        self, *, object_id: str, access_token: str, fields: tuple[str, ...]
    ) -> dict[str, Any]:
        return await self._post(
            f"/{object_id}/subscribed_apps",
            access_token=access_token,
            params={"subscribed_fields": ",".join(fields)},
        )

    async def unsubscribe(self, *, object_id: str, access_token: str) -> dict[str, Any]:
        return await self._delete(f"/{object_id}/subscribed_apps", access_token=access_token)

    async def subscribed_apps(self, *, object_id: str, access_token: str) -> list[dict[str, Any]]:
        data = await self._get(f"/{object_id}/subscribed_apps", access_token=access_token)
        return [a for a in data.get("data") or [] if isinstance(a, dict)]

    # ── messaging ────────────────────────────────────────────────────────

    async def send(
        self, *, sender_id: str, access_token: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._post(f"/{sender_id}/messages", access_token=access_token, json_body=body)

    async def reply_comment(
        self, *, comment_id: str, access_token: str, message: str, edge: str = "replies"
    ) -> dict[str, Any]:
        """Public reply under a comment: ``/replies`` on Instagram,
        ``/comments`` on a Page's post."""
        return await self._post(
            f"/{comment_id}/{edge}", access_token=access_token, params={"message": message}
        )

    async def user_profile(self, *, user_id: str, access_token: str, fields: str) -> dict[str, Any]:
        return await self._get(f"/{user_id}", access_token=access_token, params={"fields": fields})

    async def download_attachment(self, url: str, *, max_bytes: int) -> tuple[bytes, str | None]:
        """Fetch an attachment from Meta's CDN: an Instagram or Messenger file, a
        story's file or a profile picture. Only Meta hosts, only HTTPS, on every hop.

        Spec 102 D13 (``/cso`` of 2026-12-11): the redirects are followed here, at
        most :data:`ATTACHMENT_MAX_REDIRECTS`, and each ``Location`` passes
        :func:`attachment_url_allowed` before it is asked for. Below that, the
        production transport (``PublicTransport``) only connects to public
        addresses on 80/443, so a Meta name that resolves somewhere private is
        refused too."""
        current = httpx.URL(url)
        for _hop in range(ATTACHMENT_MAX_REDIRECTS + 1):
            if not attachment_url_allowed(current):
                raise ValueError(f"attachment host not allowed: {current.host}")
            async with self._download.stream("GET", current) as resp:
                if 300 <= resp.status_code < 400:
                    location = resp.headers.get("location")
                    if not location:
                        raise ValueError("attachment redirect without a location")
                    current = current.join(location)
                    continue
                resp.raise_for_status()
                chunks: list[bytes] = []
                size = 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"attachment larger than {max_bytes} bytes")
                    chunks.append(chunk)
                mime = resp.headers.get("content-type")
            return b"".join(chunks), (mime.split(";")[0].strip() if mime else None)
        raise ValueError(f"attachment: more than {ATTACHMENT_MAX_REDIRECTS} redirects")

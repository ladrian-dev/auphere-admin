"""Async ``httpx`` wrapper around the Meta Graph API for WhatsApp Cloud API.

Endpoints exercised in Phase 1 (Embedded Signup + steady-state messaging):

- ``POST /{phone_number_id}/messages`` — text, template, interactive, media.
- ``POST /{phone_number_id}/register`` — re-register a number under the
  Auphere Tech Provider after Embedded Signup.
- ``POST /{waba_id}/subscribed_apps`` — subscribe the app to a WABA's
  webhooks, optionally overriding the callback URL per-tenant.
- ``DELETE /{waba_id}/subscribed_apps`` — unsubscribe on tenant offboarding.
- ``GET /{phone_number_id}`` — display name, quality rating, messaging tier.
- ``GET /{waba_id}/message_templates`` — list templates.
- ``POST /{waba_id}/message_templates`` — create a template.
- ``DELETE /{waba_id}/message_templates`` — delete by name.
- ``POST /{template_id}`` — edit a template's content (spec 075).
- ``GET /{media_id}`` — resolve media id to a (short-lived) download URL.
- ``GET <signed_url>`` — download media bytes; the URL is the one returned
  from the previous step. Auth header is required even on the CDN URL.
- ``GET /oauth/access_token`` — exchange OAuth code for a BISUAT.
- ``GET /debug_token`` — introspect a BISUAT (scopes, expiry).

Auth model:

- Every call (except token exchange) takes ``access_token`` as a kwarg.
  No token is held internally — the BISUAT lives in
  ``tenant_credentials.encrypted_payload`` and is resolved per request by
  the caller. The token-exchange call uses ``client_secret`` instead.
- When ``require_appsecret_proof=True`` (the default; matches the app
  setting since 2026-05-21), the client appends
  ``appsecret_proof = HMAC_SHA256(token, app_secret)`` to every
  authenticated request.

Retry policy:

- Lives inside the client (vs adapters where retries could live in the
  outbound dispatcher). Reason: the dispatcher is only the outbound path;
  webhook handlers, signup orchestrator, and background jobs all use
  ``MetaClient`` too, and they need a uniform retry policy without
  duplicating tenacity decorators on every callsite. Retries:

  * HTTP 5xx, 429, ``ConnectError``, ``ReadTimeout`` → up to 3 attempts
    with exponential backoff (0.5s, 1s, 2s).
  * 4xx (other than 429), ``OAuthException`` 190 → no retry; surface
    immediately.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, Final, cast

import httpx
import structlog
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from nexus_channels.whatsapp_meta.exceptions import (
    MetaAPIError,
    MetaRateLimitedError,
    MetaTransientError,
    TokenExchangeError,
    TokenInvalidatedError,
)
from nexus_channels.whatsapp_meta.signature import appsecret_proof

#: The library's default. Callers pass ``version=settings.meta_graph_api_version``
#: (spec 050): one version for the server and the browsers.
META_GRAPH_VERSION: Final = "v26.0"
META_GRAPH_BASE_URL: Final = f"https://graph.facebook.com/{META_GRAPH_VERSION}"

# OAuthException subcodes / codes that mean "user must re-authenticate".
# https://developers.facebook.com/docs/graph-api/guides/error-handling/
_TOKEN_INVALIDATED_CODES: Final = frozenset({102, 190, 463, 467})

# Code 4: Application request limit reached.
# Code 80004: Throttled — too many calls.
_RATE_LIMIT_CODES: Final = frozenset({4, 80004})

log = structlog.get_logger(__name__)


def recipient_field(to: str) -> dict[str, str]:
    """Spec 050: a phone goes in ``to``; a business-scoped user id (BSUID,
    ``CC.…``, which a phone never contains) goes in ``recipient``. Meta lets
    a person with a username be messaged without their number."""
    return {"recipient": to} if "." in to else {"to": to}


class MetaClient:
    """Thin async client. Reuse one instance per worker process — it owns
    an ``httpx`` connection pool. Construct with :func:`build_meta_client`
    when wiring from FastAPI dependencies so settings come from the
    central config rather than the call site.
    """

    def __init__(
        self,
        app_secret: str,
        *,
        require_appsecret_proof: bool = True,
        max_retries: int = 3,
        timeout: float = 15.0,
        version: str | None = None,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not app_secret:
            raise ValueError("MetaClient.app_secret must be non-empty")
        self._app_secret = app_secret
        self._require_appsecret_proof = require_appsecret_proof
        self._max_retries = max_retries
        if base_url is None:
            base_url = f"https://graph.facebook.com/{version or META_GRAPH_VERSION}"
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={
                "Accept": "application/json",
                "User-Agent": "auphere-nexus-meta/0.1",
            },
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> MetaClient:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    # ── messages ───────────────────────────────────────────────────────────

    async def send_text(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        body: str,
        context_message_id: str | None = None,
        preview_url: bool = False,
    ) -> dict[str, Any]:
        """Send a text message. Cloud API contract — see
        https://developers.facebook.com/docs/whatsapp/cloud-api/reference/messages
        """
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **recipient_field(to),
            "type": "text",
            "text": {"body": body, "preview_url": preview_url},
        }
        if context_message_id:
            payload["context"] = {"message_id": context_message_id}
        return await self._post(
            f"/{phone_number_id}/messages",
            access_token=access_token,
            json_body=payload,
        )

    async def send_template(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        template_name: str,
        language: str,
        components: list[dict[str, Any]] | None = None,
        context_message_id: str | None = None,
    ) -> dict[str, Any]:
        """Send a template message.

        ``components`` is the Cloud API native shape — list of dicts each
        with ``type`` in ``{"header","body","footer","button"}`` and a
        ``parameters`` array. The adapter layer builds these from the YAML
        templates registered on the WABA.
        """
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **recipient_field(to),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language, "policy": "deterministic"},
                "components": components or [],
            },
        }
        if context_message_id:
            payload["context"] = {"message_id": context_message_id}
        return await self._post(
            f"/{phone_number_id}/messages",
            access_token=access_token,
            json_body=payload,
        )

    async def send_interactive(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        interactive: dict[str, Any],
        context_message_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **recipient_field(to),
            "type": "interactive",
            "interactive": interactive,
        }
        if context_message_id:
            payload["context"] = {"message_id": context_message_id}
        return await self._post(
            f"/{phone_number_id}/messages",
            access_token=access_token,
            json_body=payload,
        )

    async def send_media(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        media_type: str,
        link: str,
        caption: str | None = None,
        filename: str | None = None,
        context_message_id: str | None = None,
    ) -> dict[str, Any]:
        """Send image/video/audio/document/sticker via a public ``link``.

        Meta fetches the URL synchronously — keep TTL > the few seconds it
        takes them to download. Presigned S3 URLs valid for 5 minutes are
        ample.
        """
        if media_type not in {"image", "video", "audio", "document", "sticker"}:
            raise ValueError(f"unsupported media type: {media_type!r}")
        media: dict[str, Any] = {"link": link}
        if caption and media_type in {"image", "video", "document"}:
            media["caption"] = caption
        if filename and media_type == "document":
            media["filename"] = filename
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **recipient_field(to),
            "type": media_type,
            media_type: media,
        }
        if context_message_id:
            payload["context"] = {"message_id": context_message_id}
        return await self._post(
            f"/{phone_number_id}/messages",
            access_token=access_token,
            json_body=payload,
        )

    async def send_reaction(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        target_message_id: str,
        emoji: str,
    ) -> dict[str, Any]:
        """Set or remove a reaction. Empty ``emoji`` removes a previous one."""
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **recipient_field(to),
            "type": "reaction",
            "reaction": {"message_id": target_message_id, "emoji": emoji},
        }
        return await self._post(
            f"/{phone_number_id}/messages",
            access_token=access_token,
            json_body=payload,
        )

    async def mark_as_read(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        message_id: str,
    ) -> dict[str, Any]:
        return await self._post(
            f"/{phone_number_id}/messages",
            access_token=access_token,
            json_body={"messaging_product": "whatsapp", "status": "read", "message_id": message_id},
        )

    # ── media inbound ──────────────────────────────────────────────────────

    async def get_media_url(
        self,
        *,
        media_id: str,
        access_token: str,
    ) -> dict[str, Any]:
        """Resolve a ``media_id`` to ``{url, mime_type, sha256, file_size}``.

        The returned ``url`` is short-lived (~5 min). Authenticated GET to
        the URL returns the bytes — use :meth:`download_media`.
        """
        return await self._get(f"/{media_id}", access_token=access_token)

    async def download_media(
        self,
        *,
        url: str,
        access_token: str,
    ) -> tuple[bytes, str | None]:
        """Fetch the media bytes. The CDN URL still requires the BISUAT.

        Returns ``(content, content_type)``. Use :meth:`get_media_url` to
        obtain the URL first.
        """
        # Spec 102 D13 (``/cso`` of 2026-12-11): the token only travels over https,
        # and a redirect is never followed nor its body kept as the file.
        if httpx.URL(url).scheme != "https":
            raise MetaAPIError("media download refused: the URL is not https", status_code=0)
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            response = await self._client.get(url, headers=headers, follow_redirects=False)
        except (httpx.ConnectError, httpx.ReadTimeout) as exc:
            raise MetaTransientError(str(exc), status_code=0, body=None) from exc
        if 300 <= response.status_code < 400:
            raise MetaAPIError(
                f"media download redirected ({response.status_code}); not followed",
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise MetaAPIError(
                f"media download failed: {response.text[:200]}",
                status_code=response.status_code,
                body=response.text,
            )
        return response.content, response.headers.get("content-type")

    # ── phone numbers ──────────────────────────────────────────────────────

    async def register_phone(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        pin: str,
    ) -> dict[str, Any]:
        """Re-register a phone number under our app after Embedded Signup.

        Must run before the WABA can send/receive messages through us.
        Idempotent — Meta returns 200 if the number is already registered
        under the same app with the same PIN.
        """
        return await self._post(
            f"/{phone_number_id}/register",
            access_token=access_token,
            json_body={"messaging_product": "whatsapp", "pin": pin},
        )

    async def set_two_step_pin(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        pin: str,
    ) -> dict[str, Any]:
        """Spec 050: set (or change) the number's two-step verification PIN.

        Meta's ``POST /{phone_number_id}`` with ``{"pin": …}``. The caller
        stores the PIN encrypted; Meta never returns it.
        """
        return await self._post(
            f"/{phone_number_id}",
            access_token=access_token,
            json_body={"pin": pin},
        )

    async def deregister_phone(
        self,
        *,
        phone_number_id: str,
        access_token: str,
    ) -> dict[str, Any]:
        """La pareja de ``register_phone`` (spec 021): dar de baja el número
        del Cloud API bajo nuestra app.

        Es lo que hace que desvincular signifique soltar y no solo apagar: sin
        esto el número seguía registrado bajo nosotros y otro cliente no podía
        registrarlo. En coexistencia lo retira de nuestra app, **no** de la app
        WhatsApp Business del partner: sigue chateando desde su teléfono.
        """
        return await self._post(
            f"/{phone_number_id}/deregister",
            access_token=access_token,
        )

    async def get_phone_number(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        fields: str = (
            # Spec 050: ``messaging_limit_tier`` is deprecated since v24;
            # the limit is ``whatsapp_business_manager_messaging_limit``.
            "display_phone_number,verified_name,quality_rating,"
            "whatsapp_business_manager_messaging_limit,name_status,code_verification_status"
        ),
    ) -> dict[str, Any]:
        return await self._get(
            f"/{phone_number_id}",
            access_token=access_token,
            params={"fields": fields},
        )

    async def list_phone_numbers(
        self,
        *,
        waba_id: str,
        access_token: str,
        fields: str = ("id,display_phone_number,verified_name,quality_rating,messaging_limit_tier"),
    ) -> dict[str, Any]:
        """``GET /{waba_id}/phone_numbers``.

        Returns ``{"data": [{"id": ..., "display_phone_number": ...}, ...]}``.
        Used by the Coexistence branch of the signup orchestrator: the
        ``FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING`` postMessage event only
        carries ``waba_id``, so the phone number id must be discovered
        before the channel row can be written.
        """
        return await self._get(
            f"/{waba_id}/phone_numbers",
            access_token=access_token,
            params={"fields": fields},
        )

    # ── subscribed apps (webhook) ──────────────────────────────────────────

    async def subscribe_app(
        self,
        *,
        waba_id: str,
        access_token: str,
        override_callback_uri: str | None = None,
        verify_token: str | None = None,
    ) -> dict[str, Any]:
        """``POST /{waba_id}/subscribed_apps``.

        When ``override_callback_uri`` is set, this WABA emits webhooks to
        that URL instead of the app-level default. Auphere uses this to
        route per-environment (dev/staging/prod) without juggling the
        app-level config. ``verify_token`` is the secret Meta echoes back
        on the GET handshake — generate one per-tenant and persist it
        alongside the BISUAT.
        """
        body: dict[str, Any] = {}
        if override_callback_uri is not None:
            body["override_callback_uri"] = override_callback_uri
        if verify_token is not None:
            body["verify_token"] = verify_token
        return await self._post(
            f"/{waba_id}/subscribed_apps",
            access_token=access_token,
            json_body=body or None,
        )

    async def unsubscribe_app(
        self,
        *,
        waba_id: str,
        access_token: str,
    ) -> dict[str, Any]:
        return await self._delete(
            f"/{waba_id}/subscribed_apps",
            access_token=access_token,
        )

    async def list_subscribed_apps(
        self,
        *,
        waba_id: str,
        access_token: str,
    ) -> dict[str, Any]:
        return await self._get(
            f"/{waba_id}/subscribed_apps",
            access_token=access_token,
        )

    # ── catálogo de Commerce Manager (spec 022) ───────────────────────────
    #
    # Un catálogo es del negocio (``business_id``) y se enlaza a la cuenta de
    # WhatsApp Business (``waba_id``): una cuenta tiene **un** catálogo. Las
    # llamadas piden ``catalog_management`` en el token, además de
    # ``whatsapp_business_management``; sin él Meta contesta con ``code``
    # 10/200, y el que llama lo traduce (no este cliente). No hay
    # ``unlink``: el edge ``/{waba}/product_catalogs`` no admite DELETE.

    async def list_catalogs(
        self,
        *,
        business_id: str,
        access_token: str,
    ) -> list[dict[str, Any]]:
        data = await self._get(
            f"/{business_id}/owned_product_catalogs",
            access_token=access_token,
            params={"fields": "id,name,product_count", "limit": 50},
        )
        items = data.get("data")
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []

    async def get_linked_catalog(
        self,
        *,
        waba_id: str,
        access_token: str,
    ) -> dict[str, Any] | None:
        data = await self._get(
            f"/{waba_id}/product_catalogs",
            access_token=access_token,
            params={"fields": "id,name"},
        )
        items = data.get("data")
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            return None
        return items[0]

    async def link_catalog(
        self,
        *,
        waba_id: str,
        catalog_id: str,
        access_token: str,
    ) -> dict[str, Any]:
        return await self._post(
            f"/{waba_id}/product_catalogs",
            access_token=access_token,
            json_body={"catalog_id": catalog_id},
        )

    async def search_products(
        self,
        *,
        catalog_id: str,
        access_token: str,
        query: str = "",
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Los productos del catálogo, filtrados por nombre si ``query``.
        ``limit`` se acota a [1, 10]: es para que un agente elija, no para
        volcar un catálogo."""
        params: dict[str, Any] = {
            "fields": "retailer_id,name,price,currency,availability,image_url,description",
            "limit": min(max(int(limit), 1), 10),
        }
        if query.strip():
            params["filter"] = json.dumps({"name": {"i_contains": query.strip()}})
        data = await self._get(f"/{catalog_id}/products", access_token=access_token, params=params)
        items = data.get("data")
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []

    async def get_product(
        self,
        *,
        catalog_id: str,
        retailer_id: str,
        access_token: str,
    ) -> dict[str, Any] | None:
        """Un producto por su ``retailer_id`` (el identificador del catálogo,
        que es el que viaja en la tarjeta), o ``None`` si no está."""
        data = await self._get(
            f"/{catalog_id}/products",
            access_token=access_token,
            params={
                "fields": "retailer_id,name,price,currency,availability,image_url,description",
                "filter": json.dumps({"retailer_id": {"eq": retailer_id}}),
                "limit": 1,
            },
        )
        items = data.get("data")
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            return None
        return items[0]

    # ── templates ──────────────────────────────────────────────────────────

    async def list_templates(
        self,
        *,
        waba_id: str,
        access_token: str,
        limit: int = 100,
        after: str | None = None,
    ) -> dict[str, Any]:
        """One page. ``after`` is the ``paging.cursors.after`` of the previous
        one; a caller that must see every template (spec 043: never ask twice
        for one Meta already has) follows it while ``paging.next`` exists."""
        params: dict[str, Any] = {"limit": limit}
        if after:
            params["after"] = after
        return await self._get(
            f"/{waba_id}/message_templates",
            access_token=access_token,
            params=params,
        )

    async def create_template(
        self,
        *,
        waba_id: str,
        access_token: str,
        name: str,
        language: str,
        category: str,
        components: list[dict[str, Any]],
        parameter_format: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "name": name,
            "language": language,
            "category": category,
            "components": components,
        }
        if parameter_format:
            # ``NAMED`` for ``{{nombre}}`` variables; Meta's default is positional.
            body["parameter_format"] = parameter_format
        return await self._post(
            f"/{waba_id}/message_templates",
            access_token=access_token,
            json_body=body,
        )

    async def edit_template(
        self,
        *,
        template_id: str,
        access_token: str,
        components: list[dict[str, Any]],
        category: str | None = None,
        parameter_format: str | None = None,
    ) -> dict[str, Any]:
        """Spec 075: replace a template's content in place, keeping its name.

        Meta only lets ``category``, ``components`` and the TTL change — name
        and language never travel. The components are replaced as a whole, so
        the caller sends everything the template must keep. The documented
        answer is ``{"success": true}`` without the new status: read the
        template again to learn it.
        """
        body: dict[str, Any] = {"components": components}
        if category:
            body["category"] = category
        if parameter_format:
            body["parameter_format"] = parameter_format
        return await self._post(
            f"/{template_id}",
            access_token=access_token,
            json_body=body,
        )

    async def delete_template(
        self,
        *,
        waba_id: str,
        access_token: str,
        name: str,
    ) -> dict[str, Any]:
        return await self._delete(
            f"/{waba_id}/message_templates",
            access_token=access_token,
            params={"name": name},
        )

    # ── OAuth / tokens ─────────────────────────────────────────────────────

    async def exchange_code(
        self,
        *,
        app_id: str,
        code: str,
        redirect_uri: str | None = None,
    ) -> dict[str, Any]:
        """Exchange an OAuth ``code`` (from Embedded Signup) for a BISUAT.

        Uses the App Secret (held by :attr:`_app_secret`) — does NOT use a
        BISUAT, so ``appsecret_proof`` is irrelevant here.
        """
        params: dict[str, Any] = {
            "client_id": app_id,
            "client_secret": self._app_secret,
            "code": code,
        }
        if redirect_uri:
            params["redirect_uri"] = redirect_uri
        try:
            response = await self._client.get("/oauth/access_token", params=params)
        except (httpx.ConnectError, httpx.ReadTimeout) as exc:
            raise TokenExchangeError(f"transport error: {exc}") from exc
        if response.status_code >= 400:
            raise TokenExchangeError(
                f"code exchange failed ({response.status_code}): {response.text[:200]}"
            )
        return cast(dict[str, Any], response.json())

    async def debug_token(
        self,
        *,
        input_token: str,
        admin_access_token: str,
    ) -> dict[str, Any]:
        """``GET /debug_token`` — inspect scopes, expiry, app_id.

        Note: ``admin_access_token`` is an app or system-user token (NOT
        the token being inspected). For Auphere we pass the system-user
        token of the Tech Provider system user.
        """
        return await self._get(
            "/debug_token",
            access_token=admin_access_token,
            params={"input_token": input_token},
        )

    # ── Conversions API for business messaging (spec 076) ──────────────────

    async def token_scopes(self, *, input_token: str, app_id: str) -> set[str]:
        """The permissions a number's token carries, read with the app token
        (``{app_id}|{app_secret}``): ``data.scopes`` and every
        ``data.granular_scopes[].scope``."""
        data = await self.debug_token(
            input_token=input_token, admin_access_token=f"{app_id}|{self._app_secret}"
        )
        info = data.get("data") or {}
        scopes = {str(s) for s in info.get("scopes") or [] if s}
        for g in info.get("granular_scopes") or []:
            if isinstance(g, dict) and g.get("scope"):
                scopes.add(str(g["scope"]))
        return scopes

    async def ensure_dataset(self, *, waba_id: str, access_token: str) -> str:
        """``POST /{waba_id}/dataset``: creates the WhatsApp account's dataset, or
        returns the one it already has. Needs ``whatsapp_business_manage_events``."""
        data = await self._post(f"/{waba_id}/dataset", access_token=access_token)
        dataset_id = data.get("id")
        if not dataset_id:
            raise MetaAPIError("dataset response without id", status_code=200, body=str(data)[:500])
        return str(dataset_id)

    async def send_conversion_event(
        self,
        *,
        dataset_id: str,
        access_token: str,
        event: dict[str, Any],
        partner_agent: str,
        test_event_code: str | None = None,
    ) -> dict[str, Any]:
        """``POST /{dataset_id}/events`` with **one** event: Meta rejects the
        whole batch for one bad or late event, so one per call keeps an error to
        its own event (research D8)."""
        body: dict[str, Any] = {"data": [event], "partner_agent": partner_agent}
        if test_event_code:
            body["test_event_code"] = test_event_code
        return await self._post(f"/{dataset_id}/events", access_token=access_token, json_body=body)

    # ── HTTP primitives ────────────────────────────────────────────────────

    async def _get(
        self,
        path: str,
        *,
        access_token: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async def attempt() -> dict[str, Any]:
            resp = await self._client.get(
                path,
                params=self._with_auth(params or {}, access_token),
                headers=self._auth_headers(access_token),
            )
            return self._handle_response(resp)

        return await self._with_retries(attempt)

    async def _post(
        self,
        path: str,
        *,
        access_token: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async def attempt() -> dict[str, Any]:
            resp = await self._client.post(
                path,
                params=self._with_auth(params or {}, access_token),
                headers=self._auth_headers(access_token),
                json=json_body,
            )
            return self._handle_response(resp)

        return await self._with_retries(attempt)

    async def _delete(
        self,
        path: str,
        *,
        access_token: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async def attempt() -> dict[str, Any]:
            resp = await self._client.delete(
                path,
                params=self._with_auth(params or {}, access_token),
                headers=self._auth_headers(access_token),
            )
            return self._handle_response(resp)

        return await self._with_retries(attempt)

    def _with_auth(
        self,
        params: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        # The token travels in the ``Authorization`` header, never in the
        # query string: httpx logs the full URL at INFO and a token in it
        # ends up in CloudWatch (seen in production on 2026-09-30). The
        # ``appsecret_proof`` stays a query parameter, as Meta expects.
        params = dict(params)
        if self._require_appsecret_proof:
            params["appsecret_proof"] = appsecret_proof(access_token, self._app_secret)
        return params

    @staticmethod
    def _auth_headers(access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    def _handle_response(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code < 400:
            if not response.content:
                return {}
            try:
                return cast(dict[str, Any], response.json())
            except json.JSONDecodeError:
                return {"raw": response.text}
        # Error branch — try to parse Graph API error envelope.
        body_text = response.text
        err: dict[str, Any] = {}
        try:
            envelope = response.json()
            if isinstance(envelope, dict):
                maybe_err = envelope.get("error", envelope)
                if isinstance(maybe_err, dict):
                    err = maybe_err
        except json.JSONDecodeError:
            pass
        code_raw = err.get("code")
        code: int | None = code_raw if isinstance(code_raw, int) else None
        subcode_raw = err.get("error_subcode")
        subcode: int | None = subcode_raw if isinstance(subcode_raw, int) else None
        fbtrace_raw = err.get("fbtrace_id")
        fbtrace: str | None = fbtrace_raw if isinstance(fbtrace_raw, str) else None
        message_raw = err.get("message")
        message: str = (
            message_raw if isinstance(message_raw, str) else f"HTTP {response.status_code}"
        )
        if code is not None and code in _TOKEN_INVALIDATED_CODES:
            raise TokenInvalidatedError(
                message,
                status_code=response.status_code,
                code=code,
                subcode=subcode,
                fbtrace_id=fbtrace,
                body=body_text,
            )
        if response.status_code == 429 or (code is not None and code in _RATE_LIMIT_CODES):
            raise MetaRateLimitedError(
                message,
                status_code=response.status_code,
                code=code,
                subcode=subcode,
                fbtrace_id=fbtrace,
                body=body_text,
            )
        if response.status_code >= 500:
            raise MetaTransientError(
                message,
                status_code=response.status_code,
                code=code,
                subcode=subcode,
                fbtrace_id=fbtrace,
                body=body_text,
            )
        raise MetaAPIError(
            message,
            status_code=response.status_code,
            code=code,
            subcode=subcode,
            fbtrace_id=fbtrace,
            body=body_text,
        )

    async def _with_retries(
        self,
        attempt: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        # Tenacity wraps the awaitable; non-retriable exceptions (the bulk
        # of 4xx and TokenInvalidatedError) escape immediately.
        #
        # ``httpx.TransportError`` — NOT the two leaf classes it is tempting
        # to list — is the base of every failure that happens before a
        # response exists: connect/read/write/pool timeouts, connection and
        # protocol errors. Naming leaves instead let ``PoolTimeout`` and
        # ``ConnectTimeout`` escape raw, and a raw httpx error is not a
        # ``MetaAPIError``, so every caller that maps Meta failures to a
        # clean 4xx/502 missed it and FastAPI turned it into a 500. That is
        # exactly what broke the New Air campaign: a burst of template
        # lookups exhausted the pool and the 500 aborted the whole run.
        try:
            async for retry_state in AsyncRetrying(
                stop=stop_after_attempt(self._max_retries),
                wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
                retry=retry_if_exception_type(
                    (
                        MetaTransientError,
                        MetaRateLimitedError,
                        httpx.TransportError,
                    )
                ),
                reraise=True,
            ):
                with retry_state:
                    try:
                        return await attempt()
                    except httpx.TransportError as exc:
                        # Promote transport errors to MetaTransientError so
                        # callers don't have to know about httpx internals.
                        raise MetaTransientError(
                            f"transport error: {type(exc).__name__}: {exc}",
                            status_code=0,
                        ) from exc
        except RetryError as exc:
            inner = exc.last_attempt.exception() if exc.last_attempt else None
            if isinstance(inner, MetaAPIError):
                raise inner from exc
            raise MetaTransientError(
                f"retries exhausted: {inner!r}",
                status_code=0,
            ) from exc
        # AsyncRetrying either returns inside the loop or raises; reaching
        # here is impossible but mypy needs an explicit return / raise.
        raise RuntimeError("unreachable: _with_retries fell through")

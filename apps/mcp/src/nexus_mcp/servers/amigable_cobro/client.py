"""Amigable Cobro REST client — thin wrapper over the shared HTTP base.

Amigable Cobro (https://api-amigablecobro.amacruxlab.com/api/v1) is the
debt-management platform that owns the accounts-receivable ("cuentas y
cobros") the cobranza agent reminds about.

Auth is two headers on every call (no httpx.Auth object):

    X-Entity-ID:   <entity uuid>          # the authorised agent/entity
    Authorization: Bearer <token>

Per-tenant: each tenant's connector carries its own entity-id + token +
``business_uuid``. The client is constructed per call (cheap) with the
tenant's credentials already resolved, and ``business_uuid`` baked in so
the tools just ask for a page.

Response envelope (GET /cuentas-y-cobros):

    {
      "success": true,
      "message": "...",
      "data": {
        "data": [ {account…}, … ],
        "meta": {"total": N, "current_page": 1, "last_page": 5}
      }
    }
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from nexus_mcp.http import BaseHTTPConnectorClient
from nexus_mcp.servers.amigable_cobro.errors import (
    AmigableCobroAuthError,
    AmigableCobroNotFound,
    AmigableCobroRateLimited,
    AmigableCobroUnavailable,
    AmigableCobroValidationError,
)
from nexus_mcp.servers.amigable_cobro.trace import record_request

log = structlog.get_logger(__name__)

#: Spec 089 (4.1): the current host. ``cobro-api.amigable.app`` stopped answering
#: and a connection without ``endpoint_meta.base_url`` fell back to it.
DEFAULT_BASE_URL = "https://api-amigablecobro.amacruxlab.com/api/v1"


class AmigableCobroClient(BaseHTTPConnectorClient):
    """REST client scoped to one tenant's Amigable Cobro business."""

    def __init__(
        self,
        *,
        entity_id: str,
        token: str,
        business_uuid: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float | None = None,
        max_retries: int | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not (entity_id and token and business_uuid):
            msg = "entity_id, token and business_uuid are required"
            raise ValueError(msg)
        super().__init__(
            base_url=base_url, timeout_s=timeout_s, max_retries=max_retries, transport=transport
        )
        self._entity_id = entity_id
        self._token = token
        self.business_uuid = business_uuid

    # ── overrides ────────────────────────────────────────────────────────

    def _default_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
            "X-Entity-ID": self._entity_id,
            "Authorization": f"Bearer {self._token}",
        }

    def _extract_error_message(self, response: httpx.Response) -> str:
        """Amigable Cobro returns ``{"success": false, "message": ...,
        "error_code": ..., "details": {...}}``."""
        try:
            body = response.json()
            if isinstance(body, dict):
                msg = body.get("message")
                code = body.get("error_code")
                details = body.get("details")
                parts = [p for p in (msg, f"code={code}" if code else None) if p]
                base = " ".join(parts) if parts else None
                if base and details:
                    return f"{base} — {details}"
                if base:
                    return base
        except (ValueError, UnicodeDecodeError):
            pass
        return response.text[:300] or f"HTTP {response.status_code}"

    def _raise_for_status(self, response: httpx.Response) -> None:
        status = response.status_code
        message = self._extract_error_message(response)
        if status in (401, 403):
            raise AmigableCobroAuthError(message, status_code=status)
        if status == 404:
            raise AmigableCobroNotFound(message, status_code=status)
        if status == 429:
            raise AmigableCobroRateLimited(message, status_code=status)
        if 400 <= status < 500:
            raise AmigableCobroValidationError(message, status_code=status)
        raise AmigableCobroUnavailable(message, status_code=status)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        files: list[tuple[str, tuple[str, bytes, str]]] | None = None,
    ) -> tuple[httpx.Response, dict[str, Any] | list[Any] | None]:
        """The base request, noted in the trace of the call in progress
        (spec 089, requisito 7): resource, HTTP status or network failure."""
        try:
            result = await super().request(
                method, path, params=params, json=json, data=data, files=files
            )
        except BaseException as exc:
            # BaseException: a request cut by a cancelled turn still counts.
            record_request(self.base_url, method, path, exc)
            raise
        record_request(self.base_url, method, path, None)
        return result

    # ── high-level helpers used by tools ─────────────────────────────────

    async def list_cuentas(
        self,
        *,
        page: int = 1,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """GET one page of accounts-receivable for this business.

        Returns ``(records, meta)`` where ``meta`` is
        ``{"total", "current_page", "last_page"}``. Unwraps the nested
        ``data.data`` / ``data.meta`` envelope.
        """
        params: dict[str, Any] = {"business_uuid": self.business_uuid, "page": page}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        _response, body = await self.get("/cuentas-y-cobros", params=params)
        if not isinstance(body, dict):
            raise AmigableCobroValidationError(
                f"expected JSON object from /cuentas-y-cobros, got {type(body).__name__}"
            )
        inner = body.get("data")
        if not isinstance(inner, dict):
            # Some deployments may return data as a bare list; tolerate it.
            bare: list[dict[str, Any]] = [r for r in (inner or []) if isinstance(r, dict)]
            return bare, {"total": len(bare), "current_page": page, "last_page": page}
        records: list[dict[str, Any]] = [
            r for r in (inner.get("data") or []) if isinstance(r, dict)
        ]
        meta_raw = inner.get("meta")
        meta: dict[str, Any] = meta_raw if isinstance(meta_raw, dict) else {}
        return records, meta

    def _unwrap(self, body: Any, *, context: str) -> dict[str, Any]:
        """Return the ``data`` object of a success envelope (or the whole
        body when the endpoint answers flat)."""
        if not isinstance(body, dict):
            raise AmigableCobroValidationError(
                f"expected JSON object from {context}, got {type(body).__name__}"
            )
        data = body.get("data")
        return data if isinstance(data, dict) else body

    async def get_cuenta(self, transaction_id: int) -> dict[str, Any]:
        """GET one account with its full ``payments`` history."""
        _resp, body = await self.get(
            f"/cuentas-y-cobros/{transaction_id}",
            params={"business_uuid": self.business_uuid},
        )
        return self._unwrap(body, context=f"GET /cuentas-y-cobros/{transaction_id}")

    async def register_payment(
        self,
        transaction_id: int,
        *,
        amount: float,
        payment_method: str | None = None,
        reference: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """POST /cuentas-y-cobros/{id}/payments — record a partial/total payment.

        The platform updates ``paid_amount`` and flips status to PAID
        automatically when the balance reaches zero.
        """
        payload: dict[str, Any] = {"business_uuid": self.business_uuid, "amount": amount}
        if payment_method:
            payload["payment_method"] = payment_method
        if reference:
            payload["reference"] = reference
        if notes:
            payload["notes"] = notes
        _resp, body = await self.post(f"/cuentas-y-cobros/{transaction_id}/payments", json=payload)
        return self._unwrap(body, context="POST payments")

    async def update_status(self, transaction_id: int, *, status: str) -> dict[str, Any]:
        """PUT /cuentas-y-cobros/{id}/status — PENDING | PAID | OVERDUE | CANCELLED."""
        payload = {"business_uuid": self.business_uuid, "status": status}
        _resp, body = await self.put(f"/cuentas-y-cobros/{transaction_id}/status", json=payload)
        return self._unwrap(body, context="PUT status")

    async def apply_discount(
        self, transaction_ids: list[int], *, percentage: float
    ) -> dict[str, Any]:
        """POST /cuentas-y-cobros/apply-discount — % off the pending balance."""
        payload = {
            "business_uuid": self.business_uuid,
            "transaction_ids": transaction_ids,
            "percentage": percentage,
        }
        _resp, body = await self.post("/cuentas-y-cobros/apply-discount", json=payload)
        return self._unwrap(body, context="POST apply-discount")

    async def create_cuenta(self, fields: dict[str, Any]) -> dict[str, Any]:
        """POST /cuentas-y-cobros — new PENDING account (paid_amount=0)."""
        payload = {"business_uuid": self.business_uuid, **fields}
        _resp, body = await self.post("/cuentas-y-cobros", json=payload)
        return self._unwrap(body, context="POST cuentas-y-cobros")

    async def update_cuenta(self, transaction_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        """PUT /cuentas-y-cobros/{id} — edit account fields."""
        payload = {"business_uuid": self.business_uuid, **fields}
        _resp, body = await self.put(f"/cuentas-y-cobros/{transaction_id}", json=payload)
        return self._unwrap(body, context="PUT cuentas-y-cobros/{id}")

    # ── spec 089: official summary, KPIs and global payment ──────────────

    async def get_resumen(
        self,
        *,
        client_name: str | None = None,
        client_phone: str | None = None,
        search: str | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """GET /cuentas-y-cobros/resumen — Amigable's own totals and debtor
        ranking, computed like its dashboard. Returns ``(summary, ranking)``.

        At most one filter: ``client_name`` (partial), ``client_phone`` or
        ``search`` (name, document or phone). The business always comes from the
        connection (requisito 1.5).
        """
        params: dict[str, Any] = {"business_uuid": self.business_uuid}
        for key, value in (
            ("client_name", client_name),
            ("client_phone", client_phone),
            ("search", search),
        ):
            if value:
                params[key] = value
        _resp, body = await self.get("/cuentas-y-cobros/resumen", params=params)
        data = self._unwrap(body, context="GET /cuentas-y-cobros/resumen")
        summary = data.get("summary")
        ranking = data.get("debtors_ranking")
        if not isinstance(summary, dict):
            raise AmigableCobroValidationError("/cuentas-y-cobros/resumen answered without summary")
        rows = [r for r in (ranking or []) if isinstance(r, dict)]
        return summary, rows

    async def get_kpis(self, period: str) -> dict[str, Any]:
        """GET /analytics/kpis — emitted, collected and rate for ``period``."""
        params = {"business_uuid": self.business_uuid, "period": period}
        _resp, body = await self.get("/analytics/kpis", params=params)
        return self._unwrap(body, context="GET /analytics/kpis")

    async def abono_global(
        self,
        *,
        amount: float,
        payment_method: str,
        client_name: str | None = None,
        client_phone: str | None = None,
        client_document: str | None = None,
        payment_date: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """POST /cuentas-y-cobros/abono-global — one payment that Amigable spreads
        over the client's pending accounts, oldest due date first.

        **Never retried** (requisito 6.2): a timeout or a 5xx may hide a payment
        that went through, and a retry would register it twice. A one-shot copy
        of this client sends it with ``max_retries=0``.
        """
        payload: dict[str, Any] = {"business_uuid": self.business_uuid}
        for key, value in (
            ("client_name", client_name),
            ("client_phone", client_phone),
            ("client_document", client_document),
        ):
            if value:
                payload[key] = value
        payload["amount"] = amount
        if payment_date:
            payload["payment_date"] = payment_date
        payload["payment_method"] = payment_method
        if notes:
            payload["notes"] = notes
        once = AmigableCobroClient(
            entity_id=self._entity_id,
            token=self._token,
            business_uuid=self.business_uuid,
            base_url=self.base_url,
            timeout_s=self.timeout_s,
            max_retries=0,
            transport=self._transport,
        )
        _resp, body = await once.post("/cuentas-y-cobros/abono-global", json=payload)
        return self._unwrap(body, context="POST abono-global")


__all__ = ["DEFAULT_BASE_URL", "AmigableCobroClient"]

"""LLM-facing Amigable Cobro tools (``billing.*``).

A tenant's accounts-receivable for the cobranza agent: reads (the official
summary, KPIs, a client's balance, the account listing) and admin writes.

Spec 089: totals never come from adding up listing pages. Amigable sorts the
listing by ``created_at`` and many accounts share midnight, so its pages repeat
some accounts and skip others; the official summary (``/resumen``) is the only
source of totals, and every walk of the listing de-duplicates and says when it
does not add up to the summary.

Credential resolution mirrors the WooCommerce server: read
``tenant_connectors.credentials_ref`` (slug ``amigable_cobro``), fetch the
``tenant_credentials`` row, decrypt the Fernet payload to
``{"entity_id", "token"}``, take ``business_uuid`` (+ optional
``base_url``) from ``endpoint_meta``, and return a ready client.
"""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import math
import re
import time
import unicodedata
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, ClassVar, TypeVar

import structlog
from nexus_api.core.tenant_context import (
    get_current_customer,
    require_current_tenant,
    tenant_scoped_session,
)
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Connector,
    Customer,
    Tenant,
    TenantConnector,
    TenantConnectorStatus,
    TenantCredentials,
)
from sqlalchemy import select, text

from nexus_mcp._connector_access import connection_is_available
from nexus_mcp.base import OutputModel, ToolBase, ToolError, ToolResult
from nexus_mcp.http import HTTPConnectorError, HTTPConnectorUnavailable
from nexus_mcp.servers.amigable_cobro import trace as call_trace
from nexus_mcp.servers.amigable_cobro.client import DEFAULT_BASE_URL, AmigableCobroClient
from nexus_mcp.servers.amigable_cobro.errors import AmigableCobroNotFound
from nexus_mcp.servers.amigable_cobro.schemas import (
    AddChargeInput,
    ApplyDiscountInput,
    ClientBalanceInput,
    ClientBalanceOutput,
    ClientCandidate,
    ClientMatch,
    CollectionKpisInput,
    CollectionKpisOutput,
    CreateAccountInput,
    DebtRecord,
    FindClientInput,
    FindClientOutput,
    GetAccountInput,
    GetAccountOutput,
    GetDebtorByPhoneInput,
    GetDebtorByPhoneOutput,
    GetMyDebtInput,
    GlobalPaymentOutput,
    ListOverdueInput,
    ListOverdueOutput,
    PaymentEntry,
    PortfolioSummaryInput,
    PortfolioSummaryOutput,
    RankingEntry,
    RegisterGlobalPaymentInput,
    RegisterPaymentInput,
    ReminderRecipient,
    SendRemindersInput,
    SendRemindersOutput,
    UpdateAccountInput,
    UpdateStatusInput,
    WriteResultOutput,
)

log = structlog.get_logger(__name__)

_AMIGABLE_SLUG = "amigable_cobro"


# ── credential resolution ────────────────────────────────────────────────


class AmigableCobroNotConfigured(ToolError):
    """No active ``tenant_connectors`` row for Amigable Cobro. Surfaced as
    a clean "connector not connected" message, not a stack trace."""


async def _load_amigable_client(tenant_id: uuid.UUID) -> AmigableCobroClient:
    """Resolve the active Amigable Cobro connector for ``tenant_id``."""
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        row = (
            await session.execute(
                select(TenantConnector, Connector)
                .join(Connector, Connector.id == TenantConnector.connector_id)
                .where(
                    TenantConnector.tenant_id == tenant_id,
                    Connector.slug == _AMIGABLE_SLUG,
                    TenantConnector.status.in_(
                        [
                            TenantConnectorStatus.CONNECTED.value,
                            TenantConnectorStatus.PARTIAL.value,
                        ]
                    ),
                )
            )
        ).first()
        if row is None:
            raise AmigableCobroNotConfigured(
                "Amigable Cobro connector is not connected for this tenant"
            )
        # Spec 060 (5.4): si el partner del cliente perdió el conector, «sin conexión».
        if not await connection_is_available(session, tenant_id, _AMIGABLE_SLUG):
            raise AmigableCobroNotConfigured(
                "Amigable Cobro is not available to this client's partner"
            )
        tc: TenantConnector = row[0]
        cred_ref: dict[str, Any] = tc.credentials_ref or {}
        tenant_credentials_id_raw = cred_ref.get("tenant_credentials_id")
        endpoint_meta = cred_ref.get("endpoint_meta") or {}
        business_uuid = endpoint_meta.get("business_uuid")
        base_url = endpoint_meta.get("base_url") or DEFAULT_BASE_URL
        if not (tenant_credentials_id_raw and business_uuid):
            raise AmigableCobroNotConfigured(
                "Amigable Cobro credentials_ref missing tenant_credentials_id or "
                "endpoint_meta.business_uuid"
            )
        try:
            tenant_credentials_id = uuid.UUID(str(tenant_credentials_id_raw))
        except ValueError as exc:
            raise AmigableCobroNotConfigured(
                "Amigable Cobro credentials_ref.tenant_credentials_id is not a UUID: "
                f"{tenant_credentials_id_raw!r}"
            ) from exc

        creds_row = await session.get(TenantCredentials, tenant_credentials_id)
        if creds_row is None:
            raise AmigableCobroNotConfigured(
                f"tenant_credentials row {tenant_credentials_id} not found"
            )
        try:
            payload = json.loads(bytes(creds_row.encrypted_payload).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise AmigableCobroNotConfigured(
                f"Amigable Cobro credentials payload is not valid JSON: {exc}"
            ) from exc

    entity_id = payload.get("entity_id")
    token = payload.get("token")
    if not (isinstance(entity_id, str) and isinstance(token, str)):
        raise AmigableCobroNotConfigured(
            "Amigable Cobro credentials payload missing entity_id / token"
        )
    return AmigableCobroClient(
        entity_id=entity_id,
        token=token,
        business_uuid=str(business_uuid),
        base_url=str(base_url),
    )


# ── test hook ────────────────────────────────────────────────────────────


_client_override: AmigableCobroClient | None = None


def set_test_client(client: AmigableCobroClient | None) -> None:
    """Bypass credential resolution. Test-only."""
    global _client_override
    _client_override = client


#: ``(key, run) -> (result, replayed)``. ``result`` is ``None`` when an earlier
#: attempt claimed the key and never recorded what happened.
OnceRunner = Callable[
    [str, Callable[[], Awaitable[dict[str, Any]]]],
    Awaitable[tuple[dict[str, Any] | None, bool]],
]
_once_override: OnceRunner | None = None


def set_test_once(runner: OnceRunner | None) -> None:
    """Swap the per-turn «at most once» store for a fake in unit tests."""
    global _once_override
    _once_override = runner


async def _once(
    key: str, run: Callable[[], Awaitable[dict[str, Any]]]
) -> tuple[dict[str, Any] | None, bool]:
    """Run ``run`` at most once per turn for ``key`` (spec 089, D5).

    In a channel turn the key lives in ``turn_effects``; outside one (or outside
    the worker, where there is no turn) it simply runs.
    """
    if _once_override is not None:
        return await _once_override(key, run)
    try:
        from nexus_worker.runtime.turn_effects import claim_key
    except ImportError:  # pragma: no cover - the tools only run in the worker
        return await run(), False
    # The worker is not a dependency of this package: its types arrive as Any.
    claimed: tuple[dict[str, Any] | None, bool] = await claim_key(key, run)
    return claimed


async def _resolve_client(tenant_id: uuid.UUID) -> AmigableCobroClient:
    if _client_override is not None:
        return _client_override
    return await _load_amigable_client(tenant_id)


# ── shaping ──────────────────────────────────────────────────────────────


def _to_record(raw: dict[str, Any]) -> DebtRecord:
    total = float(raw.get("total_amount") or 0)
    paid = float(raw.get("paid_amount") or 0)
    return DebtRecord(
        id=int(raw.get("id") or 0),
        client_name=raw.get("client_name"),
        client_phone=raw.get("client_phone"),
        client_document=raw.get("client_document"),
        total_amount=total,
        paid_amount=paid,
        balance=round(total - paid, 2),
        status=raw.get("status"),
        due_date=raw.get("due_date"),
        created_at=raw.get("created_at"),
    )


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def _phone_matches(a: str | None, b: str | None) -> bool:
    """Compare phones by their last 7+ digits, ignoring prefixes/format."""
    da, db = _digits(a), _digits(b)
    if len(da) < 7 or len(db) < 7:
        return False
    n = min(len(da), len(db), 10)
    return da[-n:] == db[-n:]


# ── spec 089: one walk of the listing, one definition of «pending» ──────

#: Pages of the listing a walk reads at most, whatever the model asks for.
MAX_WALK_PAGES = 40
#: Characters a tool result may take, measured like the runtime measures it
#: (``json.dumps(..., ensure_ascii=False)``) before its 8,000 cap; the envelope
#: around it adds about 100.
OUTPUT_BUDGET = 6000
#: Accounts per page of ``billing.list_overdue``.
LIST_PAGE_SIZE = 20
#: Clients a lookup returns at most.
MAX_CLIENT_MATCHES = 20

_CLOSED_STATUSES = frozenset({"PAID", "CANCELLED"})


def is_pending(record: DebtRecord) -> bool:
    """The one definition of a pending account (spec 089, D3): money still owed
    and not closed. OVERDUE is pending. If Amigable's summary counts otherwise,
    this is the only place to change."""
    return (record.status or "").upper() not in _CLOSED_STATUSES and record.balance > 0


def completeness(found: int, expected: int | None, *, reached_end: bool) -> bool | None:
    """Whether a walk adds up to the summary: ``None`` if the summary could not
    be read, ``False`` if the walk stopped early or the counts differ."""
    if expected is None:
        return None
    return reached_end and found == expected


@dataclass(frozen=True)
class AccountWalk:
    records: list[DebtRecord]
    pages_read: int
    last_page: int
    reached_end: bool
    repeats: int


async def walk_accounts(client: AmigableCobroClient, max_pages: int) -> AccountWalk:
    """Read the listing page by page and return each account once (requisito 3.1).

    Amigable's order is unstable, so the same account can come back on two
    pages; the first one seen wins. ``reached_end`` is ``False`` when the walk
    stopped at its cap before ``last_page``.
    """
    cap = max(1, min(max_pages, MAX_WALK_PAGES))
    seen: dict[int, DebtRecord] = {}
    repeats = 0
    page = 1
    last = 1
    reached_end = False
    while page <= cap:
        raw, meta = await client.list_cuentas(page=page)
        for r in raw:
            record = _to_record(r)
            if record.id in seen:
                repeats += 1
                continue
            seen[record.id] = record
        last = int(meta.get("last_page") or page)
        if page >= last:
            reached_end = True
            break
        page += 1
    call_trace.note(
        walk_pages=min(page, cap),
        walk_last_page=last,
        walk_reached_end=reached_end,
        walk_repeats=repeats,
        walk_unique=len(seen),
    )
    return AccountWalk(
        records=list(seen.values()),
        pages_read=min(page, cap),
        last_page=last,
        reached_end=reached_end,
        repeats=repeats,
    )


async def _expected_pending(client: AmigableCobroClient) -> int | None:
    """Pending accounts according to Amigable's summary; ``None`` if it fails."""
    try:
        summary, _ranking = await client.get_resumen()
    except HTTPConnectorError as exc:
        log.warning("amigable_cobro.summary_unavailable", error_kind=type(exc).__name__)
        call_trace.note(summary_unavailable=True)
        return None
    return int(summary.get("pending_accounts_count") or 0)


def _norm_doc(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


async def _resolve_clients(
    client: AmigableCobroClient,
    *,
    name: str | None = None,
    phone: str | None = None,
    document: str | None = None,
) -> list[dict[str, Any]]:
    """The summary's debtors that match one criterion, each one apart
    (requisitos 2.1 y 2.2). A phone matches by its last digits whatever its
    format; a document must match exactly.

    Amendment of 2026-12-03 (requisito 2.4): a phone or a document is looked up
    in the unfiltered ranking when it carries every debtor, so the answer does not
    depend on how Amigable compares formats. Otherwise, Amigable's filter, and
    what it returns is compared the same way. A name keeps Amigable's partial match.
    """
    if name:
        _summary, rows = await client.get_resumen(client_name=name)
        call_trace.note(resolved_by="name", match_count=len(rows))
        return rows
    if not (phone or document):
        return []

    def matches(row: dict[str, Any]) -> bool:
        if phone:
            return _phone_matches(row.get("client_phone"), phone)
        want = _norm_doc(document)
        return bool(want) and _norm_doc(row.get("client_document")) == want

    summary, ranking = await client.get_resumen()
    debtors = int(summary.get("debtors_count") or 0)
    call_trace.note(ranking_rows=len(ranking), debtors_count=debtors)
    if len(ranking) >= debtors:
        rows = [r for r in ranking if matches(r)]
        call_trace.note(resolved_by="ranking", match_count=len(rows))
        return rows
    if phone:
        _summary, filtered = await client.get_resumen(client_phone=phone)
    else:
        _summary, filtered = await client.get_resumen(search=document)
    rows = [r for r in filtered if matches(r)]
    call_trace.note(resolved_by="filter", match_count=len(rows))
    return rows


def _money(value: Any) -> float:
    return round(float(value or 0), 2)


def _num(value: Any) -> float:
    """A figure from Amigable, as it came."""
    return float(value or 0)


def _size(model: OutputModel) -> int:
    return len(json.dumps(model.model_dump(mode="json"), ensure_ascii=False))


_M = TypeVar("_M", bound=OutputModel)


def _fit(build: Callable[[int], _M], wanted: int) -> _M:
    """The largest ``build(n)`` with ``n <= wanted`` that fits the budget."""
    n = wanted
    out = build(n)
    while n > 0 and _size(out) > OUTPUT_BUDGET:
        n -= 1
        out = build(n)
    return out


# ── concurrency: per-account advisory lock ───────────────────────────────
#
# The Amigable Cobro API is last-write-wins; when several admins text about
# the SAME account at once (add a charge, register a payment…), the agent
# would read-modify-write on stale data and clobber each other. We serialize
# writes to one account with a Postgres transaction-scoped advisory lock
# keyed by (tenant, account id). It auto-releases when the short lock
# transaction commits. Writes to different accounts never block each other.


def _lock_key(tenant_id: uuid.UUID, transaction_id: int) -> int:
    digest = hashlib.blake2b(f"{tenant_id}:{transaction_id}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


@asynccontextmanager
async def _account_lock(tenant_id: uuid.UUID, transaction_id: int) -> AsyncIterator[None]:
    """Serialize concurrent billing writes to one account across turns."""
    if _client_override is not None:  # unit tests bypass the DB
        yield
        return
    sm = get_sessionmaker()
    key = _lock_key(tenant_id, transaction_id)
    # ``tenant_scoped_session`` already opens the transaction; take the
    # xact-scoped advisory lock inside it (released when it commits on exit).
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})
        yield


# ── dedup: find an existing client before creating a new account ──────────


def _norm_name(value: str | None) -> str:
    """Lowercase, strip accents + non-alphanumerics for fuzzy name compare."""
    if not value:
        return ""
    nfkd = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", ascii_only.lower()).strip()


def _token_matches(token: str, pool: set[str]) -> bool:
    """A name token matches a token in ``pool`` exactly or via a small typo."""
    return any(token == p or difflib.SequenceMatcher(None, token, p).ratio() >= 0.85 for p in pool)


def _name_matches(a: str | None, b: str | None) -> bool:
    """Match names tolerating partial names ("Leo" vs "Leo Morales Prueba") and
    typos ("jhonny" vs "johnny"). One name's tokens being a (fuzzy) subset of
    the other's counts as a match — the admin disambiguates."""
    na, nb = _norm_name(a), _norm_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ta, tb = set(na.split()), set(nb.split())
    if not ta or not tb:
        return False
    shorter, longer = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    # Every token of the shorter name matches some token of the longer one.
    if all(_token_matches(t, longer) for t in shorter):
        return True
    # Whole-string fuzzy as a fallback (handles token order / minor edits).
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.85


async def _find_existing_client(
    client: AmigableCobroClient,
    *,
    name: str | None,
    phone: str | None,
    document: str | None,
    max_pages: int,
) -> tuple[list[DebtRecord], AccountWalk]:
    """Walk the accounts and return those that likely belong to the same client,
    matching by phone (last digits), document (normalized) or fuzzy name."""
    doc = _norm_name(document)
    walk = await walk_accounts(client, max_pages)
    matches = [
        r
        for r in walk.records
        if (phone and _phone_matches(r.client_phone, phone))
        or (doc and _norm_name(r.client_document) == doc)
        or (name and _name_matches(r.client_name, name))
    ]
    return matches, walk


async def _listing_complete(client: AmigableCobroClient, walk: AccountWalk) -> bool | None:
    found = sum(1 for r in walk.records if is_pending(r))
    expected = await _expected_pending(client)
    complete = completeness(found, expected, reached_end=walk.reached_end)
    call_trace.note(accounts_found=found, accounts_expected=expected, accounts_complete=complete)
    return complete


def _log_call(
    tool: str,
    tenant_id: uuid.UUID,
    trace: call_trace.CallTrace,
    error: str | None,
    started: float,
) -> None:
    """Write the call's single line (requisitos 7.1 to 7.5). Only counts, booleans,
    enums, the host and class names: never a name, phone, document or amount."""
    outcome = trace.outcome or "ok"
    fields: dict[str, Any] = {
        "tool": tool,
        "tenant_id": str(tenant_id),
        "outcome": outcome,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "host": trace.host,
        "requests": dict(trace.requests),
        **trace.facts,
    }
    if error is not None:
        fields["error_kind"] = error
    if trace.network_error is not None:
        fields["network_error"] = trace.network_error
    if trace.http_status is not None:
        fields["http_status"] = trace.http_status
    if outcome in call_trace.WARNING_OUTCOMES:
        log.warning("amigable_cobro.call", **fields)
    else:
        log.info("amigable_cobro.call", **fields)


# ── tools ────────────────────────────────────────────────────────────────


class _AmigableTool(ToolBase):
    """Shared client resolution for every billing.* tool."""

    # Read-only lookups: no side effect to block, so the QA Playground
    # (dry_run) executes them for real. Reading a debtor's balance is
    # idempotent and is exactly what the operator needs to preview.
    side_effects: ClassVar[tuple[str, ...]] = ()

    async def _client(self) -> AmigableCobroClient:
        return await _resolve_client(require_current_tenant())

    async def invoke(self, args: dict[str, Any]) -> ToolResult:
        """The registry's entry point, with one ``amigable_cobro.call`` line per
        call, good or bad (spec 089, requisito 7)."""
        tenant_id = require_current_tenant()
        started = time.perf_counter()
        with call_trace.opened() as trace:
            error: str | None = None
            try:
                return await super().invoke(args)
            except asyncio.CancelledError:
                # The turn was cut (turn timeout, worker shutdown) mid-call: the
                # call never finished, whatever it had found so far.
                error = "CancelledError"
                trace.outcome = "cancelled"
                raise
            except BaseException as exc:
                error = type(exc).__name__
                if trace.outcome is None:
                    trace.outcome = "error"
                raise
            finally:
                _log_call(self.name, tenant_id, trace, error, started)


class ListOverdue(_AmigableTool):
    name = "billing.list_overdue"
    description = (
        "Lista las cuentas por cobrar de Amigable Cobro una a una, en páginas de 20 "
        "sin repetidas (vencimiento, luego id). Por defecto, solo las pendientes: "
        "con saldo y sin estar PAID ni CANCELLED; las vencidas entran. Sirve para "
        "ver cuentas sueltas, nunca para dar un total: los totales salen de "
        "billing.portfolio_summary. Si `complete` es false, el listado de Amigable "
        "puede estar incompleto."
    )
    input_model = ListOverdueInput
    output_model = ListOverdueOutput

    async def run(self, payload: ListOverdueInput) -> ListOverdueOutput:  # type: ignore[override]
        client = await self._client()
        walk = await walk_accounts(client, MAX_WALK_PAGES)
        records = walk.records
        if payload.only_with_balance:
            records = [r for r in records if is_pending(r)]
        if payload.status:
            want = payload.status.strip().lower()
            records = [r for r in records if (r.status or "").lower() == want]
        records = sorted(records, key=lambda r: (r.due_date or "9999-12-31", r.id))
        total = len(records)
        last = max(1, math.ceil(total / LIST_PAGE_SIZE))
        start = (payload.page - 1) * LIST_PAGE_SIZE
        items = records[start : start + LIST_PAGE_SIZE]

        expected: int | None = None
        complete: bool | None = None
        note: str | None = None
        if payload.only_with_balance and not payload.status:
            expected = await _expected_pending(client)
            complete = completeness(total, expected, reached_end=walk.reached_end)
            call_trace.note(
                accounts_found=total, accounts_expected=expected, accounts_complete=complete
            )
            if complete is False:
                call_trace.set_outcome("incomplete")
            elif complete is None:
                call_trace.set_outcome("unverified")
            if complete is False:
                note = (
                    f"El listado de Amigable no cuadra con su resumen ({total} cuentas "
                    f"pendientes encontradas de {expected}): puede estar incompleto. No des "
                    "por hecho que un cliente no existe. Los totales salen de "
                    "billing.portfolio_summary."
                )
            elif complete is None:
                note = (
                    "No pude comprobar si el listado está completo: el resumen de Amigable "
                    "no respondió. No des cifras totales sumando este listado."
                )
        elif not walk.reached_end:
            call_trace.set_outcome("incomplete")
            note = "El listado de Amigable es más largo de lo que recorro: puede estar incompleto."
        return ListOverdueOutput(
            total=total,
            page_count=len(items),
            page_balance=round(sum(r.balance for r in items), 2),
            current_page=payload.page,
            last_page=last,
            has_more=payload.page < last,
            expected_pending=expected,
            complete=complete,
            note=note,
            items=items,
        )


async def _debtor_by_phone(
    client: AmigableCobroClient, phone: str, max_pages: int
) -> GetDebtorByPhoneOutput:
    """The balance from the summary (requisito 2.3); the accounts, for their due
    dates, from a walk that says whether it adds up. Without the summary there
    is no balance: the error goes up rather than a sum of the listing."""
    rows = await _resolve_clients(client, phone=phone)
    walk = await walk_accounts(client, max_pages)
    debts = [r for r in walk.records if _phone_matches(r.client_phone, phone)]
    expected = sum(int(r.get("pending_accounts_count") or 0) for r in rows)
    found_pending = sum(1 for d in debts if is_pending(d))
    complete = completeness(found_pending, expected, reached_end=walk.reached_end)
    call_trace.note(
        accounts_found=found_pending, accounts_expected=expected, accounts_complete=complete
    )
    if not rows and found_pending:
        # Amendment 2.5: the summary has no debtor with this phone but the listing
        # has pending accounts for it. A 0 here would be a lie.
        call_trace.set_outcome("balance_unknown")
        raise ToolError(
            "El resumen de Amigable no trae a este deudor, pero su listado tiene "
            "cuentas pendientes con ese teléfono: no sé su saldo ahora. No des ninguna "
            "cifra; di que no pudiste comprobar su saldo en este momento."
        )
    if not rows and not debts:
        call_trace.set_outcome("no_match")
    elif complete is False:
        call_trace.set_outcome("incomplete")
    return GetDebtorByPhoneOutput(
        found=bool(rows) or bool(debts),
        total_balance=round(sum(_money(r.get("total_pending_debt")) for r in rows), 2),
        pending_accounts_count=expected,
        total_emitted=round(sum(_money(r.get("total_emitted")) for r in rows), 2),
        total_paid=round(sum(_money(r.get("total_paid")) for r in rows), 2),
        accounts_complete=complete,
        debts=debts,
    )


class GetDebtorByPhone(_AmigableTool):
    name = "billing.get_debtor_by_phone"
    description = (
        "Look up a debtor's accounts-receivable by phone number. Use when a "
        "customer replies to a reminder so you can confirm their real pending "
        "balance, status and due date before answering. The balance comes from "
        "Amigable's official summary; the accounts, matched by the last digits of "
        "the number (tolerating +58 / leading 0 / formatting), come with "
        "`accounts_complete` saying whether the listing added up."
    )
    input_model = GetDebtorByPhoneInput
    output_model = GetDebtorByPhoneOutput

    async def run(self, payload: GetDebtorByPhoneInput) -> GetDebtorByPhoneOutput:  # type: ignore[override]
        client = await self._client()
        return await _debtor_by_phone(client, payload.phone, payload.max_pages)


class GetMyDebt(_AmigableTool):
    name = "billing.get_my_debt"
    description = (
        "Consulta el saldo del DEUDOR ACTUAL — el cliente de ESTA conversación. "
        "No recibe teléfono: usa la identidad del chat, así nunca puede consultar "
        "la deuda de otra persona. Úsala cuando el cliente pregunta cuánto debe o "
        "antes de hablar de montos con él."
    )
    input_model = GetMyDebtInput
    output_model = GetDebtorByPhoneOutput

    async def run(self, payload: GetMyDebtInput) -> GetDebtorByPhoneOutput:  # type: ignore[override]
        customer_id = get_current_customer()
        if customer_id is None:
            return GetDebtorByPhoneOutput(found=False, debts=[], total_balance=0.0)
        sm = get_sessionmaker()
        async with sm() as session, tenant_scoped_session(session, require_current_tenant()):
            customer = await session.get(Customer, customer_id)
            phone = customer.identifier if customer else None
        if not phone:
            return GetDebtorByPhoneOutput(found=False, debts=[], total_balance=0.0)
        client = await self._client()
        return await _debtor_by_phone(client, phone, payload.max_pages)


class GetAccount(_AmigableTool):
    name = "billing.get_account"
    description = (
        "Consulta UNA cuenta por cobrar por su ID, incluyendo el historial "
        "completo de abonos (payments). Úsala antes de registrar un pago o "
        "modificar una cuenta, para confirmar con el admin sobre datos reales."
    )
    input_model = GetAccountInput
    output_model = GetAccountOutput

    async def run(self, payload: GetAccountInput) -> GetAccountOutput:  # type: ignore[override]
        client = await self._client()
        try:
            raw = await client.get_cuenta(payload.transaction_id)
        except AmigableCobroNotFound:
            return GetAccountOutput(found=False, account=None, payments=[])
        payments = [
            PaymentEntry(
                id=p.get("id"),
                amount=float(p.get("amount") or 0),
                payment_date=p.get("payment_date"),
                payment_method=p.get("payment_method"),
                reference=p.get("reference"),
                notes=p.get("notes"),
            )
            for p in (raw.get("payments") or [])
            if isinstance(p, dict)
        ]
        return GetAccountOutput(found=True, account=_to_record(raw), payments=payments)


# ── write tools (admin-only agent) ───────────────────────────────────────
#
# These mutate real data in Amigable Cobro. They declare
# ``side_effects=("mutates_db",)`` so the QA Playground (dry_run)
# intercepts them — the operator sees WHAT would have been written
# without touching production data. The agent's system prompt requires
# an explicit admin confirmation before calling any of these.


class _AmigableWriteTool(_AmigableTool):
    side_effects: ClassVar[tuple[str, ...]] = ("mutates_db",)

    @staticmethod
    def _shape(raw: dict[str, Any], default_msg: str) -> WriteResultOutput:
        """Map the API's write response into WriteResultOutput.

        ``_unwrap`` returns either the refreshed account object or the
        flat ``{"success": ..., "message": ...}`` envelope.
        """
        account = _to_record(raw) if raw.get("id") and raw.get("total_amount") is not None else None
        message = str(raw.get("message") or default_msg)
        ok = bool(raw.get("success", True))
        return WriteResultOutput(ok=ok, message=message, account=account)


class RegisterPayment(_AmigableWriteTool):
    name = "billing.register_payment"
    description = (
        "Registra un abono (pago parcial o total) en una cuenta por cobrar de "
        "Amigable Cobro. La plataforma actualiza el monto pagado y marca PAID "
        "automáticamente si el saldo llega a cero. SOLO llamar después de que "
        "el administrador confirme explícitamente monto y cuenta."
    )
    input_model = RegisterPaymentInput
    output_model = WriteResultOutput

    async def run(self, payload: RegisterPaymentInput) -> WriteResultOutput:  # type: ignore[override]
        tenant_id = require_current_tenant()
        client = await self._client()
        async with _account_lock(tenant_id, payload.transaction_id):
            raw = await client.register_payment(
                payload.transaction_id,
                amount=payload.amount,
                payment_method=payload.payment_method,
                reference=payload.reference,
                notes=payload.notes,
            )
        return self._shape(raw, "Abono registrado")


class AddCharge(_AmigableWriteTool):
    name = "billing.add_charge"
    description = (
        "SUMA un cargo/anexo al monto total de una cuenta (aumenta la deuda) de "
        "forma segura: re-lee el total actual y le suma el monto, serializado por "
        "cuenta para no pisar cambios concurrentes de otros admins. USA ESTA para "
        "'agregar deuda / anexar un monto', NUNCA update_account para eso. SOLO "
        "tras confirmación explícita del admin (cuenta + monto a sumar)."
    )
    input_model = AddChargeInput
    output_model = WriteResultOutput

    async def run(self, payload: AddChargeInput) -> WriteResultOutput:  # type: ignore[override]
        tenant_id = require_current_tenant()
        client = await self._client()
        async with _account_lock(tenant_id, payload.transaction_id):
            try:
                current = await client.get_cuenta(payload.transaction_id)
            except AmigableCobroNotFound:
                return WriteResultOutput(
                    ok=False,
                    message=f"No existe la cuenta {payload.transaction_id}.",
                    account=None,
                )
            base_total = float(current.get("total_amount") or 0)
            new_total = round(base_total + payload.amount, 2)
            # Only send total_amount (the proven update shape). The lock +
            # fresh read is what prevents the lost-update corruption.
            raw = await client.update_cuenta(payload.transaction_id, {"total_amount": new_total})
        return self._shape(raw, f"Cargo de {payload.amount} agregado. Nuevo total: {new_total}")


class UpdateStatus(_AmigableWriteTool):
    name = "billing.update_status"
    description = (
        "Cambia manualmente el estado de una cuenta por cobrar: PENDING, PAID, "
        "OVERDUE o CANCELLED. Ej.: marcar PAID si se cobró en efectivo fuera del "
        "sistema, o CANCELLED para anularla. SOLO tras confirmación del admin."
    )
    input_model = UpdateStatusInput
    output_model = WriteResultOutput

    async def run(self, payload: UpdateStatusInput) -> WriteResultOutput:  # type: ignore[override]
        tenant_id = require_current_tenant()
        client = await self._client()
        async with _account_lock(tenant_id, payload.transaction_id):
            raw = await client.update_status(payload.transaction_id, status=payload.status)
        return self._shape(raw, f"Estado actualizado a {payload.status}")


class ApplyDiscount(_AmigableWriteTool):
    name = "billing.apply_discount"
    description = (
        "Aplica un descuento porcentual sobre el saldo pendiente de una o varias "
        "cuentas. Si el saldo queda en cero la cuenta pasa a PAID automáticamente. "
        "SOLO tras confirmación explícita del admin (cuentas + porcentaje)."
    )
    input_model = ApplyDiscountInput
    output_model = WriteResultOutput

    async def run(self, payload: ApplyDiscountInput) -> WriteResultOutput:  # type: ignore[override]
        client = await self._client()
        raw = await client.apply_discount(payload.transaction_ids, percentage=payload.percentage)
        return self._shape(raw, "Descuento aplicado")


class CreateAccount(_AmigableWriteTool):
    name = "billing.create_account"
    description = (
        "Crea una nueva cuenta por cobrar (deuda) en Amigable Cobro, con estado "
        "inicial PENDING y monto pagado en cero. SOLO tras confirmación del admin "
        "con nombre del deudor y monto. Si el listado de Amigable está incompleto y "
        "no encuentra al cliente, no crea nada y pide confirmar con force."
    )
    input_model = CreateAccountInput
    output_model = WriteResultOutput

    async def run(self, payload: CreateAccountInput) -> WriteResultOutput:  # type: ignore[override]
        client = await self._client()
        # Anti-duplicate guard: unless the admin forced it, refuse to create a
        # client that already exists (same phone / document / fuzzy name) and
        # return the match so the agent can ask the admin.
        listing_complete: bool | None = None
        if not payload.force:
            dupes, walk = await _find_existing_client(
                client,
                name=payload.client_name,
                phone=payload.client_phone,
                document=payload.client_document,
                max_pages=MAX_WALK_PAGES,
            )
            if dupes:
                call_trace.note(duplicates=len(dupes))
                call_trace.set_outcome("ambiguous")
                d = dupes[0]
                return WriteResultOutput(
                    ok=False,
                    message=(
                        f"Posible duplicado: ya existe '{d.client_name}' "
                        f"(cuenta ID {d.id}, saldo {d.balance}). ¿Usas esa cuenta o "
                        f"es otra persona? Para crear igual, confirma con force."
                    ),
                    account=d,
                )
            # Spec 089 (3.4): no match in a listing that does not add up is not
            # proof that the client is new. Ask instead of creating.
            listing_complete = await _listing_complete(client, walk)
            if listing_complete is False:
                call_trace.set_outcome("incomplete")
                return WriteResultOutput(
                    ok=False,
                    message=(
                        "No lo encontré, pero el listado de Amigable puede estar incompleto: "
                        "pregunta al admin si ese cliente ya existe. Para crearla igual, "
                        "confirma con force."
                    ),
                    listing_complete=False,
                    account=None,
                )
        fields: dict[str, Any] = {
            "client_name": payload.client_name,
            "total_amount": payload.total_amount,
        }
        if payload.client_phone:
            fields["client_phone"] = payload.client_phone
        if payload.client_document:
            fields["client_document"] = payload.client_document
        fields["due_date"] = payload.due_date
        raw = await client.create_cuenta(fields)
        return self._shape(raw, "Cuenta creada").model_copy(
            update={"listing_complete": listing_complete}
        )


class FindClient(_AmigableTool):
    name = "billing.find_client"
    description = (
        "Busca si un cliente YA existe en Amigable Cobro por nombre, teléfono o "
        "documento (tolera errores de tipeo en el nombre). Úsala ANTES de crear "
        "una cuenta nueva para no duplicar clientes. Si `listing_complete` es false, "
        "el listado de Amigable no cuadra con su resumen: no encontrarlo no prueba "
        "que no exista. Para saber cuánto debe alguien, billing.client_balance."
    )
    input_model = FindClientInput
    output_model = FindClientOutput

    async def run(self, payload: FindClientInput) -> FindClientOutput:  # type: ignore[override]
        client = await self._client()
        matches, walk = await _find_existing_client(
            client,
            name=payload.name,
            phone=payload.phone,
            document=payload.document,
            max_pages=payload.max_pages,
        )
        complete = await _listing_complete(client, walk)
        call_trace.note(match_count=len(matches))
        if complete is False:
            call_trace.set_outcome("incomplete")
        return FindClientOutput(found=bool(matches), listing_complete=complete, matches=matches)


class UpdateAccount(_AmigableWriteTool):
    name = "billing.update_account"
    description = (
        "Actualiza los datos de una cuenta por cobrar existente (nombre, teléfono, "
        "documento, monto total, vencimiento o estado). SOLO tras confirmación del "
        "admin, y solo los campos que pidió cambiar."
    )
    input_model = UpdateAccountInput
    output_model = WriteResultOutput

    async def run(self, payload: UpdateAccountInput) -> WriteResultOutput:  # type: ignore[override]
        tenant_id = require_current_tenant()
        client = await self._client()
        fields = {
            k: v
            for k, v in {
                "client_name": payload.client_name,
                "client_phone": payload.client_phone,
                "client_document": payload.client_document,
                "total_amount": payload.total_amount,
                "due_date": payload.due_date,
                "status": payload.status,
            }.items()
            if v is not None
        }
        async with _account_lock(tenant_id, payload.transaction_id):
            raw = await client.update_cuenta(payload.transaction_id, fields)
        return self._shape(raw, "Cuenta actualizada")


_REMINDER_STATUS_MESSAGE: dict[str, str] = {
    "no_connector": "No pude enviar: este negocio no tiene el conector de Amigable Cobro conectado.",
    "no_channel": "No pude enviar: este negocio aún no tiene una línea de WhatsApp activa.",
    "templates_not_approved": (
        "No pude enviar: las plantillas de recordatorio todavía no están aprobadas por Meta."
    ),
    "no_due_accounts": "No hay cuentas con recordatorio pendiente para hoy — no se envió ninguno.",
    "not_confirmed": "No se enviaron recordatorios: falta la confirmación explícita del admin.",
    # The business has more than one active WhatsApp number and none is
    # marked as the notifications line. We refuse rather than pick one:
    # sending a debt reminder from the line the owner administers on is not
    # something a retry can undo.
    "channel_role_unassigned": (
        "No pude enviar: este negocio tiene más de una línea de WhatsApp activa y ninguna "
        "está marcada como línea de notificaciones. Hay que asignarla en el panel antes "
        "de enviar."
    ),
    "channel_not_available": (
        "No pude enviar: la línea de WhatsApp indicada no está activa para este negocio."
    ),
}


async def _tenant_name(tenant_id: uuid.UUID) -> str:
    sm = get_sessionmaker()
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        tenant = await session.get(Tenant, tenant_id)
        return tenant.name if tenant else ""


class SendReminders(_AmigableTool):
    name = "billing.send_reminders"
    description = (
        "Envía AHORA los recordatorios de vencimiento a los DEUDORES del negocio "
        "(vence hoy, vence en 1-3 días, o lleva 7+ días vencida). El sistema ya hace "
        "este barrido solo una vez al día; esta herramienta es el adelanto manual, "
        "para cuando el admin no quiere esperar al barrido. Úsala SOLO si un admin te "
        "lo pide explícitamente, y con confirm=true únicamente después de que "
        "confirme. Es idempotente: un recordatorio ya enviado para esa cuenta, etapa "
        "y fecha de vencimiento no se reenvía, así que no duplica lo que ya mandó el "
        "barrido automático."
    )
    input_model = SendRemindersInput
    output_model = SendRemindersOutput
    # Encola mensajes salientes reales → efecto de lado (interceptado en QA dry_run).
    side_effects: ClassVar[tuple[str, ...]] = ("mutates_db",)

    async def run(self, payload: SendRemindersInput) -> SendRemindersOutput:  # type: ignore[override]
        if not payload.confirm:
            return SendRemindersOutput(
                status="not_confirmed",
                queued=0,
                recipients=[],
                message=_REMINDER_STATUS_MESSAGE["not_confirmed"],
            )
        tenant_id = require_current_tenant()
        tenant_name = await _tenant_name(tenant_id)
        # Lazy import: the reminder engine lives in the worker package.
        from nexus_worker.streams.cobranza_reminder_cron import send_due_reminders_for_tenant

        result = await send_due_reminders_for_tenant(tenant_id, tenant_name)
        recipients = [ReminderRecipient(**r) for r in result.get("recipients", [])]
        queued = int(result.get("queued") or 0)
        deferred = int(result.get("deferred") or 0)
        status = str(result.get("status") or "ok")
        if status == "ok":
            message = f"Encolé {queued} recordatorio(s) de vencimiento."
        else:
            message = _REMINDER_STATUS_MESSAGE.get(status, "No se enviaron recordatorios.")
        if deferred:
            # Say it out loud. A cap that goes unmentioned reads to the admin
            # as "that was everybody".
            message += (
                f" Quedaron {deferred} fuera por el tope de este envío; "
                "salen en el barrido siguiente."
            )
        return SendRemindersOutput(
            status=status,
            queued=queued,
            deferred=deferred,
            recipients=recipients,
            message=message,
        )


# ── spec 089: the official figures ──────────────────────────────────────


class PortfolioSummary(_AmigableTool):
    name = "billing.portfolio_summary"
    description = (
        "Totales oficiales de la cartera en Amigable Cobro, en este momento: deuda "
        "pendiente, cuentas pendientes, deudores, total emitido, total cobrado y tasa "
        "de cobro, más el ranking de quién debe más (de mayor a menor). Úsala para "
        "CUALQUIER total de la cartera o «quién me debe más»: nunca sumes "
        "billing.list_overdue. Si el ranking viene recortado, `note` dice cuántos de cuántos."
    )
    input_model = PortfolioSummaryInput
    output_model = PortfolioSummaryOutput

    async def run(self, payload: PortfolioSummaryInput) -> PortfolioSummaryOutput:  # type: ignore[override]
        client = await self._client()
        summary, rows = await client.get_resumen()
        call_trace.note(
            ranking_rows=len(rows), debtors_count=int(summary.get("debtors_count") or 0)
        )
        ranking = [
            RankingEntry(
                rank=int(r.get("rank") or i),
                client_name=r.get("client_name"),
                total_pending_debt=_num(r.get("total_pending_debt")),
                total_emitted=_num(r.get("total_emitted")),
                total_paid=_num(r.get("total_paid")),
                pending_accounts_count=int(r.get("pending_accounts_count") or 0),
            )
            for i, r in enumerate(rows, start=1)
        ]
        total = len(ranking)

        def build(n: int) -> PortfolioSummaryOutput:
            return PortfolioSummaryOutput(
                total_pending_debt=_num(summary.get("total_pending_debt")),
                pending_accounts_count=int(summary.get("pending_accounts_count") or 0),
                debtors_count=int(summary.get("debtors_count") or 0),
                total_emitted=_num(summary.get("total_emitted")),
                total_collected=_num(summary.get("total_collected")),
                collection_rate=_num(summary.get("collection_rate")),
                ranking_returned=n,
                ranking_total=total,
                note=(
                    None
                    if n >= total
                    else (
                        f"Ranking recortado: muestro {n} de {total} deudores, de mayor a "
                        "menor deuda. Los totales son de toda la cartera."
                    )
                ),
                ranking=ranking[:n],
            )

        return _fit(build, min(payload.ranking_limit, total))


class CollectionKpis(_AmigableTool):
    name = "billing.collection_kpis"
    description = (
        "Indicadores de Amigable Cobro para un periodo: emitido (facturado), cobrado, "
        "tasa de cobro, cuentas activas y pagadas. Periodos: today, this_week, "
        "this_month, this_year, all_time; no hay otros. Si te piden otro periodo (un "
        "mes concreto, el año pasado), di cuáles hay y no calcules. Su total_pending "
        "es del periodo: el pendiente de la cartera sale de billing.portfolio_summary."
    )
    input_model = CollectionKpisInput
    output_model = CollectionKpisOutput

    async def run(self, payload: CollectionKpisInput) -> CollectionKpisOutput:  # type: ignore[override]
        client = await self._client()
        call_trace.note(period=payload.period)
        raw = await client.get_kpis(payload.period)
        return CollectionKpisOutput(
            period=payload.period,
            total_emitted=_num(raw.get("total_emitted")),
            total_collected=_num(raw.get("total_collected")),
            total_pending=_num(raw.get("total_pending")),
            collection_rate=_num(raw.get("collection_rate")),
            active_accounts=int(raw.get("active_accounts") or 0),
            paid_accounts=int(raw.get("paid_accounts") or 0),
        )


class ClientBalance(_AmigableTool):
    name = "billing.client_balance"
    description = (
        "Lo que debe un cliente según Amigable Cobro, buscándolo por UNO de: nombre "
        "(o parte), teléfono (cualquier formato) o cédula/RIF. Si coinciden varios, "
        "vienen por separado: nunca los sumes; pregunta al admin cuál es. Solo salen "
        "clientes con deuda pendiente."
    )
    input_model = ClientBalanceInput
    output_model = ClientBalanceOutput

    async def run(self, payload: ClientBalanceInput) -> ClientBalanceOutput:  # type: ignore[override]
        client = await self._client()
        rows = await _resolve_clients(
            client, name=payload.name, phone=payload.phone, document=payload.document
        )
        matches = [
            ClientMatch(
                client_name=r.get("client_name"),
                client_phone=r.get("client_phone"),
                client_document=r.get("client_document"),
                total_pending_debt=_num(r.get("total_pending_debt")),
                total_emitted=_num(r.get("total_emitted")),
                total_paid=_num(r.get("total_paid")),
                pending_accounts_count=int(r.get("pending_accounts_count") or 0),
            )
            for r in rows
        ]
        count = len(matches)
        if count == 0:
            call_trace.set_outcome("no_match")
        elif count > 1:
            call_trace.set_outcome("ambiguous")

        def build(n: int) -> ClientBalanceOutput:
            note: str | None = None
            if count == 0:
                note = (
                    "Ningún cliente con deuda pendiente coincide: puede que no deba nada "
                    "o que el dato no sea el que tiene Amigable."
                )
            elif count > 1:
                note = "Varios clientes coinciden: son personas distintas, no los sumes."
                if n < count:
                    note += f" Muestro {n} de {count}."
            return ClientBalanceOutput(match_count=count, note=note, matches=matches[:n])

        return _fit(build, min(count, MAX_CLIENT_MATCHES))


def _payment_identifier(row: dict[str, Any]) -> dict[str, str]:
    """The most precise identifier Amigable has for this client (research D6):
    document, else phone, else the exact name from its own summary."""
    for field in ("client_document", "client_phone", "client_name"):
        value = row.get(field)
        if value:
            return {field: str(value)}
    return {}


_PAYMENT_UNCERTAIN = (
    "Amigable no contestó y puede que se haya registrado. No lo repitas: pide al admin "
    "que lo compruebe en Amigable antes de volver a intentarlo."
)


class RegisterGlobalPayment(_AmigableWriteTool):
    name = "billing.register_global_payment"
    description = (
        "Registra un abono a un cliente en Amigable Cobro y Amigable lo reparte solo "
        "entre sus cuentas pendientes. Identifica al cliente por UNO de: nombre, "
        "teléfono o cédula/RIF. Si coinciden varios no registra nada y devuelve los "
        "candidatos: pregunta cuál. SOLO después de que el admin confirme cliente, "
        "monto y método de pago. Si sobra dinero, `leftover_unapplied` dice cuánto: "
        "díselo al admin. Si el mensaje dice que puede que se haya registrado, NO lo "
        "repitas."
    )
    input_model = RegisterGlobalPaymentInput
    output_model = GlobalPaymentOutput

    async def run(self, payload: RegisterGlobalPaymentInput) -> GlobalPaymentOutput:  # type: ignore[override]
        client = await self._client()
        rows = await _resolve_clients(
            client, name=payload.name, phone=payload.phone, document=payload.document
        )
        if not rows:
            call_trace.set_outcome("no_match")
            return GlobalPaymentOutput(
                ok=False,
                message=(
                    "No encontré ningún cliente con deuda pendiente con ese dato: no "
                    "registré nada. Comprueba el nombre, el teléfono o la cédula."
                ),
            )
        if len(rows) > 1:
            call_trace.set_outcome("ambiguous")
            return GlobalPaymentOutput(
                ok=False,
                message=(
                    f"Varios clientes coinciden ({len(rows)}): no registré nada. Pregunta "
                    "al admin cuál es y repítelo con su nombre completo, teléfono o cédula."
                ),
                candidates=[
                    ClientCandidate(
                        client_name=r.get("client_name"),
                        total_pending_debt=_num(r.get("total_pending_debt")),
                        pending_accounts_count=int(r.get("pending_accounts_count") or 0),
                    )
                    for r in rows[:MAX_CLIENT_MATCHES]
                ],
            )
        ident = _payment_identifier(rows[0])
        if not ident:
            return GlobalPaymentOutput(
                ok=False,
                message="Amigable no da ningún dato de ese cliente: no registré nada.",
            )
        ((field, value),) = ident.items()
        digest = hashlib.sha256(
            "|".join(
                (
                    f"{field}={value}",
                    f"{payload.amount:.2f}",
                    payload.payment_method,
                    payload.payment_date or "",
                )
            ).encode()
        ).hexdigest()
        key = f"{self.name}:{digest[:32]}"

        async def pay() -> dict[str, Any]:
            # What is stored under the key carries no client data (data-model).
            try:
                data = await client.abono_global(
                    amount=payload.amount,
                    payment_method=payload.payment_method,
                    payment_date=payload.payment_date,
                    notes=payload.notes,
                    **ident,
                )
            except HTTPConnectorUnavailable as exc:
                # A timeout or a 5xx: Amigable may have applied it. Never again
                # in this turn (requisito 6.4).
                log.warning(
                    "amigable_cobro.global_payment_uncertain", error_kind=type(exc).__name__
                )
                return {"ok": False, "message": _PAYMENT_UNCERTAIN}
            except HTTPConnectorError as exc:
                # Amigable answered no: nothing was written, it can be retried.
                return {
                    "ok": False,
                    "message": f"Amigable rechazó el abono y no se registró nada: {exc}",
                    "nothing_done": True,
                }
            return {
                "ok": True,
                "message": "Abono registrado en Amigable.",
                "total_applied": _num(data.get("total_applied")),
                "leftover_unapplied": _num(data.get("leftover_unapplied")),
                "remaining_debt": _num(data.get("remaining_global_debt")),
                "affected_accounts": [
                    {
                        "id": int(a.get("transaction_id") or a.get("id") or 0),
                        "amount_paid": _num(a.get("amount_paid")),
                        "remaining_debt": _num(a.get("remaining_debt")),
                        "new_status": a.get("new_status"),
                    }
                    for a in data.get("affected_accounts") or []
                ],
            }

        result, replayed = await _once(key, pay)
        call_trace.note(replayed=replayed)
        if result is None:
            call_trace.set_outcome("uncertain")
            return GlobalPaymentOutput(ok=False, message=_PAYMENT_UNCERTAIN, replayed=True)
        if not result.get("ok"):
            call_trace.set_outcome("rejected" if result.get("nothing_done") else "uncertain")
        fields = {k: v for k, v in result.items() if k != "nothing_done"}
        return GlobalPaymentOutput(**fields, replayed=replayed)


AMIGABLE_COBRO_TOOLS: tuple[type[ToolBase], ...] = (
    # Debtor-facing (own debt only, no phone arg). Not whitelisted in the
    # admin-only cobranza_v1 vertical; kept for future debtor-facing use.
    GetMyDebt,
    # Admin reads.
    ClientBalance,
    CollectionKpis,
    FindClient,
    GetAccount,
    GetDebtorByPhone,
    ListOverdue,
    PortfolioSummary,
    # Admin writes (dry_run-intercepted in QA; prompt requires confirmation).
    AddCharge,
    ApplyDiscount,
    CreateAccount,
    RegisterGlobalPayment,
    RegisterPayment,
    UpdateAccount,
    UpdateStatus,
    # Admin on-demand action: send due-date reminders (requires confirm=true).
    SendReminders,
)


def build_amigable_cobro_tools() -> list[ToolBase]:
    """Materialise tool instances. Called once at process startup from
    ``build_default_registry``."""
    return [cls() for cls in AMIGABLE_COBRO_TOOLS]


__all__ = [
    "AMIGABLE_COBRO_TOOLS",
    "LIST_PAGE_SIZE",
    "MAX_CLIENT_MATCHES",
    "MAX_WALK_PAGES",
    "OUTPUT_BUDGET",
    "AccountWalk",
    "AmigableCobroNotConfigured",
    "build_amigable_cobro_tools",
    "completeness",
    "is_pending",
    "set_test_client",
    "set_test_once",
    "walk_accounts",
]

"""One trace per ``billing.*`` call (spec 089, amendment of 2026-12-03, requisito 7).

``_AmigableTool.invoke`` opens a :class:`CallTrace` for the call. The client records
every request in it (resource, HTTP status or network failure, host) and the tools
add the facts that judge the result (pages, found vs expected, matches). The tool
then writes it as a single ``amigable_cobro.call`` line.

Nothing personal goes in: no names, phones, documents, amounts, or Amigable's
error text. Only counts, booleans, enums, the host and exception class names.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

# Results that mean "look at this": they are logged as a warning (requisito 7.5).
WARNING_OUTCOMES = frozenset(
    {
        "error",
        "cancelled",
        "incomplete",
        "unverified",
        "balance_unknown",
        "no_match",
        "ambiguous",
        "uncertain",
        "rejected",
    }
)

_FIXED = {
    "/cuentas-y-cobros/resumen": "resumen",
    "/cuentas-y-cobros/abono-global": "abono_global",
    "/analytics/kpis": "kpis",
}
_ACCOUNT = re.compile(r"^/cuentas-y-cobros/\d+(/.*)?$")


def resource_of(method: str, path: str) -> str:
    """A short, data-free name for the Amigable resource a request hit."""
    clean = "/" + path.split("?", 1)[0].strip("/")
    if clean in _FIXED:
        return _FIXED[clean]
    if clean == "/cuentas-y-cobros":
        return "listing" if method.upper() == "GET" else "create"
    if _ACCOUNT.match(clean):
        return "account" if method.upper() == "GET" else "account_write"
    return "other"


@dataclass
class CallTrace:
    host: str | None = None
    requests: dict[str, int] = field(default_factory=dict)
    network_error: str | None = None
    http_status: int | None = None
    outcome: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)


_CURRENT: ContextVar[CallTrace | None] = ContextVar("amigable_cobro_call_trace", default=None)


@contextmanager
def opened() -> Iterator[CallTrace]:
    trace = CallTrace()
    token = _CURRENT.set(trace)
    try:
        yield trace
    finally:
        _CURRENT.reset(token)


def note(**facts: Any) -> None:
    """Add facts to the call in progress. Counts, booleans and enums only."""
    trace = _CURRENT.get()
    if trace is not None:
        trace.facts.update(facts)


def set_outcome(outcome: str) -> None:
    trace = _CURRENT.get()
    if trace is not None:
        trace.outcome = outcome


def record_request(base_url: str, method: str, path: str, exc: BaseException | None) -> None:
    """Called by the client after each request, with the exception if it failed."""
    trace = _CURRENT.get()
    if trace is None:
        return
    if trace.host is None:
        trace.host = urlsplit(base_url).hostname
    resource = resource_of(method, path)
    trace.requests[resource] = trace.requests.get(resource, 0) + 1
    if exc is None:
        return
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        if trace.http_status is None:
            trace.http_status = status
        return
    cause = exc.__cause__
    if isinstance(cause, httpx.HTTPError) and trace.network_error is None:
        # ConnectTimeout, ConnectError, ReadTimeout…: the class says what failed.
        trace.network_error = type(cause).__name__


__all__ = [
    "WARNING_OUTCOMES",
    "CallTrace",
    "note",
    "opened",
    "record_request",
    "resource_of",
    "set_outcome",
]

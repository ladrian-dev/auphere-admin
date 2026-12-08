"""MCP registry — name → ``ToolBase`` instance, with whitelist + dispatch.

Block C had a simple ``tools/registry.py`` in the worker holding 21 stub
callables. Block D moves the surface here and gives it three concrete jobs:

1. Hold the active set of tool instances (loaded once, in-process).
2. Produce ``ToolDef``s filtered by the active tenant's whitelist so the
   pipeline can hand them to LiteLLM as the ``tools`` param.
3. Dispatch invocations: validate the name against the whitelist (defense
   in depth on top of pre-LLM filtering), enter ``tenant_context``, run
   the tool, count metrics, and return the envelope dict.

The dispatch surface ``async def dispatch(name, args, *, whitelist) -> ToolResult``
is the single integration point the worker depends on. If a server moves
out-of-process in the future, only the registry's internals change — the
caller surface stays.

Tenant context: the dispatch path expects ``require_current_tenant()`` to
already resolve, i.e. the caller (the LangGraph node) opened
``tenant_context`` for this tenant before invoking. The registry does not
re-set the contextvar — it only asserts it is present. This mirrors the
block-C stubs.
"""

from __future__ import annotations

import copy
import secrets
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Self

import structlog
from nexus_api.core.log_pipeline import no_text_zone
from nexus_api.core.metrics import (
    ISOLATION_TOOL_WHITELIST_VIOLATION,
    record_isolation_event,
)
from nexus_api.core.tenant_context import require_current_tenant

from nexus_mcp.base import (
    ToolBase,
    ToolDef,
    ToolError,
    ToolNotInWhitelist,
    ToolResult,
    make_envelope,
)
from nexus_mcp.metrics import record_error, record_invocation, record_latency

log = structlog.get_logger(__name__)


# ── internal caller token ───────────────────────────────────────────────────
#
# Bloque E introduce ``MCPRegistry.dispatch_internal`` para que un server
# pueda invocar tools internas sin que el LLM tenga forma de alcanzarlas.
# Su único inquilino, el conector de agenda por navegador, se retiró en la
# spec 048: hoy el espacio interno está vacío y el mecanismo se queda. Tres capas defensivas,
# cualquiera de las cuales sería suficiente:
#
#   1. ESTRUCTURAL — las internal tools viven en ``_internal_tools``,
#      separado del ``_tools`` público. ``dispatch(name, ...)`` consulta solo
#      ``_tools``; aunque el LLM alucine un nombre interno,
#      ``_tools.get(name)`` devuelve None.
#
#   2. CATÁLOGO — una tool interna lleva ``tool_status='internal'``. El
#      endpoint admin que edita ``agent_config.tools`` rechaza nombres con ese
#      status.
#
#   3. SIGNING (cinturón y tirante) — ``dispatch_internal`` requiere
#      ``caller_token`` que es un secret in-memory generado al startup del
#      proceso. Lo conoce solo el código del paquete que se compila junto
#      con booking-server. El LLM nunca lo ve, así que aunque (hipotético)
#      lograra invocar la función Python, no puede pasar el token.
#
# El token rota por proceso (no se persiste). Si alguien lo loggea por
# accidente, queda en disco pero no es reutilizable a través de restarts.

_INTERNAL_CALLER_TOKEN: str = secrets.token_urlsafe(32)


def get_internal_caller_token() -> str:
    """Token in-memory que ``dispatch_internal`` exige.

    Lo importa un server que necesita delegar a una tool interna. Tests
    pueden importarlo igual.
    """
    return _INTERNAL_CALLER_TOKEN


class InternalCallerTokenInvalid(ToolError):
    """``dispatch_internal`` rechazó el caller_token."""


DryRunAuditCallback = Callable[[str, dict[str, Any], dict[str, Any]], Awaitable[None]]
"""Signature for the side-effect audit hook used by ``dry_run`` mode.

Arguments:
    tool_name           the tool the LLM tried to invoke
    args                the (already-validated) arguments
    synthetic_result    the placeholder result the agent will see

The callback is awaited inside dispatch, BEFORE the synthetic envelope is
returned. It must be idempotent against partial failures (the registry
does NOT retry on callback errors — see ``dispatch`` below).
"""


def _tool_error_code(exc: BaseException) -> str | None:
    """El código de un fallo de herramienta, si lo trae (el suyo o el de su causa)."""
    for candidate in (exc, exc.__cause__):
        code = getattr(candidate, "code", None)
        if isinstance(code, int | str) and not isinstance(code, bool) and code != "":
            return str(code)
    return None


def _write_tool_closing(
    tenant_id: Any, name: str, outcome: str, started: float, failure: BaseException | None
) -> None:
    """``tool.call_complete`` (contrato ``events.md`` §3). Sin argumentos ni
    respuesta; con ``error``, solo tipo y código: la excepción viene de la zona
    sin texto, así que su mensaje no sale."""
    duration_ms = int((time.perf_counter() - started) * 1000)
    if outcome == "error" and failure is not None:
        log.warning(
            "tool.call_complete",
            tenant_id=str(tenant_id),
            tool=name,
            outcome=outcome,
            duration_ms=duration_ms,
            error=failure,
            error_code=_tool_error_code(failure),
        )
        return
    write = log.warning if outcome in ("not_in_whitelist", "unknown_tool") else log.info
    write(
        "tool.call_complete",
        tenant_id=str(tenant_id),
        tool=name,
        outcome=outcome,
        duration_ms=duration_ms,
    )


class MCPRegistry:
    def __init__(
        self,
        tools: Iterable[ToolBase] | None = None,
        internal_tools: Iterable[ToolBase] | None = None,
        *,
        dry_run: bool = False,
        dry_run_audit: DryRunAuditCallback | None = None,
    ) -> None:
        self._tools: dict[str, ToolBase] = {}
        self._internal_tools: dict[str, ToolBase] = {}
        self._dry_run = dry_run
        self._dry_run_audit = dry_run_audit
        if tools is not None:
            for t in tools:
                self.register(t)
        if internal_tools is not None:
            for t in internal_tools:
                self.register_internal(t)

    @property
    def dry_run(self) -> bool:
        """When True, dispatches of side-effecting tools are blocked.

        The check uses ``ToolBase.side_effects`` — any non-empty tuple
        marks the tool as side-effecting. Read-only tools (empty tuple)
        run normally so the operator gets real data while the agent
        explores. The audit callback records every blocked attempt.
        """
        return self._dry_run

    def view(self) -> Self:
        """A per-turn copy to layer a tenant's proxies on (Composio): its own
        tool tables, so the shared registry is never mutated, and **everything
        else kept** — ``dry_run``, its audit hook and whatever a subclass adds
        (the simulated world of the playground). A bare ``MCPRegistry()`` here
        would turn a dry run into a live one."""
        clone = copy.copy(self)
        clone._tools = dict(self._tools)
        clone._internal_tools = dict(self._internal_tools)
        return clone

    def note_simulated_approval(self, name: str, args: dict[str, Any]) -> None:
        """Dry run: the owner would have been asked before running ``name``
        («Preguntar antes de escribir»), and nobody is. A simulated world
        records it as something it would have done; a plain dry run has nothing
        to record — its dispatch gate blocks and audits the write itself."""
        del name, args

    def simulated_booking_stands(self) -> bool:
        """A simulated world: does a booking stand in its agenda? The booking
        brake (spec 056) reads it for the earlier turns of a simulated
        conversation, whose bookings never reach the database. A real registry
        has no simulated agenda: the brake reads ``reservations`` itself."""
        return False

    # ── registration ─────────────────────────────────────────────────────

    def register(self, tool: ToolBase) -> None:
        if tool.name in self._tools:
            raise RuntimeError(f"tool {tool.name!r} is already registered")
        if tool.name in self._internal_tools:
            raise RuntimeError(
                f"tool {tool.name!r} already registered as internal — cannot also be public"
            )
        self._tools[tool.name] = tool

    def register_internal(self, tool: ToolBase) -> None:
        """Registra una tool en el espacio interno (no LLM-facing).

        Solo invocable vía ``dispatch_internal`` con caller_token. NO
        aparece en ``names()``, ``get_tool_definitions()``, ni
        ``dispatch()``.
        """
        if tool.name in self._internal_tools:
            raise RuntimeError(f"internal tool {tool.name!r} is already registered")
        if tool.name in self._tools:
            raise RuntimeError(
                f"tool {tool.name!r} already registered as public — cannot also be internal"
            )
        self._internal_tools[tool.name] = tool

    def is_side_effecting(self, name: str) -> bool:
        """True when the public tool ``name`` declares side effects
        (non-empty ``ToolBase.side_effects`` — e.g. ``mutates_db``). Unknown
        names are False. Used to gate write tools for read-only admins."""
        tool = self._tools.get(name)
        return bool(tool and tool.side_effects)

    def has(self, name: str) -> bool:
        return name in self._tools

    def has_internal(self, name: str) -> bool:
        return name in self._internal_tools

    def names(self) -> tuple[str, ...]:
        return tuple(self._tools.keys())

    def internal_names(self) -> tuple[str, ...]:
        return tuple(self._internal_tools.keys())

    # ── LLM-facing definitions ───────────────────────────────────────────

    def get_tool_definitions(self, whitelist: Iterable[str]) -> list[ToolDef]:
        """Return the ``ToolDef`` for every tool name in ``whitelist`` that
        is also registered. Order is stable — sorted by name — so the LLM
        sees a deterministic prompt."""
        wl = set(whitelist)
        out: list[ToolDef] = []
        for name in sorted(self._tools.keys()):
            if name in wl:
                out.append(self._tools[name].to_tool_def())
        return out

    def get_openai_tools(self, whitelist: Iterable[str]) -> list[dict[str, Any]]:
        return [d.to_openai_tool() for d in self.get_tool_definitions(whitelist)]

    # ── dispatch ─────────────────────────────────────────────────────────

    async def dispatch(
        self,
        name: str,
        args: dict[str, Any],
        *,
        whitelist: Iterable[str],
    ) -> ToolResult:
        """Run ``name`` with ``args``, after asserting:

        - The active tenant context is set (else ``IsolationViolation``).
        - The tool name is in the active tenant's ``whitelist``. If not,
          increment ``isolation.tool_whitelist_violation`` and raise
          ``ToolNotInWhitelist``. The pipeline catches this and records a
          ``skipped:not_in_whitelist`` entry — same behaviour as block C.
        - The tool is registered. If a name is in the whitelist but not in
          the registry (e.g. tool removed mid-deploy), raise ``ToolError``
          so it's loud — silently skipping would mask a misconfiguration.
        """
        tenant_id = require_current_tenant()
        started = time.perf_counter()
        # Spec 096 (requisito 7.3): un ``tool.call_complete`` por llamada, salga
        # como salga. Cada rama pone su ``outcome`` antes de volver o lanzar.
        outcome = "error"
        failure: BaseException | None = None
        try:
            wl = set(whitelist)
            if name not in wl:
                record_isolation_event(
                    ISOLATION_TOOL_WHITELIST_VIOLATION,
                    tenant_id,
                    {"tool": name, "whitelist": sorted(wl)},
                )
                log.warning(
                    "tool.whitelist_violation",
                    tenant_id=str(tenant_id),
                    tool=name,
                )
                outcome = "not_in_whitelist"
                raise ToolNotInWhitelist(
                    f"tool {name!r} is not in the active whitelist for tenant {tenant_id}"
                )

            tool = self._tools.get(name)
            if tool is None:
                outcome = "unknown_tool"
                raise ToolError(f"tool {name!r} is not registered in the MCP runtime")

            # ── dry_run gate (ADR-020 Phase 3) ───────────────────────────
            # When the registry is in dry_run mode (QA Playground) and the
            # tool declares any side_effects, we MUST NOT actually invoke it.
            # The agent receives a synthetic envelope that lets the
            # conversation continue, and the operator-side audit table gets
            # one row per blocked attempt so the QA UI can show what would
            # have happened in a real run.
            if self._dry_run and tool.side_effects:
                synthetic = make_envelope(
                    tool=name,
                    tenant_id=tenant_id,
                    args=dict(args),
                    result={
                        "ok": True,
                        "blocked_by": "dry_run",
                        "side_effects_declared": list(tool.side_effects),
                        "note": (
                            "QA Playground intercepted this tool call. No real "
                            "side effect was performed."
                        ),
                    },
                    status="skipped:dry_run",
                )
                if self._dry_run_audit is not None:
                    # Audit before returning so the operator sees the row even
                    # if the agent's run errors out later in the turn.
                    try:
                        await self._dry_run_audit(name, dict(args), synthetic)
                    except Exception:
                        # Audit MUST NOT take down the conversation — log
                        # loudly and move on. The contract is best-effort
                        # persistence; the gate itself (no real call) holds
                        # regardless.
                        log.exception(
                            "dry_run_audit_callback_failed",
                            tool=name,
                            tenant_id=str(tenant_id),
                        )
                record_invocation(name)
                outcome = "dry_run"
                return synthetic

            record_invocation(name)
            invoked = time.perf_counter()
            # Spec 096 (criterio 4.4): la validación de los argumentos y la
            # ejecución pueden fallar con el texto del cliente en el mensaje.
            # Dentro de la zona, ningún log escribe ese texto, y la excepción
            # que sale queda marcada para los logs de fuera (el cierre de
            # abajo, también).
            with no_text_zone():
                try:
                    envelope = await tool.invoke(args)
                except ToolError:
                    record_error(name, "ToolError")
                    raise
                except Exception as exc:
                    record_error(name, type(exc).__name__)
                    raise ToolError(f"tool {name!r} failed: {exc}") from exc
                finally:
                    record_latency(name, int((time.perf_counter() - invoked) * 1000))
            outcome = "ok"
            return envelope
        except BaseException as exc:
            failure = exc
            raise
        finally:
            _write_tool_closing(tenant_id, name, outcome, started, failure)

    async def dispatch_internal(
        self,
        name: str,
        args: dict[str, Any],
        *,
        caller_token: str,
    ) -> ToolResult:
        """Invoca una tool del espacio interno. NO chequea whitelist
        (las internal tools están fuera de cualquier whitelist por
        construcción), pero exige ``caller_token`` válido.

        Hoy no hay ninguna registrada (spec 048 retiró el único uso); el
        mecanismo se queda para el siguiente delegado.
        """
        if not secrets.compare_digest(caller_token, _INTERNAL_CALLER_TOKEN):
            log.warning("dispatch_internal.invalid_caller_token", tool=name)
            raise InternalCallerTokenInvalid(f"caller_token rejected for internal tool {name!r}")
        tenant_id = require_current_tenant()
        tool = self._internal_tools.get(name)
        if tool is None:
            raise ToolError(f"internal tool {name!r} is not registered")

        # dry_run also gates internal dispatches — otherwise a public tool
        # would be blocked but its internal delegate would still hit the
        # real provider. Same audit hook fires.
        if self._dry_run and tool.side_effects:
            synthetic = make_envelope(
                tool=name,
                tenant_id=tenant_id,
                args=dict(args),
                result={
                    "ok": True,
                    "blocked_by": "dry_run",
                    "side_effects_declared": list(tool.side_effects),
                    "note": "QA Playground intercepted this internal tool call.",
                },
                status="skipped:dry_run",
            )
            if self._dry_run_audit is not None:
                try:
                    await self._dry_run_audit(name, dict(args), synthetic)
                except Exception:
                    log.exception(
                        "dry_run_audit_callback_failed",
                        tool=name,
                        tenant_id=str(tenant_id),
                    )
            record_invocation(name)
            return synthetic

        record_invocation(name)
        started = time.perf_counter()
        try:
            envelope = await tool.invoke(args)
        except ToolError:
            record_error(name, "ToolError")
            raise
        except Exception as exc:
            record_error(name, type(exc).__name__)
            log.exception("internal_tool.run_failed", tool=name, tenant_id=str(tenant_id))
            raise ToolError(f"internal tool {name!r} failed: {exc}") from exc
        finally:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            record_latency(name, elapsed_ms)
        return envelope

    async def safe_dispatch(
        self,
        name: str,
        args: dict[str, Any],
        *,
        whitelist: Iterable[str],
    ) -> ToolResult:
        """Variant that returns a ``skipped:not_in_whitelist`` envelope
        instead of raising when the whitelist rejects. Used by the pipeline
        when the LLM hallucinates a tool name outside the filtered set —
        the conversation can continue with a graceful "tool unavailable"
        rather than blowing up the turn.
        """
        try:
            return await self.dispatch(name, args, whitelist=whitelist)
        except ToolNotInWhitelist:
            tenant_id = require_current_tenant()
            return make_envelope(
                tool=name,
                tenant_id=tenant_id,
                args=dict(args),
                result={},
                status="skipped:not_in_whitelist",
            )


# ── default registry built lazily ────────────────────────────────────────────


_default_registry: MCPRegistry | None = None


def build_default_registry() -> MCPRegistry:
    """Construct the registry with the public Block-D servers.

    Nothing is registered as INTERNAL: spec 048 retired the public-link
    booking MCP, the only internal tools.
    """
    global _default_registry
    if _default_registry is not None:
        return _default_registry

    # Local imports to avoid circular deps (each server's tools.py can
    # import from nexus_mcp.base safely).
    from nexus_mcp.servers.amigable_cobro.tools import AMIGABLE_COBRO_TOOLS
    from nexus_mcp.servers.booking.tools import BOOKING_TOOLS
    from nexus_mcp.servers.client.tools import CLIENT_TOOLS
    from nexus_mcp.servers.commission.tools import COMMISSION_TOOLS
    from nexus_mcp.servers.escalate.tools import ESCALATE_TOOLS
    from nexus_mcp.servers.inventory.tools import INVENTORY_TOOLS
    from nexus_mcp.servers.meta_catalog.tools import META_CATALOG_TOOLS
    from nexus_mcp.servers.notification.tools import NOTIFICATION_TOOLS
    from nexus_mcp.servers.operator.tools import OPERATOR_TOOLS
    from nexus_mcp.servers.payments.tools import PAYMENTS_TOOLS
    from nexus_mcp.servers.quedate.tools import QUEDATE_TOOLS
    from nexus_mcp.servers.queue.tools import QUEUE_TOOLS
    from nexus_mcp.servers.reception.tools import RECEPTION_TOOLS
    from nexus_mcp.servers.reservas.tools import RESERVAS_TOOLS
    from nexus_mcp.servers.woocommerce.tools import WOOCOMMERCE_TOOLS

    registry = MCPRegistry()
    for tool_cls in (
        *ESCALATE_TOOLS,
        *CLIENT_TOOLS,
        *BOOKING_TOOLS,
        *QUEUE_TOOLS,
        *COMMISSION_TOOLS,
        *NOTIFICATION_TOOLS,
        *OPERATOR_TOOLS,
        *WOOCOMMERCE_TOOLS,
        *AMIGABLE_COBRO_TOOLS,
        *INVENTORY_TOOLS,
        *META_CATALOG_TOOLS,
        *PAYMENTS_TOOLS,
        *RESERVAS_TOOLS,
        # Spec 047 (requisito 53): Recepción que deriva.
        *RECEPTION_TOOLS,
        # Spec 061: Quédate, la plataforma de alquileres de Amacrux.
        *QUEDATE_TOOLS,
    ):
        registry.register(tool_cls())
    _default_registry = registry
    return registry


def reset_default_registry() -> None:
    global _default_registry
    _default_registry = None

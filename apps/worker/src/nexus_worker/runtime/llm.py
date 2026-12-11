"""LLM routing — thin wrapper around LiteLLM with the contract from
architecture/agent-isolation.md garantía 7 baked in.

Roles:
- ``classify`` → Haiku 4.5
- ``respond``  → Sonnet 4.6
- ``fallback`` → GPT-4o (used when the primary call errors)

Block D adds function-calling: ``acomplete_with_tools`` accepts a list of
tool definitions filtered by the active tenant's whitelist and returns
both text and a list of tool calls the model wants to make. The pipeline
then dispatches those through ``MCPRegistry`` (which re-checks the
whitelist as defense in depth).

Batching:
- Calls go through ``litellm.acompletion`` one-at-a-time. We never aggregate
  requests across tenants. The contract is published in ``litellm_kwargs_contract``
  so the isolation tests can assert it without reaching into LiteLLM internals.

Context editing (Fase A — claude-platform-integration):
- ``LiteLLMProvider`` accepts a ``context_management`` dict and passes it
  through to ``litellm.acompletion`` *only* when tools are present (the
  classify call carries no tools and would not benefit). LiteLLM's
  Anthropic adapter auto-injects the ``context-management-2025-06-27``
  beta header — we do NOT pass it via ``extra_headers``.

Spec 047 (T141) — the router's transport. A call routed by
``model_resolver.chain_for`` runs inside ``routed(hop)``: the hop carries the
task, the decision id and the chosen deployment, and the transport adapts the
call to what that deployment declares (cache marks, dotted tool names, strict
structured outputs, zero retention, reasoning level, a stable prefix and a
per-client cache key). Every call — routed or not — reaches the meter with its
task. ``LLMRouter.complete_routed`` / ``respond_routed`` walk the decision's
chain (chosen + two alternatives), cool a deployment whose provider fails and
log ``llm.route_decision``. A call **without** a hop keeps today's transport
exactly: the legacy paths are untouched.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import dataclasses
import json
import math
import os
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final, Generic, Protocol, TypeVar, cast

import structlog
from nexus_api.core.errors import IsolationViolation
from nexus_api.core.llm_call import current_llm_call, llm_call
from nexus_api.core.llm_proxy import (
    apply_litellm_proxy_kwargs,
    proxy_required,
    raise_mapped_proxy_failure,
    require_llm_proxy_payer,
)
from nexus_api.core.metrics import (
    ISOLATION_LLM_BATCH_CROSS_TENANT,
    record_isolation_event,
)
from nexus_api.core.otel_metrics import record_llm_call
from nexus_api.core.respond_catalog import require_hop_model
from nexus_api.core.respond_profiles import (
    BLOCK_BINDING_BETA,
    FORCED_TOOL_CHOICE,
    RespondProfile,
    profile_for,
)
from nexus_api.metering.pricing_policy import QUOTA_TARGET_MULTIPLIER
from nexus_api.services.router_catalog import (
    Deployment,
    MissingTask,
    TokenEstimate,
    estimate_cost_micros,
)
from pydantic import BaseModel, ValidationError

from nexus_worker.metering.collector import provider_of, record_llm_usage, usage_fields
from nexus_worker.observability.tracing import record_generation
from nexus_worker.runtime.model_resolver import RouteDecision, current_turn_budget

log = structlog.get_logger(__name__)


# Contract shared with the isolation suite (test_7_*). If anything here changes,
# the runtime test fails too — that's the point.
def litellm_kwargs_contract() -> dict[str, Any]:
    return {
        "enable_batching": False,
        "group_by": None,
    }


# ── resilience knobs ─────────────────────────────────────────────────────────

# Attempts per model before moving on. 1 = first try, 2 = one retry.
_MAX_ATTEMPTS_PER_MODEL = 2
# Linear backoff base, in seconds (attempt 0 → 0.5s, attempt 1 → 1.0s …).
_RETRY_BACKOFF_S = 0.5

# Transient connection/timeout failures where the socket died before the
# request completed — a stale keep-alive connection reused from the pool after
# the server closed it (litellm maps aiohttp ``ServerDisconnected`` / connect
# errors onto ``Timeout`` / ``APIConnectionError``, failing in ~1ms). Retrying
# on a fresh connection succeeds instantly, so these skip the backoff: the
# ``_RETRY_BACKOFF_S`` wait was pure added latency on every post-idle turn.
# Matched by class NAME so the router stays provider-agnostic (no litellm /
# openai import here). Rate-limit / auth / bad-request errors are deliberately
# absent — those must keep backing off, an immediate retry would just re-fail.
_FAST_RETRY_ERROR_NAMES = frozenset(
    {
        "Timeout",
        "APITimeoutError",
        "APIConnectionError",
        "ServiceUnavailableError",
        "InternalServerError",
    }
)


def _error_classes(exc: BaseException) -> dict[str, str | None]:
    """The class of the error that happened, and what it was mapped to, if anything.

    Spec 065 (T042, requisito 5.4): a provider failure re-raised as
    ``LLMProxyUnavailable`` (``raise … from original``) used to log only the mapped class,
    so a 429 and a dead proxy read the same. ``error_class`` is the original;
    ``mapped_to`` is set only when there was a mapping."""
    original = exc.__cause__ if exc.__cause__ is not None else exc
    return {
        "error_class": type(original).__name__,
        "mapped_to": type(exc).__name__ if original is not exc else None,
    }


def _is_fast_retry_error(exc: BaseException) -> bool:
    """True for transient connection/timeout errors that should retry with no
    backoff (a dead pooled socket), False for anything else (rate limits, …)."""
    return type(exc).__name__ in _FAST_RETRY_ERROR_NAMES


# Spec 047 (requisito 40.6): a deployment whose provider is down — server error,
# timeout or rate limit after the retries — is cooled for the time its catalog
# row says. A bad request is OUR fault, not the provider's: it moves to the next
# alternative but cools nothing.
_COOLDOWN_ERROR_NAMES = _FAST_RETRY_ERROR_NAMES | {"RateLimitError"}


def _is_provider_failure(exc: BaseException) -> bool:
    return type(exc).__name__ in _COOLDOWN_ERROR_NAMES


# ── latency / cache observability ────────────────────────────────────────────


# Which token-usage fields we surface on ``llm.call_complete``. ``cache_read``
# > 0 means the Anthropic prompt cache HIT (the ~90% input discount + latency
# drop); ``cache_creation`` > 0 means we paid to write the cache this call. If
# every call shows cache_read=0 the caching is not working and that alone
# explains slow turns — the exact question "why are all agents slow" needs.
#
# The extractor itself moved to ``metering.collector``: the multimodal
# processor calls litellm directly (vision, transcription) and needs the same
# parsing to bill those calls. Re-exported under the old private name so the
# resilience tests keep importing it from here.
_usage_fields = usage_fields


# Return type of a resilient call — preserved through ``_call_with_resilience``.
_T = TypeVar("_T")


# ── context editing (Fase A — claude-platform-integration) ───────────────────

# Default ``context_management`` payload sent to Anthropic alongside tools.
# ``clear_tool_uses_20250919`` trims older tool_use/tool_result pairs out of
# the messages once the prefix grows past ``trigger.value`` tokens, keeping the
# last ``keep.value`` tool uses verbatim. The Anthropic server applies the
# edit and reports what it cleared in ``response.context_management.applied_edits``.
#
# Numbers picked to match the docs' default and not impact short turns:
# - trigger 30k input_tokens: only fires on long ReAct loops (booking with
#   availability scans, ecommerce catalog searches) — typical chit-chat
#   turns stay below the threshold and pay nothing.
# - keep 3 most recent tool_uses: enough for the model to follow the
#   immediate chain of evidence; older invocations are summarised away.
# - clear_at_least 5k: avoid death by paper cuts (trim only when there is
#   meaningful bloat to remove).
DEFAULT_CONTEXT_MANAGEMENT: dict[str, Any] = {
    "edits": [
        {
            "type": "clear_tool_uses_20250919",
            "trigger": {"type": "input_tokens", "value": 30_000},
            "keep": {"type": "tool_uses", "value": 3},
            "clear_at_least": {"type": "input_tokens", "value": 5_000},
            "exclude_tools": [],
        }
    ]
}


def default_context_management_from_env() -> dict[str, Any] | None:
    """Return the default ``context_management`` payload, or ``None`` when
    the feature is disabled via ``NEXUS_CONTEXT_EDITING_ENABLED=0``.

    Read at provider-construction time so a deploy with the env var flipped
    immediately stops emitting the field (rollback per §A.7 of the feature
    spec). Tests pass an explicit ``context_management`` to override.
    """
    flag = os.getenv("NEXUS_CONTEXT_EDITING_ENABLED", "1")
    if flag.strip().lower() in {"0", "false", "no", "off", ""}:
        return None
    return DEFAULT_CONTEXT_MANAGEMENT


def _cache_the_tail(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Segundo punto de corte, móvil, sobre el último mensaje.

    El corte del prefijo cachea el prompt de sistema y las definiciones de
    herramientas. Todo lo que viene después —historial, mensajes del asistente
    y resultados de herramientas— se reenvía **entero y sin cachear** en cada
    pasada del bucle, y en un agente que da doce pasadas eso crece de forma
    cuadrática: medido en el Companion, 42.000 tokens de entrada no cacheada en
    un turno de ocho pasadas frente a los 12.000 que costaría con este corte.

    Anthropic admite cuatro puntos por petición y el prefijo usa uno; este es
    el segundo. Se mueve con la conversación: como cachea *todo lo anterior a
    él*, ponerlo en el último mensaje convierte el historial de la pasada N en
    prefijo cacheado de la pasada N+1.

    Los bloques de texto se convierten a la forma canónica de Anthropic porque
    ``cache_control`` vive en el bloque, no en el mensaje. Un mensaje cuyo
    contenido no sea texto se deja intacto: no es sitio para un punto de corte
    y forzarlo es un 400.
    """
    if not messages:
        return messages
    tail = messages[-1]
    content = tail.get("content")
    if isinstance(content, str):
        if not content:
            return messages
        blocks: list[dict[str, Any]] = [{"type": "text", "text": content}]
    elif isinstance(content, list) and content:
        blocks = [dict(b) for b in content if isinstance(b, dict)]
        if not blocks or blocks[-1].get("type") != "text":
            return messages
    else:
        return messages
    blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
    return [*messages[:-1], {**tail, "content": blocks}]


def _with_prompt_caching(
    messages: list[dict[str, Any]], *, cache_tail: bool = False, split_header: bool = False
) -> list[dict[str, Any]]:
    """Mark the leading system prefix as an Anthropic cache breakpoint.

    Anthropic prompt caching: a ``cache_control`` block caches the entire
    prefix up to it (tools + every earlier system block). The agent's
    system prefix — rendered system prompt + KG snapshot + channel/turn
    notes — is stable across a conversation, so one breakpoint on the last
    system block yields a ~90% input-token discount and a latency drop on
    cache hits. Content below the model minimum (1024 tokens for Sonnet,
    4096 for Haiku) is silently not cached — no error, no cost.

    We merge the contiguous leading ``system`` messages into a single
    system message with text blocks (Anthropic's canonical shape). Non-system
    messages (history, the user turn, tool round-trips) stay after the
    breakpoint, uncached.

    ``split_header`` parte la cabecera en dos (spec 015, R3.1), numerados por
    posición: el **corte 1** va tras el primer bloque —el texto compartido,
    idéntico para todos— y el **corte 2** tras el último. El **corte 3** es el
    móvil de :func:`_cache_the_tail`.

    Sin el corte 1, la fusión de arriba hace daño: el bloque de identidad del
    teammate cae **dentro** del único punto de corte, así que el prefijo deja
    de ser común y **los 7 KB compartidos se escriben una vez por teammate**.
    Con los dos, lo compartido se cachea una vez para todo el mundo y lo único
    que se escribe por teammate es su delta de unos cientos de caracteres.

    **Apagado por defecto, y por la misma razón que ``cache_tail``**: el agente
    de cliente y los dos playgrounds usan este proveedor y son carga viva.
    Cambiarles el reparto de puntos de corte para arreglar un problema del
    Companion es exactamente cómo se rompe algo que funcionaba — y este fichero
    ya lo tenía escrito unas líneas más abajo. Lo enciende quien tenga un bloque
    **estable y otro variable** en la cabecera, que hoy es solo el Companion con
    teammate.

    Anthropic admite cuatro puntos por petición; con los dos encendidos, tres.
    """
    leading: list[dict[str, Any]] = []
    rest_start = 0
    for i, m in enumerate(messages):
        if m.get("role") == "system":
            leading.append(m)
            rest_start = i + 1
        else:
            break
    if not leading:
        return _cache_the_tail(messages) if cache_tail else messages

    blocks: list[dict[str, Any]] = []
    shared_end = 0  # cuántos bloques aporta el PRIMER mensaje de sistema
    for idx, m in enumerate(leading):
        content = m.get("content")
        if isinstance(content, str):
            blocks.append({"type": "text", "text": content})
        elif isinstance(content, list):
            blocks.extend(content)
        if idx == 0:
            shared_end = len(blocks)
    if not blocks:
        return messages

    # Corte 1: cierra el texto compartido. Solo si se pidió y si hay algo
    # después — si el primer mensaje es el único, el corte 1 y el 2 serían el
    # mismo punto y gastar dos de los cuatro en el mismo sitio no compra nada.
    if split_header and 0 < shared_end < len(blocks):
        blocks[shared_end - 1] = {
            **blocks[shared_end - 1],
            "cache_control": {"type": "ephemeral"},
        }
    # Corte 2: cierra la cabecera entera.
    blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
    merged = {"role": "system", "content": blocks}
    rest = messages[rest_start:]
    if cache_tail:
        rest = _cache_the_tail(rest)
    return [merged, *rest]


# ── data shapes ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ToolCall:
    """A function-call request emitted by the LLM."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class LLMResponse:
    """Unified result for both plain ``acomplete`` and ``acomplete_with_tools``.

    Spec 065 (T042, requisitos 3.1 y 5.3): ``model`` is the model that actually answered and
    ``fell_back`` whether it was not the first of the chain; ``_call_with_resilience`` fills
    both. ``finish_reason`` is the provider's, as it came."""

    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    model: str = ""
    fell_back: bool = False
    finish_reason: str | None = None
    #: Spec 065 (T052, requisito 4.3): los bloques de razonamiento que devolvió el modelo
    #: (``thinking`` y ``redacted_thinking``, firma incluida), tal cual: vuelven a él mismo
    #: en la siguiente llamada del turno y a ningún otro.
    reasoning_blocks: tuple[dict[str, Any], ...] = ()
    #: Por qué la cadena pasó del primer modelo, si pasó: ``error``, ``timeout``,
    #: ``refusal`` o ``rate_limit`` (``llm.respond_fell_back``, data-model.md §7).
    fallback_reason: str | None = None


@dataclass(frozen=True)
class LLMCall:
    """Auditable record of a provider invocation."""

    tenant_id: uuid.UUID
    role: str
    model: str
    messages: list[dict[str, str]]
    tools: tuple[dict[str, Any], ...] = ()
    # ``extra`` captures any Anthropic-specific kwargs we pass through
    # to LiteLLM that don't fit the OpenAI shape. Today populated by
    # Fase D (Skills): ``container={"skills": [...]}`` +
    # ``extra_headers={"anthropic-beta": "..."}``. Future betas
    # (mcp_servers for Fase E, dreaming for Fase F) plug in the same way
    # without changing the protocol.
    extra: dict[str, Any] = field(default_factory=dict)


# ── routing hop (spec 047, T141) ─────────────────────────────────────────────

#: The router's decision event (``contracts/events.md`` §5). Emitted once per
#: routed call, when the decision is used: that is when it knows whether an
#: alternative answered, how long it took and what it cost.
ROUTE_DECISION_EVENT = "llm.route_decision"

#: How each ``model_profiles.retention_how`` is put on the wire (requisito 41.3).
#: A deployment that declares zero retention by a mechanism not listed here
#: never receives data: the transport refuses before calling.
RETENTION_WIRE: dict[str, dict[str, Any]] = {
    # Responses API and Chat Completions (OpenAI-compatible).
    "store=false": {"store": False},
    # Bedrock. Verified on the wire with T142, when the route exists.
    "data_retention_mode:none": {"data_retention_mode": "none"},
}

#: Thinking budget per reasoning level, for ``reasoning_control = budget``.
REASONING_BUDGET_TOKENS: dict[str, int] = {"low": 1024, "medium": 4096, "high": 16384}

#: The task of a call that does not come through the router, by its role. The
#: whole system goes through this transport, so this is what makes every call
#: reach the meter with a task (requisito 40.1) before C3 routes them all.
TASK_BY_ROLE: dict[str, str] = {
    "classify": "classify",
    "grader": "judge",
    "judge": "judge",
    "companion": "build",
    "builder": "build",
    # Spec 047 (requisito 15.7): the builder's draft job calls with this role
    # (``jobs/handlers/agent_draft.py``).
    "build": "build",
    "vision": "vision",
    "transcribe": "transcribe",
    "summarize": "summarize",
    "translate": "translate",
    "extract": "extract",
    "read_source": "read_source",
    # Spec 047, amendment of 2026-10-29 (61.1): the simulated customer of the
    # agent's tests writes a customer's message — an answer, measured in the
    # tests line with the rest of the pass (``jobs/handlers/agent_tests.py``).
    "customer_sim": "answer",
}
#: Roles that answer the end customer: ``answer`` without tools, ``tool_turn``
#: with them. The pipeline passes the intent as the role.
_CONVERSATION_ROLES = frozenset({"respond", "book", "queue", "info", "escalate", "fallback"})


class UnknownRetention(RuntimeError):
    """The deployment's ``retention_how`` is not one the transport can apply."""


class RetentionNotGuaranteed(RuntimeError):
    """A routed call to a deployment without zero retention: never sent."""


class StructuredOutputInvalid(ValueError):
    """The reply did not validate against the expected shape — our own check,
    which runs always, strict provider or not (requisito 41.3)."""


class NoModelAvailable(RuntimeError):
    """No deployment for the client's residency (40.7): the conversation goes
    to the Inbox with ``no_model`` and Auphere is told."""

    reason = "no_model"

    def __init__(self, decision: RouteDecision) -> None:
        super().__init__(f"no model for task {decision.task}")
        self.decision = decision


class ProviderChainExhausted(RuntimeError):
    """Every deployment of the chain failed (40.6): ``provider_failure``."""

    reason = "provider_failure"

    def __init__(self, decision: RouteDecision) -> None:
        super().__init__(f"every deployment failed for task {decision.task}")
        self.decision = decision


@dataclass(frozen=True)
class RouteHop:
    """One attempt of a routed call: what the transport needs to adapt it."""

    task: str
    deployment: Deployment | None = None
    decision_id: uuid.UUID | None = None
    reasoning: str = "none"
    #: Per client and agent version (``model_resolver.cache_key_for``).
    cache_key: str | None = None
    #: JSON Schema of the expected reply, for structured outputs.
    response_schema: Mapping[str, Any] | None = None
    schema_name: str = "result"


_current_hop: ContextVar[RouteHop | None] = ContextVar("llm_route_hop", default=None)


@contextlib.contextmanager
def routed(hop: RouteHop) -> Iterator[RouteHop]:
    """Every provider call inside goes out adapted to ``hop``."""
    token = _current_hop.set(hop)
    try:
        yield hop
    finally:
        _current_hop.reset(token)


def current_hop() -> RouteHop | None:
    return _current_hop.get()


#: Clasificar con Claude: la etiqueta cabe de sobra y no hay nada que razonar.
#: ``allowed_openai_params``: si el mapa de modelos de LiteLLM aún no conoce el modelo,
#: rechazaría ``thinking`` antes de salir, sin ninguna petición, y clasificaría siempre la
#: reserva sin que se notara. LiteLLM lo consume: no llega al proveedor.
CLASSIFY_ON_ANTHROPIC: Final[dict[str, Any]] = {
    "max_tokens": 32,
    "thinking": {"type": "disabled"},
    "allowed_openai_params": ["thinking"],
}
#: A forced label comes back as a tool call, whose JSON and wrapper cost more output
#: than a bare word: with 32 a cut-off call would fall to ``fallback`` again.
FORCED_LABEL_MAX_TOKENS: Final = 64
#: Spec 102 (D2): ``{"label": …, "silent": …}`` is some ten tokens more than the bare
#: label. Only when the silence is asked: with the mode ``off`` the cap is the one above.
FORCED_SILENT_LABEL_MAX_TOKENS: Final = 96


class EmptyClassification(RuntimeError):
    """El modelo no dio etiqueta (un rechazo llega así): que clasifique el siguiente."""


#: Where the label can be forced, verified on the wire
#: (``tests/unit/test_classifier_reaches_the_provider.py``): OpenAI takes the JSON schema
#: as it is; LiteLLM turns it into a forced tool for Anthropic (``json_tool_call`` with
#: ``tool_choice``) and gives its arguments back as the text. Any other provider gets the
#: request of always and its text is read as a bare word: an unverified parameter there
#: would be a call that fails every time.
_FORCED_LABEL_PREFIXES: Final = ("anthropic/", "openai/")


def label_format(labels: Sequence[str]) -> dict[str, Any]:
    """The ``response_format`` that holds a reply to one of ``labels``: ``{"label": …}``.

    Without it Claude Haiku 5.5 answered the customer instead of labelling the message
    (bug ``el-clasificador-contesta-en-vez-de-clasificar``, staging 2026-11-07)."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "label",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {"label": {"type": "string", "enum": list(labels)}},
                "required": ["label"],
                "additionalProperties": False,
            },
        },
    }


def forces_label(model: str) -> bool:
    """Whether the label classifier forces this model's answer (``label_format``)."""
    return model.startswith(_FORCED_LABEL_PREFIXES)


def silent_label_format(labels: Sequence[str]) -> dict[str, Any]:
    """Spec 102 (D2): :func:`label_format` with ``silent`` next to the label. Both
    required: OpenAI's strict output rejects an optional property."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "label",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "enum": list(labels)},
                    "silent": {"type": "boolean"},
                },
                "required": ["label", "silent"],
                "additionalProperties": False,
            },
        },
    }


def silent_in(raw: str | None) -> bool:
    """Spec 102 (4.4): ``True`` only when the forced JSON says exactly ``"silent": true``.
    A bare word, broken JSON or any other value is ``False``: in doubt, answer."""
    text = (raw or "").strip()
    if not text.startswith(("{", "```")):
        return False
    try:
        data = json.loads(_strip_fence(text))
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("silent") is True


@dataclass(frozen=True)
class Classification:
    """Spec 102 (D2): what the label classifier gave. ``asked`` says whether the model
    that answered was asked for ``silent`` (a forced wire, with the silence on); when it
    was not, ``silent`` is always ``False``."""

    label: str
    silent: bool = False
    asked: bool = False


def label_in(raw: str | None) -> str:
    """The label of a classifier's reply, lowercase: the ``label`` of the forced JSON
    (``intent`` or ``answer`` too), or else the first word of a bare one. «book.» or
    «Book» are still ``book``: changing models cannot send turns to ``fallback`` over a
    full stop. ``""`` when there is none."""
    text = (raw or "").strip()
    if text.startswith(("{", "```")):
        try:
            data = json.loads(_strip_fence(text))
        except ValueError:
            data = None
        if isinstance(data, dict):
            for key in ("label", "intent", "answer"):
                value = data.get(key)
                if isinstance(value, str):
                    return value.strip().lower()
            return ""
    words = re.findall(r"[a-z_]+", text.lower())
    return words[0] if words else ""


def task_for_call(role: str, *, has_tools: bool) -> str | None:
    """The task of this call: the hop's, or the one its role implies."""
    hop = current_hop()
    if hop is not None:
        return hop.task
    if role in TASK_BY_ROLE:
        return TASK_BY_ROLE[role]
    if role in _CONVERSATION_ROLES:
        return "tool_turn" if has_tools else "answer"
    return None


def _canonical(value: Any) -> Any:
    """JSON with sorted keys, recursively: same tools, same bytes (41.4)."""
    return json.loads(json.dumps(value, sort_keys=True, default=str))


def _tool_name(spec: Any) -> str:
    function = spec.get("function") if isinstance(spec, dict) else None
    return str(function.get("name") or "") if isinstance(function, dict) else ""


def _prepare_messages(
    messages: list[dict[str, Any]], *, cache_tail: bool, split_header: bool
) -> list[dict[str, Any]]:
    """Cache marks only where the deployment takes them (41.3). Without a hop,
    or with explicit caching, today's breakpoints; with implicit caching (Gemini,
    OpenAI) or none, the messages go as they are."""
    hop = current_hop()
    if (
        hop is not None
        and hop.deployment is not None
        and hop.deployment.capabilities.cache_mode != "explicit"
    ):
        return list(messages)
    return _with_prompt_caching(messages, cache_tail=cache_tail, split_header=split_header)


def apply_capabilities(kwargs: dict[str, Any], hop: RouteHop) -> dict[str, Any]:
    """Adapt one routed call to its deployment (requisitos 41.3 y 41.4).

    Retention first: a call that could be kept never leaves. Then the stable
    prefix (tools sorted by name, JSON keys sorted), the per-client cache key
    where the provider has one, structured outputs (strict where they exist;
    our own validation runs anyway in the caller) and the reasoning level of
    the task. Dotted tool names are rewritten in ``_proxied_acompletion``,
    which also maps them back on the reply.
    """
    deployment = hop.deployment
    if deployment is None:
        return kwargs
    caps = deployment.capabilities
    if not (deployment.zero_retention and deployment.contract_dpa):
        raise RetentionNotGuaranteed(f"{deployment.key} has no zero-retention contract")
    how = deployment.retention_how
    if how is None or how not in RETENTION_WIRE:
        raise UnknownRetention(f"{deployment.key}: retention_how={how!r}")
    kwargs.update(RETENTION_WIRE[how])

    if caps.cache_key and hop.cache_key:
        kwargs["prompt_cache_key"] = hop.cache_key
    if not caps.context_management:
        kwargs.pop("context_management", None)

    tools = kwargs.get("tools")
    if isinstance(tools, list) and tools:
        kwargs["tools"] = sorted((_canonical(t) for t in tools), key=_tool_name)

    if hop.response_schema is not None:
        if caps.strict_structured_outputs:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": hop.schema_name,
                    "schema": _canonical(dict(hop.response_schema)),
                    "strict": True,
                },
            }
        elif caps.structured_outputs:
            kwargs["response_format"] = {"type": "json_object"}

    profile = profile_for(deployment.model) or profile_for(deployment.key)
    if profile is not None:
        # Spec 065 (T007): el razonamiento de un modelo con perfil lo fija su perfil, no la
        # tarea. Claude 5.5 rechaza ``budget_tokens`` y GPT-5.6 con herramientas exige el
        # razonamiento apagado (research.md §D3, §D12).
        for key, value in profile.request.items():
            kwargs[key] = dict(value) if isinstance(value, Mapping) else value
    elif caps.reasoning_control == "effort":
        kwargs["reasoning_effort"] = hop.reasoning
    elif caps.reasoning_control == "budget" and hop.reasoning in REASONING_BUDGET_TOKENS:
        budget = REASONING_BUDGET_TOKENS[hop.reasoning]
        kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
        # The thinking budget has to fit under the reply's limit.
        ceiling = caps.max_output or budget * 4
        kwargs["max_tokens"] = max(int(kwargs.get("max_tokens") or 0), min(ceiling, budget * 2))
    return kwargs


@dataclass
class _CallLedger:
    """What the provider measured for the routed call in flight."""

    cost_micros: int = 0


_current_ledger: ContextVar[_CallLedger | None] = ContextVar("llm_call_ledger", default=None)


def _call_cost_micros(deployment: Deployment, usage: Mapping[str, int]) -> int:
    """Provider cost of one call, from what it reported and today's price."""
    price = deployment.current_price(datetime.now(UTC).date())
    if price is None:
        return 0
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    cache_write = int(usage.get("cache_creation_input_tokens") or 0)
    prompt = int(usage.get("prompt_tokens") or 0)
    estimate = TokenEstimate(
        input_tokens=max(0, prompt - cache_read - cache_write),
        output_tokens=int(usage.get("completion_tokens") or 0),
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
    )
    return estimate_cost_micros(price, estimate) or 0


def _price_micros(cost_micros: int) -> int:
    """What the partner pays: 2,2 times the cost (ADR-037, research D19)."""
    multiplier: Decimal = Decimal(QUOTA_TARGET_MULTIPLIER)
    return math.ceil(Decimal(cost_micros) * multiplier)


@dataclass
class CooldownBook:
    """Deployments resting after a provider failure (40.6). Process-local, like
    LiteLLM's own router cooldowns without Redis: a cooled deployment in one
    worker is still tried by another, which costs one failed attempt there —
    never a turn."""

    clock: Callable[[], float] = time.monotonic
    _until: dict[str, float] = field(default_factory=dict)

    def cool(self, key: str, seconds: float) -> None:
        self._until[key] = self.clock() + max(0.0, seconds)

    def is_cool(self, key: str) -> bool:
        until = self._until.get(key)
        if until is None:
            return False
        if self.clock() >= until:
            self._until.pop(key, None)
            return False
        return True

    def active(self) -> frozenset[str]:
        return frozenset(k for k in list(self._until) if self.is_cool(k))


_R = TypeVar("_R")
_M = TypeVar("_M", bound=BaseModel)


@dataclass(frozen=True)
class RoutedCall(Generic[_R]):
    """The result of a routed call and what C3 needs to keep the affinity."""

    value: _R
    decision: RouteDecision
    served: str
    fallback_used: bool
    cooled: tuple[str, ...]
    latency_ms: int
    cost_micros: int


# ── provider protocol ────────────────────────────────────────────────────────


class LLMProvider(Protocol):
    async def acomplete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        extra: dict[str, Any] | None = None,
    ) -> str: ...

    async def acomplete_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = ...,
    ) -> LLMResponse: ...

    def astream_complete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, Any]],
        extra: dict[str, Any] | None = ...,
    ) -> AsyncIterator[tuple[str, str]]: ...

    def astream_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = ...,
    ) -> AsyncIterator[tuple[str, str]]: ...


def _with_hop(extra: dict[str, Any] | None) -> dict[str, Any]:
    """What a test double records of the call: its extras and, when routed, the
    hop's task and decision — the graph tests (C3) assert on them."""
    out = dict(extra) if extra else {}
    hop = current_hop()
    if hop is not None:
        out["task"] = hop.task
        out["route_decision_id"] = hop.decision_id
        if hop.deployment is not None:
            out["deployment"] = hop.deployment.key
    return out


# ── in-memory provider ───────────────────────────────────────────────────────


@dataclass
class InMemoryProvider:
    """Test provider. Records every call (including the ``tools`` argument)
    and returns a canned response per role.

    Two configurable hooks:

    - ``responder``: ``LLMCall -> str``. Plain text response. Default echoes
      a deterministic string.
    - ``tool_caller``: ``LLMCall -> list[ToolCall]``. Optional. Used by
      ``acomplete_with_tools`` to script the tool calls the LLM emits — the
      defining feature of function-calling tests. Default: no tool calls.
    """

    calls: list[LLMCall] = field(default_factory=list)
    responder: Callable[[LLMCall], str] | None = None
    tool_caller: Callable[[LLMCall], list[ToolCall]] | None = None
    # Scripted extras for ``astream_complete``: what the summarised
    # thinking looks like, and the usage the provider would report.
    thinking_text: str = ""
    stream_usage: dict[str, int] = field(
        default_factory=lambda: {"prompt_tokens": 100, "completion_tokens": 20}
    )
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    def _record_like_the_canal(self, *, role: str, model: str) -> dict[str, int]:
        """Same choke point as ``LiteLLMProvider._record_call`` for OTel.

        The Companion graph (and every other caller) talks to this double in
        tests. Without this, ``record_llm_call`` only ran on the real
        provider and a Companion turn with ``cache_read > 0`` never appeared
        on ``llm_tokens_total`` — the P5 ratio would look like the cache
        was dead. Native keys, existing ``role`` label (``companion`` when
        the graph asks for it). No partner dimension (WP-15).
        """
        usage = {k: int(v) for k, v in dict(self.stream_usage).items()}
        record_llm_call(model=model, duration_ms=0.0, usage=usage)
        return usage

    async def acomplete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        extra: dict[str, Any] | None = None,
    ) -> str:
        call = LLMCall(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=list(messages),
            extra=_with_hop(extra),
        )
        async with self._lock:
            self.calls.append(call)
        if self.responder is None:
            return f"[{role}:{model}] ok"
        return self.responder(call)

    async def acomplete_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> LLMResponse:
        call = LLMCall(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=list(messages),
            tools=tuple(tools),
            extra=_with_hop(extra),
        )
        async with self._lock:
            self.calls.append(call)
        emitted: list[ToolCall] = []
        if self.tool_caller is not None:
            emitted = list(self.tool_caller(call))
        text = self.responder(call) if self.responder else f"[{role}:{model}] ok"
        return LLMResponse(text=text, tool_calls=tuple(emitted))

    async def astream_complete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """Streaming stand-in: records the call (``extra`` included, so a
        test can assert the ``thinking`` parameter is really being sent) and
        chops the canned answer into word-sized deltas."""
        call = LLMCall(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=list(messages),
            extra=_with_hop(extra),
        )
        async with self._lock:
            self.calls.append(call)
        if self.thinking_text:
            yield ("thinking", self.thinking_text)
        text = self.responder(call) if self.responder else f"[{role}:{model}] ok"
        for i, word in enumerate(text.split(" ")):
            yield ("text", word if i == 0 else f" {word}")
        yield ("usage", json.dumps(self._record_like_the_canal(role=role, model=model)))

    async def astream_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """Doble del bucle de herramientas: ``tool_caller`` guiona lo que
        el modelo pide en cada paso, y ``responder`` lo que escribe.

        Recibe el número de paso en ``LLMCall`` a través de la longitud de
        ``messages``, así que un ``tool_caller`` puede devolver llamadas en
        el primer paso y ninguna en el segundo — que es exactamente la
        forma de un bucle real.
        """
        call = LLMCall(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=list(messages),
            tools=tuple(tools),
            extra=_with_hop(extra),
        )
        async with self._lock:
            self.calls.append(call)
        if self.thinking_text:
            yield ("thinking", self.thinking_text)

        emitted = list(self.tool_caller(call)) if self.tool_caller else []
        text = (
            "" if emitted else (self.responder(call) if self.responder else f"[{role}:{model}] ok")
        )
        for i, word in enumerate(text.split(" ")) if text else ():
            yield ("text", word if i == 0 else f" {word}")
        for tc in emitted:
            yield (
                "tool_call",
                json.dumps({"id": tc.id, "name": tc.name, "arguments": tc.arguments}),
            )
        yield (
            "assistant",
            json.dumps(
                {
                    "role": "assistant",
                    "content": text or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in emitted
                    ]
                    or None,
                }
            ),
        )
        yield ("usage", json.dumps(self._record_like_the_canal(role=role, model=model)))


def _thinking_pieces(delta: Any) -> list[tuple[str, dict[str, Any] | None]]:
    """Trozos de pensamiento de un ``delta``, con su bloque crudo si lo hay.

    LiteLLM entrega el pensamiento de dos formas según el proveedor y la
    versión: como cadena en ``reasoning_content`` o como lista de bloques en
    ``thinking_blocks``. El bloque crudo importa porque lleva la ``signature``
    que Anthropic exige de vuelta.
    """
    out: list[tuple[str, dict[str, Any] | None]] = []
    blocks = getattr(delta, "thinking_blocks", None)
    if isinstance(blocks, list):
        for block in blocks:
            if isinstance(block, dict):
                piece = block.get("thinking") or block.get("text") or ""
                out.append((str(piece), block))
    reasoning = getattr(delta, "reasoning_content", None)
    if isinstance(reasoning, str) and reasoning and not out:
        out.append((reasoning, None))
    return out


def _accumulate_tool_call(pending: dict[int, dict[str, Any]], raw: Any) -> None:
    """Junta los fragmentos de una llamada a herramienta.

    El proveedor manda el ``id`` y el nombre en el primer fragmento y los
    argumentos a cachos de JSON en los siguientes. El único identificador
    estable entre ellos es el ``index``.
    """
    index = getattr(raw, "index", None)
    if index is None:
        index = len(pending)
    slot = pending.setdefault(int(index), {"id": "", "name": "", "arguments": ""})
    call_id = getattr(raw, "id", None)
    if call_id:
        slot["id"] = str(call_id)
    function = getattr(raw, "function", None)
    if function is None:
        return
    name = getattr(function, "name", None)
    if name:
        slot["name"] = str(slot["name"]) + str(name)
    args = getattr(function, "arguments", None)
    if args:
        slot["arguments"] = str(slot["arguments"]) + str(args)


def _finish_tool_call(slot: dict[str, Any]) -> dict[str, Any]:
    """Cierra una llamada acumulada. Unos argumentos que no parsean se
    entregan vacíos: el ejecutor los rechazará con un mensaje que el modelo
    puede corregir, que es mejor que tirar el turno entero."""
    raw = str(slot.get("arguments") or "")
    try:
        arguments = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    return {
        "id": str(slot.get("id") or uuid.uuid4().hex[:12]),
        "name": str(slot.get("name") or ""),
        "arguments": arguments,
    }


#: Spec 065 (T009): ``output_config`` (el esfuerzo del Companion) también es solo de
#: Anthropic. Con Sol como modelo del Companion salía en el cuerpo hacia OpenAI.
#: /cso del 2026-11-20: ``mcp_servers`` lleva el token del servidor MCP del cliente y
#: ``container`` sus Skills; hacia OpenAI no salen nunca.
_ANTHROPIC_ONLY_ON_OPENAI = (
    "thinking",
    "context_management",
    "output_config",
    "mcp_servers",
    "container",
)


def _drop_openai_unsupported(kwargs: dict[str, Any]) -> dict[str, Any]:
    """LiteLLM 1.83 raises UnsupportedParamsError in-process for Anthropic-only
    kwargs on openai hops (drop_params=False). Companion always sends thinking;
    the handler also sends context_management when there are tools. Strip them
    here so the hop reaches the proxy.

    GPT-5.4+/5.6 Chat Completions reject function tools unless
    ``reasoning_effort`` is exactly ``none``. Sol/Terra/Luna default is
    ``medium``; omitting the field is still not none. Set it explicitly
    when tools are present. Stay on ``acompletion`` — no Responses API.

    The staging proxy (LiteLLM 1.74.15) registers Sol/Terra/Luna as bare
    OpenAI aliases, so its param validator 400s ``reasoning_effort``
    unless the TOP-LEVEL HTTP body also carries
    ``allowed_openai_params=["reasoning_effort"]`` (probed 2026-08-30:
    both keys top-level → 200 with tool_calls).

    ``allowed_openai_params`` is a LiteLLM-proxy parameter and ONLY the
    proxy knows it. Sent to the vendor it is a 400 ``Unknown parameter:
    'allowed_openai_params'`` — probed against api.openai.com on
    2026-09-01, with and without tools. So it is stamped only when the
    hop actually goes through the proxy, which after ADR-036 is not a
    given: ``api_base`` is set by ``apply_litellm_proxy_kwargs`` right
    before this function and is empty on a direct-to-vendor deploy,
    which is what production runs. ``reasoning_effort`` itself IS a
    vendor parameter and stays either way: without it, tools on
    gpt-5.6-* are a 400 from OpenAI too (same probe).

    Both keys go through ``extra_body``, NOT as litellm kwargs, on
    purpose: the OpenAI SDK merges ``extra_body`` into the top level of
    the outgoing JSON, which reproduces the verified probe exactly. As
    kwargs, litellm ≥1.83 does two different things instead
    (``responses_api_bridge_check``): ``reasoning_effort`` + tools on a
    gpt-5.4+ model silently reroutes the call to ``/responses``, and
    ``allowed_openai_params`` is consumed client-side and never
    forwarded. Verified against this venv's litellm with an HTTP echo
    server (2026-08-30).
    """
    model = kwargs.get("model")
    if isinstance(model, str) and model.startswith("openai/"):
        for key in _ANTHROPIC_ONLY_ON_OPENAI:
            kwargs.pop(key, None)
        tools = kwargs.get("tools")
        if isinstance(tools, list) and tools:
            # A top-level kwarg would trigger the Responses-API bridge.
            kwargs.pop("reasoning_effort", None)
            extra_body = kwargs.get("extra_body")
            if not isinstance(extra_body, dict):
                extra_body = {}
                kwargs["extra_body"] = extra_body
            extra_body["reasoning_effort"] = "none"
            if kwargs.get("api_base"):
                extra_body["allowed_openai_params"] = ["reasoning_effort"]
            else:
                extra_body.pop("allowed_openai_params", None)
    return kwargs


def _proxy_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Stamp the partner virtual key. Console-injected auth is dropped.

    Con ``llm_proxy_required`` el partner es obligatorio: sin él no hay clave
    virtual que estampar y el hop no puede salir — se queda como el error
    ruidoso que es.

    Sin la bandera (ADR-036) el hop va al vendor, y entonces un tenant **sin
    partner** es un caso legítimo, no un fallo. Demo Farmacia lo es, en
    staging y en producción: exigir aquí el partner mataba su turno con
    ``missing partner virtual key``. La limpieza de la auth inyectada por la
    consola sigue siendo incondicional — la hace ``apply_litellm_proxy_kwargs``.

    Lo que paga Auphere sin partner (el panel de operador) va dentro de
    ``llm_proxy_platform_scope`` y sale con la clave de Auphere.
    """
    if proxy_required():
        require_llm_proxy_payer()
    apply_litellm_proxy_kwargs(kwargs)
    return kwargs


#: Dot → double underscore, same transport contract as
#: ``runtime/companion/tools.py``. GPT-5.6 rejects dots in function names
#: (``Invalid 'tools[0].function.name': string does not match pattern`` —
#: probed 2026-08-31 against the staging proxy), and the whole tool catalog
#: uses dotted names (``booking.check_availability``). The catalog is NOT
#: renamed — dotted names are contract in the UI, evals and audit — so the
#: restriction is solved at the transport, exactly like the Companion does.
_WIRE_SEPARATOR = "__"
_OPENAI_TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _wire_openai_tool_names(kwargs: dict[str, Any], *, force: bool = False) -> dict[str, str]:
    """Rewrite dotted tool names to their wire form for openai/ hops.

    Touches ``tools[]`` and the assistant ``tool_calls`` echoes in the
    message history (OpenAI validates those against the same pattern, and
    the tool-free final iteration still carries the history). Non-streaming
    only: the streaming paths are Companion-only and already send wire
    names. Returns the wire→catalog back-map; empty when nothing changed.

    Spec 047 (41.3): ``force`` does the same for every deployment that
    declares ``tool_name_charset = no_dots``, not only GPT-5.6.
    Spec 065 (T099): and for every ``anthropic/`` hop, which rejects dots too.
    """
    model = kwargs.get("model")
    openai_hop = isinstance(model, str) and model.startswith("openai/")
    if not (force or openai_hop) or kwargs.get("stream"):
        return {}

    back: dict[str, str] = {}
    tools = kwargs.get("tools")
    if isinstance(tools, list) and tools:
        seen: dict[str, str] = {}
        wired_tools: list[Any] = []
        for spec in tools:
            function = spec.get("function") if isinstance(spec, dict) else None
            if isinstance(function, dict):
                name = str(function.get("name") or "")
                wire = name.replace(".", _WIRE_SEPARATOR)
                if seen.setdefault(wire, name) != name:
                    raise RuntimeError(f"{name!r} and {seen[wire]!r} collide on wire name {wire!r}")
                if wire != name:
                    if not _OPENAI_TOOL_NAME.match(wire):
                        raise RuntimeError(
                            f"tool name {name!r} is invalid on the wire even as {wire!r}"
                        )
                    back[wire] = name
                    spec = {**spec, "function": {**function, "name": wire}}
            wired_tools.append(spec)
        if back:
            kwargs["tools"] = wired_tools

    messages = kwargs.get("messages")
    if isinstance(messages, list):
        rewritten: list[Any] = []
        changed = False
        for message in messages:
            calls = message.get("tool_calls") if isinstance(message, dict) else None
            if isinstance(calls, list) and calls:
                new_calls: list[Any] = []
                for call in calls:
                    function = call.get("function") if isinstance(call, dict) else None
                    if isinstance(function, dict):
                        name = str(function.get("name") or "")
                        wire = name.replace(".", _WIRE_SEPARATOR)
                        if wire != name:
                            call = {**call, "function": {**function, "name": wire}}
                            changed = True
                    new_calls.append(call)
                message = {**message, "tool_calls": new_calls}
            rewritten.append(message)
        if changed:
            kwargs["messages"] = rewritten

    return back


def _unwire_response_tool_calls(response: Any, back: dict[str, str]) -> None:
    """Map the provider's wire tool names back to catalog names, in place.
    Handles both dict-shaped responses (tests) and litellm ModelResponse."""
    try:
        choices = response["choices"]
    except (TypeError, KeyError, IndexError):
        choices = getattr(response, "choices", None)
    for choice in choices or []:
        message = (
            choice.get("message") if isinstance(choice, dict) else getattr(choice, "message", None)
        )
        calls = (
            message.get("tool_calls")
            if isinstance(message, dict)
            else getattr(message, "tool_calls", None)
        )
        for call in calls or []:
            function = (
                call.get("function") if isinstance(call, dict) else getattr(call, "function", None)
            )
            if function is None:
                continue
            name = (
                function.get("name")
                if isinstance(function, dict)
                else getattr(function, "name", None)
            )
            if isinstance(name, str) and name in back:
                if isinstance(function, dict):
                    function["name"] = back[name]
                else:
                    function.name = back[name]


async def _proxied_acompletion(litellm: Any, kwargs: dict[str, Any]) -> Any:
    """Single hop: catalog id, same api_base, no vendor fallback.

    A routed hop (spec 047) is adapted to its deployment first — retention
    before anything, so a call that could be kept never reaches the vendor —
    and the OpenAI-specific rules below still apply on top."""
    model = kwargs.get("model")
    require_hop_model(model if isinstance(model, str) else "")
    hop = current_hop()
    no_dots = False
    if hop is not None and hop.deployment is not None:
        apply_capabilities(kwargs, hop)
        no_dots = hop.deployment.capabilities.tool_name_charset == "no_dots"
    _proxy_kwargs(kwargs)
    _drop_openai_unsupported(kwargs)
    # Spec 065 (T099): Anthropic tampoco admite el punto (``tools.0.custom.name: String should
    # match pattern '^[a-zA-Z0-9_-]{1,128}$'``). Sin esto, todo turno de Claude con
    # herramientas por el camino directo recibía un 400 y lo terminaba la reserva.
    anthropic_hop = isinstance(model, str) and _is_anthropic(model)
    back = _wire_openai_tool_names(kwargs, force=no_dots or anthropic_hop)
    try:
        response = await litellm.acompletion(**kwargs)
    except Exception as exc:
        raise_mapped_proxy_failure(exc)
        raise
    if back:
        _unwire_response_tool_calls(response, back)
    return response


# ── el perfil de cada salto (spec 065, T052) ─────────────────────────────────


class ProviderRefused(RuntimeError):
    """El proveedor no quiso responder: ``finish_reason == "content_filter"``, que es como
    llega un ``stop_reason: "refusal"`` de Claude 5.5 (sin excepción y con el texto parcial,
    si lo hay; research.md §D3). Es un fallo (requisito 4.4): el texto parcial se descarta,
    no se reintenta en el mismo modelo y pasa a la reserva."""

    def __init__(self, model: str) -> None:
        super().__init__(f"{model} refused to answer")
        self.model = model


#: Clases de error de un plazo agotado, por nombre, como ``_FAST_RETRY_ERROR_NAMES``.
_TIMEOUT_ERROR_NAMES = frozenset({"Timeout", "APITimeoutError", "ReadTimeout", "ConnectTimeout"})


def fallback_reason(exc: BaseException | None) -> str | None:
    """Por qué se dejó un modelo, de la clase **original** del error (``raise … from``):
    un 429 que el proxy convierte en ``LLMProxyUnavailable`` sigue siendo ``rate_limit``."""
    if exc is None:
        return None
    chain = [exc] if exc.__cause__ is None else [exc, exc.__cause__]
    if any(isinstance(e, ProviderRefused) for e in chain):
        return "refusal"
    names = {type(e).__name__ for e in chain}
    if names & _TIMEOUT_ERROR_NAMES or any(isinstance(e, TimeoutError) for e in chain):
        return "timeout"
    if "RateLimitError" in names or any(getattr(e, "status_code", None) == 429 for e in chain):
        return "rate_limit"
    return "error"


#: Quién escribió un mensaje de herramientas del turno (``pipeline._assistant_tool_message``).
#: Solo vive en la memoria del turno: :func:`messages_for` lo quita antes de cada llamada.
SERVED_BY_KEY: Final = "nexus_served_by"
#: Lo que LiteLLM reenvía tal cual a OpenAI en un mensaje del asistente (research.md §D3).
_REASONING_KEYS = ("thinking_blocks", "reasoning_content", "provider_specific_fields")


def _is_anthropic(model: str) -> bool:
    return model.startswith("anthropic/")


def messages_for(model: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Los mensajes del turno saneados para ``model`` (research.md §D4.4). Copia: lo que el
    turno ya envió no cambia.

    - Hacia OpenAI (y cualquier otro que no sea Anthropic): sin razonamiento ni
      ``tool_calls[].index``.
    - Hacia Anthropic: los bloques de razonamiento solo vuelven al modelo que los escribió.
    - Siempre sin :data:`SERVED_BY_KEY`.

    Con un hilo sin razonamiento, lo que sale es lo de antes de la 065, byte a byte."""
    out: list[dict[str, Any]] = []
    for message in messages:
        if message.get("role") != "assistant":
            out.append(message)
            continue
        clean = dict(message)
        author = clean.pop(SERVED_BY_KEY, None)
        if not _is_anthropic(model):
            for key in _REASONING_KEYS:
                clean.pop(key, None)
            calls = clean.get("tool_calls")
            if isinstance(calls, list):
                clean["tool_calls"] = [
                    {k: v for k, v in c.items() if k != "index"} if isinstance(c, dict) else c
                    for c in calls
                ]
        elif author is not None and author != model:
            for key in _REASONING_KEYS:
                clean.pop(key, None)
        out.append(clean if clean != message else message)
    return out


def crosses_into(model: str, messages: list[dict[str, Any]]) -> bool:
    """¿Entra ``model`` en un turno con herramientas que llamó **otro** modelo? Solo cuenta
    para un perfil con modo de cruce (Sonnet 5.5, research.md §D5.4): sigue el turno con el
    razonamiento apagado, porque los bloques del otro ni existen ni se pueden comprobar."""
    profile = profile_for(model)
    if profile is None or profile.cross_in_request is None:
        return False
    return any(
        m.get("role") == "assistant"
        and m.get("tool_calls")
        and m.get(SERVED_BY_KEY, model) != model
        for m in messages
    )


def _forced(tool_choice: Any) -> bool:
    if isinstance(tool_choice, str):
        return tool_choice not in {"none", "auto"}
    if isinstance(tool_choice, Mapping):
        return tool_choice.get("type") not in {"none", "auto"}
    return False


def _join_betas(*values: Any) -> str:
    seen: dict[str, None] = {}
    for value in values:
        for beta in str(value or "").split(","):
            if beta.strip():
                seen.setdefault(beta.strip(), None)
    return ",".join(seen)


def respond_hop_extra(
    model: str,
    extra: Mapping[str, Any] | None,
    *,
    tools: bool,
    crossed: bool = False,
    prefix_mismatch: str | None = None,
) -> dict[str, Any] | None:
    """Lo que lleva una llamada de conversación a ``model`` según su perfil (research.md
    §D3, §D4, §D5.4, §D7, §D12): los kwargs del perfil, el razonamiento con su
    ``block_binding`` y su beta (o el del cruce, sin nada más), ``max_tokens``, el plazo y lo
    que pide quien llama (``tool_choice``, Skills, MCP), sin lo prohibido y con las betas
    unidas.

    Un modelo sin perfil sale como hoy: ``extra`` tal cual (CE-005). ``prefix_mismatch``
    cambia el ``drop_block`` del perfil (la batería real corre con ``"error"``, §D9.2)."""
    profile: RespondProfile | None = profile_for(model)
    if profile is None:
        return dict(extra) if extra else None
    out: dict[str, Any] = {}
    if tools or profile.family != "openai":
        # GPT-5.6 sin herramientas sale como hoy: el razonamiento apagado solo lo exige Chat
        # Completions con herramientas (§D3).
        out.update(copy.deepcopy(dict(profile.request)))
    out.update(copy.deepcopy(dict(profile.turn_request or {})))
    headers: dict[str, Any] = {}
    if crossed and profile.cross_in_request is not None:
        # Nada más dentro de ``thinking``: ``block_binding`` junto a ``between_tools`` es un
        # 400 (§D5.4).
        out.update(copy.deepcopy(dict(profile.cross_in_request)))
    elif profile.block_binding is not None:
        binding = dict(profile.block_binding)
        if prefix_mismatch:
            binding["prefix_mismatch_behavior"] = prefix_mismatch
        out["thinking"] = {
            **dict(out.get("thinking") or {"type": "adaptive"}),
            "block_binding": binding,
        }
        headers["anthropic-beta"] = BLOCK_BINDING_BETA
    if "thinking" in out:
        # Si el mapa de LiteLLM no conociera el modelo, rechazaría ``thinking`` antes de
        # salir; con esto lo deja pasar. LiteLLM lo consume: no llega al proveedor.
        out["allowed_openai_params"] = ["thinking"]
    if profile.max_tokens is not None:
        out["max_tokens"] = profile.max_tokens
    out["timeout"] = profile.timeout_s
    for key, value in (extra or {}).items():
        if key in profile.forbidden:
            continue
        if key == "tool_choice" and FORCED_TOOL_CHOICE in profile.forbidden and _forced(value):
            continue
        if key == "extra_headers":
            merged = {**dict(value or {}), **headers}
            if "anthropic-beta" in headers and (value or {}).get("anthropic-beta"):
                merged["anthropic-beta"] = _join_betas(
                    value["anthropic-beta"], headers["anthropic-beta"]
                )
            headers = merged
            continue
        out.setdefault(key, value)
    if headers:
        out["extra_headers"] = headers
    return out


@dataclass
class TurnModelPin:
    """El modelo de un turno (research.md §D5.3, data-model.md §6): la cadena es el elegido
    y su reserva, y cuando la reserva responde una llamada, el resto del turno sigue con
    ella. ``crossed``: entró tras herramientas de otro modelo y sigue con el razonamiento
    apagado (§D5.4)."""

    chosen: str
    reserve: str | None = None
    pinned: str | None = None
    crossed: bool = False

    @property
    def current(self) -> str:
        return self.pinned or self.chosen

    def models(self) -> tuple[str, ...]:
        if self.pinned:
            return (self.pinned,)
        return tuple(dict.fromkeys(m for m in (self.chosen, self.reserve) if m))

    def answered(self, model: str, *, crossed: bool) -> None:
        if model and model != self.chosen and self.pinned is None:
            self.pinned = model
            self.crossed = crossed

    def keeps_reasoning(self) -> bool:
        """¿Razona el modelo que va a responder? Entonces el turno solo añade (§D4.2)."""
        profile = profile_for(self.current)
        return profile is not None and profile.keeps_reasoning


# ── litellm provider ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Completion:
    """Spec 063 (requisito 3): una respuesta del modelo con cómo terminó, para el
    constructor. ``finish_reason == "length"`` es una salida cortada."""

    text: str
    finish_reason: str | None
    output_tokens: int | None


def supports_json_object(model: str) -> bool:
    """¿Admite el modelo ``response_format={"type": "json_object"}``? Lo dice el mapa
    de LiteLLM; un modelo que no conoce, o un error al preguntar, es que no."""
    try:
        from nexus_api.core.litellm_map import litellm_module

        litellm = litellm_module()

        params = litellm.get_supported_openai_params(model=model)
    except Exception:
        return False
    return params is not None and "response_format" in params


def _finish_and_tokens(response: Any) -> tuple[str | None, int | None]:
    choice = response["choices"][0]
    finish = getattr(choice, "finish_reason", None)
    if finish is None and isinstance(choice, dict):
        finish = choice.get("finish_reason")
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    tokens = (
        usage.get("completion_tokens")
        if isinstance(usage, dict)
        else getattr(usage, "completion_tokens", None)
    )
    return (
        str(finish) if finish is not None else None,
        int(tokens) if tokens is not None else None,
    )


@dataclass
class LiteLLMProvider:
    """Real provider. Imports LiteLLM eagerly in ``__post_init__`` so the
    sync ``sys.path.append(os.getcwd())`` LiteLLM does on first import
    happens at construction (server startup, off the event loop) — not
    inside the first ASGI request, where blockbuster (LangGraph dev)
    rejects it. Tests use ``InMemoryProvider`` and never instantiate
    this class, so the heavy import stays out of the unit-test path.

    ``context_management`` controls the Anthropic context-editing feature
    (Fase A — claude-platform-integration). When set, the dict is forwarded
    to ``litellm.acompletion`` on every call that carries tools (handler
    ReAct loops). LiteLLM's Anthropic adapter takes care of adding the
    ``context-management-2025-06-27`` beta header automatically — see
    ``litellm/llms/anthropic/chat/transformation.py::_ensure_context_management_beta_header``.

    Pass ``context_management=None`` (e.g. tests, or via
    ``NEXUS_CONTEXT_EDITING_ENABLED=0``) to disable the feature without
    code changes. The classify call never carries tools, so context
    editing is a no-op for it regardless.
    """

    timeout_s: float = 30.0
    #: Reintentos del SDK del proveedor ante un corte. ``None``: los suyos (dos). Un
    #: trabajo que escribe mucho pone 0 y un plazo largo: repetir una generación que
    #: no cupo en el plazo paga lo mismo tres veces y termina igual (el constructor en
    #: staging, 2026-11-04: tres cortes de 30 s y 91 s de espera por trabajo).
    max_retries: int | None = None
    context_management: dict[str, Any] | None = field(
        default_factory=default_context_management_from_env
    )
    #: Segundo punto de corte de caché, móvil, sobre el último mensaje
    #: (:func:`_cache_the_tail`). **Apagado por defecto**: el agente de cliente
    #: y los dos playgrounds usan este mismo proveedor y son carga viva, así
    #: que cambiarles el comportamiento para arreglar un problema del Companion
    #: es exactamente cómo se rompe algo que funcionaba.
    #:
    #: Lo enciende quien tenga un bucle agéntico largo, que es donde el
    #: historial sin cachear crece de forma cuadrática. Se generaliza —o no—
    #: cuando haya semanas de ``cache_read`` medido en producción.
    cache_tail: bool = False
    #: Parte la cabecera en dos puntos de corte (spec 015, R3.1). **Apagado por
    #: defecto, por la misma razón que ``cache_tail``**: lo enciende quien tenga
    #: en la cabecera un bloque estable y otro que varía —hoy solo el Companion
    #: con teammate—. El agente de cliente y los playgrounds comparten esta
    #: clase y son carga viva.
    split_header: bool = False
    #: Spec 047 (40.1): a call without a task fails here instead of reaching
    #: the vendor. Off in production — there it is logged as an anomaly
    #: (``llm.task_missing``) and the call goes out — and on in the tests that
    #: check every call site carries one.
    require_task: bool = False

    def __post_init__(self) -> None:
        # Pre-import litellm so the first acomplete() doesn't pay the
        # synchronous ``sys.path.append(os.getcwd())`` at import time
        # during a request. Cached in module-level state thereafter.
        from nexus_api.core.litellm_map import litellm_module

        litellm_module()

    async def acomplete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        extra: dict[str, Any] | None = None,
    ) -> str:
        response = await self._raw_complete(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=messages,
            tools=None,
            extra=extra,
        )
        choices = response["choices"]
        if not choices:
            raise RuntimeError("provider returned no choices")
        return str(choices[0]["message"]["content"] or "")

    async def acomplete_detailed(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        extra: dict[str, Any] | None = None,
    ) -> Completion:
        """``acomplete`` con cómo terminó el modelo y cuántos tokens escribió
        (spec 063): el constructor distingue una salida cortada de una ilegible."""
        response = await self._raw_complete(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=messages,
            tools=None,
            extra=extra,
        )
        if not response["choices"]:
            raise RuntimeError("provider returned no choices")
        finish, tokens = _finish_and_tokens(response)
        text = str(response["choices"][0]["message"]["content"] or "")
        return Completion(text=text, finish_reason=finish, output_tokens=tokens)

    async def acomplete_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> LLMResponse:
        response = await self._raw_complete(
            tenant_id=tenant_id,
            role=role,
            model=model,
            messages=messages,
            tools=tools or None,
            extra=extra,
        )
        choices = response["choices"]
        if not choices:
            raise RuntimeError("provider returned no choices")
        msg = choices[0]["message"]
        finish = choices[0].get("finish_reason")
        if finish == "content_filter":
            # Spec 065 (T052, requisito 4.4): un rechazo es un fallo, sin su texto parcial.
            raise ProviderRefused(model)
        text = str(msg.get("content") or "")
        blocks = msg.get("thinking_blocks") or ()
        emitted: list[ToolCall] = []
        for raw in msg.get("tool_calls") or []:
            fn = raw.get("function") or {}
            args_raw = fn.get("arguments")
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
            except json.JSONDecodeError:
                args = {}
            emitted.append(
                ToolCall(
                    id=str(raw.get("id") or ""),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )
        return LLMResponse(
            text=text,
            tool_calls=tuple(emitted),
            finish_reason=str(finish) if finish is not None else None,
            reasoning_blocks=tuple(dict(b) for b in blocks if isinstance(b, Mapping)),
        )

    async def _raw_complete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]] | None,
        extra: dict[str, Any] | None = None,
    ) -> Any:
        from nexus_api.core.litellm_map import litellm_module

        litellm = litellm_module()

        task = self._task_or_refuse(tenant_id=tenant_id, role=role, model=model, tools=tools)
        kwargs: dict[str, Any] = {
            "model": model,
            # Prompt caching: mark the stable system prefix as a cache
            # breakpoint so repeated turns / loop iterations reuse it — where
            # the deployment takes marks (spec 047, 41.3).
            "messages": _prepare_messages(
                messages, cache_tail=self.cache_tail, split_header=self.split_header
            ),
            "metadata": {"tenant_id": str(tenant_id), "role": role},
            "timeout": self.timeout_s,
        }
        if self.max_retries is not None:
            kwargs["max_retries"] = self.max_retries
        if tools:
            kwargs["tools"] = tools
            # Context editing only makes sense for calls that carry tools —
            # ``clear_tool_uses_20250919`` operates on the tool_use /
            # tool_result pairs in messages. classify() carries no tools so
            # we skip the field there entirely (no beta header, no edits).
            if self.context_management is not None:
                kwargs["context_management"] = self.context_management
        # Per-call passthrough for Anthropic-specific kwargs (Fase D
        # Skills: ``container``, ``extra_headers``; future Fase E/F can
        # plug ``mcp_servers`` here without touching the protocol). We
        # MERGE rather than overwrite so cache_control / context_management
        # set above survive; if the caller intentionally wants to replace
        # them they pass the same key in ``extra`` and that wins.
        if extra:
            for key, value in extra.items():
                if key == "extra_headers" and "extra_headers" in kwargs:
                    # Anthropic headers — combine instead of clobber so a
                    # caller that adds Skills betas doesn't drop the
                    # context-management beta LiteLLM injected itself.
                    merged = dict(kwargs.get("extra_headers") or {})
                    merged.update(value or {})
                    kwargs["extra_headers"] = merged
                else:
                    kwargs[key] = value

        # Sanity: if a future change ever turns batching on globally, surface it
        # immediately rather than letting it ship.
        global_router = getattr(litellm, "default_router", None)
        if global_router is not None and getattr(global_router, "enable_batching", False):
            record_isolation_event(
                ISOLATION_LLM_BATCH_CROSS_TENANT,
                tenant_id,
                {"role": role, "model": model},
            )
            raise RuntimeError(
                "litellm batching is enabled globally; refusing to invoke for "
                f"tenant {tenant_id!s} — see architecture/agent-isolation.md garantía 7"
            )

        # Per-call latency + token/cache telemetry. This is the single choke
        # point every litellm call (classify, respond, grader, multimodal) of
        # every agent flows through, so one INFO event here gives us the whole
        # latency picture we were missing — where turn time goes and whether
        # the Anthropic prompt cache is actually hitting (cache_read > 0).
        started = time.perf_counter()
        response = await _proxied_acompletion(litellm, kwargs)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        await self._record_call(
            tenant_id=tenant_id,
            role=role,
            model=model,
            elapsed_ms=elapsed_ms,
            has_tools=bool(tools),
            usage_counts=usage_fields(response),
            task=task,
        )
        return response

    def _task_or_refuse(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        tools: Sequence[Any] | None,
    ) -> str | None:
        """Every call carries its task (40.1). Without one: refused under
        ``require_task``, an anomaly otherwise."""
        task = task_for_call(role, has_tools=bool(tools))
        if task is None:
            if self.require_task:
                raise MissingTask(f"call without task (role={role!r})")
            log.warning("llm.task_missing", tenant_id=str(tenant_id), role=role, model=model)
        return task

    async def astream_complete(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """Streaming completion — yields ``(kind, text)`` with ``kind`` in
        ``{"text", "thinking"}``, then a final ``("usage", json)`` chunk.

        Built for the Companion (CO-01): its drawer has to show words
        appearing, and the honest context-window meter needs the
        ``input_tokens`` the provider reports for THIS call — an estimate
        from characters would miss the system prompt, the tool definitions
        and the tool results, which are most of the prefix in this agent.

        The post-call telemetry is the SAME ``_record_call`` the buffered
        path uses. That matters more than it looks: ``record_llm_usage`` is
        the single choke point every LLM call in the system flows through,
        and a second streaming path with its own copy would silently stop
        billing the Companion the first time one of the two drifted.
        """
        from nexus_api.core.litellm_map import litellm_module

        litellm = litellm_module()

        task = self._task_or_refuse(tenant_id=tenant_id, role=role, model=model, tools=None)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": _prepare_messages(
                messages, cache_tail=self.cache_tail, split_header=self.split_header
            ),
            "metadata": {"tenant_id": str(tenant_id), "role": role},
            "timeout": self.timeout_s,
            "stream": True,
            # Without this the final chunk carries no usage and both the
            # cost meter and the context-window meter go blind.
            "stream_options": {"include_usage": True},
        }
        for key, value in (extra or {}).items():
            kwargs[key] = value

        # Spec 096: el flujo entero, en una zona sin texto (4.4).
        with llm_call(
            tenant_id=tenant_id, role=role, model=model, task=task, has_tools=False
        ) as this_call:
            started = time.perf_counter()
            usage_counts: dict[str, int] = {}
            this_call.attempt(model)
            try:
                stream = await _proxied_acompletion(litellm, kwargs)
                async for chunk in stream:
                    chunk_usage = usage_fields(chunk)
                    if any(chunk_usage.values()):
                        usage_counts = chunk_usage
                    for choice in getattr(chunk, "choices", None) or []:
                        delta = getattr(choice, "delta", None)
                        if delta is None:
                            continue
                        thinking = getattr(delta, "thinking_blocks", None) or getattr(
                            delta, "reasoning_content", None
                        )
                        if isinstance(thinking, str) and thinking:
                            yield ("thinking", thinking)
                        elif isinstance(thinking, list):
                            for block in thinking:
                                piece = (
                                    block.get("thinking") or block.get("text") or ""
                                    if isinstance(block, dict)
                                    else ""
                                )
                                if piece:
                                    yield ("thinking", str(piece))
                        content = getattr(delta, "content", None)
                        if isinstance(content, str) and content:
                            yield ("text", content)
                this_call.answered(model=model, usage=usage_counts)
            finally:
                elapsed_ms = round((time.perf_counter() - started) * 1000)
                await self._record_call(
                    tenant_id=tenant_id,
                    role=role,
                    model=model,
                    elapsed_ms=elapsed_ms,
                    has_tools=False,
                    usage_counts=usage_counts,
                    task=task,
                )
        yield ("usage", json.dumps(usage_counts))

    async def astream_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """Un paso del bucle de herramientas del Companion, en streaming.

        Hermano de :meth:`astream_complete` y con la misma telemetría —el
        mismo ``_record_call``—, porque el punto de estrangulamiento del
        consumo tiene que seguir siendo uno solo. Un tercer camino con su
        propia copia dejaría de facturar el Companion en cuanto uno de los
        tres se moviera, y sin error que lo delate.

        Cede ``(kind, payload)``:

        - ``text`` / ``thinking`` — trozos, tal cual llegan;
        - ``tool_call`` — una llamada YA COMPLETA (``{id, name,
          arguments}``), no fragmentos: el proveedor manda los argumentos a
          cachos de JSON y entregarlos a medias no le sirve a nadie;
        - ``assistant`` — el mensaje del asistente reconstruido, listo para
          volver a ``messages``. Lleva los ``thinking_blocks`` con su firma:
          con pensamiento activo, Anthropic **exige** que vuelvan tal cual
          junto a los resultados de herramienta, y perderlos es un 400, no
          un detalle estético;
        - ``usage`` — el recuento final del proveedor.
        """
        from nexus_api.core.litellm_map import litellm_module

        litellm = litellm_module()

        task = self._task_or_refuse(tenant_id=tenant_id, role=role, model=model, tools=tools)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": _prepare_messages(
                messages, cache_tail=self.cache_tail, split_header=self.split_header
            ),
            "tools": tools,
            "metadata": {"tenant_id": str(tenant_id), "role": role},
            "timeout": self.timeout_s,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        for key, value in (extra or {}).items():
            kwargs[key] = value

        # Spec 096: el flujo entero, en una zona sin texto (4.4).
        with llm_call(
            tenant_id=tenant_id, role=role, model=model, task=task, has_tools=True
        ) as this_call:
            started = time.perf_counter()
            usage_counts: dict[str, int] = {}
            text_parts: list[str] = []
            thinking_blocks: list[dict[str, Any]] = []
            # índice del proveedor → llamada a medio montar. El índice es el
            # único identificador estable entre fragmentos: el ``id`` llega solo
            # en el primero y el nombre puede llegar troceado.
            pending: dict[int, dict[str, Any]] = {}
            this_call.attempt(model)
            try:
                stream = await _proxied_acompletion(litellm, kwargs)
                async for chunk in stream:
                    chunk_usage = usage_fields(chunk)
                    if any(chunk_usage.values()):
                        usage_counts = chunk_usage
                    for choice in getattr(chunk, "choices", None) or []:
                        delta = getattr(choice, "delta", None)
                        if delta is None:
                            continue
                        for piece, block in _thinking_pieces(delta):
                            if block is not None:
                                thinking_blocks.append(block)
                            if piece:
                                yield ("thinking", piece)
                        content = getattr(delta, "content", None)
                        if isinstance(content, str) and content:
                            text_parts.append(content)
                            yield ("text", content)
                        for raw in getattr(delta, "tool_calls", None) or []:
                            _accumulate_tool_call(pending, raw)
                this_call.answered(model=model, usage=usage_counts)
            finally:
                elapsed_ms = round((time.perf_counter() - started) * 1000)
                await self._record_call(
                    tenant_id=tenant_id,
                    role=role,
                    model=model,
                    elapsed_ms=elapsed_ms,
                    has_tools=True,
                    usage_counts=usage_counts,
                    task=task,
                )

        emitted = [_finish_tool_call(c) for _idx, c in sorted(pending.items())]
        for call in emitted:
            yield ("tool_call", json.dumps(call))
        text = "".join(text_parts)
        assistant: dict[str, Any] = {"role": "assistant", "content": text or None}
        if thinking_blocks:
            assistant["thinking_blocks"] = thinking_blocks
        if emitted:
            assistant["tool_calls"] = [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])},
                }
                for c in emitted
            ]
        yield ("assistant", json.dumps(assistant))
        yield ("usage", json.dumps(usage_counts))

    async def _record_call(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        model: str,
        elapsed_ms: int,
        has_tools: bool,
        usage_counts: dict[str, int],
        task: str | None = None,
    ) -> None:
        """Telemetry + metering of one provider invocation.

        Shared by the buffered and the streaming path. The closing event
        ``llm.call_complete`` is no longer written here, once per attempt:
        spec 096 writes it once per logical call, from ``llm_call``. What
        this attempt reported (the real provider, its tokens — ``cache_read``
        > 0 says the prompt cache hit — and whether it carried tools) goes to
        that open call.
        """
        hop = current_hop()
        deployment = hop.deployment if hop is not None else None
        call = current_llm_call()
        if call is not None:
            call.served(
                provider=deployment.provider if deployment is not None else provider_of(model),
                usage=usage_counts,
                has_tools=has_tools,
                task=task,
            )
        # WP-05: llm_call_ms + llm_tokens_total (the cache-read ratio panel
        # derives from these counters). Never raises.
        record_llm_call(model=model, duration_ms=elapsed_ms, usage=usage_counts)
        # WP-17: los mismos tokens, pero para FACTURAR. Las métricas de
        # arriba son agregados de observabilidad; esto es el hecho contable
        # por tenant. Mismo sitio porque es el único por el que pasan todas
        # las llamadas del sistema. Solo cuenta cantidades — el precio lo
        # pone el consumidor desde ``model_profiles``. Fuera de un turno
        # (evals, scripts) es no-op.
        record_llm_usage(
            model=model,
            provider=deployment.provider if deployment is not None else provider_of(model),
            usage=usage_counts,
            task=task,
            route_decision_id=hop.decision_id if hop is not None else None,
        )
        # Spec 047 (40.10): what a routed call cost counts against the turn's
        # ceiling, and the router reports it in ``llm.route_decision``.
        if deployment is not None:
            cost = _call_cost_micros(deployment, usage_counts)
            ledger = _current_ledger.get()
            if ledger is not None:
                ledger.cost_micros += cost
            budget = current_turn_budget()
            if budget is not None:
                budget.add_cost(cost)
        # WP-06: hourly token counters for the cache-ratio alert. Best-effort.
        with contextlib.suppress(Exception):
            from nexus_api.core.redis_client import get_redis

            redis = get_redis()
            hour_window = int(time.time()) // 3600
            for usage_key, label in (
                ("prompt_tokens", "input"),
                ("cache_read_input_tokens", "cache_read"),
            ):
                value = usage_counts.get(usage_key)
                if value:
                    token_key = f"nexus:alert:llmtok:{label}:{hour_window}"
                    await redis.incrby(token_key, value)
                    await redis.expire(token_key, 7_200)
        # WP-02: one Langfuse generation per call, with token counts and
        # tenant_id as metadata. Noop when Langfuse is disabled; never raises.
        record_generation(
            tenant_id=tenant_id,
            role=role,
            model=model,
            usage=usage_counts,
            latency_ms=elapsed_ms,
        )


# ── Router ────────────────────────────────────────────────────────────────────


@dataclass
class LLMRouter:
    """Picks a model per role and invokes the provider — with retry and
    cross-model fallback baked in (ADR-023 / agent-quality-roadmap E4).

    Every call tries the primary model up to ``_MAX_ATTEMPTS_PER_MODEL``
    times, then the ``fallback_model``. A transient provider error
    (timeout, 5xx, quota) no longer kills the turn. The error only
    propagates if EVERY model and retry is exhausted — the caller (the
    pipeline node) then degrades gracefully.

    ``classify`` and ``respond`` are plain text completions.
    ``respond_with_tools`` is the function-calling entry point used by the
    handler ReAct loop.
    """

    provider: LLMProvider
    classify_model: str
    respond_model: str
    fallback_model: str
    #: Spec 047 (40.6): deployments resting after a provider failure.
    cooldowns: CooldownBook = field(default_factory=CooldownBook)
    #: Backoff between attempts of a routed call; None = ``_RETRY_BACKOFF_S``.
    retry_backoff_s: float | None = None
    #: Requisito 69.1: si no responde el clasificador, clasifica este. Las simulaciones no
    #: dan reserva a responder, pero sin reserva aquí una caída de Anthropic sería un fallo
    #: del agente en la prueba. Vacío: ``fallback_model``.
    classify_fallback_model: str = ""
    #: Spec 065 (research.md §D9.2): ``prefix_mismatch_behavior`` de los modelos que razonan.
    #: ``None``: el del perfil (``drop_block``); la batería real pone ``"error"``.
    prefix_mismatch_behavior: str | None = None

    @property
    def classify_fallback(self) -> str:
        return self.classify_fallback_model or self.fallback_model

    async def _call_with_resilience(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        models: tuple[str, ...],
        invoke: Callable[[str], Awaitable[_T]],
    ) -> _T:
        """Run ``invoke(model)`` across ``models`` with per-model retries.

        ``invoke`` is the actual provider call, parametrised by model name.
        Returns the first success; raises the last exception only when
        every model and retry has failed.
        """
        # Spec 096: la llamada lógica entera, en una zona sin texto (4.4).
        with llm_call(tenant_id=tenant_id, role=role, model=models[0], chain=True) as call:
            last_exc: Exception | None = None
            #: El último error del modelo anterior: por qué la cadena siguió (T042).
            left_because: Exception | None = None
            for model in models:
                if last_exc is not None:
                    left_because = last_exc
                for attempt in range(_MAX_ATTEMPTS_PER_MODEL):
                    # Spec 047 (40.10): every attempt is a call against the turn's
                    # ceiling, when C3 has set one. Outside the ``try``: reaching the
                    # limit is not a model failure to fall back from.
                    budget = current_turn_budget()
                    if budget is not None:
                        budget.before_call()
                    call.attempt(model)
                    try:
                        value = await invoke(model)
                    except Exception as exc:
                        last_exc = exc
                        fast_retry = _is_fast_retry_error(exc)
                        log.warning(
                            "llm.attempt_failed",
                            tenant_id=str(tenant_id),
                            role=role,
                            model=model,
                            attempt=attempt,
                            error=exc,
                            fast_retry=fast_retry,
                            **_error_classes(exc),
                        )
                        if isinstance(exc, ProviderRefused):
                            # Spec 065 (requisito 4.4): a refusal is not retried on the same
                            # model; the chain goes on to the reserve.
                            break
                        # A dead pooled socket fails in ~1ms; retry it on a fresh
                        # connection immediately instead of paying the backoff.
                        # Everything else (rate limits, …) still backs off.
                        if attempt + 1 < _MAX_ATTEMPTS_PER_MODEL and not fast_retry:
                            await asyncio.sleep(_RETRY_BACKOFF_S * (attempt + 1))
                        continue
                    if isinstance(value, LLMResponse):
                        # Spec 065 (T042): the model that answered, not the one that was asked,
                        # and why the chain moved past the first one.
                        fell_back = model != models[0]
                        served = dataclasses.replace(
                            value,
                            model=model,
                            fell_back=fell_back,
                            fallback_reason=fallback_reason(left_because) if fell_back else None,
                        )
                        call.answered(model=model)
                        return cast(_T, served)
                    call.answered(model=model)
                    return value
            assert last_exc is not None  # the loop ran at least once
            # Spec 096: ``llm_call`` cierra la llamada como ``exhausted``.
            raise last_exc

    def _model_chain(self, primary: str, extra: Sequence[str] = ()) -> tuple[str, ...]:
        """Primary model, then the tenant's own fallbacks (WP-19), then the
        global fallback. De-duplicated, order preserved: a model repeated in
        the chain would be retried twice for nothing but latency."""
        chain = [primary, *extra]
        if self.fallback_model:
            chain.append(self.fallback_model)
        return tuple(dict.fromkeys(m for m in chain if m))

    async def classify(
        self,
        *,
        tenant_id: uuid.UUID,
        messages: list[dict[str, str]],
        models: Sequence[str] = (),
        labels: Sequence[str] = (),
    ) -> str:
        """``models`` is the tenant's resolved chain (WP-19). Empty = the
        global classify model.

        ``labels`` are the only answers that count. Where the wire is known to take it
        (``_FORCED_LABEL_PREFIXES``) the reply is forced to one of them, and a reply that
        carries one comes back as that bare label, spelt as in ``labels``. Anything else
        comes back as the model wrote it, for the caller to fall back on: the chain is not
        walked again for it (an empty reply still is, :class:`EmptyClassification`)."""
        classified = await self.classify_turn(
            tenant_id=tenant_id, messages=messages, models=models, labels=labels
        )
        return classified.label

    async def classify_turn(
        self,
        *,
        tenant_id: uuid.UUID,
        messages: list[dict[str, str]],
        models: Sequence[str] = (),
        labels: Sequence[str] = (),
        silence: bool = False,
        silence_messages: list[dict[str, str]] | None = None,
    ) -> Classification:
        """:meth:`classify`, and spec 102 (D2): with ``silence``, a forced wire is asked
        for ``{"label", "silent"}`` in the same call, with ``silence_messages`` (the
        prompt with the closing rule) when given. Without it, the request is the one of
        :meth:`classify` byte for byte. A model that cannot be forced is never asked and
        never silent, and gets ``messages``, today's request, also in a mixed chain."""

        async def invoke(model: str) -> Classification:
            extra: dict[str, Any] = {}
            # Requisito 69: una palabra. Solo aquí, en la etiqueta suelta: el tipado y el
            # sector usan el mismo rol y necesitan más salida.
            if model.startswith("anthropic/"):
                extra.update(CLASSIFY_ON_ANTHROPIC)
            asked = bool(silence and labels and forces_label(model))
            if labels and model.startswith(_FORCED_LABEL_PREFIXES):
                extra["response_format"] = (
                    silent_label_format(labels) if asked else label_format(labels)
                )
                if "max_tokens" in extra:
                    extra["max_tokens"] = (
                        FORCED_SILENT_LABEL_MAX_TOKENS if asked else FORCED_LABEL_MAX_TOKENS
                    )
            options: dict[str, Any] = {"extra": extra} if extra else {}
            text = await self.provider.acomplete(
                tenant_id=tenant_id,
                role="classify",
                model=model,
                messages=silence_messages if asked and silence_messages is not None else messages,
                **options,
            )
            if not text.strip():
                raise EmptyClassification(model)
            label = label_in(text)
            known = next((k for k in labels if k.lower() == label), text)
            return Classification(label=known, silent=asked and silent_in(text), asked=asked)

        chain = [self.classify_model, self.classify_fallback]
        return await self._call_with_resilience(
            tenant_id=tenant_id,
            role="classify",
            models=tuple(models) or tuple(dict.fromkeys(m for m in chain if m)),
            invoke=invoke,
        )

    async def respond(
        self,
        *,
        tenant_id: uuid.UUID,
        messages: list[dict[str, str]],
        model_override: str | None = None,
    ) -> str:
        async def invoke(model: str) -> str:
            # Spec 065: the agent's model goes out with its profile here too (the rewrite).
            hop = respond_hop_extra(
                model, None, tools=False, prefix_mismatch=self.prefix_mismatch_behavior
            )
            return await self.provider.acomplete(
                tenant_id=tenant_id,
                role="respond",
                model=model,
                messages=messages,
                **({"extra": hop} if hop else {}),
            )

        return await self._call_with_resilience(
            tenant_id=tenant_id,
            role="respond",
            # Spec 065 (T042): the agent's model when the caller has it (the grader's
            # rewrite), not the global one.
            models=self._model_chain(model_override or self.respond_model),
            invoke=invoke,
        )

    async def respond_with_tools(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
        model_override: str | None = None,
        fallback_override: Sequence[str] = (),
        pin: TurnModelPin | None = None,
    ) -> LLMResponse:
        """Function-calling completion for the handler ReAct loop. ``role``
        is the intent (``book``, ``queue``, …) so traces can attribute the
        tool selection. Retries + falls back like every router call.

        ``extra`` carries Anthropic-specific kwargs (container, extra_headers,
        mcp_servers) the caller wants the provider to passthrough — Fase D
        Skills uses it, future Fase E (MCP connector) will too.

        Spec 065 (T052): every hop goes out with **its** model's profile
        (:func:`respond_hop_extra`) and the thread sanitized for it
        (:func:`messages_for`). With a ``pin`` the chain is the turn's — the
        chosen model and its cross-family reserve, then only the reserve once
        it answered — and ``model_override`` / ``fallback_override`` are not used.
        """

        async def invoke(model: str) -> LLMResponse:
            return await self.provider.acomplete_with_tools(
                tenant_id=tenant_id,
                role=role,
                model=model,
                messages=messages_for(model, messages),
                tools=tools,
                extra=respond_hop_extra(
                    model,
                    extra,
                    tools=bool(tools),
                    crossed=crosses_into(model, messages),
                    prefix_mismatch=self.prefix_mismatch_behavior,
                ),
            )

        if pin is not None:
            models = pin.models()
        else:
            # Per-tenant override wins over the global respond model; the global
            # fallback closes the chain so resilience never depends on config.
            models = self._model_chain(model_override or self.respond_model, fallback_override)
        response = await self._call_with_resilience(
            tenant_id=tenant_id,
            role=role,
            models=models,
            invoke=invoke,
        )
        if pin is not None:
            pin.answered(response.model, crossed=crosses_into(response.model, messages))
        return response

    # ── routed calls (spec 047, T141) ────────────────────────────────────

    async def complete_routed(
        self,
        *,
        decision: RouteDecision,
        tenant_id: uuid.UUID,
        messages: list[dict[str, str]],
        role: str | None = None,
    ) -> RoutedCall[str]:
        """A plain completion along the decision's chain."""

        async def invoke(model: str) -> str:
            return await self.provider.acomplete(
                tenant_id=tenant_id,
                role=role or decision.task,
                model=model,
                messages=messages,
            )

        return await self._routed(decision=decision, tenant_id=tenant_id, invoke=invoke)

    async def complete_structured(
        self,
        *,
        decision: RouteDecision,
        tenant_id: uuid.UUID,
        messages: list[dict[str, str]],
        output: type[_M],
        role: str | None = None,
    ) -> RoutedCall[_M]:
        """A typed completion: strict structured outputs where the deployment has
        them, and our own validation **always** (41.3). An invalid reply raises
        :class:`StructuredOutputInvalid`; it is not a provider failure, so it
        neither falls back nor cools anything."""

        async def invoke(model: str) -> str:
            return await self.provider.acomplete(
                tenant_id=tenant_id,
                role=role or decision.task,
                model=model,
                messages=messages,
            )

        raw = await self._routed(
            decision=decision,
            tenant_id=tenant_id,
            invoke=invoke,
            response_schema=output.model_json_schema(),
            schema_name=output.__name__.lower(),
        )
        try:
            parsed = output.model_validate_json(_strip_fence(raw.value))
        except ValidationError as exc:
            raise StructuredOutputInvalid(f"{decision.task}: {exc.error_count()} errors") from exc
        return RoutedCall(
            value=parsed,
            decision=raw.decision,
            served=raw.served,
            fallback_used=raw.fallback_used,
            cooled=raw.cooled,
            latency_ms=raw.latency_ms,
            cost_micros=raw.cost_micros,
        )

    async def respond_routed(
        self,
        *,
        decision: RouteDecision,
        tenant_id: uuid.UUID,
        role: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
    ) -> RoutedCall[LLMResponse]:
        """One step of the ReAct loop along the decision's chain."""

        async def invoke(model: str) -> LLMResponse:
            return await self.provider.acomplete_with_tools(
                tenant_id=tenant_id,
                role=role,
                model=model,
                messages=messages_for(model, messages),
                tools=tools,
                extra=extra,
            )

        return await self._routed(decision=decision, tenant_id=tenant_id, invoke=invoke)

    async def _routed(
        self,
        *,
        decision: RouteDecision,
        tenant_id: uuid.UUID,
        invoke: Callable[[str], Awaitable[_R]],
        response_schema: Mapping[str, Any] | None = None,
        schema_name: str = "result",
    ) -> RoutedCall[_R]:
        """Walk the chain: the chosen deployment, then its alternatives in the
        same turn (40.6). A deployment whose provider failed after the retries
        is cooled for its catalog time and skipped while it rests. Logs
        ``llm.route_decision`` once, success or not."""
        if decision.tenant_id != tenant_id:
            # A decision is one client's: never the key to another's call (garantía 7).
            raise IsolationViolation("route decision used for another tenant")
        started = time.perf_counter()
        ledger = _CallLedger()
        ledger_token = _current_ledger.set(ledger)
        cooled: list[str] = []
        backoff = _RETRY_BACKOFF_S if self.retry_backoff_s is None else self.retry_backoff_s
        # Spec 096: la llamada lógica entera, en una zona sin texto (4.4).
        with llm_call(
            tenant_id=tenant_id,
            role=decision.task,
            model=decision.chosen or "",
            task=decision.task,
            chain=True,
        ) as call:
            try:
                if not decision.chain:
                    raise NoModelAvailable(decision)
                for deployment in decision.chain:
                    if self.cooldowns.is_cool(deployment.key):
                        continue
                    hop = RouteHop(
                        task=decision.task,
                        deployment=deployment,
                        decision_id=decision.id,
                        reasoning=decision.reasoning,
                        cache_key=decision.cache_key,
                        response_schema=response_schema,
                        schema_name=schema_name,
                    )
                    failure: Exception | None = None
                    for attempt in range(_MAX_ATTEMPTS_PER_MODEL):
                        budget = current_turn_budget()
                        if budget is not None:
                            budget.before_call()
                        call.attempt(deployment.key)
                        try:
                            with routed(hop):
                                value = await invoke(deployment.key)
                        except (UnknownRetention, RetentionNotGuaranteed) as exc:
                            # A catalog error, not a provider one: never retried,
                            # never cooled, and the next alternative has its own rule.
                            log.error(
                                "llm.retention_refused",
                                tenant_id=str(tenant_id),
                                deployment=deployment.key,
                                error=exc,
                            )
                            failure = exc
                            break
                        except Exception as exc:
                            failure = exc
                            fast = _is_fast_retry_error(exc)
                            log.warning(
                                "llm.attempt_failed",
                                tenant_id=str(tenant_id),
                                role=decision.task,
                                model=deployment.key,
                                attempt=attempt,
                                error=exc,
                                fast_retry=fast,
                                **_error_classes(exc),
                            )
                            if attempt + 1 < _MAX_ATTEMPTS_PER_MODEL and not fast:
                                await asyncio.sleep(backoff * (attempt + 1))
                        else:
                            latency_ms = round((time.perf_counter() - started) * 1000)
                            self._log_decision(
                                decision,
                                served=deployment.key,
                                latency_ms=latency_ms,
                                cost_micros=ledger.cost_micros,
                            )
                            call.answered(model=deployment.key)
                            return RoutedCall(
                                value=value,
                                decision=decision,
                                served=deployment.key,
                                fallback_used=deployment.key != decision.chosen,
                                cooled=tuple(cooled),
                                latency_ms=latency_ms,
                                cost_micros=ledger.cost_micros,
                            )
                    if failure is not None and _is_provider_failure(failure):
                        seconds = deployment.capabilities.cooldown_s
                        self.cooldowns.cool(deployment.key, seconds)
                        cooled.append(deployment.key)
                        log.warning(
                            "llm.cooldown",
                            tenant_id=str(tenant_id),
                            deployment=deployment.key,
                            seconds=seconds,
                        )
                raise ProviderChainExhausted(decision)
            except BaseException:
                self._log_decision(
                    decision,
                    served=None,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    cost_micros=ledger.cost_micros,
                )
                raise
            finally:
                _current_ledger.reset(ledger_token)

    @staticmethod
    def _log_decision(
        decision: RouteDecision, *, served: str | None, latency_ms: int, cost_micros: int
    ) -> None:
        """``llm.route_decision`` (``events.md`` §5, garantía 6): client and
        agent, the task and its policy, who was discarded and why, who answered —
        and no text of the conversation."""
        log.info(
            ROUTE_DECISION_EVENT,
            tenant_id=str(decision.tenant_id),
            agent_id=None if decision.agent_id is None else str(decision.agent_id),
            # What ``usage_records.route_decision_id`` points at.
            decision_id=str(decision.id),
            agent_version=decision.agent_version,
            turn_id=decision.turn_id,
            job_id=decision.job_id,
            conversation_id=decision.conversation_id,
            task=decision.task,
            profile=decision.profile,
            policy_version=decision.policy_version,
            candidates_rejected=[r.as_log() for r in decision.rejected],
            chosen=decision.chosen,
            fallback_used=served if served is not None and served != decision.chosen else None,
            escalated=decision.escalated,
            latency_ms=latency_ms,
            cost_micros=cost_micros,
            price_micros=_price_micros(cost_micros),
        )

    async def call_with_fallback(
        self,
        *,
        tenant_id: uuid.UUID,
        role: str,
        primary_model: str,
        messages: list[dict[str, str]],
    ) -> tuple[str, str]:
        try:
            text = await self.provider.acomplete(
                tenant_id=tenant_id,
                role=role,
                model=primary_model,
                messages=messages,
            )
            return text, primary_model
        except Exception as exc:
            log.warning(
                "llm.primary_failed_using_fallback",
                tenant_id=str(tenant_id),
                role=role,
                primary_model=primary_model,
                fallback_model=self.fallback_model,
                error=exc,
            )
            text = await self.provider.acomplete(
                tenant_id=tenant_id,
                role=role,
                model=self.fallback_model,
                messages=messages,
            )
            return text, self.fallback_model


def _strip_fence(raw: str) -> str:
    """Some models wrap JSON in a markdown fence even when told not to."""
    text = raw.strip()
    if text.startswith("```"):
        first_nl = text.find("\n")
        text = text[first_nl + 1 :] if first_nl != -1 else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text


def build_default_router(
    *,
    classify_model: str,
    respond_model: str,
    fallback_model: str,
    use_inmemory: bool,
) -> LLMRouter:
    provider: LLMProvider = InMemoryProvider() if use_inmemory else LiteLLMProvider()
    return LLMRouter(
        provider=provider,
        classify_model=classify_model,
        respond_model=respond_model,
        fallback_model=fallback_model,
    )


__all__ = [
    "DEFAULT_CONTEXT_MANAGEMENT",
    "REASONING_BUDGET_TOKENS",
    "RETENTION_WIRE",
    "ROUTE_DECISION_EVENT",
    "SERVED_BY_KEY",
    "TASK_BY_ROLE",
    "Classification",
    "Completion",
    "CooldownBook",
    "InMemoryProvider",
    "LLMCall",
    "LLMProvider",
    "LLMResponse",
    "LLMRouter",
    "LiteLLMProvider",
    "NoModelAvailable",
    "ProviderChainExhausted",
    "ProviderRefused",
    "RetentionNotGuaranteed",
    "RouteHop",
    "RoutedCall",
    "StructuredOutputInvalid",
    "ToolCall",
    "TurnModelPin",
    "UnknownRetention",
    "apply_capabilities",
    "build_default_router",
    "crosses_into",
    "current_hop",
    "default_context_management_from_env",
    "fallback_reason",
    "forces_label",
    "label_format",
    "label_in",
    "litellm_kwargs_contract",
    "messages_for",
    "respond_hop_extra",
    "routed",
    "silent_in",
    "silent_label_format",
    "supports_json_object",
    "task_for_call",
]


# Re-export a typed callable shape for handlers that pass a plain function:
LLMCallable = Callable[..., Awaitable[str]]

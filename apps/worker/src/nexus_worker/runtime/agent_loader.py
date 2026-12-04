"""AgentLoader — resolves a tenant's active ``agent_config`` to a runtime bundle.

The bundle holds:
- ``system_prompt``: the pre-rendered prompt verbatim (no Jinja in runtime —
  garantía 5).
- ``tools``: the whitelist as a frozenset for O(1) ``in`` checks. This is the
  ONLY tool surface the pipeline ever sees — handlers ``call_with_whitelist``
  through this set, never against the global catalog (garantía 2).
- ``policies``: opaque JSONB for the handlers.
- ``version``, ``version_id``: useful for traces and the no-redeploy promote
  test.

Caching:
- Per-process ``OrderedDict`` LRU keyed by ``tenant_id``.
- Invalidation arrives via ``invalidate(tenant_id)``. The promote subscriber
  drives that on every ``nexus:agent_config:promote`` message.
- A staged version that is NOT promoted does not change the active row, so we
  never need to invalidate on stage.
- Spec 047 (research D4): a change of the business profile **recompiles** the
  active version in place (``nexus_api.services.business.compilation``) — same
  version, new ``system_prompt_rendered`` — and, after its commit, publishes
  ``<tenant_id>:<agent_id>`` on the same channel. That is what drops the entry
  here, so the next message uses the new hours or price without a publish.

The bundle also carries the profile's hours (``policies[RUNTIME_KEY]``, never
persisted): the per-turn operating block computes «open now?» from them, with
night shifts and special dates, instead of from ``policies.console.schedule``.

The loader opens its own SQLAlchemy session inside ``tenant_scoped_session``
so it can be called from worker code that already has a transaction open
(e.g. the persistence layer); the gotcha from block B (RLS only takes effect
inside an active transaction) is satisfied here.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
import structlog
from nexus_api.core.errors import IsolationViolation
from nexus_api.core.respond_profiles import ANTHROPIC_MCP, ANTHROPIC_SKILLS
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Agent, BusinessProfile, ModelProfile, Tenant
from nexus_api.repositories import AgentConfigRepository
from nexus_api.services.business.hours import RUNTIME_KEY, runtime_snapshot
from nexus_api.services.business.profile import ClockFormat, business_clock
from nexus_api.services.reception import targets_of

from nexus_worker.runtime.model_resolver import ModelBinding, load_bindings

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ReceptionTarget:
    """Spec 047 (requisito 53): un destino de Recepción, con su nombre de hoy y
    cuándo derivarle. Lo pinta la nota de Recepción en su turno; lo decide la
    herramienta, que vuelve a leer la lista de la versión publicada."""

    agent_id: uuid.UUID
    name: str
    when: str


@dataclass(frozen=True)
class AgentBundle:
    tenant_id: uuid.UUID
    version: int
    version_id: uuid.UUID
    system_prompt: str
    tools: frozenset[str]
    policies: dict[str, Any] = field(default_factory=dict)
    # Fase D — Anthropic Skills attached to this agent_config. Each
    # element: ``{"skill_id": str, "version": str | "latest",
    # "channels": tuple[str, ...]}``. Empty tuple = no skills, the
    # handler skips Skills injection entirely. ``channels`` is the
    # optional channel-gate: when non-empty, the skill is only injected
    # if ``state.channel_type`` is in the tuple. Empty / missing =
    # inject for every channel. Tuple (not list) for immutability of
    # the frozen dataclass.
    runtime_skills: tuple[dict[str, Any], ...] = ()
    # Fase E — Anthropic MCP connector servers. Each element:
    # ``{name, url, allowed_tools, credential_key}``. Empty tuple =
    # no servers configured; the handler skips ``mcp_servers``
    # + the mcp-client beta header entirely. The auth token is resolved
    # per-turn from tenant_credentials by ``credential_key``.
    runtime_mcp_servers: tuple[dict[str, Any], ...] = ()

    # IANA timezone of the business (tenants.timezone). Default UTC so
    # existing constructors keep compiling; pipeline._now_note reads this.
    timezone: str = "UTC"

    # Spec 091 (research D4) — how the business says its hours: the **effective**
    # format, ``business_clock(country, chosen=time_format)``, so the one chosen in
    # the profile reaches the agent and not only the country's. Default «24h»: a
    # bundle built by hand speaks as before 091. Cached with the rest of the bundle
    # and dropped with it on ``PROMOTE_CHANNEL``.
    clock: ClockFormat = "24h"

    # Per-config runtime feature flags (migration 0035). Travel with the
    # config through STAGED → ACTIVE so activation is auditable and
    # rollback is atomic with the rest of the config.
    runtime_memory_tool: bool = False
    runtime_outcome_grader: bool = False
    runtime_mcp_connector: bool = False
    #: Spec 047 (37.4): ``own`` = la memoria del contacto es solo de este agente.
    memory_scope: str = "shared"

    # WP-21 — cuándo corre el grader cuando ``runtime_outcome_grader``
    # está activo. Viaja en el bundle como el resto de flags: activar
    # el muestreo es una promoción de config, no una variable de
    # entorno, así que es auditable y se revierte con un rollback.
    grader_mode: str = "sampled"
    grader_sample_rate: float = 0.10

    # WP-19 — elección de modelo por rol de ESTE tenant
    # (``tenant_model_bindings``). Viaja con el bundle porque comparte
    # ciclo de vida y caché: se lee en la misma sesión scopeada, así que
    # la RLS de la tabla es quien aísla, y se invalida con el mismo
    # ``invalidate(tenant_id)`` que ya dispara el promote. Vacío = este
    # tenant no ha elegido nada y el runtime usa la configuración global,
    # que es el comportamiento anterior a WP-19.
    model_bindings: dict[str, ModelBinding] = field(default_factory=dict)

    # Spec 030 — which of the client's agents this is. ``None`` only for
    # bundles built by hand (tests, evals) before agents existed.
    agent_id: uuid.UUID | None = None

    # Spec 047 (research D4) — the fingerprint of the prompt that answers:
    # ``agent_version_compilations.sha256`` of the compilation, for traces.
    prompt_sha256: str = ""

    # Spec 047 (requisito 53) — the agents this version may hand a conversation
    # to, when it is «Recepción» (``AgentSpec.reception``). Empty for any other.
    reception_targets: tuple[ReceptionTarget, ...] = ()

    # Spec 065 (requisito 2.1) — the model this agent chose to answer with, and who chose
    # it (``partner`` / ``operator``). ``None``: Auphere's default for this environment.
    respond_model: str | None = None
    respond_model_set_by: str | None = None

    @property
    def agent_needs(self) -> frozenset[str]:
        """What this agent uses that only some models can run (requisito 4.8)."""
        needs: set[str] = set()
        if self.runtime_skills:
            needs.add(ANTHROPIC_SKILLS)
        if self.runtime_mcp_connector:
            needs.add(ANTHROPIC_MCP)
        return frozenset(needs)


#: Cache key: the tenant and the agent; ``None`` = «the principal agent».
CacheKey = tuple[uuid.UUID, uuid.UUID | None]


class AgentLoader:
    """Per-process loader. Threadsafe via an asyncio lock.

    The cache is keyed by ``(tenant_id, agent_id)`` — the active version of
    that agent is whatever the DB says it is at fetch time. Spec 030: a client
    may have several agents, so the tenant alone is no longer a key — two
    agents of one client sharing an entry would answer with each other's
    prompt and tools. ``agent_id = None`` means «the principal agent», what
    every caller that does not name one (evals, the QA pipeline) gets.
    """

    def __init__(self, max_size: int = 64) -> None:
        self._cache: OrderedDict[CacheKey, AgentBundle] = OrderedDict()
        self._max_size = max_size
        self._lock = asyncio.Lock()

    async def load(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None = None) -> AgentBundle:
        key: CacheKey = (tenant_id, agent_id)
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached

        bundle = await self._fetch(tenant_id, agent_id)

        async with self._lock:
            self._cache[key] = bundle
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_size:
                self._cache.popitem(last=False)
        return bundle

    def prime(self, bundle: AgentBundle) -> None:
        """Seed the cache with a pre-built bundle, bypassing the DB fetch.

        The eval runner uses this to pin the loader to a SPECIFIC
        ``agent_config`` version — including a STAGED candidate that is
        not the active row — so the real pipeline evaluates the exact
        config under test rather than whatever ``get_active()`` returns.
        ``load`` then returns this bundle for ``bundle.tenant_id`` until
        it is invalidated.

        Sync on purpose: callers prime the loader at setup time, before
        any concurrent ``load`` is awaited, so the lock is unnecessary.

        Spec 030: the pinned bundle answers for its agent **and** for the
        principal — the eval pipeline does not always name an agent.
        """
        for key in {(bundle.tenant_id, bundle.agent_id), (bundle.tenant_id, None)}:
            self._cache[key] = bundle
            self._cache.move_to_end(key)

    async def invalidate(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None = None) -> None:
        """Without an agent: every agent of the tenant (what a promotion of
        any of them, a timezone change or a model binding needs). With one:
        that agent and the principal's entry, which may be the same agent."""
        async with self._lock:
            if agent_id is None:
                for key in [k for k in self._cache if k[0] == tenant_id]:
                    self._cache.pop(key, None)
            else:
                self._cache.pop((tenant_id, agent_id), None)
                self._cache.pop((tenant_id, None), None)
        log.info(
            "agent_loader.invalidated",
            tenant_id=str(tenant_id),
            agent_id=str(agent_id) if agent_id else None,
        )

    async def invalidate_many(self, tenant_ids: Iterable[uuid.UUID]) -> None:
        wanted = set(tenant_ids)
        async with self._lock:
            for key in [k for k in self._cache if k[0] in wanted]:
                self._cache.pop(key, None)

    def cache_size(self) -> int:
        return len(self._cache)

    # ── internals ─────────────────────────────────────────────────────────

    async def _fetch(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None = None) -> AgentBundle:
        """Open a tenant-scoped session and read the active config row.

        ``tenant_scoped_session`` performs ``set_config('app.tenant_id', …)``
        + ``SET LOCAL ROLE nexus_app`` inside an open transaction so RLS
        actually applies (block B gotcha #1).
        """
        sm = get_sessionmaker()
        async with sm() as session, tenant_scoped_session(session, tenant_id):
            repo = AgentConfigRepository(session)
            cfg = await repo.get_active(agent_id=agent_id)
            if cfg is None:
                raise IsolationViolation(
                    f"no active agent_config for tenant {tenant_id}"
                    f" (agent {agent_id or 'principal'}) — refusing to run"
                )
            return await bundle_of(session, tenant_id, cfg)


_default_loader: AgentLoader | None = None


def get_default_loader() -> AgentLoader:
    """Process-singleton used by the streaming consumer. Tests typically
    construct their own ``AgentLoader`` and pass it explicitly."""
    global _default_loader
    if _default_loader is None:
        _default_loader = AgentLoader()
    return _default_loader


def reset_default_loader() -> None:
    global _default_loader
    _default_loader = None


async def bundle_of(session: Any, tenant_id: uuid.UUID, cfg: Any) -> AgentBundle:
    """The whole bundle of ``cfg`` — the active version or any other one (spec
    047, T085: the playground and the tests run a draft with the same model
    bindings, flags, agent and timezone the channel would use). Must run inside
    the client's scoped session."""
    # Misma sesión scopeada: la RLS de ``tenant_model_bindings``
    # es lo que impide ver la elección de otro tenant.
    model_bindings = await load_bindings(session, tenant_id)
    tenant_tz = await session.scalar(sa.select(Tenant.timezone).where(Tenant.id == tenant_id))
    # Same scoped session: the profile's tables force RLS.
    business_hours = await runtime_snapshot(session, tenant_id)
    return AgentBundle(
        tenant_id=tenant_id,
        agent_id=cfg.agent_id,
        timezone=str(tenant_tz or "UTC"),
        clock=await _clock_of(session, tenant_id),
        version=cfg.version,
        version_id=cfg.id,
        system_prompt=cfg.system_prompt_rendered,
        prompt_sha256=hashlib.sha256(cfg.system_prompt_rendered.encode()).hexdigest(),
        tools=frozenset(cfg.tools or ()),
        policies={**dict(cfg.policies or {}), RUNTIME_KEY: business_hours},
        memory_scope=str(
            ((getattr(cfg, "spec", None) or {}).get("memory") or {}).get("scope") or "shared"
        ),
        runtime_skills=tuple(
            {
                "skill_id": str(s.get("skill_id", "")),
                "version": str(s.get("version", "latest")),
                "channels": tuple(str(c) for c in (s.get("channels") or ())),
            }
            for s in (cfg.runtime_skills or ())
            if isinstance(s, dict) and s.get("skill_id")
        ),
        runtime_mcp_servers=tuple(
            {
                "name": str(s.get("name", "")),
                "url": str(s.get("url", "")),
                "allowed_tools": tuple(str(t) for t in (s.get("allowed_tools") or ())),
                "credential_key": str(s.get("credential_key", "")),
            }
            for s in (cfg.runtime_mcp_servers or ())
            if isinstance(s, dict) and s.get("name") and s.get("url")
        ),
        runtime_memory_tool=bool(cfg.runtime_memory_tool),
        runtime_outcome_grader=bool(cfg.runtime_outcome_grader),
        runtime_mcp_connector=bool(cfg.runtime_mcp_connector),
        grader_mode=str(cfg.grader_mode or "sampled"),
        grader_sample_rate=float(cfg.grader_sample_rate or 0),
        model_bindings=model_bindings,
        reception_targets=await _reception_targets(session, cfg),
        **await _respond_choice(session, cfg.agent_id),
    )


async def _clock_of(session: Any, tenant_id: uuid.UUID) -> ClockFormat:
    """Spec 091 (research D4): the effective clock of the business — the format
    chosen in its profile, else its country's, else «24h» as today. Same scoped
    session: ``business_profiles`` forces RLS. No profile yet: «24h»."""
    row = (
        await session.execute(
            sa.select(BusinessProfile.country, BusinessProfile.time_format).where(
                BusinessProfile.tenant_id == tenant_id
            )
        )
    ).one_or_none()
    country, chosen = (row[0], row[1]) if row is not None else (None, None)
    return business_clock(country, chosen=chosen)


async def _respond_choice(session: Any, agent_id: uuid.UUID | None) -> dict[str, str | None]:
    """Spec 065 (T012): the agent's choice of model, read in the client's scoped session.

    By the agent's id and with no ``tenant_id`` of its own: the forced RLS of ``agents``
    is what keeps another client's agent out, as for the rest of the bundle."""
    if agent_id is None:
        return {"respond_model": None, "respond_model_set_by": None}
    row = (
        await session.execute(
            sa.select(ModelProfile.model_id, Agent.respond_model_set_by)
            .join(ModelProfile, ModelProfile.id == Agent.respond_model_profile_id)
            .where(Agent.id == agent_id)
        )
    ).one_or_none()
    if row is None:
        return {"respond_model": None, "respond_model_set_by": None}
    return {"respond_model": str(row[0]), "respond_model_set_by": str(row[1])}


async def _reception_targets(session: Any, cfg: Any) -> tuple[ReceptionTarget, ...]:
    """Spec 047 (requisito 53): los destinos de Recepción de ``cfg``, con su
    nombre de hoy y en el orden de la lista. Uno que ya no existe para el cliente
    (la RLS) o que está archivado no se ofrece; uno en pausa sí, y la
    herramienta dice que no está disponible."""
    targets = targets_of(getattr(cfg, "spec", None))
    if not targets:
        return ()
    names = dict(
        (
            await session.execute(
                sa.select(Agent.id, Agent.name).where(
                    Agent.id.in_([t.agent_id for t in targets]), Agent.lifecycle != "archived"
                )
            )
        )
        .tuples()
        .all()
    )
    return tuple(
        ReceptionTarget(agent_id=t.agent_id, name=str(names[t.agent_id]), when=t.when)
        for t in targets
        if t.agent_id in names
    )

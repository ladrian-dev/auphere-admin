"""LangGraph state for the agent pipeline.

All fields are replace-on-write — the LangGraph default. Each turn dispatches
exactly one handler so ``tool_calls`` does not need an additive reducer; if
we used one, the previous turn's entries would carry over via the
checkpointer-restored state and the handler would *append* on top of them.

Identity fields (``tenant_id`` etc.) are duplicated into the state so traces
are self-describing; the source of truth for repo/tool dispatch is still
``nexus_api.core.tenant_context`` (set by the consumer before the run).
"""

from __future__ import annotations

import uuid
from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # WP-20 — degradación por presupuesto blando. Las pone el
    # dispatcher ANTES de invocar el grafo; los nodos las leen para
    # bajar de modelo y/o saltarse el grader. Ausentes = sin degradar.
    budget_degrade_model: bool
    budget_disable_grader: bool

    # Identity (set at entry, never mutated by nodes)
    tenant_id: str
    # Spec 030 — the client's agent that answers on this number. Absent =
    # the principal agent (evals, QA, anything built before agents existed).
    agent_id: str
    channel_id: str
    # The channel medium this turn runs on — "whatsapp", "web", … (mirrors
    # ``ChannelType``). Carried so the ``ucm_formatter`` node degrades the
    # UCM for the right channel instead of assuming WhatsApp. The QA
    # Playground runs on a tenant's "web" channel; the production
    # dispatcher on "whatsapp". Optional (``total=False``): nodes fall
    # back to "whatsapp" when a caller omits it.
    channel_type: str
    user_id: str
    conversation_id: str
    customer_id: str
    inbound_message_id: str

    # Inbound payload
    user_message: str

    # ADR-018 fanout — when the turn is triggered by an owner response
    # (not a new customer message), the fanout passes a synthetic note
    # describing what the owner said. The classify + handler + respond
    # nodes prepend this to the system prompt so the agent can act on
    # the new information. None / empty on normal customer turns.
    system_addendum: str

    # Filled by classify
    intent: str
    route: str
    # The recent conversation turns as LLM ``messages``, loaded ONCE per
    # turn by ``classify`` and reused by the chosen handler. Before ADR-023
    # every node re-queried the DB (3x per turn); now it travels in state.
    history: list[dict[str, str]]

    # Filled by the chosen handler — replaces the previous turn's tool calls.
    # After ADR-023 this is the list of tool envelopes accumulated across
    # ALL iterations of the handler's ReAct loop, not a single round.
    tool_calls: list[dict[str, Any]]

    # Filled by the chosen handler (ADR-023). The handler's ReAct loop now
    # produces the final user-visible text directly — the old blind
    # ``respond`` node is gone.
    response: str
    response_model: str
    # Spec 065 (T042): the turn ended on a model that was not the first of its chain.
    response_fell_back: bool
    # Set by the handler when ``response`` is the neutral fallback text
    # rather than something the model said: the router exhausted every
    # model (``kind="llm_failed"``, ``detail`` = provider error) or the
    # model answered nothing (``kind="empty_response"``). The customer
    # still gets the fallback — that is deliberate — but whoever is
    # watching the turn (the Playground, a trace) must see a failed turn,
    # not "completed · 0 tokens". ``None`` on a healthy turn.
    turn_failure: dict[str, Any] | None
    # Spec 102 (fase 5): what ``checkpoint`` decided instead of saving the reply
    # — ``{"outcome": "discarded", "reason", "streak"}``,
    # ``{"outcome": "gated_mid_turn", "reason"}`` or (fase 6)
    # ``{"outcome": "silent", "reason"}``. ``{}`` when it saved it.
    turn_hold: dict[str, Any]
    # Spec 102 (fases 6 y 7): what the dispatcher read in the turn's own rows, for
    # the silence and the unreadable — ``{"mode": "off" | "shadow" | "on", "media":
    # bool, "question": bool, "unreadable": None | "only" | "mixed" | "repeat"}``.
    # Only a channel turn has it: without it (the Playground, the agent's tests,
    # the owner's fanout) nothing is asked and the agent never stays silent.
    turn_content: dict[str, Any]
    # Spec 102 (fase 6): the turn goes silent — ``{"reason": "closing" |
    # "unreadable_repeat"}``, set by ``classify`` and read by ``checkpoint``.
    silence: dict[str, Any]

    # Phase 2 (ADR-020): filled by ``ucm_formatter`` when
    # ``settings.use_ucm_formatter`` is True. ``ucm`` is the UCM v1.0.0
    # payload as a plain dict (already validated through the schema), and
    # ``ucm_shadow_diff`` is the comparison record between the channel-
    # degraded UCM and the legacy ``response`` text. Both stay ``None`` /
    # unset while the flag is off so existing code paths see no change.
    ucm: dict[str, Any]
    ucm_shadow_diff: dict[str, Any]

    # Fase C — outcome grader. ``outcome_overall`` is the final verdict
    # the pipeline acted on (``pass`` / ``fail`` / ``skipped`` /
    # ``error``); ``outcome_retries`` counts how many times the agent
    # was re-prompted before the grader passed (or before the pipeline
    # gave up); ``outcome_feedback`` is the LAST feedback string from
    # the grader (empty if the original draft passed). ``skipped`` is
    # used when the feature is off for this config — keeps Langfuse
    # traces self-describing.
    outcome_overall: str
    outcome_retries: int
    outcome_feedback: str

    # Per-config runtime flags forwarded by the handler so downstream
    # nodes (grade_outcome, ucm_formatter, checkpoint) can act on them
    # without re-querying the bundle. Populated from
    # ``AgentBundle.runtime_*`` by ``make_handler_node``.
    agent_runtime_flags: dict[str, bool]

    # Filled by the handler when the LLM calls ``response.send_interactive``.
    # Holds the validated tool args — body, optional header/footer, and
    # exactly one of buttons/list/cta_url. The ucm_formatter consumes it
    # to build the interactive UCM (composite-wrapped with the text reply
    # when ``response`` is also non-empty), and the checkpoint node
    # persists it on a second Message row so the outbound dispatcher can
    # route to ``adapter.send_interactive``. Empty / unset on turns that
    # produce plain text only.
    interactive_payload: dict[str, Any]
    # Spec 047 (38.3): las fuentes del conocimiento que usó la respuesta; el
    # nodo que la guarda las deja en ``turn_sources``.
    knowledge_sources: list[dict[str, Any]]

    # Free-form trace metadata (replaced by the last writer)
    meta: dict[str, Any]

    # Spec 047 (T140, requisito 40.3) — la afinidad del router. Agente →
    # ``PinnedModel.to_state()``: el modelo de las tareas de conversación queda
    # fijado por conversación, dentro del checkpoint del hilo del cliente
    # (garantía 4), y por agente porque con «memoria propia» o con Recepción dos
    # agentes comparten hilo. Lo leen y lo escriben ``model_resolver.pins_from_state``
    # y ``with_pin``; sobrevive a ``checkpoint_shrink_update``.
    pinned_model: dict[str, Any]
    # Los escalados de la última hora (segundos desde la época), para el techo
    # de 3 por hora y conversación (40.10). ``model_resolver.record_escalation``.
    router_escalations: list[float]
    # Spec 047 (T140, requisito 40.5) — lo que dio el clasificador tipado en
    # este turno (``ClassifyResult.model_dump()``): intención, herramientas,
    # riesgo, complejidad, idioma y cuántas peticiones trae. Vacío cuando el
    # turno clasificó por el camino de hoy (la etiqueta suelta).
    classification: dict[str, Any]
    # Lo que llevan gastado las llamadas enrutadas del turno, de un nodo al
    # siguiente (``{"calls", "cost_micros"}``): el techo de 12 llamadas y el de
    # coste son del turno entero (40.10), y cada nodo de LangGraph corre en su
    # propio contexto. ``new_state`` lo vacía al empezar cada turno.
    router_turn: dict[str, Any]
    # Spec 047 (requisito 53) — Recepción derivó en este turno: ``{"to_agent_id",
    # "hop"}``. El manejador corta su bucle (contesta el destino, no Recepción) y
    # el juez no gradúa una respuesta que no se dio. ``new_state`` lo vacía: una
    # derivación es del turno que la hizo.
    reception_handoff: dict[str, Any]


# ── WP-13: checkpoint bloat control ─────────────────────────────────────────
#
# Every LangGraph super-step checkpoints the FULL state. The two fields that
# made checkpoint storage grow 100:1 against ``messages`` are ``history``
# (re-loaded fresh from Postgres by ``classify`` every turn — persisting it
# in the checkpoint is pure duplication) and oversized tool results inside
# ``tool_calls``. ``checkpoint_shrink_update`` is merged into the checkpoint
# node's final state update so the durable end-of-turn checkpoint carries
# pointers/summaries, not dumps.
MAX_STATE_FIELD_BYTES = 32 * 1024


def _clamp_value(value: Any) -> Any:
    if isinstance(value, str) and len(value.encode("utf-8", "ignore")) > MAX_STATE_FIELD_BYTES:
        clipped = value.encode("utf-8", "ignore")[:MAX_STATE_FIELD_BYTES].decode("utf-8", "ignore")
        return f"{clipped}\n[truncated: state field exceeded {MAX_STATE_FIELD_BYTES} bytes]"
    return value


def checkpoint_shrink_update(state: AgentState) -> dict[str, Any]:
    """State update applied at the checkpoint node (end of turn).

    - ``history`` → ``[]``: classify reloads it from ``messages`` next turn;
      keeping it in the checkpoint doubles every conversation's storage.
    - ``tool_calls`` string fields → clamped to ``MAX_STATE_FIELD_BYTES``
      with an explicit marker (a catalog dump inside a checkpoint is dead
      weight — the business artifact already lives in ``messages`` /
      ``tool_calls`` rows persisted by the checkpoint node).
    """
    update: dict[str, Any] = {"history": []}
    tool_calls = state.get("tool_calls") or []
    if tool_calls:
        update["tool_calls"] = [
            {key: _clamp_value(val) for key, val in call.items()}
            if isinstance(call, dict)
            else call
            for call in tool_calls
        ]
    return update


def new_state(
    *,
    tenant_id: uuid.UUID,
    channel_id: uuid.UUID,
    user_id: str,
    conversation_id: uuid.UUID,
    customer_id: uuid.UUID,
    inbound_message_id: uuid.UUID,
    user_message: str,
    system_addendum: str | None = None,
    channel_type: str = "whatsapp",
    turn_content: dict[str, Any] | None = None,
) -> AgentState:
    return {
        "tenant_id": str(tenant_id),
        "channel_id": str(channel_id),
        "channel_type": channel_type,
        "user_id": user_id,
        "conversation_id": str(conversation_id),
        "customer_id": str(customer_id),
        "inbound_message_id": str(inbound_message_id),
        "user_message": user_message,
        "system_addendum": system_addendum or "",
        "tool_calls": [],
        "meta": {},
        # Spec 047: lo del turno anterior no cuenta para este (el checkpoint los
        # devolvería). La afinidad y los escalados de la hora, en cambio, sí.
        "classification": {},
        "router_turn": {},
        "reception_handoff": {},
        # Spec 102: el checkpointer guarda el estado por hilo; lo que decidió el
        # guardado del turno anterior no vale para este. Tampoco su respuesta, su
        # fallo, su componente ni su intención: un turno que calla no pasa por el
        # manejador, que es quien los pisa.
        "turn_hold": {},
        "response": "",
        "turn_failure": None,
        "interactive_payload": {},
        "intent": "",
        "route": "",
        "silence": {},
        "turn_content": dict(turn_content or {}),
    }

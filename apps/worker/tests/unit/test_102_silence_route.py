"""Spec 102 (T038, requisitos 4.1 a 4.3, 4.5a y 4.8): el nodo que decide callar.

Lo de esta prueba no necesita base: la decisión del nodo ``classify``, los vetos, el
evento ``turn.silence_decision``, la ruta del grafo hasta ``checkpoint`` sin pasar por
el manejador (ni por su disculpa) y lo que ``new_state`` limpia. Lo que escribe en la
base (los motivos de los mensajes, el contador, ``pipeline.run.done``) está en
``apps/api/tests/integration/test_102_silence_route.py``.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from langgraph.checkpoint.memory import MemorySaver
from structlog.testing import capture_logs

from nexus_worker.runtime import pipeline
from nexus_worker.runtime.llm import InMemoryProvider, LLMCall, LLMRouter
from nexus_worker.runtime.state import new_state

HISTORY: list[dict[str, str]] = [
    {"role": "user", "content": "¿Me reservas el martes a las 17:00?"},
    {"role": "assistant", "content": "Listo, te dejé la cita el martes a las 17:00."},
]


def _provider(label: str = "fallback", silent: bool = True) -> InMemoryProvider:
    provider = InMemoryProvider()

    def responder(call: LLMCall) -> str:
        if call.role == "classify":
            return json.dumps({"label": label, "silent": silent})
        return "¡De nada! ¿Te ayudo con algo más?"

    provider.responder = responder
    return provider


def _router(provider: InMemoryProvider) -> LLMRouter:
    return LLMRouter(
        provider=provider,
        classify_model="anthropic/claude-haiku-5-5",
        respond_model="t/r",
        fallback_model="",
        retry_backoff_s=0.0,
    )


class _Loader:
    async def load(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None = None) -> Any:
        return SimpleNamespace(model_bindings={}, policies={})


@pytest.fixture(autouse=True)
def _no_base(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_router(*_a: Any, **_k: Any) -> None:
        return None

    async def recent(*_a: Any, **_k: Any) -> list[dict[str, str]]:
        return list(HISTORY)

    monkeypatch.setattr(pipeline, "_classify_routed", no_router)
    monkeypatch.setattr(pipeline, "_load_recent_history", recent)


def _state(mode: str, text: str = "gracias", **content: Any) -> dict[str, Any]:
    return {
        "tenant_id": str(uuid.uuid4()),
        "agent_id": str(uuid.uuid4()),
        "conversation_id": str(uuid.uuid4()),
        "inbound_message_id": str(uuid.uuid4()),
        "user_message": text,
        "turn_content": {"mode": mode, **content},
    }


async def _classify(provider: InMemoryProvider, state: dict[str, Any]) -> tuple[Any, Any]:
    node = pipeline.make_classify_node(_Loader(), _router(provider))  # type: ignore[arg-type]
    with capture_logs() as logs:
        out = await node(state)  # type: ignore[arg-type]
    return out, [e for e in logs if e["event"] == "turn.silence_decision"]


# ── on, shadow, off ──────────────────────────────────────────────────────────


async def test_on_and_a_closing_route_the_turn_to_silence() -> None:
    state = _state("on")
    out, events = await _classify(_provider(), state)

    assert out["route"] == "silent"
    assert out["intent"] == "fallback", "la intención se sigue clasificando igual (4.5)"
    assert out["silence"] == {"reason": "closing"}
    (event,) = events
    assert event["tenant_id"] == state["tenant_id"]
    assert event["agent_id"] == state["agent_id"]
    assert event["conversation_id"] == state["conversation_id"]
    assert "turn_id" in event
    assert (event["mode"], event["silent"], event["vetoed"], event["veto"], event["applied"]) == (
        "on",
        True,
        False,
        None,
        True,
    )
    assert not {"text", "content", "user_message", "message"} & set(event)


async def test_shadow_decides_and_logs_but_answers_by_the_same_route_as_off() -> None:
    shadow, events = await _classify(_provider(label="book"), _state("shadow"))
    off, none = await _classify(_provider(label="book"), _state("off"))

    assert shadow["route"] == off["route"] == "book", "mismo manejador, mismas herramientas"
    assert shadow["intent"] == off["intent"] == "book"
    assert not shadow.get("silence") and not off.get("silence")
    (event,) = events
    assert (event["mode"], event["silent"], event["applied"]) == ("shadow", True, False)
    assert none == [], "con off no se decide nada"


async def test_a_reply_that_is_not_a_closing_is_answered_and_logged() -> None:
    out, events = await _classify(_provider(silent=False), _state("on"))
    assert out["route"] == "fallback"
    assert not out.get("silence")
    (event,) = events
    assert (event["silent"], event["applied"]) == (False, False)


# ── los vetos sin modelo (5a) ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("content", "veto"),
    [
        ({"media": True}, "media"),
        ({"question": True}, "question"),
        ({"unreadable": "only"}, "unreadable"),
        ({"unreadable": "mixed"}, "unreadable"),
    ],
)
async def test_a_veto_overrides_the_model(content: dict[str, Any], veto: str) -> None:
    out, events = await _classify(_provider(), _state("on", **content))

    assert out["route"] == "fallback", "un veto responde"
    assert not out.get("silence")
    (event,) = events
    assert (event["silent"], event["vetoed"], event["veto"], event["applied"]) == (
        True,
        True,
        veto,
        False,
    )


async def test_without_the_turn_facts_a_question_mark_still_vetoes() -> None:
    """Sin hechos del turno (no hay filas) no se pide nada: el Playground nunca calla."""
    state = _state("on", text="gracias, ¿abren el sábado?")
    del state["turn_content"]
    out, events = await _classify(_provider(), state)
    assert out["route"] == "fallback"
    assert events == []


async def test_an_escalation_is_never_silenced() -> None:
    out, events = await _classify(_provider(label="escalate"), _state("on"))
    assert out["route"] == "escalate"
    assert not out.get("silence")
    (event,) = events
    assert event["applied"] is False


# ── lo ilegible repetido: sin modelo, en cualquier modo ─────────────────────


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
async def test_a_repeated_unreadable_is_silent_without_asking_the_model(mode: str) -> None:
    provider = _provider()
    out, events = await _classify(
        provider, _state(mode, text="[unsupported:poll]", unreadable="repeat")
    )
    assert out["route"] == "silent"
    assert out["silence"] == {"reason": "unreadable_repeat"}
    assert provider.calls == [], "no interviene el modelo"
    assert events == []


# ── el grafo ─────────────────────────────────────────────────────────────────


async def test_the_silent_turn_skips_the_handler_and_its_apology() -> None:
    """Del clasificador a ``checkpoint`` por el nodo ``silent``: ni manejador, ni juez,
    ni disculpa de respuesta vacía (4.8). Fuera de un turno de canal (aquí no hay
    ``TurnRef``) no se escribe nada."""
    provider = _provider()
    graph = pipeline.build_pipeline(
        agent_loader=_Loader(),  # type: ignore[arg-type]
        llm_router=_router(provider),
        checkpointer=MemorySaver(),
        use_ucm_formatter=False,
    )
    config = {"configurable": {"thread_id": f"t:{uuid.uuid4()}"}}
    # Lo que dejó el turno anterior en el hilo (el checkpointer lo devolvería).
    await graph.aupdate_state(
        config,
        {
            "response": "Respuesta del turno anterior",
            "interactive_payload": {"body": "¿Confirmas?", "buttons": [{"id": "y", "title": "Sí"}]},
            "turn_failure": {"kind": "empty_response"},
            "intent": "book",
        },
        as_node="checkpoint",
    )
    state = new_state(
        tenant_id=uuid.uuid4(),
        channel_id=uuid.uuid4(),
        user_id="+34600111222",
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        inbound_message_id=uuid.uuid4(),
        user_message="gracias",
        turn_content={"mode": "on"},
    )

    final = await graph.ainvoke(state, config=config)

    assert [c.role for c in provider.calls] == ["classify"], "el manejador no corre"
    assert final["response"] == ""
    assert not final.get("interactive_payload")
    assert final.get("turn_failure") is None
    assert final["intent"] == "fallback"
    assert final["turn_hold"] == {"outcome": "silent", "reason": "closing"}
    assert pipeline._EMPTY_RESPONSE_FALLBACK not in json.dumps(final, ensure_ascii=False)


# ── el estado del turno anterior ─────────────────────────────────────────────


def test_new_state_clears_what_the_previous_turn_left() -> None:
    state = new_state(
        tenant_id=uuid.uuid4(),
        channel_id=uuid.uuid4(),
        user_id="u",
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        inbound_message_id=uuid.uuid4(),
        user_message="gracias",
    )
    assert state["response"] == ""
    assert state["turn_failure"] is None
    assert state["interactive_payload"] == {}
    assert state["intent"] == ""
    assert state["route"] == ""
    assert state["silence"] == {}
    assert state["turn_content"] == {}

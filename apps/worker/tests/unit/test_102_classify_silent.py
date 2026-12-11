"""Spec 102 (T037, requisitos 4.4 y 4.5): ``silent`` viaja en la llamada que ya
clasifica, al lado de la etiqueta, y nunca le cuesta la intención al turno.

- En la ruta de etiquetas, el esquema pasa a ``{label, silent}`` solo si el modo no es
  ``off``; con ``off`` la petición es idéntica a la de hoy, byte a byte.
- En la ruta tipada, ``ClassifyResult.silent`` vale ``False`` por defecto y el esquema
  de hoy no cambia; el que pide el booleano lo declara obligatorio, como exige la salida
  estricta de OpenAI.
- Un fallo, un proveedor sin salida forzada o un ``silent`` roto dan ``silent=False``,
  con la etiqueta intacta.
- Los topes de tokens dejan sitio al campo.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from nexus_worker.runtime import pipeline
from nexus_worker.runtime.agent_loader import AgentBundle
from nexus_worker.runtime.llm import (
    FORCED_LABEL_MAX_TOKENS,
    FORCED_SILENT_LABEL_MAX_TOKENS,
    Classification,
    InMemoryProvider,
    LLMCall,
    LLMRouter,
    label_format,
)
from nexus_worker.runtime.model_resolver import (
    CLASSIFY_SCHEMA,
    CLASSIFY_SILENCE_SCHEMA,
    ClassifyResult,
    ClassifySilenceResult,
)
from nexus_worker.runtime.pipeline import VALID_INTENTS
from tests.unit._router_world import AGENT, TENANT, cert, dep, profile, snapshot

HISTORY: list[dict[str, str]] = [
    {"role": "user", "content": "¿Me reservas el martes a las 17:00?"},
    {"role": "assistant", "content": "Listo, te dejé la cita el martes a las 17:00."},
]
LATEST = "gracias"
TYPED = {
    "intent": "fallback",
    "needs_tools": False,
    "risk": "low",
    "complexity": "low",
    "language": "es",
    "intents": 1,
}


def _router(provider: InMemoryProvider, model: str = "anthropic/claude-haiku-5-5") -> LLMRouter:
    return LLMRouter(
        provider=provider,
        classify_model=model,
        respond_model="t/r",
        fallback_model="",
        retry_backoff_s=0.0,
    )


def _answers(text: str) -> InMemoryProvider:
    provider = InMemoryProvider()
    provider.responder = lambda _call: text
    return provider


def _node(
    monkeypatch: pytest.MonkeyPatch, provider: InMemoryProvider, model: str
) -> pipeline.NodeFn:
    async def no_router(*_a: Any, **_k: Any) -> None:
        return None

    async def recent(*_a: Any, **_k: Any) -> list[dict[str, str]]:
        return list(HISTORY)

    class Loader:
        async def load(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None) -> Any:
            return SimpleNamespace(model_bindings={}, policies={})

    monkeypatch.setattr(pipeline, "_classify_routed", no_router)
    monkeypatch.setattr(pipeline, "_load_recent_history", recent)
    return pipeline.make_classify_node(Loader(), _router(provider, model))  # type: ignore[arg-type]


def _state(mode: str | None) -> dict[str, Any]:
    state: dict[str, Any] = {
        "tenant_id": str(uuid.uuid4()),
        "conversation_id": str(uuid.uuid4()),
        "inbound_message_id": str(uuid.uuid4()),
        "user_message": LATEST,
    }
    if mode is not None:
        state["turn_content"] = {"mode": mode}
    return state


def _wire(call: LLMCall) -> tuple[Any, ...]:
    return (call.model, json.dumps(call.messages), json.dumps(call.extra, sort_keys=True))


# ── la ruta de etiquetas ─────────────────────────────────────────────────────


async def test_the_label_route_asks_for_silent_next_to_the_label() -> None:
    provider = _answers(json.dumps({"label": "fallback", "silent": True}))

    out = await _router(provider).classify_turn(
        tenant_id=uuid.uuid4(),
        messages=[{"role": "user", "content": "x"}],
        labels=VALID_INTENTS,
        silence=True,
    )

    assert out == Classification(label="fallback", silent=True, asked=True)
    fmt = provider.calls[-1].extra["response_format"]
    assert fmt["json_schema"]["strict"] is True
    schema = fmt["json_schema"]["schema"]
    assert schema["required"] == ["label", "silent"], "estricto: todas las propiedades"
    assert schema["properties"]["label"]["enum"] == list(VALID_INTENTS)
    assert schema["properties"]["silent"] == {"type": "boolean"}
    assert schema["additionalProperties"] is False


@pytest.mark.parametrize("model", ["anthropic/claude-haiku-5-5", "openai/gpt-5.6-sol"])
async def test_without_silence_the_request_is_the_one_of_today(model: str) -> None:
    today, asked = _answers("info"), _answers("info")
    await _router(today, model).classify(
        tenant_id=TENANT, messages=[{"role": "user", "content": "x"}], labels=VALID_INTENTS
    )
    out = await _router(asked, model).classify_turn(
        tenant_id=TENANT,
        messages=[{"role": "user", "content": "x"}],
        labels=VALID_INTENTS,
        silence=False,
    )
    assert out == Classification(label="info", silent=False, asked=False)
    assert _wire(asked.calls[-1]) == _wire(today.calls[-1])
    assert asked.calls[-1].extra["response_format"] == label_format(VALID_INTENTS)


async def test_with_the_mode_off_the_node_sends_exactly_the_request_of_today(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin hechos del turno (el Playground, o antes de la 102) y con ``off``: la misma
    petición, el mismo prompt y el mismo tope."""
    today = _answers(json.dumps({"label": "info"}))
    off = _answers(json.dumps({"label": "info"}))
    out_today = await _node(monkeypatch, today, "anthropic/claude-haiku-5-5")(_state(None))  # type: ignore[arg-type]
    out_off = await _node(monkeypatch, off, "anthropic/claude-haiku-5-5")(_state("off"))  # type: ignore[arg-type]

    assert [_wire(c) for c in off.calls] == [_wire(c) for c in today.calls]
    (call,) = off.calls
    assert call.messages[0] == {"role": "system", "content": pipeline._CLASSIFY_LABEL_PROMPT}
    assert call.extra["max_tokens"] == FORCED_LABEL_MAX_TOKENS
    assert out_off["route"] == out_today["route"] == "info"
    assert not out_off.get("silence")


@pytest.mark.parametrize("mode", ["shadow", "on"])
async def test_shadow_and_on_ask_with_the_closing_rule(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    provider = _answers(json.dumps({"label": "fallback", "silent": False}))
    await _node(monkeypatch, provider, "anthropic/claude-haiku-5-5")(_state(mode))  # type: ignore[arg-type]

    (call,) = provider.calls
    system = call.messages[0]["content"]
    assert system.startswith(pipeline._CLASSIFY_LABEL_PROMPT)
    assert pipeline.SILENCE_RULE in system
    assert "When in doubt, silent is false" in pipeline.SILENCE_RULE
    schema = call.extra["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["label", "silent"]


async def test_a_mixed_chain_asks_only_the_model_that_can_be_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Una cadena mixta (un modelo sin salida forzada y, de alternativa, uno con ella):
    el primero recibe la petición de hoy, sin la regla del cierre; el segundo, la regla.
    Un modelo al que no se le puede pedir ``silent`` no ve una instrucción que no puede
    cumplir con su etiqueta suelta."""
    provider = InMemoryProvider()

    def responder(call: LLMCall) -> str:
        # El primero no contesta: la cadena pasa al siguiente.
        return "" if call.model == "t/c" else json.dumps({"label": "fallback", "silent": True})

    provider.responder = responder

    async def no_router(*_a: Any, **_k: Any) -> None:
        return None

    async def recent(*_a: Any, **_k: Any) -> list[dict[str, str]]:
        return list(HISTORY)

    class Loader:
        async def load(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None) -> Any:
            return SimpleNamespace(model_bindings={}, policies={})

    monkeypatch.setattr(pipeline, "_classify_routed", no_router)
    monkeypatch.setattr(pipeline, "_load_recent_history", recent)
    router = LLMRouter(
        provider=provider,
        classify_model="t/c",
        respond_model="t/r",
        fallback_model="anthropic/claude-haiku-5-5",
        retry_backoff_s=0.0,
    )
    out = await pipeline.make_classify_node(Loader(), router)(_state("on"))  # type: ignore[arg-type]

    # La respuesta vacía se reintenta en el mismo modelo antes de pasar al siguiente.
    unforced = [c for c in provider.calls if c.model == "t/c"]
    (forced,) = [c for c in provider.calls if c.model == "anthropic/claude-haiku-5-5"]
    assert unforced, "el primero de la cadena se llamó"
    for call in unforced:
        assert call.messages[0] == {"role": "system", "content": pipeline._CLASSIFY_LABEL_PROMPT}
        assert call.extra == {}
        assert call.messages[1] == forced.messages[1], "la misma conversación"
    assert pipeline.SILENCE_RULE in forced.messages[0]["content"]
    assert out["route"] == "silent"


async def test_an_unforced_model_alone_gets_the_request_of_today(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    today = _answers("fallback")
    on = _answers("fallback")
    await _node(monkeypatch, today, "t/c")(_state(None))  # type: ignore[arg-type]
    out = await _node(monkeypatch, on, "t/c")(_state("on"))  # type: ignore[arg-type]
    assert [_wire(c) for c in on.calls] == [_wire(c) for c in today.calls]
    assert not out.get("silence")


async def test_the_token_caps_leave_room_for_the_field() -> None:
    provider = _answers(json.dumps({"label": "fallback", "silent": True}))
    await _router(provider).classify_turn(
        tenant_id=uuid.uuid4(),
        messages=[{"role": "user", "content": "x"}],
        labels=VALID_INTENTS,
        silence=True,
    )
    assert provider.calls[-1].extra["max_tokens"] == FORCED_SILENT_LABEL_MAX_TOKENS
    assert FORCED_SILENT_LABEL_MAX_TOKENS > FORCED_LABEL_MAX_TOKENS


# ── nunca calla por error ────────────────────────────────────────────────────


async def test_a_provider_without_forced_output_never_silences() -> None:
    provider = _answers(json.dumps({"label": "fallback", "silent": True}))
    out = await _router(provider, "t/c").classify_turn(
        tenant_id=uuid.uuid4(),
        messages=[{"role": "user", "content": "x"}],
        labels=VALID_INTENTS,
        silence=True,
    )
    assert out == Classification(label="fallback", silent=False, asked=False)
    assert provider.calls[-1].extra == {}, "la petición de siempre"


@pytest.mark.parametrize(
    "reply",
    [
        json.dumps({"label": "book", "silent": "yes"}),
        json.dumps({"label": "book", "silent": 1}),
        json.dumps({"label": "book"}),
        "book",
    ],
)
async def test_a_broken_silent_keeps_the_label_and_answers(reply: str) -> None:
    out = await _router(_answers(reply)).classify_turn(
        tenant_id=uuid.uuid4(),
        messages=[{"role": "user", "content": "x"}],
        labels=VALID_INTENTS,
        silence=True,
    )
    assert out.label == "book"
    assert out.silent is False


async def test_a_failed_classification_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = InMemoryProvider()

    def down(_call: LLMCall) -> str:
        raise RuntimeError("upstream 503")

    provider.responder = down
    monkeypatch.setattr("nexus_worker.runtime.llm._RETRY_BACKOFF_S", 0.0)
    out = await _node(monkeypatch, provider, "anthropic/claude-haiku-5-5")(_state("on"))  # type: ignore[arg-type]
    assert out["route"] == "fallback"
    assert not out.get("silence")


# ── la ruta tipada ───────────────────────────────────────────────────────────


def test_the_typed_result_is_not_silent_by_default() -> None:
    result = ClassifyResult.model_validate(TYPED)
    assert result.silent is False
    assert ClassifyResult.model_fields["silent"].default is False
    # El esquema de hoy no cambia: con ``off`` la petición tipada es la misma.
    assert "silent" not in CLASSIFY_SCHEMA["properties"]
    assert CLASSIFY_SCHEMA["required"] == list(CLASSIFY_SCHEMA["properties"])
    assert result.model_dump(exclude={"silent"}) == TYPED


def test_the_typed_schema_that_asks_declares_every_property_required() -> None:
    """La salida estricta de OpenAI rechaza un esquema con una propiedad opcional."""
    props = CLASSIFY_SILENCE_SCHEMA["properties"]
    assert props["silent"]["type"] == "boolean"
    assert CLASSIFY_SILENCE_SCHEMA["required"] == list(props)
    assert all("default" not in p for p in props.values())
    assert CLASSIFY_SILENCE_SCHEMA["additionalProperties"] is False


@pytest.mark.parametrize(
    ("extra", "silent"),
    [({"silent": True}, True), ({"silent": "true"}, False), ({}, False), ({"silent": 1}, False)],
)
def test_a_typed_reply_without_a_clean_silent_keeps_its_intent(
    extra: dict[str, Any], silent: bool
) -> None:
    parsed = ClassifySilenceResult.model_validate_json(json.dumps({**TYPED, **extra}))
    assert parsed.intent == "fallback"
    assert parsed.silent is silent


# ── la ruta tipada, por el nodo ──────────────────────────────────────────────

TINY = dep("eu-t/tiny", provider="prov_t", family="openai-gpt-oss", price_in="0.02")
LOOSE = dep(
    "eu-l/loose",
    provider="prov_l",
    family="openai-gpt-oss",
    price_in="0.01",
    caps={"strict_structured_outputs": False},
)


def _typed_node(monkeypatch: pytest.MonkeyPatch, provider: InMemoryProvider, *deps: Any) -> Any:
    catalog = snapshot(list(deps), [cert(d, "classify") for d in deps], profile())

    async def get_catalog(*, force: bool = False) -> Any:
        return catalog

    async def facts(*_a: Any, **_k: Any) -> Any:
        from nexus_worker.runtime.model_resolver import RouteFacts

        return RouteFacts(eu_only=True)

    async def nothing(*_a: Any, **_k: Any) -> None:
        return None

    async def recent(*_a: Any, **_k: Any) -> list[dict[str, str]]:
        return list(HISTORY)

    monkeypatch.setattr(pipeline, "get_catalog_snapshot", get_catalog)
    monkeypatch.setattr(pipeline, "load_route_facts", facts)
    monkeypatch.setattr(pipeline, "_record_router_anomaly", nothing)
    monkeypatch.setattr(pipeline, "_load_recent_history", recent)
    bundle = AgentBundle(
        tenant_id=TENANT,
        version=1,
        version_id=uuid.uuid4(),
        system_prompt="P",
        tools=frozenset(),
        policies={"model_policy": {"kind": "profile", "profile": "auto"}},
        agent_id=AGENT,
    )

    class Loader:
        async def load(self, _t: uuid.UUID, _a: uuid.UUID | None = None) -> AgentBundle:
            return bundle

    llm = LLMRouter(
        provider=provider,
        classify_model="legacy/classify",
        respond_model="legacy/respond",
        fallback_model="",
        retry_backoff_s=0.0,
    )
    return pipeline.make_classify_node(Loader(), llm)  # type: ignore[arg-type]


def _typed_state(mode: str | None) -> dict[str, Any]:
    state = {**_state(mode), "tenant_id": str(TENANT), "agent_id": str(AGENT)}
    return state


def _schemas(provider: InMemoryProvider, text: str) -> list[dict[str, Any]]:
    """El esquema de cada llamada: lo lleva el salto del router (``current_hop``), y
    ``apply_capabilities`` lo pone en la petición del proveedor real."""
    from nexus_worker.runtime.llm import current_hop

    sent: list[dict[str, Any]] = []

    def responder(_call: LLMCall) -> str:
        hop = current_hop()
        assert hop is not None and hop.response_schema is not None
        sent.append(dict(hop.response_schema))
        return text

    provider.responder = responder
    return sent


async def test_the_typed_route_asks_only_when_the_mode_is_not_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    off = InMemoryProvider()
    sent_off = _schemas(off, json.dumps(TYPED))
    out_off = await _typed_node(monkeypatch, off, TINY)(_typed_state("off"))
    (call,) = off.calls
    (sent,) = sent_off
    assert sent == CLASSIFY_SCHEMA, "la petición tipada de siempre"
    assert pipeline.SILENCE_RULE not in call.messages[0]["content"]
    assert out_off["classification"] == TYPED, "el estado de siempre, sin la clave nueva"

    on = InMemoryProvider()
    sent_on = _schemas(on, json.dumps({**TYPED, "silent": True}))
    out_on = await _typed_node(monkeypatch, on, TINY)(_typed_state("on"))
    (call,) = on.calls
    (sent,) = sent_on
    assert sent == CLASSIFY_SILENCE_SCHEMA
    assert sent["required"] == list(sent["properties"]) and "silent" in sent["required"]
    assert pipeline.SILENCE_RULE in call.messages[0]["content"]
    assert out_on["intent"] == "fallback"
    assert out_on["route"] == "silent"


async def test_a_typed_deployment_without_strict_output_never_silences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _answers(json.dumps({**TYPED, "silent": True}))
    out = await _typed_node(monkeypatch, provider, LOOSE)(_typed_state("on"))
    assert out["intent"] == "fallback"
    assert out["route"] == "fallback"
    assert not out.get("silence")

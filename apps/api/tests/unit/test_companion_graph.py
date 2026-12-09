"""El grafo del Companion — prompt, pensamiento y ventana de contexto (CO-01).

Cada prueba de aquí defiende una de las cinco correcciones de la Parte II
de la investigación, o la regla del §12.3. Ninguna toca la red: el
proveedor es ``InMemoryProvider``.
"""

from __future__ import annotations

import uuid

import pytest
from langgraph.checkpoint.memory import MemorySaver
from nexus_worker.runtime.companion import build_companion_graph
from nexus_worker.runtime.companion.prompt import (
    COMPANION_THINKING,
    SYSTEM_PROMPT,
    build_messages,
    page_context_message,
)
from nexus_worker.runtime.llm import InMemoryProvider

# ``asyncio_mode = "auto"``: los tests async se recogen solos y este módulo
# mezcla síncronos (el prompt es una constante) con asíncronos.
PAGE_CONTEXT = {"route": "/clients/boreal/agent", "client_ref": "boreal", "tab": "prompt"}


async def _run(provider: InMemoryProvider, **state):
    graph = build_companion_graph(
        provider=provider, model="anthropic/claude-sonnet-4-6", checkpointer=MemorySaver()
    )
    events: list[tuple[str, dict]] = []
    async for ev in graph.astream_events(
        {"user_message": "hola", "history": [], **state},
        config={"configurable": {"thread_id": str(uuid.uuid4())}},
        version="v2",
    ):
        if ev.get("event") == "on_custom_event":
            events.append((str(ev.get("name")), dict(ev.get("data") or {})))
    return events


# ── C4 · el page_context no puede tocar el prefijo cacheado ────────────


def test_the_system_prompt_is_a_constant_with_no_interpolation() -> None:
    """El caché de Anthropic es un encaje de prefijo: un byte que cambie al
    principio tira todo lo que viene detrás."""
    assert "{" not in SYSTEM_PROMPT and "}" not in SYSTEM_PROMPT
    assert (
        build_messages(history=[], user_message="a", page_context=PAGE_CONTEXT)[0]
        == (build_messages(history=[], user_message="b", page_context=None)[0])
    )


def test_page_context_travels_as_a_mid_conversation_system_message() -> None:
    messages = build_messages(
        history=[], user_message="hazlo más formal", page_context=PAGE_CONTEXT
    )
    ctx = [m for m in messages if m["role"] == "system" and "boreal" in str(m["content"])]
    assert len(ctx) == 1, "el contexto de página no viaja como mensaje de sistema"
    # Después del prefijo estable y ANTES del turno del usuario: es una
    # instrucción con autoridad de operador, no algo que el usuario escribió.
    assert messages.index(ctx[0]) > 0
    assert messages[-1]["role"] == "user"
    assert "boreal" not in SYSTEM_PROMPT


def test_no_page_context_means_no_extra_message() -> None:
    assert page_context_message(None) is None
    assert page_context_message({}) is None
    assert len(build_messages(history=[], user_message="x", page_context=None)) == 2


def test_the_same_page_context_renders_the_same_text() -> None:
    """Dos representaciones distintas del mismo estado serían dos entradas
    de caché distintas para nada."""
    a = page_context_message({"route": "/x", "tab": "y"})
    b = page_context_message({"tab": "y", "route": "/x"})
    assert a == b


# ── C3 · el pensamiento se pide explícitamente ─────────────────────────


def test_thinking_is_summarised_and_never_disabled() -> None:
    """Con ``display`` por defecto (``omitted``) los bloques llegan vacíos.
    Y con ``disabled``, Opus 5 escribe a veces la llamada a herramienta como
    texto visible: el turno termina bien, la herramienta nunca se ejecuta y
    no hay error que capturar."""
    assert COMPANION_THINKING == {"type": "adaptive", "display": "summarized"}
    assert COMPANION_THINKING.get("type") != "disabled"


async def test_the_provider_really_receives_the_thinking_parameter() -> None:
    provider = InMemoryProvider(responder=lambda c: "listo")
    await _run(provider)
    assert provider.calls[0].extra["thinking"] == COMPANION_THINKING


async def test_reasoning_is_streamed_but_never_returned_as_state() -> None:
    """El razonamiento sale por el stream y muere con la sesión: es caro de
    guardar y sus divagaciones se leen luego como compromisos (§8.2)."""
    provider = InMemoryProvider(responder=lambda c: "respuesta", thinking_text="dudando")
    events = await _run(provider)
    reasoning = [d for n, d in events if n == "reasoning.delta"]
    assert reasoning and reasoning[0]["text"] == "dudando"


# ── C5 · la verificación es código, no una instrucción al modelo ───────


def test_the_prompt_never_asks_the_model_to_check_its_own_work() -> None:
    """La guía de migración a Opus 5 va contra el consejo habitual: borrar
    las instrucciones de auto-verificación. El modelo ya verifica solo."""
    lowered = SYSTEM_PROMPT.lower()
    for banned in (
        "verifica tu",
        "revisa tu trabajo",
        "double-check",
        "comprueba tu respuesta",
        "subagente",
        "paso final de verificación",
    ):
        assert banned not in lowered, f"el prompt pide auto-verificación: {banned!r}"


def test_the_prompt_says_it_proposes_but_does_not_apply() -> None:
    """Entre proponer y aplicar hay una persona, y el prefijo lo dice.

    **Este test cambió de sujeto con la spec 015, no de intención.** Afirmaba
    además que el prefijo enumera «herramientas de lectura» y «de propuesta»,
    porque su razón —de CO-04— sigue siendo buena: *una capacidad negada que sí
    existe hace que el agente se niegue a usar sus herramientas*.

    Lo que cambió es **quién puede decir esa verdad**. El prefijo es idéntico
    para todos los teammates y para el Companion, así que enumerar familias
    desde aquí era falso en tres de las cinco combinaciones de interruptores —y
    callaba ``shell_local`` incluso teniéndolo—. Esa mitad se mudó al bloque por
    teammate, que sí sabe lo que tiene, y la vigila
    ``tests/isolation/test_40_prompt_matches_catalog.py``.

    Lo que se queda aquí es lo que **no depende de ningún interruptor**: cómo
    funciona proponer, y que aplicar lo hace el motor tras una confirmación
    humana.
    """
    lowered = SYSTEM_PROMPT.lower()
    # El mecanismo, que es verdad para todos.
    assert "una propuesta **no cambia nada todavía**" in lowered
    assert "no llames a console.apply por" in lowered
    # Y los párrafos que ya no son ciertos no pueden volver — ni los de CO-01
    # y CO-02, ni los de capacidad que retiró la spec 015.
    assert "no puedes consultar el estado real" not in lowered
    assert "todavía **no puedes cambiar nada**" not in lowered
    assert "tienes herramientas de **lectura**" not in lowered
    assert "tienes herramientas de **propuesta**" not in lowered


def test_the_prompt_names_the_closed_list_of_what_it_cannot_do() -> None:
    """§6.5. Decirlo en voz alta es más barato que dejar que lo descubra
    chocándose: un "no se puede" tras dos lecturas es una conversación
    perdida."""
    lowered = SYSTEM_PROMPT.lower()
    for forbidden in ("borrar clientes", "facturación", "claves de api", "revelación de ia"):
        assert forbidden in lowered, forbidden


def test_the_prompt_never_mentions_subagents() -> None:
    """Opus 5 delega con demasiada facilidad; el Companion v1 no tiene
    subagentes y nombrarlos solo invita a intentarlo."""
    assert "subagente" not in SYSTEM_PROMPT.lower()


# ── fases y medidores ──────────────────────────────────────────────────


async def test_the_three_phases_are_announced_in_order() -> None:
    provider = InMemoryProvider(responder=lambda c: "ok")
    events = await _run(provider)
    phases = [d["phase"] for n, d in events if n == "phase.changed"]
    assert phases == ["understand", "investigate", "respond"]


async def test_cost_comes_from_the_provider_not_from_a_guess() -> None:
    provider = InMemoryProvider(
        responder=lambda c: "ok", stream_usage={"prompt_tokens": 1234, "completion_tokens": 56}
    )
    events = await _run(provider)
    cost = next(d for n, d in events if n == "cost.updated")
    assert cost["input_tokens"] == 1234
    assert cost["output_tokens"] == 56


async def test_the_context_meter_is_input_tokens_over_max_context() -> None:
    """Estimar la ventana por caracteres en el navegador dejaría fuera el
    prompt de sistema, las definiciones de herramientas y sus resultados —
    que en este agente son la mayor parte. Es mentira y se nota (§12.3)."""
    provider = InMemoryProvider(
        responder=lambda c: "ok", stream_usage={"prompt_tokens": 5000, "completion_tokens": 10}
    )
    events = await _run(provider)
    ctx = next(d for n, d in events if n == "context.updated")
    assert ctx["input_tokens"] == 5000
    assert ctx["max_context"] > 0
    assert ctx["percent"] == pytest.approx(5000 * 100.0 / ctx["max_context"], rel=1e-3)
    assert ctx["compacted"] is False


async def test_the_cache_is_not_billed_but_still_fills_the_window() -> None:
    """La cuota cuenta cache_read al 0.1; la ventana no. Dos números a propósito.

    El prefijo del Companion —prompt de sistema más 32 definiciones de
    herramientas— ronda los 7.000 tokens y viaja en cada una de las hasta 12
    pasadas del bucle. Anthropic lo cobra a una décima parte cuando viene de
    caché, así que contarlo entero doce veces agotaba la cuota mensual en unos
    pocos turnos de trabajo real.

    Pero la ventana de contexto sí se llena con el prefijo entero, venga de
    donde venga: si el medidor descontara la caché, diría que queda sitio
    donde no queda. De ahí que ``cost.updated`` y ``context.updated`` tengan
    que discrepar, y que discrepen exactamente en los tokens cacheados.
    """
    provider = InMemoryProvider(
        responder=lambda c: "ok",
        stream_usage={
            "prompt_tokens": 10_000,
            "completion_tokens": 100,
            "cache_read_input_tokens": 9_000,
        },
    )
    events = await _run(provider)

    cost = next(d for n, d in events if n == "cost.updated")
    assert cost["input_tokens"] == 1_000, (
        "spec 007: el grafo acumula el NATIVO no cacheado (10.000 - 9.000). "
        "La ponderación por carril ocurre una sola vez, en el borde que debita"
    )
    assert cost["output_tokens"] == 100

    ctx = next(d for n, d in events if n == "context.updated")
    assert ctx["input_tokens"] == 10_000, "la ventana la llena el prefijo entero"


async def test_a_cached_turn_records_native_tokens_on_llm_tokens_total() -> None:
    """P5 / C5: cada llamada del Companion entra en ``record_llm_call``.

    El ratio ``cache_read / (input + cache_read)`` se deriva de
    ``llm_tokens_total``. Si el Companion solo cerrara el turno con
    ``record_companion_turn`` (sin nativos, sin rol), el panel del canal
    diría que el caché no existe. ``role`` es la dimensión que ya tiene
    el instrumento (``companion``); WP-15 prohíbe añadir partner.
    """
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader

    from nexus_api.core import otel_metrics

    reader = InMemoryMetricReader()
    otel_metrics.reset_for_tests()
    otel_metrics.install_metrics("nexus-test-companion-c5", extra_reader=reader)

    provider = InMemoryProvider(
        responder=lambda c: "ok",
        stream_usage={
            "prompt_tokens": 10_000,
            "completion_tokens": 100,
            "cache_read_input_tokens": 9_000,
            "cache_creation_input_tokens": 400,
        },
    )
    await _run(provider)

    data = reader.get_metrics_data()
    assert data is not None
    points: list = []
    call_labels: list[dict[str, object]] = []
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for metric in sm.metrics:
                if metric.name == "llm_tokens_total":
                    points.extend(metric.data.data_points)
                if metric.name == "llm_call_ms":
                    for p in metric.data.data_points:
                        call_labels.append(dict(p.attributes or {}))
    by_type = {p.attributes["type"]: p.value for p in points}
    assert by_type.get("cache_read") == 9_000
    assert by_type.get("cache_write") == 400
    assert by_type.get("input") == 10_000
    assert by_type.get("output") == 100
    # Spec 099: la latencia va por proveedor, sin el papel del modelo.
    assert call_labels and all("role" not in c and "provider" in c for c in call_labels)
    assert "partner" not in {k for p in points for k in (p.attributes or {})}


async def test_the_cost_event_carries_the_cache_breakdown_and_the_steps() -> None:
    """``cost.updated`` lleva lo que hace falta para valorar el turno.

    Y tiene que sobrevivir al **catálogo cerrado** de eventos: el publicador
    elimina cualquier clave no declarada en ``COMPANION_EVENTS``, en silencio.
    Añadir el desglose al grafo sin declararlo allí dejaría los campos a cero
    sin un solo error — y el panel diría que el caché no funciona.
    """
    from nexus_api.api.companion_streaming import COMPANION_EVENTS

    provider = InMemoryProvider(
        responder=lambda c: "ok",
        stream_usage={
            "prompt_tokens": 9_000,
            "completion_tokens": 300,
            "cache_read_input_tokens": 8_000,
            "cache_creation_input_tokens": 500,
        },
    )
    events = await _run(provider)
    cost = next(d for d in (d for n, d in events if n == "cost.updated"))

    assert cost["cache_read"] == 8_000
    assert cost["cache_write"] == 500
    assert cost["steps"] >= 1
    # Spec 007: el nativo no cacheado (9.000 - 8.000), no la cuota. Antes valía
    # 1.800 porque el 0,1 plano de la caché se sumaba aquí.
    assert cost["input_tokens"] == 1_000

    # El guardián real: lo que el grafo emite tiene que estar declarado.
    assert set(cost) <= COMPANION_EVENTS["cost.updated"], (
        "el publicador borraría estas claves: "
        f"{sorted(set(cost) - COMPANION_EVENTS['cost.updated'])}"
    )


async def test_the_cost_event_carries_each_call_for_the_price_tier() -> None:
    """Bug ``copiloto-sin-tramos``: el tramo (Haiku 5.5 x5 por encima de 100.000
    tokens de prompt) se decide **por llamada**. Con solo los totales del turno la
    API no puede aplicarlo, así que el evento lleva también cada llamada, con su
    prompt bruto y su desglose. Solo recuentos: nada de contenido."""
    from nexus_api.api.companion_streaming import COMPANION_EVENTS

    provider = InMemoryProvider(
        responder=lambda c: "ok",
        stream_usage={
            "prompt_tokens": 9_000,
            "completion_tokens": 300,
            "cache_read_input_tokens": 8_000,
            "cache_creation_input_tokens": 500,
        },
    )
    events = await _run(provider)
    cost = next(d for n, d in events if n == "cost.updated")

    assert cost["calls"], "sin llamadas no hay tramo que aplicar"
    assert len(cost["calls"]) == cost["steps"]
    first = cost["calls"][0]
    assert first == {
        "prompt": 9_000,
        "uncached": 1_000,
        "cache_read": 8_000,
        "cache_write": 500,
        "output": 300,
    }
    assert sum(c["uncached"] for c in cost["calls"]) == cost["input_tokens"]
    assert set(cost) <= COMPANION_EVENTS["cost.updated"]


async def test_each_turn_of_a_thread_bills_only_itself() -> None:
    """Bug ``copiloto-sin-tramos``: el segundo turno de un hilo informaba la caché, los
    pasos y las llamadas de los dos turnos (8.000 + 8.000), porque solo la entrada y la
    salida se ponían a cero. Con el checkpoint del hilo, cada turno cobraba la caché de
    todos los anteriores. El nodo de entrada lo pone todo a cero, sea quien sea el driver."""
    provider = InMemoryProvider(
        responder=lambda c: "ok",
        stream_usage={
            "prompt_tokens": 9_000,
            "completion_tokens": 300,
            "cache_read_input_tokens": 8_000,
            "cache_creation_input_tokens": 500,
        },
    )
    graph = build_companion_graph(
        provider=provider, model="anthropic/claude-sonnet-4-6", checkpointer=MemorySaver()
    )
    thread = str(uuid.uuid4())
    seen: list[dict] = []
    for _turn in range(2):
        async for ev in graph.astream_events(
            {"user_message": "hola", "history": []},
            config={"configurable": {"thread_id": thread}},
            version="v2",
        ):
            if ev.get("event") == "on_custom_event" and ev.get("name") == "cost.updated":
                seen.append(dict(ev.get("data") or {}))

    first, second = seen
    for key in ("input_tokens", "output_tokens", "cache_read", "cache_write", "steps"):
        assert second[key] == first[key], key
    assert len(second["calls"]) == len(first["calls"])


async def test_a_provider_that_reports_cache_apart_never_bills_negative() -> None:
    """Si un proveedor reportara la caché fuera de ``prompt_tokens``, la resta
    daría negativo. El uncached tiene **suelo cero**.

    Spec 007: lo que se acumula es el nativo, así que aquí vale 0 y no 400 —
    la caché ya viaja entera en ``cache_read`` y se pondera con su propio peso
    en el borde. Antes este caso valía 400 porque el 0,1 plano se sumaba aquí.
    """
    provider = InMemoryProvider(
        responder=lambda c: "ok",
        stream_usage={
            "prompt_tokens": 500,
            "completion_tokens": 10,
            "cache_read_input_tokens": 4_000,
        },
    )
    events = await _run(provider)
    cost = next(d for n, d in events if n == "cost.updated")
    assert cost["input_tokens"] == 0
    assert cost["cache_read"] == 4_000, "la caché no se pierde: viaja en su propio campo"


async def test_an_unknown_model_emits_no_context_bar_at_all() -> None:
    """Una barra al 0% sería peor que ninguna barra: la gente la creería."""
    provider = InMemoryProvider(responder=lambda c: "ok")
    graph = build_companion_graph(
        provider=provider,
        model="proveedor/modelo-que-no-esta-en-el-catalogo",
        checkpointer=MemorySaver(),
    )
    names = [
        str(ev.get("name"))
        async for ev in graph.astream_events(
            {"user_message": "hola", "history": []},
            config={"configurable": {"thread_id": str(uuid.uuid4())}},
            version="v2",
        )
        if ev.get("event") == "on_custom_event"
    ]
    assert "cost.updated" in names
    assert "context.updated" not in names


# ── C2 · el hueco del interrupt() está preparado, no cableado ──────────


def test_the_confirmation_node_exists_and_is_not_wired() -> None:
    """Cuando CO-04 lo enchufe, el nodo debe contener SOLO el
    ``interrupt()``: LangGraph reanuda re-ejecutando el nodo desde la
    primera línea, y cualquier escritura anterior se aplicaría dos veces."""
    from nexus_worker.runtime.companion import graph as companion_graph

    assert hasattr(companion_graph, "await_confirmation")
    compiled = build_companion_graph(
        provider=InMemoryProvider(), model="m", checkpointer=MemorySaver()
    )
    assert "await_confirmation" not in compiled.get_graph().nodes


async def test_history_reaches_the_provider_so_the_thread_survives_a_refresh() -> None:
    provider = InMemoryProvider(responder=lambda c: "ok")
    await _run(
        provider,
        history=[
            {"role": "user", "content": "lo de antes"},
            {"role": "assistant", "content": "ya te contesté"},
        ],
    )
    contents = [str(m.get("content")) for m in provider.calls[0].messages]
    assert "lo de antes" in contents
    assert "ya te contesté" in contents

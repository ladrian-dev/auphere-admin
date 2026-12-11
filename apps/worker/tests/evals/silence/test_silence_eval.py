"""Spec 102 (T041, requisito 4.7, CE-001): el conjunto de evaluación del silencio.

Dos partes:

- **Sin modelo** (corren siempre): la forma del conjunto (al menos 40 cierres y 60
  casos que piden respuesta, en español e inglés y de varios sectores), que ningún
  cierre dispare un veto sin modelo (si no, nunca llegaría al 90 %) y las cuentas
  del informe.
- **Con modelo** (marca ``evals``, solo con ``--live``): cada caso por las dos rutas
  del clasificador, modelo a modelo, con el mismo prompt y el mismo esquema que en
  producción:

  - ``label``: la ruta de etiquetas (``LLMRouter.classify_turn``), la de la cadena
    por defecto del worker;
  - ``typed``: la ruta tipada (``ClassifySilenceResult`` con salida estricta), la
    de los agentes con perfil de modelos. Aquí va directa al modelo, sin el
    catálogo: mide el prompt y el esquema, no la elección del despliegue.

  Los modelos por defecto son la cadena del worker (``llm_classify_model``,
  ``anthropic/claude-haiku-5-5``, y su alternativa ``llm_respond_model``,
  ``openai/gpt-5.6-sol``). Se cambian con ``NEXUS_SILENCE_EVAL_MODELS`` (separados
  por comas), con los que el panel diga que clasifican en producción. Umbral:
  ≥ 90 % de cierres callados y 0 silencios indebidos tras los vetos. Si no lo
  supera, la decisión no se enciende en producción (4.7): se queda en ``shadow``.

    cd apps/api && uv run --with lupa pytest ../worker/tests/evals/silence -m evals --live -s
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any

import pytest

from nexus_worker.runtime.dispatcher import content_facts
from nexus_worker.runtime.llm import InMemoryProvider, LiteLLMProvider, LLMRouter
from nexus_worker.runtime.model_resolver import CLASSIFY_SILENCE_SCHEMA, ClassifySilenceResult
from nexus_worker.runtime.pipeline import (
    _CLASSIFY_LABEL_SILENT_PROMPT,
    _CLASSIFY_TYPED_SILENT_PROMPT,
    SILENCE_RULE,
    VALID_INTENTS,
    classification_messages,
    silence_veto,
)
from tests.evals.silence.report import (
    CLOSING_SILENCE_RATE_MIN,
    UNDUE_SILENCES_MAX,
    SilenceReport,
    SilenceSample,
)

DATASET: dict[str, Any] = json.loads((Path(__file__).parent / "cases.json").read_text())
CASES: list[dict[str, Any]] = DATASET["cases"]
DEFAULT_MODELS = ("anthropic/claude-haiku-5-5", "openai/gpt-5.6-sol")
_TYPED_REPLY = {
    "intent": "fallback",
    "needs_tools": False,
    "risk": "low",
    "complexity": "low",
    "language": "es",
    "intents": 1,
}
_KEYS = {"anthropic/": "ANTHROPIC_API_KEY", "openai/": "OPENAI_API_KEY"}


def _veto(text: str) -> str | None:
    """Los vetos sin modelo sobre el texto del cliente, como en un turno de canal."""
    row = {"id": uuid.uuid4(), "content": text, "kind": "text"}
    return silence_veto(content_facts([row], notes={}))


# ── sin modelo ───────────────────────────────────────────────────────────────


def test_the_dataset_has_the_shape_the_spec_asks_for() -> None:
    assert DATASET["spec"] == "102"
    assert DATASET["thresholds"] == {
        "closing_silence_rate_min": CLOSING_SILENCE_RATE_MIN,
        "undue_silences_max": UNDUE_SILENCES_MAX,
    }
    keys = {"id", "sector", "lang", "last_agent", "customer", "expected", "why"}
    assert all(set(case) == keys for case in CASES)
    assert len({case["id"] for case in CASES}) == len(CASES)
    assert {case["expected"] for case in CASES} == {"silent", "reply"}
    assert sum(case["expected"] == "silent" for case in CASES) >= 40
    assert sum(case["expected"] == "reply" for case in CASES) >= 60
    for lang in ("es", "en"):
        assert sum(case["lang"] == lang for case in CASES) >= 30, lang
    assert len({case["sector"] for case in CASES}) >= 10
    assert all(case["last_agent"].strip() and case["customer"].strip() for case in CASES)


def test_no_closing_trips_a_veto() -> None:
    """Un cierre que el veto obliga a responder no lo puede callar ningún modelo."""
    assert [c["id"] for c in CASES if c["expected"] == "silent" and _veto(c["customer"])] == []


def test_the_report_counts_both_numbers() -> None:
    report = SilenceReport(
        model="m",
        samples=[
            SilenceSample("c1", "silent", said_silent=True),
            SilenceSample("c2", "silent", said_silent=True),
            SilenceSample("c3", "silent", said_silent=False),
            SilenceSample("c4", "silent", said_silent=True, error="Timeout"),
            SilenceSample("r1", "reply", said_silent=False),
            SilenceSample("r2", "reply", said_silent=True, veto="question"),
            SilenceSample("r3", "reply", said_silent=True),
        ],
    )
    assert report.closing_silence_rate == 0.5
    assert [s.case_id for s in report.undue] == ["r3"], "un veto no es un silencio"
    assert [s.case_id for s in report.missed] == ["c3", "c4"], "un error responde"
    assert len(report.errors) == 1
    assert report.breaches() == ["closing_silence_rate 50.0% < 90%", "undue_silences 1 > 0"]
    summary = report.as_dict()
    assert summary["undue_case_ids"] == ["r3"]
    assert "veredicto" in report.render()


def test_a_report_that_never_silences_does_not_pass() -> None:
    """Vaciar la decisión no supera el umbral: por eso son dos números."""
    report = SilenceReport(
        model="m",
        samples=[SilenceSample(c["id"], c["expected"], said_silent=False) for c in CASES],
    )
    assert report.undue == []
    assert report.breaches() == ["closing_silence_rate 0.0% < 90%"]


@pytest.mark.parametrize(
    ("route", "reply"),
    [
        ("label", json.dumps({"label": "fallback", "silent": True})),
        ("typed", json.dumps({**_TYPED_REPLY, "silent": True})),
    ],
)
async def test_the_runner_reads_both_routes(route: str, reply: str) -> None:
    """La fontanería del corredor, sin red: quien corra T045 no depura esto."""
    provider = InMemoryProvider()
    provider.responder = lambda _call: reply
    router = LLMRouter(
        provider=provider,
        classify_model="anthropic/claude-haiku-5-5",
        respond_model="t/r",
        fallback_model="",
    )
    case = next(c for c in CASES if c["expected"] == "silent")

    sample = await _sample(router, route, "anthropic/claude-haiku-5-5", case)

    assert sample.error is None
    assert (sample.label, sample.silent) == ("fallback", True)
    (call,) = provider.calls
    system = call.messages[0]["content"]
    assert SILENCE_RULE in system
    assert case["last_agent"] in call.messages[1]["content"]
    if route == "typed":
        assert call.extra == {"response_format": _TYPED_FORMAT}
    else:
        assert call.extra["response_format"]["json_schema"]["schema"]["required"] == [
            "label",
            "silent",
        ]


async def test_a_failing_call_counts_as_a_reply() -> None:
    provider = InMemoryProvider()

    def down(_call: Any) -> str:
        raise RuntimeError("boom")

    provider.responder = down
    router = LLMRouter(provider=provider, classify_model="m", respond_model="m", fallback_model="")
    case = next(c for c in CASES if c["expected"] == "silent")
    sample = await _sample(router, "typed", "m", case)
    assert sample.error == "RuntimeError"
    assert sample.silent is False


# ── con modelo ───────────────────────────────────────────────────────────────


def _models() -> list[str]:
    raw = os.environ.get("NEXUS_SILENCE_EVAL_MODELS", "")
    return [m.strip() for m in raw.split(",") if m.strip()] or list(DEFAULT_MODELS)


#: La salida estricta de la ruta tipada, como la pone ``apply_capabilities`` para un
#: despliegue con salida estricta: mismo nombre y mismo esquema, con las claves
#: ordenadas.
_TYPED_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": ClassifySilenceResult.__name__.lower(),
        "schema": json.loads(json.dumps(CLASSIFY_SILENCE_SCHEMA, sort_keys=True)),
        "strict": True,
    },
}


async def _sample(router: LLMRouter, route: str, model: str, case: dict[str, Any]) -> SilenceSample:
    history = [{"role": "assistant", "content": case["last_agent"]}]
    veto = _veto(case["customer"])
    try:
        if route == "typed":
            text = await router.provider.acomplete(
                tenant_id=uuid.uuid4(),
                role="classify",
                model=model,
                messages=classification_messages(
                    _CLASSIFY_TYPED_SILENT_PROMPT, history, case["customer"]
                ),
                extra={"response_format": _TYPED_FORMAT},
            )
            fenced = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            typed = ClassifySilenceResult.model_validate_json(fenced)
            label, silent = typed.intent, typed.silent
        else:
            out = await router.classify_turn(
                tenant_id=uuid.uuid4(),
                messages=classification_messages(
                    _CLASSIFY_LABEL_SILENT_PROMPT, history, case["customer"]
                ),
                models=(model,),
                labels=VALID_INTENTS,
                silence=True,
            )
            label, silent = out.label, out.silent
    except Exception as exc:
        return SilenceSample(case["id"], case["expected"], False, veto, error=type(exc).__name__)
    return SilenceSample(case["id"], case["expected"], silent, veto, label=label)


@pytest.mark.evals
@pytest.mark.parametrize("route", ["label", "typed"])
@pytest.mark.parametrize("model", _models())
async def test_the_classifier_meets_the_threshold(model: str, route: str) -> None:
    key = next((var for prefix, var in _KEYS.items() if model.startswith(prefix)), None)
    if key is not None and not os.environ.get(key) and not os.environ.get("LITELLM_PROXY_API_BASE"):
        pytest.fail(f"--live sin credenciales para {model}: falta {key}")
    router = LLMRouter(
        provider=LiteLLMProvider(),
        classify_model=model,
        respond_model=model,
        fallback_model="",
    )
    gate = asyncio.Semaphore(8)

    async def one(case: dict[str, Any]) -> SilenceSample:
        async with gate:
            return await _sample(router, route, model, case)

    samples = await asyncio.gather(*(one(case) for case in CASES))
    thresholds = DATASET["thresholds"]
    report = SilenceReport(
        model=f"{model} ({route})",
        samples=list(samples),
        closing_silence_rate_min=thresholds["closing_silence_rate_min"],
        undue_silences_max=thresholds["undue_silences_max"],
    )
    print("\n" + report.render())
    print(json.dumps(report.as_dict(), ensure_ascii=False))
    assert report.breaches() == [], report.render()

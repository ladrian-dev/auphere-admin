"""Cada evento, tarea y métrica que consulta un monitor existe (spec 101, criterio 9.1).

Un monitor que pregunta por un evento que nadie escribe se queda en OK para
siempre. Estas pruebas buscan cada nombre en el código, como literal.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "infra" / "terraform" / "50-datadog"
CATALOG = json.loads((STACK / "alerts" / "monitors.json").read_text(encoding="utf-8"))
SOURCES = [ROOT / "apps" / app / "src" for app in ("api", "worker", "mcp")]


def _source() -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for base in SOURCES for p in sorted(base.rglob("*.py"))
    )


def _queries() -> list[str]:
    return [m["query"] for m in CATALOG["monitors"].values()]


def _values(field: str) -> set[str]:
    found: set[str] = set()
    for q in _queries():
        for raw in re.findall(rf"(?<!-)@{re.escape(field)}:(\([^)]*\)|[^\s\")]+)", q):
            found |= {v for v in re.split(r"\s+OR\s+|[()]", raw) if v and v != "*"}
    return found


def test_every_event_is_written_somewhere() -> None:
    source = _source()
    events = _values("event")
    assert len(events) > 15
    missing = sorted(e for e in events if f'"{e}"' not in source)
    assert not missing, missing


def test_every_cron_exists() -> None:
    source = _source()
    crons = _values("cron")
    assert len(crons) == 5
    assert not sorted(c for c in crons if f'"{c}"' not in source)


def test_every_outcome_reason_and_kind_exists() -> None:
    source = _source()
    for field in ("outcome", "reason", "kind"):
        missing = sorted(v for v in _values(field) if f'"{v}"' not in source)
        assert not missing, (field, missing)


def test_every_app_metric_is_an_instrument() -> None:
    otel = (ROOT / "apps/api/src/nexus_api/core/otel_metrics.py").read_text(encoding="utf-8")
    for name in (
        "queue_oldest_pending_seconds",
        "turn_latency_ms",
        "llm_tokens_total",
        "llm_call_ms",
    ):
        if any(name in q for q in _queries()):
            assert f'"{name}"' in otel, name


def test_every_metric_from_logs_is_defined() -> None:
    log_metrics = (STACK / "log_metrics.tf").read_text(encoding="utf-8")
    texts = [*_queries(), (STACK / "slos.tf").read_text(encoding="utf-8")]
    used = {n for t in texts for n in re.findall(r"\b(nexus\.[a-z_.]+?)\{", t)}
    assert used
    for name in used:
        assert f'name = "{name}"' in log_metrics, name


def test_platform_alert_kinds_match_the_watcher() -> None:
    watcher = (ROOT / "apps/worker/src/nexus_worker/streams/platform_watcher.py").read_text(
        encoding="utf-8"
    )
    for kind in _values("kind"):
        assert f'"{kind}"' in watcher, kind

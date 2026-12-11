"""Garantía 6 en Datadog (spec 101, criterios 5.3 y 9.2).

El negocio va en los logs, nunca como etiqueta de una métrica: ni los
monitores de métricas, ni los objetivos, ni los paneles de métricas agrupan o
filtran por negocio. Y nada lee campos del cliente final.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "infra" / "terraform" / "50-datadog"
CATALOG = json.loads((STACK / "alerts" / "monitors.json").read_text(encoding="utf-8"))
TENANT = re.compile(r"tenant|partner_id|negocio", re.IGNORECASE)
END_CUSTOMER = re.compile(
    r"@(user_id|customer_[a-z_]+|phone|content|text|message_body|sender[a-z_]*|wamid)\b"
)


def _metric_texts() -> list[str]:
    texts = [
        m["query"]
        for m in CATALOG["monitors"].values()
        if m["type"] in {"query alert", "metric alert"}
    ]
    slos = (STACK / "slos.tf").read_text(encoding="utf-8")
    texts += re.findall(r'(?:numerator|denominator|query)\s*=\s*"([^"]+)"', slos)
    for path in sorted((STACK / "alerts" / "dashboards").glob("*.tftpl")):
        board = json.loads(re.sub(r"\$\{[a-z_]+\}", "x", path.read_text(encoding="utf-8")))
        for widget in _widgets(board):
            for q in widget.get("definition", {}).get("requests", []):
                for query in q.get("queries", []):
                    if query.get("data_source") == "metrics":
                        texts.append(query["query"])
    return texts


def _widgets(node: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    if isinstance(node, dict):
        if "definition" in node:
            found.append(node)
        for value in node.values():
            found += _widgets(value)
    elif isinstance(node, list):
        for value in node:
            found += _widgets(value)
    return found


def test_no_metric_query_groups_or_filters_by_business() -> None:
    texts = _metric_texts()
    assert len(texts) > 10
    for text in texts:
        assert not TENANT.search(text), text


def test_new_metrics_from_logs_group_by_environment_only() -> None:
    log_metrics = (STACK / "log_metrics.tf").read_text(encoding="utf-8")
    for name in ("turns_good", "turns_bad"):
        block = re.search(
            rf'resource "datadog_logs_metric" "{name}" \{{(.*?)\n\}}', log_metrics, re.DOTALL
        )
        assert block, name
        assert re.findall(r'path\s*=\s*"([^"]+)"', block.group(1)) == ["env"], name


def test_nothing_reads_end_customer_fields() -> None:
    everything = json.dumps(CATALOG) + "".join(
        p.read_text(encoding="utf-8")
        for p in sorted((STACK / "alerts" / "dashboards").glob("*.tftpl"))
    )
    assert not END_CUSTOMER.search(everything)

"""Cada alarma de CloudWatch tiene su sustituto en Datadog (spec 101, criterios 8.1 y 9.3).

La lista sale de los recursos de ``30-observability``, no de un número: una
alarma nueva sin sustituto pone esta prueba en rojo.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OBSERVABILITY = ROOT / "infra" / "terraform" / "30-observability"
CATALOG = json.loads(
    (ROOT / "infra/terraform/50-datadog/alerts/monitors.json").read_text(encoding="utf-8")
)


def _cloudwatch_alarms() -> set[str]:
    names: set[str] = set()
    for path in sorted(OBSERVABILITY.glob("*.tf")):
        text = path.read_text(encoding="utf-8")
        names |= set(re.findall(r'resource "aws_cloudwatch_metric_alarm" "([a-z_0-9]+)"', text))
        names |= set(re.findall(r'resource "aws_cloudwatch_event_rule" "([a-z_0-9]+)"', text))
    if "platform_alert" in names:
        alarms = (OBSERVABILITY / "alarms.tf").read_text(encoding="utf-8")
        block = re.search(r"platform_alert_kinds = \{(.*?)\n  \}", alarms, re.DOTALL)
        assert block
        kinds = re.findall(r"^\s+([a-z_]+)\s+=", block.group(1), re.MULTILINE)
        names.remove("platform_alert")
        names |= {f"platform_alert:{k}" for k in kinds}
    return names


def _replaced() -> set[str]:
    entries = list(CATALOG["monitors"].values()) + list(CATALOG["composites"].values())
    return {r for m in entries for r in m.get("replaces", [])}


def test_every_cloudwatch_alarm_has_a_replacement() -> None:
    alarms = _cloudwatch_alarms()
    assert len(alarms) >= 16
    missing = sorted(alarms - _replaced())
    assert not missing, missing


def test_no_replacement_points_at_an_alarm_that_does_not_exist() -> None:
    alarms = _cloudwatch_alarms()
    if not alarms:
        return  # Después de la retirada (historia 5) ya no queda ninguna.
    assert not sorted(_replaced() - alarms)

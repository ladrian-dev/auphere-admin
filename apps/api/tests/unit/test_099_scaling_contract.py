"""Lo que publica ``scaling_metrics`` es lo que leen el autoescalado y la alarma.

Spec 099 (criterios 6.1 a 6.4 y 12.5). Lectura estática de Terraform: una
dimensión o un nombre distinto deja la política sin datos, y el servicio se
queda en su mínimo sin que nada avise.
"""

from __future__ import annotations

import re
from pathlib import Path

from nexus_api.core import scaling_metrics

ROOT = Path(__file__).resolve().parents[4]
SERVICES = ROOT / "infra" / "terraform" / "20-services"
OBSERVABILITY = ROOT / "infra" / "terraform" / "30-observability"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_the_policy_and_the_alarm_read_the_published_names() -> None:
    autoscaling = _read(SERVICES / "autoscaling.tf")
    alarms = _read(OBSERVABILITY / "alarms.tf")
    assert f'metric_name = "{scaling_metrics.QUEUE_METRIC}"' in autoscaling
    assert f'metric_name = "{scaling_metrics.OUTBOUND_METRIC}"' in autoscaling
    assert f'metric_name = "{scaling_metrics.QUEUE_METRIC}"' in alarms
    # La cola, por entorno y ``stream``; la salida, solo por entorno. Staging y
    # prod comparten cuenta y región: sin el entorno, cada uno leería al otro.
    queue = re.search(
        r'resource "aws_appautoscaling_policy" "runner_queue_age"(.*?)\n\}', autoscaling, re.DOTALL
    )
    assert queue and re.search(r'name\s*=\s*"stream"', queue.group(1))
    egress = re.search(
        r'resource "aws_appautoscaling_policy" "egress_pending_depth"(.*?)\n\}',
        autoscaling,
        re.DOTALL,
    )
    stalled = re.search(
        r'resource "aws_cloudwatch_metric_alarm" "runner_queue_stalled"(.*?)\n\}', alarms, re.DOTALL
    )
    for block in (queue, egress, stalled):
        assert block
        dims = re.findall(r'name\s*=\s*"environment"\s*\n\s*value\s*=\s*([^\n]+)', block.group(1))
        dims += re.findall(r"environment\s*=\s*(local\.[a-z_]+)", block.group(1))
        assert dims and all("nexus_environment" in d for d in dims), dims


def test_only_runner_and_egress_publish() -> None:
    taskdefs = _read(SERVICES / "taskdefs.tf")
    assert taskdefs.count('{ name = "NEXUS_SCALING_METRICS", value = "true" }') == 2
    for service in ("runner", "egress"):
        block = re.search(rf"\n    {service} = concat\(\[(.*?)\n    \], ", taskdefs, re.DOTALL)
        assert block and "NEXUS_SCALING_METRICS" in block.group(1), service


def test_the_task_roles_can_only_publish_in_their_namespace() -> None:
    every = "\n".join(_read(p) for p in sorted(SERVICES.glob("*.tf")))
    doc = re.search(
        r'data "aws_iam_policy_document" "scaling_metrics"\s*\{(.*?)\n\}', every, re.DOTALL
    )
    assert doc, 'falta data "aws_iam_policy_document" "scaling_metrics"'
    body = doc.group(1)
    assert '"cloudwatch:PutMetricData"' in body
    assert re.search(r'variable\s*=\s*"cloudwatch:namespace"', body)
    assert f'values   = ["{scaling_metrics.NAMESPACE}"]' in body or (
        f'values = ["{scaling_metrics.NAMESPACE}"]' in body
    )
    attach = re.search(
        r'resource "aws_iam_role_policy" "scaling_metrics"\s*\{(.*?)\n\}', every, re.DOTALL
    )
    assert attach and 'toset(["runner", "egress"])' in attach.group(1)

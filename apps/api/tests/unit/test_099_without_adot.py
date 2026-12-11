"""Sin ADOT (spec 099, T024; criterio 6.4).

Tras el día de comparación, el autoescalado y la alarma de la cola leen lo que
publica la app en ``Nexus/Scaling``, y se retiran el sidecar ADOT, su
configuración EMF, su grupo de logs, su permiso y la regla de X-Ray. Lectura
estática de Terraform: una política que siguiera leyendo ``Nexus`` se quedaría
sin datos en cuanto ADOT desaparece, y el servicio no escalaría.
"""

from __future__ import annotations

import re
from pathlib import Path

from nexus_api.core import scaling_metrics

ROOT = Path(__file__).resolve().parents[4]
SERVICES = ROOT / "infra" / "terraform" / "20-services"
OBSERVABILITY = ROOT / "infra" / "terraform" / "30-observability"


def _all(folder: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.tf")))


def _code(text: str) -> str:
    """Sin comentarios: lo que cuenta es lo que Terraform lee."""
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


def test_scaling_and_the_queue_alarm_read_the_app_namespace() -> None:
    autoscaling = _code((SERVICES / "autoscaling.tf").read_text(encoding="utf-8"))
    alarms = _code((OBSERVABILITY / "alarms.tf").read_text(encoding="utf-8"))
    for name, text in (("autoscaling.tf", autoscaling), ("alarms.tf", alarms)):
        for metric in (scaling_metrics.QUEUE_METRIC, scaling_metrics.OUTBOUND_METRIC):
            for block in re.finditer(
                rf'namespace\s*=\s*"([^"]+)"\s*\n\s*(?:metric_name|statistic)\s*=\s*"{metric}"'
                rf'|metric_name\s*=\s*"{metric}"\s*\n\s*namespace\s*=\s*"([^"]+)"',
                text,
            ):
                namespace = block.group(1) or block.group(2)
                assert namespace == scaling_metrics.NAMESPACE, (name, metric, namespace)
        assert f'"{scaling_metrics.NAMESPACE}"' in text, name
        assert not re.search(
            r'namespace\s*=\s*"Nexus"\s*\n\s*metric_name\s*=\s*"(queue|outbound)', text
        )


def test_no_adot_sidecar_emf_or_xray_is_left() -> None:
    services = _code(_all(SERVICES))
    for gone in (
        "adot_sidecar",
        "adot_config",
        "awsemf",
        "awsxray",
        "var.adot_image",
        'variable "adot_image"',
        'aws_cloudwatch_log_group" "emf"',
        'aws_iam_role_policy" "task_adot"',
        "OTEL_EXPORTER_OTLP_ENDPOINT",
        "NEXUS_OTEL_ENABLED",
    ):
        assert gone not in services, gone
    observability = _code(_all(OBSERVABILITY))
    assert "aws_xray_sampling_rule" not in observability

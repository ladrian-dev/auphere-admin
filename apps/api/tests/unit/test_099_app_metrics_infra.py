"""Las métricas de la app a Datadog, detrás de un interruptor (spec 099, 5.4 y 10.1).

Staging solo las manda durante la verificación de 7 días (criterio 11.3); el
resto del tiempo el interruptor está apagado y la definición de tarea no lleva
ni la variable ni la clave.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SERVICES = ROOT / "infra" / "terraform" / "20-services"


def test_the_switch_is_off_by_default_and_only_staging_turns_it_on_for_a_week() -> None:
    """Criterio 11.3: apagado por defecto y en prod. Staging solo lo enciende
    para la verificación de T033, con la fecha de encendido y la de apagado
    escritas junto al interruptor, y no más de 7 días entre las dos."""
    variables = (SERVICES / "variables.tf").read_text(encoding="utf-8")
    block = re.search(r'variable "datadog_app_metrics"\s*\{(.*?)\n\}', variables, re.DOTALL)
    assert block, 'falta variable "datadog_app_metrics"'
    assert re.search(r"default\s*=\s*false", block.group(1))
    for tfvars in SERVICES.glob("*.tfvars"):
        text = tfvars.read_text(encoding="utf-8")
        if not re.search(r"^datadog_app_metrics\s*=\s*true", text, re.MULTILINE):
            continue
        assert tfvars.name == "staging.tfvars", f"{tfvars.name} no puede mandar métricas"
        on = re.search(r"Encendido el (\d{4}-\d{2}-\d{2})", text)
        off = re.search(r"se apaga el (\d{4}-\d{2}-\d{2})", text)
        assert on and off, "faltan las fechas de encendido y apagado de T033"
        days = (date.fromisoformat(off.group(1)) - date.fromisoformat(on.group(1))).days
        assert 0 < days <= 7, days


def test_the_task_gets_the_flag_and_the_key_only_with_the_switch() -> None:
    taskdefs = (SERVICES / "taskdefs.tf").read_text(encoding="utf-8")
    assert re.search(
        r'var\.datadog_app_metrics\s*\?\s*\[\s*\{\s*name\s*=\s*"NEXUS_DATADOG_METRICS",\s*'
        r'value\s*=\s*"true"\s*\}',
        taskdefs,
    )
    assert re.search(
        r'var\.datadog_app_metrics\s*\?\s*\[\s*\{\s*name\s*=\s*"NEXUS_DATADOG_API_KEY",\s*'
        r'valueFrom\s*=\s*"\$\{data\.aws_secretsmanager_secret\.datadog\.arn\}:DD_API_KEY::"',
        taskdefs,
    )

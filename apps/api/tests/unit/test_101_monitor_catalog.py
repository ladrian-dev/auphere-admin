"""El catálogo de monitores de Datadog (spec 101, requisitos 1, 2, 3, 4 y 7; criterio 9.1).

Terraform lee ``50-datadog/alerts/monitors.json``; estas pruebas leen el mismo
archivo y los ``.tf`` que lo despliegan. No llaman a Datadog.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "infra" / "terraform" / "50-datadog"
CATALOG = json.loads((STACK / "alerts" / "monitors.json").read_text(encoding="utf-8"))
MONITORS: dict[str, dict[str, Any]] = CATALOG["monitors"]
COMPOSITES: dict[str, dict[str, Any]] = CATALOG["composites"]
ENVS = {"staging", "prod", "org"}
VARIABLES = {"logs_env", "metrics_env", "aws_env", "index", "critical", "lat_agg"}

# Los siete P1 de la spec (requisito 2), por su nombre.
P1 = {
    "Agentes en silencio",
    "Proveedor LLM caído",
    "Webhook de Meta con errores",
    "API caída",
    "Cola de entrada atascada",
    "Fuga de aislamiento",
}
P1_SERVICE_SILENCE = "Servicio sin logs"


def _all() -> dict[str, dict[str, Any]]:
    return {**MONITORS, **COMPOSITES}


def _tf(name: str) -> str:
    return (STACK / name).read_text(encoding="utf-8")


def test_every_entry_says_what_it_means_the_first_step_and_where_to_look() -> None:
    for key, m in _all().items():
        assert m["name"] and m["service"], key
        for part in ("**Qué pasa**:", "**Primer paso**:", "**Dónde mirar**:"):
            assert part in m["message"], (key, part)
        assert m["priority"] in {1, 2, 3, 4}, key
        assert set(m["envs"]) <= ENVS and m["envs"], key


def test_the_p1s_are_the_ones_the_spec_names() -> None:
    p1 = {m["name"] for m in _all().values() if m["priority"] == 1}
    assert p1 >= P1
    assert {n for n in p1 if n.startswith(P1_SERVICE_SILENCE)} == {
        "Servicio sin logs: api",
        "Servicio sin logs: scheduler",
        "Servicio sin logs: worker sin latido",
    }
    assert p1 - P1 - {n for n in p1 if n.startswith(P1_SERVICE_SILENCE)} == set()


def test_components_never_notify_and_belong_to_a_composite() -> None:
    used = {k for c in COMPOSITES.values() for k in c["components"]}
    for key, m in MONITORS.items():
        assert bool(m.get("component")) == (key in used), key
        if m.get("component"):
            assert m["priority"] == 4, key
    for key, c in COMPOSITES.items():
        names = set(re.findall(r"\$\{([a-z_0-9]+)\}", c["formula"]))
        assert names == set(c["components"]), key
        for comp in c["components"]:
            assert set(MONITORS[comp]["envs"]) >= set(c["envs"]), (key, comp)


def test_queries_use_only_the_variables_terraform_fills() -> None:
    for key, m in MONITORS.items():
        used = set(re.findall(r"\$\{([a-z_]+)\}", m["query"]))
        assert used <= VARIABLES, (key, used - VARIABLES)
        assert m["query"].rstrip().endswith("${critical}"), key
        assert "{{" not in m["query"], key
        if m["type"] == "log alert":
            assert m["query"].startswith('logs("${logs_env} '), key
        if m.get("aws"):
            assert "${aws_env}" in m["query"] and "${logs_env}" not in m["query"], key
        if m.get("app_metrics"):
            assert "${metrics_env}" in m["query"], key
        if "${index}" in m["query"] or "{*}" in m["query"]:
            continue
        assert any(v in m["query"] for v in ("${logs_env}", "${metrics_env}", "${aws_env}")), key


def test_org_wide_monitors_do_not_depend_on_an_environment() -> None:
    for key, m in MONITORS.items():
        if "org" in m["envs"]:
            assert m["envs"] == ["org"], key
            assert not re.search(r"\$\{(logs|metrics|aws)_env\}", m["query"]), key


def test_terraform_caps_staging_at_p2_and_only_prod_p1s_name_someone() -> None:
    monitors = _tf("monitors.tf")
    assert "max(m.priority, 2)" in monitors
    # El usuario solo se añade a un P1 de prod que no es componente.
    assert re.search(r'env == "prod" && each\.value\.priority == 1', monitors)
    assert "local.p1_mention" in monitors
    assert "@" not in json.dumps(CATALOG).replace("@event", "").replace("@outcome", "").replace(
        "@provider", ""
    ).replace("@kind", "").replace("@reason", "").replace("@tenant_id", "").replace(
        "@cron", ""
    ).replace("@error.code", "").replace("@http.", "")


def test_the_p1_handle_comes_from_ssm_and_only_when_prod_has_monitors() -> None:
    text = _tf("alerts_variables.tf") + _tf("monitors.tf")
    assert 'data "aws_ssm_parameter" "p1_handle"' in text
    assert '"/nexus/shared/datadog-p1-handle"' in text
    assert 'contains(var.monitor_environments, "prod")' in text


def test_monitor_environments_start_with_staging_only() -> None:
    variables = _tf("alerts_variables.tf")
    block = re.search(r'variable "monitor_environments" \{(.*?)\n\}', variables, re.DOTALL)
    assert block and re.search(r'default\s*=\s*\["staging"\]', block.group(1))


def test_staging_is_silenced_while_parked() -> None:
    downtimes = _tf("downtimes.tf")
    assert downtimes.count('resource "datadog_downtime_schedule"') == 2
    assert 'timezone = "Europe/Madrid"' in downtimes
    assert '"env:staging"' in downtimes and '"senal:cron"' in downtimes
    assert 'duration = "6h30m"' in downtimes and 'duration = "8h30m"' in downtimes


def test_cron_monitors_carry_their_tag_and_daily_ones_only_run_in_prod() -> None:
    for key, m in MONITORS.items():
        if "@event:cron.run_complete" in m["query"]:
            assert m.get("signal") == "cron", key
            if '.last("2d")' in m["query"]:
                assert m["envs"] == ["prod"], key


def test_aws_metrics_wait_for_the_integration() -> None:
    assert "evaluation_delay" in _tf("monitors.tf")
    assert all(m["type"] == "query alert" for m in MONITORS.values() if m.get("aws"))

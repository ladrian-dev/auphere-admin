"""El enrutador de logs de las tareas (spec 099, historia 1).

Lectura estática de ``infra/terraform/20-services``: el ``apply`` no corre en
una prueba, pero lo que tiene que llevar sí se comprueba antes de fusionar.
La lista de fuentes es la de ``data-model.md`` §1.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SERVICES = ROOT / "infra" / "terraform" / "20-services"

# data-model.md §1: lo que va a Datadog. litellm, renderer y grafana no.
LOG_SOURCES = ("api", "runner", "scheduler", "egress", "metering", "pgbouncer", "migrate")
SOURCE_FILES = {
    "api": "taskdefs.tf",
    "runner": "taskdefs.tf",
    "scheduler": "taskdefs.tf",
    "egress": "taskdefs.tf",
    "metering": "taskdefs.tf",
    "pgbouncer": "pgbouncer.tf",
    "migrate": "migrate.tf",
}


def _read(name: str) -> str:
    return (SERVICES / name).read_text(encoding="utf-8")


def _all_tf() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(SERVICES.glob("*.tf")))


def _block(text: str, header: str) -> str:
    """El cuerpo de un bloque de primer nivel (``resource "a" "b" {`` … ``}``)."""
    match = re.search(re.escape(header) + r"\s*\{\n(.*?)\n\}\n", text, re.DOTALL)
    assert match, f"falta {header}"
    return match.group(1)


def _conf_sections(text: str) -> list[tuple[str, dict[str, str]]]:
    sections: list[tuple[str, dict[str, str]]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sections.append((line[1:-1], {}))
            continue
        key, _, value = line.partition(" ")
        sections[-1][1][key.lower()] = value.strip()
    return sections


def test_the_sources_are_the_ones_in_the_data_model() -> None:
    text = _read("log_router.tf")
    match = re.search(r"log_sources\s*=\s*\[(.*?)\]", text, re.DOTALL)
    assert match, "falta local.log_sources"
    assert tuple(re.findall(r'"([a-z]+)"', match.group(1))) == LOG_SOURCES


def test_every_source_takes_its_driver_and_its_router_from_the_switch() -> None:
    router = _read("log_router.tf")
    assert re.search(
        r'logDriver\s*=\s*var\.log_router_enabled\s*\?\s*"awsfirelens"\s*:\s*"awslogs"', router
    )
    assert '"log-driver-buffer-limit"' in router
    taskdefs = _read("taskdefs.tf")
    # Los cinco servicios toman su ``logConfiguration`` en ``app_base``.
    assert re.search(r"logConfiguration\s*=\s*local\.log_configuration\[svc\]", taskdefs)
    for source, name in SOURCE_FILES.items():
        text = _read(name)
        if name != "taskdefs.tf":
            assert f'local.log_configuration["{source}"]' in text, (source, name)
        assert f'local.log_router_containers["{source}"]' in text, (source, name)
    # Nadie más escribe por el enrutador.
    for path in SERVICES.glob("*.tf"):
        if path.name != "log_router.tf":
            assert "awsfirelens" not in path.read_text(encoding="utf-8"), path.name


def test_the_switch_is_off_until_the_staging_gate() -> None:
    variable = _block(_read("variables.tf"), 'variable "log_router_enabled"')
    assert re.search(r"default\s*=\s*false", variable)
    for tfvars in SERVICES.glob("*.tfvars"):
        assert not re.search(
            r"^log_router_enabled\s*=\s*true", tfvars.read_text(encoding="utf-8"), re.MULTILINE
        ), tfvars.name


def test_the_router_is_not_essential_restarts_and_has_a_memory_ceiling() -> None:
    router = _read("log_router.tf")
    assert re.search(r"essential\s*=\s*false", router)
    policy = re.search(r"restartPolicy\s*=\s*\{(.*?)\}", router, re.DOTALL)
    assert policy, "falta restartPolicy"
    assert re.search(r"enabled\s*=\s*true", policy.group(1))
    assert re.search(r"restartAttemptPeriod\s*=\s*60\b", policy.group(1))
    assert re.search(r"\bmemory\s*=\s*var\.log_router_memory\b", router), "sin techo"
    ceiling = _block(_read("variables.tf"), 'variable "log_router_memory"')
    default = re.search(r"default\s*=\s*(\d+)", ceiling)
    assert default and int(default.group(1)) <= 256
    assert re.search(r'type\s*=\s*"fluentbit"', router)


def test_the_router_image_is_pinned() -> None:
    variable = _block(_read("variables.tf"), 'variable "log_router_image"')
    default = re.search(r'default\s*=\s*"([^"]+)"', variable)
    assert default
    # Versión y digest: una etiqueta se puede volver a publicar; el digest no
    # (revisión de seguridad del 2026-12-09).
    assert re.search(
        r"aws-for-fluent-bit:init-\d+\.\d+\.\d+@sha256:[0-9a-f]{64}$", default.group(1)
    ), default.group(1)


def test_the_datadog_key_only_arrives_from_its_secret() -> None:
    every = _all_tf()
    data = _block(every, 'data "aws_secretsmanager_secret" "datadog"')
    assert "nexus/${terraform.workspace}/datadog" in data
    router = _read("log_router.tf")
    assert re.search(
        r'name\s*=\s*"DD_API_KEY",\s*valueFrom\s*=\s*'
        r'"\$\{data\.aws_secretsmanager_secret\.datadog\.arn\}:DD_API_KEY::"',
        router,
    )
    assert not re.search(r'name\s*=\s*"DD_API_KEY",\s*value\s*=', every)
    # Las dos ejecuciones que arrancan tareas con enrutador leen el secreto.
    for doc in ("execution_secrets", "execution_proxy_secrets"):
        body = _block(every, f'data "aws_iam_policy_document" "{doc}"')
        assert "data.aws_secretsmanager_secret.datadog.arn" in body, doc


def test_the_router_config_has_two_bounded_outputs() -> None:
    sections = _conf_sections(_read("log-router/extra.conf"))
    outputs = {opts["name"]: opts for kind, opts in sections if kind == "OUTPUT"}
    assert set(outputs) == {"cloudwatch_logs", "datadog"}
    cloudwatch = outputs["cloudwatch_logs"]
    # La línea original, idéntica a la de awslogs: los filtros de métricas siguen casando.
    assert cloudwatch["log_key"] == "log"
    assert cloudwatch["log_group_name"] == "${NEXUS_LOG_GROUP}"
    assert cloudwatch["auto_create_group"] == "false"
    datadog = outputs["datadog"]
    assert datadog["host"] == "http-intake.logs.datadoghq.eu"
    assert datadog["tls"] == "on"
    assert datadog["compress"] == "gzip"
    assert datadog["apikey"] == "${DD_API_KEY}"
    assert datadog["dd_message_key"] == "log"
    assert datadog["dd_service"] == "${NEXUS_LOG_SERVICE}"
    assert datadog["dd_tags"].startswith("env:${NEXUS_ENV}")
    for name, opts in outputs.items():
        assert int(opts["retry_limit"]) <= 5, name
        assert opts["match"] == "*", name


def test_pgbouncer_runs_with_its_own_task_role() -> None:
    task = _block(_read("pgbouncer.tf"), 'resource "aws_ecs_task_definition" "pgbouncer"')
    assert re.search(
        r"task_role_arn\s*=\s*var\.log_router_enabled\s*\?\s*aws_iam_role\.pgbouncer_task\.arn",
        task,
    )


def test_the_router_writes_only_to_its_environment_and_reads_its_config() -> None:
    router = _read("log_router.tf")
    doc = _block(router, 'data "aws_iam_policy_document" "log_router"')
    assert '"logs:PutLogEvents"' in doc
    assert '"logs:CreateLogGroup"' not in doc
    assert "log-group:/nexus/${terraform.workspace}/*" in doc
    assert '"s3:GetObject"' in doc
    assert "aws_s3_object.log_router_config" in doc
    roles = re.search(
        r'resource "aws_iam_role_policy" "log_router"\s*\{(.*?)\n\}', router, re.DOTALL
    )
    assert roles, "falta la política log_router en los roles de tarea"
    assert "aws_iam_role.pgbouncer_task" in router

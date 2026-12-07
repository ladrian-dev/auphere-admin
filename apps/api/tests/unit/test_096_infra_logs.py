"""La infraestructura que necesitan los logs limpios (spec 096).

Lectura estática de los ficheros: el ``apply`` de Terraform y la construcción
de las imágenes no se ejecutan en una prueba, pero lo que tienen que llevar sí
se puede comprobar antes de fusionar.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SERVICES = ROOT / "infra" / "terraform" / "20-services"


def _final_stage(dockerfile: Path) -> str:
    text = dockerfile.read_text(encoding="utf-8")
    return re.split(r"^FROM .*$", text, flags=re.MULTILINE)[-1]


def test_both_images_carry_the_commit() -> None:
    """Criterio 5.1: la versión sale de ``NEXUS_GIT_SHA`` en las dos imágenes."""
    for image in ("api", "worker"):
        stage = _final_stage(ROOT / "apps" / image / "Dockerfile")
        assert re.search(r"^ARG NEXUS_GIT_SHA\b", stage, re.MULTILINE), image
        assert re.search(r"^ENV NEXUS_GIT_SHA=\$NEXUS_GIT_SHA\b", stage, re.MULTILINE), image


def test_every_task_gets_the_pseudonym_key_from_its_own_secret() -> None:
    """Criterio 1.6: la clave llega como secreto, entero (texto plano, sin clave JSON)."""
    taskdefs = (SERVICES / "taskdefs.tf").read_text(encoding="utf-8")
    data = re.search(
        r'data\s+"aws_secretsmanager_secret"\s+"log_pseudonym"\s*\{(.*?)\n\}',
        "\n".join(p.read_text(encoding="utf-8") for p in SERVICES.glob("*.tf")),
        re.DOTALL,
    )
    assert data, 'falta data "aws_secretsmanager_secret" "log_pseudonym"'
    assert "nexus/${terraform.workspace}/log-pseudonym" in data.group(1)
    secrets = re.search(r"\n  secrets\s*=(.*?)\n  \)?\n", taskdefs, re.DOTALL)
    assert secrets, "no encuentro local.secrets en taskdefs.tf"
    entry = re.search(
        r'name\s*=\s*"NEXUS_LOG_PSEUDONYM_KEY",?\s*valueFrom\s*=\s*([^\s},]+)', secrets.group(1)
    )
    assert entry, "NEXUS_LOG_PSEUDONYM_KEY no está en local.secrets"
    assert entry.group(1) == "data.aws_secretsmanager_secret.log_pseudonym.arn", (
        f"el valueFrom tiene que ser el secreto entero, no {entry.group(1)}"
    )


def test_every_execution_role_can_read_the_key() -> None:
    """Las dos: la compartida y la que usan la API y el runner de staging
    (``execution_proxy``). Sin la segunda, el ``apply`` de staging del
    2026-12-07 dejó sus tareas nuevas sin arrancar."""
    for path, name in (
        ("cluster_iam.tf", "execution_secrets"),
        ("litellm_partner_keys.tf", "execution_proxy_secrets"),
    ):
        text = (SERVICES / path).read_text(encoding="utf-8")
        policy = re.search(
            rf'data\s+"aws_iam_policy_document"\s+"{name}"\s*\{{(.*?)\n\}}', text, re.DOTALL
        )
        assert policy, f"no encuentro la política {name}"
        assert "data.aws_secretsmanager_secret.log_pseudonym.arn" in policy.group(1), name


def test_pgbouncer_writes_no_connection_lines_nor_stats() -> None:
    """Criterios 6.1 a 6.3: fuera conexiones, desconexiones y estadísticas; los
    errores del pooler (los fallos de login) se quedan."""
    pgb = (SERVICES / "pgbouncer.tf").read_text(encoding="utf-8")
    for var in ("LOG_CONNECTIONS", "LOG_DISCONNECTIONS", "LOG_STATS"):
        assert re.search(rf'name\s*=\s*"{var}",\s*value\s*=\s*"0"', pgb), var
    assert not re.search(r'name\s*=\s*"LOG_POOLER_ERRORS"', pgb), (
        "nada puede apagar los errores del pooler"
    )

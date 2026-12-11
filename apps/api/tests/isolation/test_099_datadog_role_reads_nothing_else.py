"""El rol que asume Datadog solo lee métricas y el archivo de logs (spec 099).

Criterios 7.1, 7.2 y 12.3. Una cuenta de AWS ajena, la de Datadog, asume este
rol en la nuestra: si pudiera leer un secreto, un parámetro cifrado, un log de
CloudWatch o un bucket que no fuera el archivo, un fallo de Datadog sería una
fuga de los datos de los negocios. Lectura estática de
``infra/terraform/50-datadog/integration_aws.tf``.
"""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "infra" / "terraform" / "50-datadog"

# research.md R13: la cuenta de Datadog para EU1.
DATADOG_ACCOUNT = "464622532012"

# Lo que el rol nunca puede hacer. Se compara con ``fnmatch`` contra cada
# patrón de la política, así que ``*``, ``logs:*`` o ``s3:*`` también fallan.
FORBIDDEN = (
    "secretsmanager:GetSecretValue",
    # El entorno en claro de las tareas (revisión de seguridad, 2026-12-09).
    "ecs:DescribeTaskDefinition",
    "ecs:DescribeTasks",
    "ssm:GetParameter",
    "ssm:GetParameters",
    "ssm:GetParametersByPath",
    "kms:Decrypt",
    "logs:GetLogEvents",
    "logs:GetQueryResults",
    "logs:StartQuery",
    "logs:FilterLogEvents",
    "s3:GetObject",
    "s3:PutObject",
    "s3:ListBucket",
)

# R13: los servicios cuyas acciones puede llevar el rol.
ALLOWED_SERVICES = {"cloudwatch", "tag", "ecs", "rds", "elasticache", "elasticloadbalancing", "s3"}

ARCHIVE_RESOURCES = {
    "aws_s3_bucket.datadog_archive.arn",
    '"${aws_s3_bucket.datadog_archive.arn}/*"',
}


def _all_tf() -> str:
    files = sorted(STACK.glob("*.tf"))
    assert files, "no existe infra/terraform/50-datadog"
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _blocks(text: str, header: str) -> list[str]:
    bodies: list[str] = []
    for match in re.finditer(header + r"\s*\{", text):
        depth, start = 1, match.end()
        for pos in range(start, len(text)):
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth == 0:
                    bodies.append(text[start:pos])
                    break
    return bodies


def _block(text: str, header: str) -> str:
    found = _blocks(text, header)
    assert len(found) == 1, f"esperaba un bloque {header}, hay {len(found)}"
    return found[0]


def _list(body: str, name: str) -> list[str]:
    match = re.search(rf"\b{name}\s*=\s*\[(.*?)\]", body, re.DOTALL)
    if not match:
        return []
    return [item.strip() for item in match.group(1).split(",") if item.strip()]


def _statements() -> list[tuple[list[str], list[str]]]:
    """``(acciones, recursos)`` de cada ``statement`` de la política del rol."""
    every = _all_tf()
    doc = _block(every, r'data\s+"aws_iam_policy_document"\s+"datadog_integration"')
    assert "not_actions" not in doc, "NotAction concede todo lo que no nombra"
    assert "not_resources" not in doc
    statements = _blocks(doc, r"\bstatement")
    assert statements, "la política del rol está vacía"
    out = []
    for statement in statements:
        assert not re.search(r'effect\s*=\s*"Deny"', statement), (
            "esta prueba lee permisos: un Deny aquí escondería un Allow amplio en otra parte"
        )
        actions = [a.strip('"') for a in _list(statement, "actions")]
        assert actions, statement
        out.append((actions, _list(statement, "resources")))
    return out


def test_the_role_only_carries_the_policy_this_test_reads() -> None:
    """Ninguna otra política, ni gestionada ni en línea, llega al rol."""
    every = _all_tf()
    role = _block(every, r'resource\s+"aws_iam_role"\s+"datadog_integration"')
    assert "managed_policy_arns" not in role
    assert "inline_policy" not in role
    for body in _blocks(every, r'resource\s+"aws_iam_role_policy_attachment"\s+"\w+"'):
        assert "aws_iam_role.datadog_integration" not in body, "política gestionada en el rol"
    attached = [
        body
        for body in _blocks(every, r'resource\s+"aws_iam_role_policy"\s+"\w+"')
        if "aws_iam_role.datadog_integration" in body
    ]
    assert len(attached) == 1, "el rol lleva una sola política, la de esta prueba"
    assert re.search(
        r"policy\s*=\s*data\.aws_iam_policy_document\.datadog_integration\.json", attached[0]
    )


def test_the_role_cannot_read_secrets_parameters_keys_or_logs() -> None:
    """Criterio 7.2: ni secretos, ni parámetros cifrados, ni claves, ni logs."""
    for actions, _resources in _statements():
        for pattern in actions:
            service = pattern.split(":", 1)[0]
            assert pattern != "*" and service in ALLOWED_SERVICES, pattern
            for forbidden in FORBIDDEN:
                if forbidden.startswith("s3:"):
                    continue  # lo mira la prueba del archivo
                assert not fnmatchcase(forbidden, pattern), (pattern, forbidden)


def test_the_role_reads_and_writes_only_the_archive_bucket() -> None:
    """Criterios 3.2 y 7.2: S3 solo sobre el bucket del archivo (R18)."""
    s3_seen = False
    for actions, resources in _statements():
        s3 = [a for a in actions if a.startswith("s3:")]
        if not s3:
            for forbidden in FORBIDDEN:
                assert not any(fnmatchcase(forbidden, a) for a in actions), (actions, forbidden)
            continue
        s3_seen = True
        assert len(s3) == len(actions), "S3 va en su propio statement, con sus recursos"
        assert "*" not in "".join(s3), s3
        assert resources and set(resources) <= ARCHIVE_RESOURCES, resources
    assert s3_seen, "el archivo necesita que el rol escriba y lea su bucket (R18)"


def test_only_datadog_can_assume_the_role_and_with_the_external_id() -> None:
    """Criterio 7.1: el principal es la cuenta de Datadog, con identificador externo."""
    every = _all_tf()
    role = _block(every, r'resource\s+"aws_iam_role"\s+"datadog_integration"')
    trust_name = re.search(
        r"assume_role_policy\s*=\s*data\.aws_iam_policy_document\.(\w+)\.json", role
    )
    assert trust_name, "la confianza va en un aws_iam_policy_document"
    trust = _block(every, rf'data\s+"aws_iam_policy_document"\s+"{trust_name.group(1)}"')
    statements = _blocks(trust, r"\bstatement")
    assert len(statements) == 1
    statement = statements[0]
    assert _list(statement, "actions") == ['"sts:AssumeRole"']
    principals = _block(statement, r"\bprincipals")
    assert re.search(r'type\s*=\s*"AWS"', principals)
    assert _list(principals, "identifiers") == [f'"arn:aws:iam::{DATADOG_ACCOUNT}:root"']
    condition = _block(statement, r"\bcondition")
    assert re.search(r'test\s*=\s*"StringEquals"', condition)
    assert re.search(r'variable\s*=\s*"sts:ExternalId"', condition)
    assert _list(condition, "values") == ["datadog_integration_aws_external_id.this.id"]

"""Postgres de Aurora no escribe parámetros ni filas en sus logs (spec 099).

Criterios 7.5, 7.7 y 12.6. Lectura estática de ``infra/terraform/10-data``: el
grupo de parámetros del clúster y el grupo de CloudWatch donde Aurora escribe.
Los valores son los de ``research.md`` R11 y R20.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DATA = ROOT / "infra" / "terraform" / "10-data"

# R20: dinámicos, en el grupo de clúster. ``0`` deja de escribir los
# parámetros; ``terse`` quita DETAIL, HINT, QUERY y CONTEXT.
CLEAN_PARAMETERS = {
    "log_parameter_max_length": "0",
    "log_parameter_max_length_on_error": "0",
    "log_error_verbosity": "terse",
}

LOG_GROUP = "/aws/rds/cluster/nexus-${terraform.workspace}-aurora/postgresql"


def _all_tf() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(DATA.glob("*.tf")))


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


def _parameters() -> dict[str, str]:
    group = _block(_all_tf(), r'resource\s+"aws_rds_cluster_parameter_group"\s+"aurora"')
    params: dict[str, str] = {}
    for body in _blocks(group, r"\bparameter"):
        name = re.search(r'name\s*=\s*"([^"]+)"', body)
        # Un literal entre comillas, o la expresión tal cual (``local.…``).
        value = re.search(r'value\s*=\s*(?:"([^"]*)"|(\S+))', body)
        assert name and value, body
        assert name.group(1) not in params, f"{name.group(1)} repetido"
        params[name.group(1)] = value.group(1) if value.group(1) is not None else value.group(2)
    return params


def test_postgres_writes_no_parameters_nor_row_details() -> None:
    """Criterios 7.5 y 12.6: sin parámetros, ni al ir lento ni al fallar, y sin DETAIL."""
    params = _parameters()
    for name, value in CLEAN_PARAMETERS.items():
        assert params.get(name) == value, (name, params.get(name))


def test_the_parameters_apply_without_a_reboot() -> None:
    """R20: son dinámicos; un ``pending-reboot`` los dejaría sin efecto hasta
    el siguiente reinicio."""
    group = _block(_all_tf(), r'resource\s+"aws_rds_cluster_parameter_group"\s+"aurora"')
    seen = set()
    for body in _blocks(group, r"\bparameter"):
        name = re.search(r'name\s*=\s*"([^"]+)"', body)
        if name and name.group(1) in CLEAN_PARAMETERS:
            assert "pending-reboot" not in body, name.group(1)
            seen.add(name.group(1))
    assert seen == set(CLEAN_PARAMETERS)


def test_the_aurora_log_group_is_adopted_with_one_day() -> None:
    """Criterio 7.7: el grupo que crea RDS entra en Terraform con 1 día de retención."""
    every = _all_tf()
    group = _block(every, r'resource\s+"aws_cloudwatch_log_group"\s+"aurora_postgresql"')
    assert re.search(r"retention_in_days\s*=\s*1\b", group)
    assert re.search(r'name\s*=\s*"' + re.escape(LOG_GROUP) + '"', group)
    imports = [
        body
        for body in _blocks(every, r"\bimport")
        if re.search(r"to\s*=\s*aws_cloudwatch_log_group\.aurora_postgresql\b", body)
    ]
    assert len(imports) == 1, "falta el import del grupo que ya existe"
    assert re.search(r'id\s*=\s*"' + re.escape(LOG_GROUP) + '"', imports[0])

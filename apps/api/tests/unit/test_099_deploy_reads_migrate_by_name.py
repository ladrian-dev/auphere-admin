"""El despliegue lee el código de salida de la migración por nombre (spec 099, plan §7).

Con el enrutador de logs, la tarea de migración tiene dos contenedores y ECS no
garantiza su orden: leer ``containers[0]`` podría dar por buena una migración
fallida.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS = ("deploy-staging.yml", "deploy-prod.yml")


@pytest.mark.parametrize("name", WORKFLOWS)
def test_the_migration_exit_code_is_read_by_container_name(name: str) -> None:
    text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    assert "containers[0]" not in text, f"{name} lee el primer contenedor, no el de la migración"
    assert "containers[?name=='migrate'] | [0].exitCode" in text, name

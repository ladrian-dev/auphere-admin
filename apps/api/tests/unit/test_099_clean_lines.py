"""Toda línea de las imágenes sale por la cadena (spec 099, criterios 2.1 y 2.3).

Lo que hoy se escapa a la salida sin pasar por ``log_pipeline``: los avisos de
``warnings``, el ``print`` de depuración de LiteLLM, el ``fileConfig`` de
Alembic y los ``echo``/``print`` de la tarea de migración. En Datadog, una
línea que no es JSON llega sin servicio, nivel ni versión.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import warnings
from pathlib import Path

from nexus_api.core.log_pipeline import capture_rendered

API = Path(__file__).resolve().parents[2]


def test_a_python_warning_leaves_as_a_json_line_of_the_chain() -> None:
    with capture_rendered() as out, warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.warn("t099 aviso suelto", UserWarning, stacklevel=1)
    lines = [line for line in out.lines if "t099 aviso suelto" in line["event"]]
    assert lines, out.text
    assert lines[0]["level"] == "warning"
    assert lines[0]["logger"] == "py.warnings"
    assert "version" in lines[0]


def test_warnings_are_captured_again_after_someone_restored_them() -> None:
    """``logging.captureWarnings(True)`` no hace nada la segunda vez, aunque
    alguien (pytest al cerrar una prueba) haya devuelto ``showwarning`` a su
    sitio entre medias. Pasó en la tubería, según el orden de las pruebas."""
    import logging

    original = warnings.showwarning
    logging.captureWarnings(True)
    warnings.showwarning = original  # lo que hace pytest al salir de una prueba
    try:
        with capture_rendered() as out, warnings.catch_warnings():
            warnings.simplefilter("always")
            warnings.warn("t099 aviso tras restaurar", UserWarning, stacklevel=1)
    finally:
        logging.captureWarnings(False)
        warnings.showwarning = original
    assert [line for line in out.lines if "t099 aviso tras restaurar" in line["event"]], out.text


def test_capture_rendered_leaves_warnings_as_it_found_them() -> None:
    before = warnings.showwarning
    with capture_rendered():
        pass
    assert warnings.showwarning is before


def test_litellm_never_prints_its_debug_banner() -> None:
    from nexus_api.core.litellm_map import litellm_module

    assert litellm_module().suppress_debug_info is True


def test_alembic_logs_through_the_chain() -> None:
    text = (API / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "fileConfig" not in text
    assert "configure_logging()" in text
    # Con la raíz en INFO, el motor de SQLAlchemy escribiría cada sentencia.
    assert 'logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)' in text


def test_the_release_task_writes_only_json() -> None:
    script = API / "scripts" / "release.sh"
    text = script.read_text(encoding="utf-8")
    assert not re.search(r"^\s*echo\b", text, re.MULTILINE), "un echo sale sin formato"
    body = re.search(r"^log_event\(\) \{\n.*?^\}\n", text, re.MULTILINE | re.DOTALL)
    assert body, "falta la función log_event"
    run = subprocess.run(
        ["bash", "-c", body.group(0) + "log_event release.t099_check"],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "NEXUS_GIT_SHA": "abc1234"},
    )
    line = json.loads(run.stdout)
    assert line["event"] == "release.t099_check"
    assert line["level"] == "info"
    assert line["version"] == "abc1234"
    assert line["timestamp"].endswith("Z")


def test_the_connector_seed_does_not_print() -> None:
    text = (API / "scripts" / "seed_connectors.py").read_text(encoding="utf-8")
    assert "print(" not in text

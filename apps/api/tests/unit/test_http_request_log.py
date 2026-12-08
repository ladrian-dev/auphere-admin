"""Una línea ``http.request`` por petición, y nada por los health checks en
verde (spec 096, T032).

Requisitos 3.1 a 3.7. Una app de prueba con el ``LoggingContextMiddleware`` de
verdad, leída por la cadena real de logs (``capture_rendered``).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.logging_context import LoggingContextMiddleware

ROOT = Path(__file__).resolve().parents[4]
ITEM = "itm-7Qz"
SECRET = "cabecera-que-no-sale"


def _app(*, ready: bool = True) -> FastAPI:
    app = FastAPI()
    app.add_middleware(LoggingContextMiddleware)

    @app.get("/v2/items/{item_id}")
    async def item(item_id: str) -> dict[str, Any]:
        structlog.get_logger("t096").info("t096.inside")
        return {"id": item_id}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def readiness() -> JSONResponse:
        return JSONResponse({"ready": ready}, status_code=200 if ready else 503)

    @app.get("/health/workers")
    async def workers() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v2/boom")
    async def boom() -> None:
        raise RuntimeError("se rompe")

    return app


async def _get(app: FastAPI, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, **kwargs)


def _requests(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == "http.request"]


async def test_a_request_writes_one_line_with_the_route_template() -> None:
    with capture_rendered() as out:
        res = await _get(_app(), f"/v2/items/{ITEM}")

    assert res.status_code == 200
    [line] = _requests(out.lines)
    assert line["http.method"] == "GET"
    assert line["http.route"] == "/v2/items/{item_id}"
    assert line["http.status_code"] == 200
    assert isinstance(line["duration_ms"], int)
    assert line["duration_ms"] >= 0


async def test_the_line_carries_neither_the_path_nor_the_query_nor_the_headers() -> None:
    with capture_rendered() as out:
        await _get(_app(), f"/v2/items/{ITEM}?token=consulta-que-no-sale", headers={"X-S": SECRET})

    [line] = _requests(out.lines)
    raw = str(line)
    for leaked in (ITEM, "consulta-que-no-sale", SECRET):
        assert leaked not in raw, line
    assert "path" not in line
    assert "method" not in line
    assert "request_id" in line, "el resto del contexto de la petición sigue"


async def test_the_other_lines_of_the_request_keep_method_and_path() -> None:
    with capture_rendered() as out:
        await _get(_app(), f"/v2/items/{ITEM}")

    [inside] = [line for line in out.lines if line.get("event") == "t096.inside"]
    assert inside["method"] == "GET"
    assert inside["path"] == f"/v2/items/{ITEM}"


@pytest.mark.parametrize("path", ["/health", "/health/live", "/health/ready", "/health/workers"])
async def test_a_health_check_that_passes_writes_nothing(path: str) -> None:
    with capture_rendered() as out:
        res = await _get(_app(), path)

    assert res.status_code == 200
    # La de ``httpx`` es del cliente de la prueba, no de la API (que pone
    # ``httpx`` en ``WARNING``).
    assert [line for line in out.lines if line.get("logger") != "httpx"] == []


async def test_a_health_check_that_fails_writes_its_line() -> None:
    with capture_rendered() as out:
        res = await _get(_app(ready=False), "/health/ready")

    assert res.status_code == 503
    [line] = _requests(out.lines)
    assert line["http.route"] == "/health/ready"
    assert line["http.status_code"] == 503


async def test_an_unhandled_exception_is_a_500_and_keeps_going_up() -> None:
    with capture_rendered() as out, pytest.raises(RuntimeError, match="se rompe"):
        await _get(_app(), "/v2/boom")

    [line] = _requests(out.lines)
    assert line["http.route"] == "/v2/boom"
    assert line["http.status_code"] == 500


async def test_a_path_with_no_route_is_unmatched_and_not_written() -> None:
    with capture_rendered() as out:
        res = await _get(_app(), "/v2/nada-por-aqui-7Qz")

    assert res.status_code == 404
    [line] = _requests(out.lines)
    assert line["http.route"] == "unmatched"
    assert line["http.status_code"] == 404
    assert "nada-por-aqui" not in str(line)


async def test_the_real_app_writes_one_line_through_its_outer_layers() -> None:
    """La app de verdad: los middlewares que van por fuera (obsolescencia de
    ``/v1``, tiempo de los webhooks) no contestan por su cuenta, así que toda
    petición pasa por el de logs y deja una sola línea; ``/health`` ninguna."""
    from nexus_api.main import app

    with capture_rendered() as out:
        res = await _get(app, "/v1/nada-por-aqui-7Qz")
        ok = await _get(app, "/health")

    assert res.status_code == 404
    assert "Deprecation" in res.headers, "la capa de fuera también ha corrido"
    assert ok.status_code == 200
    [line] = _requests(out.lines)
    assert line["http.route"] == "unmatched"
    assert line["http.status_code"] == 404


def test_every_health_route_of_the_real_app_is_left_out() -> None:
    """3.3 con las rutas reales, no con las de la app de prueba."""
    from nexus_api.core.logging_context import _HEALTH
    from nexus_api.main import app

    health = [
        path
        for route in app.routes
        if "health" in (path := getattr(route, "path", "")) and not path.startswith("/admin/")
    ]
    assert health, "la app tiene health checks"
    for path in health:
        assert path == _HEALTH or path.startswith(_HEALTH + "/"), path


def test_uvicorn_writes_no_access_line_of_its_own() -> None:
    """Ni la línea de acceso en texto (3.5): fuera en el arranque, y el logger
    en ``WARNING`` por si alguien arranca sin el flag."""
    from nexus_api.main import app  # noqa: F401  (configura los logs al importarse)

    assert logging.getLogger("uvicorn.access").level == logging.WARNING
    dockerfile = (ROOT / "apps" / "api" / "Dockerfile").read_text(encoding="utf-8")
    [cmd] = [line for line in dockerfile.splitlines() if re.match(r"CMD \[\"uvicorn\"", line)]
    assert '"--no-access-log"' in cmd, cmd
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    api_command = compose.split('"uvicorn", "nexus_api.main:app",', 1)[1].split("]", 1)[0]
    assert '"--no-access-log"' in api_command, api_command

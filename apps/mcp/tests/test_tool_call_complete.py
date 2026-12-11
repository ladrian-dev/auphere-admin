"""Un ``tool.call_complete`` por llamada a una herramienta (spec 096, T039).

Requisito 7.3; contrato ``events.md`` §3. Al volver de ``MCPRegistry.dispatch``,
salga como salga: ``ok``, ``error``, ``not_in_whitelist``, ``unknown_tool`` o
``dry_run``. Con su duración, sin los argumentos ni la respuesta, y con error
solo el tipo y el código, sin mensaje. Sustituye a ``tool.run_failed``. Se lee
la salida de la cadena real (``capture_rendered``).

El caso de la herramienta de memoria del pipeline está en el worker
(``apps/worker/tests/unit/test_inbound_outcome.py``).
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

import pytest
from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.tenant_context import tenant_context
from pydantic import BaseModel

from nexus_mcp.base import ToolBase, ToolError, ToolNotInWhitelist
from nexus_mcp.registry import MCPRegistry

pytestmark = [pytest.mark.unit]

TENANT = uuid.uuid4()
SECRET = "Ana García 600123456"


class Args(BaseModel):
    note: str


class Out(BaseModel):
    echoed: str


class Echo(ToolBase):
    name: ClassVar[str] = "demo.echo"
    description: ClassVar[str] = "Devuelve la nota."
    input_model: ClassVar[type[BaseModel]] = Args  # type: ignore[assignment]
    output_model: ClassVar[type[BaseModel]] = Out  # type: ignore[assignment]

    async def run(self, payload: Any) -> Any:
        return Out(echoed=payload.note)


class Breaks(Echo):
    name: ClassVar[str] = "demo.breaks"

    async def run(self, payload: Any) -> Any:
        raise RuntimeError(f"el proveedor rechazó a {payload.note}")


class Writes(Echo):
    name: ClassVar[str] = "demo.writes"
    side_effects: ClassVar[tuple[str, ...]] = ("booking.create",)


class Refuses(Echo):
    name: ClassVar[str] = "demo.refuses"

    async def run(self, payload: Any) -> Any:
        err = ToolError(f"no hay hueco para {payload.note}")
        err.code = "no_slot"  # type: ignore[attr-defined]
        raise err


def _registry(*, dry_run: bool = False) -> MCPRegistry:
    return MCPRegistry([Echo(), Breaks(), Writes(), Refuses()], dry_run=dry_run)


ALL = ["demo.echo", "demo.breaks", "demo.writes", "demo.refuses", "demo.gone"]


def _closing(lines: list[dict[str, Any]]) -> dict[str, Any]:
    [line] = [x for x in lines if x.get("event") == "tool.call_complete"]
    return line


def _no_args_nor_answer(lines: list[dict[str, Any]]) -> None:
    raw = str(lines)
    assert SECRET not in raw and "600123456" not in raw
    closing = _closing(lines)
    for key in ("args", "arguments", "result", "response", "payload", "text"):
        assert key not in closing, key


async def _dispatch(registry: MCPRegistry, name: str, whitelist: list[str] = ALL) -> Any:
    with tenant_context(TENANT):
        return await registry.dispatch(name, {"note": SECRET}, whitelist=whitelist)


async def test_a_call_that_works_is_ok_with_its_duration() -> None:
    with capture_rendered() as out:
        await _dispatch(_registry(), "demo.echo")

    line = _closing(out.lines)
    assert line["tenant_id"] == str(TENANT)
    assert line["tool"] == "demo.echo"
    assert line["outcome"] == "ok"
    assert isinstance(line["duration_ms"], int)
    assert "error" not in line
    _no_args_nor_answer(out.lines)


async def test_a_call_that_fails_is_error_with_the_kind_and_no_message() -> None:
    with capture_rendered() as out, pytest.raises(ToolError):
        await _dispatch(_registry(), "demo.breaks")

    line = _closing(out.lines)
    assert line["outcome"] == "error"
    assert line["error"]["kind"].endswith("ToolError")
    assert line["error"]["message"] == ""
    assert [x for x in out.lines if x.get("event") == "tool.run_failed"] == []
    _no_args_nor_answer(out.lines)


async def test_a_tool_error_with_a_code_keeps_the_code() -> None:
    with capture_rendered() as out, pytest.raises(ToolError):
        await _dispatch(_registry(), "demo.refuses")

    line = _closing(out.lines)
    assert line["outcome"] == "error"
    assert line["error"]["code"] == "no_slot"
    assert line["error"]["message"] == ""
    _no_args_nor_answer(out.lines)


async def test_a_tool_outside_the_whitelist_is_not_in_whitelist() -> None:
    with capture_rendered() as out, pytest.raises(ToolNotInWhitelist):
        await _dispatch(_registry(), "demo.echo", whitelist=["demo.breaks"])

    line = _closing(out.lines)
    assert line["outcome"] == "not_in_whitelist"
    assert "error" not in line
    events = [x["event"] for x in out.lines]
    assert "tool.whitelist_violation" in events, "la señal de seguridad se queda"


async def test_a_tool_that_is_not_registered_is_unknown_tool() -> None:
    with capture_rendered() as out, pytest.raises(ToolError):
        await _dispatch(_registry(), "demo.gone")

    line = _closing(out.lines)
    assert line["outcome"] == "unknown_tool"
    assert line["tool"] == "demo.gone"


async def test_a_dry_run_of_a_tool_that_writes_is_dry_run() -> None:
    with capture_rendered() as out:
        await _dispatch(_registry(dry_run=True), "demo.writes")

    line = _closing(out.lines)
    assert line["outcome"] == "dry_run"
    _no_args_nor_answer(out.lines)


async def test_a_dry_run_of_a_tool_that_only_reads_runs_and_is_ok() -> None:
    with capture_rendered() as out:
        await _dispatch(_registry(dry_run=True), "demo.echo")

    assert _closing(out.lines)["outcome"] == "ok"

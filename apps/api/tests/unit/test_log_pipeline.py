"""La cadena común de logs (spec 096, ``contracts/log-record.md``).

Todas las pruebas leen la **salida renderizada** de la cadena real
(``capture_rendered``), nunca ``structlog.testing.capture_logs()``, que
sustituye la cadena y aprobaría aunque no hiciera nada (research R9).
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from decimal import Decimal

import asyncpg
import pytest
import structlog
from nexus_api.core.log_pipeline import capture_rendered, no_text_zone
from pydantic import BaseModel

SECRET = "palabra-del-cliente"


def _boom(message: str = SECRET) -> None:
    raise ValueError(message)


# ── campos de toda línea (§1) ───────────────────────────────────────────────


def test_every_line_has_event_level_timestamp_and_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_GIT_SHA", "abc1234")
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event", count=3)
    line = out.lines[-1]
    assert line["event"] == "demo.event"
    assert line["level"] == "info"
    assert line["timestamp"].endswith("Z")
    assert line["version"] == "abc1234"
    assert line["count"] == 3


def test_version_is_unknown_without_the_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_GIT_SHA", raising=False)
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event")
    assert out.lines[-1]["version"] == "unknown"


def test_context_vars_reach_the_line() -> None:
    tenant = str(uuid.uuid4())
    with capture_rendered() as out, structlog.contextvars.bound_contextvars(tenant_id=tenant):
        structlog.get_logger().info("demo.event")
    assert out.lines[-1]["tenant_id"] == tenant


# ── el objeto error (§2) ────────────────────────────────────────────────────


def test_exc_info_gives_kind_message_and_full_stack() -> None:
    with capture_rendered() as out:
        try:
            _boom("algo falló")
        except ValueError:
            structlog.get_logger().exception("demo.failed")
    line = out.lines[-1]
    assert line["error"]["kind"] == "ValueError"
    assert line["error"]["message"] == "algo falló"
    assert "Traceback" in line["error"]["stack"]
    assert "_boom" in line["error"]["stack"]
    assert "algo falló" in line["error"]["stack"]
    assert "exception" not in line
    assert "exc_info" not in line


def test_error_exc_gives_kind_and_message_without_stack() -> None:
    with capture_rendered() as out:
        try:
            _boom("algo falló")
        except ValueError as exc:
            structlog.get_logger().warning("demo.failed", error=exc)
    error = out.lines[-1]["error"]
    assert error == {"kind": "ValueError", "message": "algo falló", "stack": ""}


def test_the_kind_is_qualified_outside_builtins() -> None:
    with capture_rendered() as out:
        structlog.get_logger().error("demo.failed", error=asyncpg.InterfaceError("x"))
    assert out.lines[-1]["error"]["kind"] == "asyncpg.exceptions._base.InterfaceError"


def test_error_kind_alone() -> None:
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.failed", error_kind="Timeout")
    line = out.lines[-1]
    assert line["error"] == {"kind": "Timeout", "message": "", "stack": ""}
    assert "error_kind" not in line


def test_error_text_without_exception() -> None:
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.rejected", error="sin plantilla aprobada")
    assert out.lines[-1]["error"] == {
        "kind": "demo.rejected",
        "message": "sin plantilla aprobada",
        "stack": "",
    }


def test_error_code_goes_inside_error() -> None:
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.rejected", error_kind="MetaError", error_code="131026")
    line = out.lines[-1]
    assert line["error"]["code"] == "131026"
    assert line["error"]["kind"] == "MetaError"
    assert "error_code" not in line


def test_a_line_without_error_has_no_error_object() -> None:
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event")
    assert "error" not in out.lines[-1]


# ── zona sin texto (criterio 4.4) ───────────────────────────────────────────


def test_inside_the_zone_message_is_empty_and_stack_has_only_frames_and_types() -> None:
    with capture_rendered() as out, no_text_zone():
        try:
            try:
                raise KeyError("otra-palabra")
            except KeyError as inner:
                raise ValueError(SECRET) from inner
        except ValueError:
            try:
                raise RuntimeError("palabra-del-contexto")
            except RuntimeError:
                structlog.get_logger().exception("demo.failed")
    error = out.lines[-1]["error"]
    assert error["kind"] == "RuntimeError"
    assert error["message"] == ""
    stack = error["stack"]
    assert "File " in stack
    for kind in ("KeyError", "ValueError", "RuntimeError"):
        assert kind in stack
    for text in (SECRET, "otra-palabra", "palabra-del-contexto"):
        assert text not in stack, text


def test_inside_the_zone_error_text_is_dropped_too() -> None:
    with capture_rendered() as out, no_text_zone():
        structlog.get_logger().warning("demo.failed", error=f"texto {SECRET}")
    assert out.lines[-1]["error"]["message"] == ""


def test_an_exception_that_left_the_zone_stays_without_text() -> None:
    log = structlog.get_logger()
    with capture_rendered() as out:
        try:
            with no_text_zone():
                _boom()
        except ValueError as exc:
            log.warning("demo.failed", error=exc)
            try:
                raise RuntimeError("envoltorio") from exc
            except RuntimeError:
                log.exception("demo.wrapped")
            try:
                raise RuntimeError("en el except")
            except RuntimeError:
                log.exception("demo.context")
    first, wrapped, context = out.lines[-3:]
    assert first["error"]["message"] == ""
    for line in (wrapped, context):
        assert line["error"]["message"] == "", line["event"]
        assert SECRET not in line["error"]["stack"], line["event"]
        assert "envoltorio" not in line["error"]["stack"]
    assert "ValueError" in wrapped["error"]["stack"]


@dataclasses.dataclass(frozen=True)
class FrozenError(Exception):
    """Rechaza ``setattr``: la marca tiene que vivir en otro sitio."""

    detail: str


def test_an_exception_that_refuses_attributes_is_still_marked() -> None:
    with capture_rendered() as out:
        try:
            with no_text_zone():
                raise FrozenError(SECRET)
        except FrozenError as exc:
            structlog.get_logger().warning("demo.failed", error=exc)
    error = out.lines[-1]["error"]
    assert error["kind"].endswith("FrozenError")
    assert error["message"] == ""


def test_outside_any_zone_the_text_stays() -> None:
    with capture_rendered() as out:
        try:
            _boom("visible")
        except ValueError as exc:
            structlog.get_logger().warning("demo.failed", error=exc)
    assert out.lines[-1]["error"]["message"] == "visible"


# ── coerce_values (R1) ──────────────────────────────────────────────────────


class Sample(BaseModel):
    name: str


def test_non_json_values_become_text_and_decimal_becomes_a_number() -> None:
    ident = uuid.uuid4()
    with capture_rendered() as out:
        structlog.get_logger().info(
            "demo.event",
            ident=ident,
            model=Sample(name="x"),
            detail=ValueError("y"),
            amount=Decimal("12.50"),
            items=[ident],
        )
    line = out.lines[-1]
    assert line["ident"] == str(ident)
    assert isinstance(line["model"], str) and "x" in line["model"]
    assert line["detail"] == "y"
    assert line["amount"] == 12.5
    assert line["items"] == [str(ident)]
    assert '"amount": 12.5' in out.text


def test_an_exception_in_another_field_inside_the_zone_keeps_only_its_type() -> None:
    with capture_rendered() as out, no_text_zone():
        structlog.get_logger().info("demo.event", detail=ValueError(SECRET))
    assert out.lines[-1]["detail"] == "ValueError"


# ── logging estándar (R1) ───────────────────────────────────────────────────


def test_a_standard_logging_line_goes_through_the_same_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_GIT_SHA", "abc1234")
    tenant = str(uuid.uuid4())
    with capture_rendered() as out, structlog.contextvars.bound_contextvars(tenant_id=tenant):
        logging.getLogger("nexus.demo").warning("algo con %s", "formato", extra={"attempt": 2})
    line = out.lines[-1]
    assert line["event"] == "algo con formato"
    assert line["level"] == "warning"
    assert line["logger"] == "nexus.demo"
    assert line["version"] == "abc1234"
    assert line["tenant_id"] == tenant
    assert line["attempt"] == 2
    assert "timestamp" in line


def test_a_standard_logging_exception_has_the_error_object() -> None:
    with capture_rendered() as out:
        try:
            _boom("de logging")
        except ValueError:
            logging.getLogger("nexus.demo").exception("falló")
    line = out.lines[-1]
    assert line["error"]["kind"] == "ValueError"
    assert "Traceback" in line["error"]["stack"]
    assert "exc_info" not in line


def test_uvicorn_lines_reach_the_chain() -> None:
    with capture_rendered() as out:
        logging.getLogger("uvicorn.error").warning("arranque raro")
    assert out.lines[-1]["logger"] == "uvicorn.error"


# ── lo que leen las alarmas (R8) ────────────────────────────────────────────


def test_the_database_password_failure_text_stays_in_the_line() -> None:
    """El filtro de métricas de prod busca ``password authentication failed``."""
    exc = asyncpg.InvalidPasswordError('password authentication failed for user "nexus"')
    with capture_rendered() as out:
        structlog.get_logger().error("db.connect_failed", error=exc)
    assert "password authentication failed" in out.text


def test_capture_restores_the_previous_configuration() -> None:
    before = structlog.get_config()
    with capture_rendered():
        pass
    assert structlog.get_config() == before

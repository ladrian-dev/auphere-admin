"""``tenant_log_scope``: el negocio y el canal de una unidad de trabajo, en el
contexto de los logs (spec 096, T029).

Requisitos 2.1 y 2.2. En el worker hay tareas que atienden a varios negocios
seguidos en el mismo contexto (research R14): lo que se fija para uno tiene que
deshacerse al terminar, pase lo que pase, o la línea siguiente sale con el
negocio de otro.
"""

from __future__ import annotations

import ast
import asyncio
import logging
import uuid
from pathlib import Path

import pytest
import structlog

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.logging_context import tenant_log_scope

A, B = uuid.uuid4(), uuid.uuid4()
CHANNEL_A, CHANNEL_B = uuid.uuid4(), uuid.uuid4()

WORKER_SRC = Path(__file__).resolve().parents[4] / "apps" / "worker" / "src"
#: Lo que fija o borra el contexto de los logs sin deshacerlo al salir.
#: ``bind_tenant`` es de la API (una petición, un negocio) y envuelve
#: ``bind_contextvars``.
LOOSE_BINDINGS = frozenset(
    {"bind_contextvars", "bind_tenant", "clear_contextvars", "unbind_contextvars"}
)


def _context() -> dict[str, object]:
    return structlog.contextvars.get_contextvars()


@pytest.fixture(autouse=True)
def _clean_context():
    structlog.contextvars.clear_contextvars()
    yield
    structlog.contextvars.clear_contextvars()


def test_it_sets_the_tenant_and_the_channel_and_leaves_the_rest() -> None:
    structlog.contextvars.bind_contextvars(request_id="r1")

    with tenant_log_scope(A, CHANNEL_A):
        assert _context() == {
            "request_id": "r1",
            "tenant_id": str(A),
            "channel_id": str(CHANNEL_A),
        }

    assert _context() == {"request_id": "r1"}


def test_it_puts_back_what_was_there_before() -> None:
    structlog.contextvars.bind_contextvars(tenant_id="antes", channel_id="canal-antes")

    with tenant_log_scope(A):
        assert _context() == {"tenant_id": str(A)}

    assert _context() == {"tenant_id": "antes", "channel_id": "canal-antes"}


def test_it_restores_after_an_exception() -> None:
    with pytest.raises(RuntimeError), tenant_log_scope(A, CHANNEL_A):
        raise RuntimeError("falla a media unidad")

    assert _context() == {}


def test_a_nested_scope_without_a_channel_does_not_show_the_outer_one() -> None:
    with tenant_log_scope(A, CHANNEL_A):
        with tenant_log_scope(B):
            assert _context() == {"tenant_id": str(B)}
        assert _context() == {"tenant_id": str(A), "channel_id": str(CHANNEL_A)}
    assert _context() == {}


def test_the_same_tenant_can_add_its_channel_inside() -> None:
    """El turno: el negocio al tomarlo, el canal en cuanto se carga."""
    with tenant_log_scope(A):
        with tenant_log_scope(A, CHANNEL_A):
            assert _context() == {"tenant_id": str(A), "channel_id": str(CHANNEL_A)}
        assert _context() == {"tenant_id": str(A)}


def test_without_a_tenant_it_hides_the_outer_one() -> None:
    """Una entrada sin negocio legible no puede salir con el de la anterior."""
    with tenant_log_scope(A, CHANNEL_A), tenant_log_scope(None):
        assert _context() == {}


async def test_a_task_created_inside_inherits_it_and_keeps_what_it_sets() -> None:
    inside = asyncio.Event()
    leave = asyncio.Event()
    seen: dict[str, dict[str, object]] = {}

    async def child() -> None:
        seen["inherited"] = _context()
        with tenant_log_scope(B, CHANNEL_B):
            seen["own"] = _context()
            inside.set()
            await leave.wait()

    with tenant_log_scope(A, CHANNEL_A):
        task = asyncio.create_task(child())
        await inside.wait()
        seen["parent_while_child_inside"] = _context()
        leave.set()
        await task
        seen["parent_after"] = _context()

    assert seen["inherited"] == {"tenant_id": str(A), "channel_id": str(CHANNEL_A)}
    assert seen["own"] == {"tenant_id": str(B), "channel_id": str(CHANNEL_B)}
    assert seen["parent_while_child_inside"] == seen["inherited"]
    assert seen["parent_after"] == seen["inherited"]
    assert _context() == {}


def test_both_kinds_of_line_carry_it_without_passing_it() -> None:
    """Lo lee la cadena real: también una línea de ``logging`` estándar."""
    with capture_rendered() as out, tenant_log_scope(A, CHANNEL_A):
        structlog.get_logger("t096").info("t096.structlog_line")
        logging.getLogger("t096").warning("t096.stdlib_line")

    lines = [line for line in out.lines if str(line.get("event", "")).startswith("t096.")]
    assert [line["event"] for line in lines] == ["t096.structlog_line", "t096.stdlib_line"]
    for line in lines:
        assert line["tenant_id"] == str(A)
        assert line["channel_id"] == str(CHANNEL_A)


def _loose_bindings(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else None
        )
        if name in LOOSE_BINDINGS:
            found.append((node.lineno, name))
    return found


def test_the_sweep_sees_every_form() -> None:
    source = (
        "import structlog\n"
        "from structlog.contextvars import bind_contextvars\n"
        "structlog.contextvars.bind_contextvars(tenant_id='x')\n"
        "bind_contextvars(tenant_id='x')\n"
        "bind_tenant('x')\n"
        "structlog.contextvars.clear_contextvars()\n"
        "structlog.contextvars.unbind_contextvars('tenant_id')\n"
    )
    assert [name for _, name in _loose_bindings(source)] == [
        "bind_contextvars",
        "bind_contextvars",
        "bind_tenant",
        "clear_contextvars",
        "unbind_contextvars",
    ]


def test_the_worker_never_binds_the_log_context_by_hand() -> None:
    """En el worker, el contexto solo lo fija ``tenant_log_scope`` (research R14)."""
    paths = sorted(WORKER_SRC.rglob("*.py"))
    assert paths, WORKER_SRC
    offenders = [
        f"{path.relative_to(WORKER_SRC)}:{line} {name}"
        for path in paths
        for line, name in _loose_bindings(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, offenders

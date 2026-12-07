"""Barrido por ``ast`` de las llamadas de log del código de producto.

Lo comparten las pruebas que leen el código en vez de ejecutarlo: el catálogo
de la garantía 6 (``test_49_new_events_carry_tenant_and_agent.py``), el de los
eventos de cierre (``test_096_closing_events.py``) y las de la spec 096 que
miran qué argumentos lleva cada llamada (nombres reservados, texto de
excepción, alarmas).

Una llamada de log es ``<algo>.<método>(...)`` con un método de
``LOG_METHODS`` y al menos un argumento posicional: el nombre del evento.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SOURCE_ROOTS = tuple(ROOT / "apps" / part / "src" for part in ("api", "worker", "mcp", "channels"))

LOG_METHODS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "msg", "log"}
)


@dataclass(frozen=True)
class Emission:
    where: str
    event: str
    fields: frozenset[str]
    dynamic: bool  # ``**kwargs``: el barrido no puede saber qué lleva


def source_files() -> Iterator[tuple[Path, str]]:
    """Cada módulo del código de producto, con su ruta relativa a la raíz."""
    for root in SOURCE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            yield path, str(path.relative_to(ROOT))


def log_calls(tree: ast.AST) -> Iterator[ast.Call]:
    """Las llamadas con forma de log de un árbol."""
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in LOG_METHODS
            and node.args
        ):
            yield node


def scan_source(source: str, where: str, events: set[str]) -> tuple[list[Emission], list[str]]:
    """Las emisiones de ``events`` en un módulo, y los usos del nombre que no son
    una emisión legible."""
    tree = ast.parse(source)
    # ``ROUTE = "llm.route_decision"`` al nivel del módulo: el literal cuenta
    # como emitido solo si alguna llamada de log usa ese nombre.
    constants: dict[str, tuple[str, ast.Constant]] = {
        t.id: (node.value.value, node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and node.value.value in events
        for t in node.targets
        if isinstance(t, ast.Name)
    }
    emissions: list[Emission] = []
    consumed: set[int] = set()
    for node in log_calls(tree):
        first = node.args[0]
        if isinstance(first, ast.Constant) and first.value in events:
            event = first.value
            consumed.add(id(first))
        elif isinstance(first, ast.Name) and first.id in constants:
            event, literal = constants[first.id]
            consumed.add(id(literal))
        else:
            continue
        emissions.append(
            Emission(
                where=f"{where}:{node.lineno}",
                event=event,
                fields=frozenset(k.arg for k in node.keywords if k.arg),
                dynamic=any(k.arg is None for k in node.keywords),
            )
        )
    stray = [
        f"{where}:{node.lineno} «{node.value}»"
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and node.value in events and id(node) not in consumed
    ]
    return emissions, stray


def sweep(events: set[str]) -> tuple[list[Emission], list[str]]:
    emissions: list[Emission] = []
    stray: list[str] = []
    for path, where in source_files():
        found, odd = scan_source(path.read_text(encoding="utf-8"), where, events)
        emissions += found
        stray += odd
    return emissions, stray

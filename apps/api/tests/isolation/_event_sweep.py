"""Barrido por ``ast`` de las llamadas de log del código de producto.

Lo comparten las pruebas que leen el código en vez de ejecutarlo: el catálogo
de la garantía 6 (``test_49_new_events_carry_tenant_and_agent.py``), el de los
eventos de cierre (``test_096_closing_events.py``) y las de la spec 096 que
miran qué argumentos lleva cada llamada (nombres reservados, texto de
excepción, alarmas).

Una llamada de log es ``<algo>.<método>(...)`` con un método de
``LOG_METHODS`` y al menos un argumento posicional: el nombre del evento. Spec
096 (T043): también la de un alias que elige el nivel,
``write = log.warning if fallo else log.info`` y luego ``write("evento", ...)``.
Y un ``**{...}`` literal de claves constantes cuenta como sus campos (así va
``http.request``, cuyas claves llevan punto); cualquier otro ``**`` es dinámico.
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


def _is_log_method(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr in LOG_METHODS


def level_aliases(tree: ast.AST) -> set[str]:
    """Los nombres que solo guardan un método de log: ``write = log.info`` o
    ``write = log.warning if fallo else log.info``."""
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            continue
        value = node.value
        if _is_log_method(value) or (
            isinstance(value, ast.IfExp)
            and _is_log_method(value.body)
            and _is_log_method(value.orelse)
        ):
            aliases.add(node.targets[0].id)
    return aliases


def log_calls(tree: ast.AST) -> Iterator[ast.Call]:
    """Las llamadas con forma de log de un árbol."""
    aliases = level_aliases(tree)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and node.args
            and (
                _is_log_method(node.func)
                or (isinstance(node.func, ast.Name) and node.func.id in aliases)
            )
        ):
            yield node


def _literal_keys(value: ast.expr) -> set[str] | None:
    """Las claves de un ``**{...}`` literal de claves constantes, o ``None``."""
    if not isinstance(value, ast.Dict) or None in value.keys:
        return None
    keys = [k.value for k in value.keys if isinstance(k, ast.Constant)]
    if len(keys) != len(value.keys) or not all(isinstance(k, str) for k in keys):
        return None
    return set(keys)


def call_fields(node: ast.Call) -> tuple[frozenset[str], bool]:
    """Los campos de una llamada y si pasa algún ``**`` que no se puede leer."""
    fields: set[str] = set()
    dynamic = False
    for k in node.keywords:
        if k.arg:
            fields.add(k.arg)
            continue
        keys = _literal_keys(k.value)
        if keys is None:
            dynamic = True
        else:
            fields |= keys
    return frozenset(fields), dynamic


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
        fields, dynamic = call_fields(node)
        emissions.append(
            Emission(where=f"{where}:{node.lineno}", event=event, fields=fields, dynamic=dynamic)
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

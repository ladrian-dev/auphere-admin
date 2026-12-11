"""Spec 102, T022a (garantía 8, principio I): barrido de las escrituras en
``messages`` que buscan un mensaje por su id de la plataforma.

Ese id lo manda alguien de fuera (una edición, un borrado). Toda escritura que
cambia **lo que dice** un mensaje y lo busca por ``provider_message_id`` tiene
que buscarlo también por ``conversation_id``: si no, el id de un mensaje de otro
cliente del mismo negocio lo alcanza (la RLS solo separa negocios).

El barrido no enumera sitios: los encuentra en ``apps/{api,worker,mcp,channels}/src``.

- **ORM**: una sentencia con ``update(Message)`` o ``delete(Message)``, o una
  lectura ``select(Message…)`` con ``with_for_update()`` (se lee para
  escribir), que filtra por ``provider_message_id``.
- **SQL**: un texto con ``UPDATE messages`` o ``DELETE FROM messages`` que filtra
  por ``provider_message_id``.

Cuenta como «cambiar lo que dice» escribir alguna de ``CONTENT_COLUMNS``. Quedan
fuera los acuses de estado de Meta (``sent``, ``delivered``…): cambian el
estado de un saliente nuestro, no su contenido, y su id no lo elige un cliente.
Un borrado de filas (``DELETE``) siempre cuenta.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

pytestmark = pytest.mark.isolation

ROOT = Path(__file__).resolve().parents[4]
SOURCE_ROOTS = tuple(ROOT / "apps" / part / "src" for part in ("api", "worker", "mcp", "channels"))

CONTENT_COLUMNS = (
    "content",
    "details",
    "previous_content",
    "edited_at",
    "deleted_at",
    "media_s3_key",
    "media_kind",
    "media_filename",
    "media_mime",
    "media_transcript",
    "interactive_payload",
)

_SQL_WRITE = re.compile(r"\b(UPDATE\s+messages\b|DELETE\s+FROM\s+messages\b)", re.I | re.S)


@dataclass(frozen=True)
class Write:
    where: str
    source: str
    #: Solo los filtros: los argumentos de ``.where()`` / ``.filter()`` en el ORM,
    #: y lo que va tras ``WHERE`` en el SQL. Un ``returning(conversation_id)`` no
    #: es un filtro.
    filters: str
    deletes: bool


def _files() -> Iterator[tuple[Path, str]]:
    for root in SOURCE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            yield path, path.read_text()


def _is_message_call(node: ast.AST, names: set[str]) -> bool:
    if not isinstance(node, ast.Call) or not node.args:
        return False
    func = node.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
    first = node.args[0]
    target = first.id if isinstance(first, ast.Name) else getattr(first, "attr", None)
    return name in names and target == "Message"


def _calls_for_update(stmt: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "with_for_update"
        for n in ast.walk(stmt)
    )


def _filters(text: str, stmt: ast.AST) -> str:
    parts = []
    for n in ast.walk(stmt):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", None) in {"where", "filter"}:
            parts.extend(ast.get_source_segment(text, a) or "" for a in n.args)
    return " ".join(parts)


def _sql_filters(sql: str) -> str:
    match = re.search(r"\bWHERE\b(.*)", sql, re.I | re.S)
    return match.group(1) if match else ""


def _writes() -> Iterator[Write]:
    for path, text in _files():
        rel = str(path.relative_to(ROOT))
        tree = ast.parse(text)
        for stmt in ast.walk(tree):
            if not isinstance(stmt, ast.stmt) or isinstance(
                stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Module
            ):
                continue
            # Solo la sentencia más interna: el cuerpo de un ``with`` o un ``if``
            # se mira en sus propias sentencias.
            if any(isinstance(c, ast.stmt) for c in ast.iter_child_nodes(stmt)):
                continue
            nodes = list(ast.walk(stmt))
            source = ast.get_source_segment(text, stmt) or ""
            where = f"{rel}:{stmt.lineno}"
            filters = _filters(text, stmt)
            if any(_is_message_call(n, {"delete"}) for n in nodes):
                yield Write(where, source, filters, deletes=True)
            elif any(_is_message_call(n, {"update"}) for n in nodes) or (
                any(_is_message_call(n, {"select"}) for n in nodes) and _calls_for_update(stmt)
            ):
                yield Write(where, source, filters, deletes=False)
            for n in nodes:
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    match = _SQL_WRITE.search(n.value)
                    if match:
                        yield Write(
                            f"{rel}:{n.lineno}",
                            n.value,
                            _sql_filters(n.value),
                            deletes=match.group(1).upper().startswith("DELETE"),
                        )


def _by_platform_id(write: Write) -> bool:
    return "provider_message_id" in write.filters


def _changes_what_it_says(write: Write) -> bool:
    if write.deletes or "with_for_update" in write.source:
        return True
    return any(re.search(rf"\b{col}\b\s*(=|:)", write.source) for col in CONTENT_COLUMNS)


def _scoped(write: Write) -> bool:
    return "conversation_id" in write.filters


def test_the_sweep_finds_the_writes() -> None:
    """Que el barrido no pase por no encontrar nada: hay escrituras en
    ``messages`` y al menos una busca por el id de la plataforma."""
    found = [w for w in _writes() if _by_platform_id(w)]
    assert len(found) >= 2, found


def test_every_write_by_platform_id_also_filters_by_conversation() -> None:
    unscoped = [
        w.where
        for w in _writes()
        if _by_platform_id(w) and _changes_what_it_says(w) and not _scoped(w)
    ]
    assert unscoped == [], (
        "Escritura en messages por provider_message_id sin conversation_id "
        f"(garantía 8): {unscoped}"
    )

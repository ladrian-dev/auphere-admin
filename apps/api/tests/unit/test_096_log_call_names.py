"""Nombres que la cadena de logs reserva (spec 096, research R10), y cómo se
pasa el tipo de un error (T035).

La cadena escribe ``version`` en toda línea, el objeto ``error`` y, en
``http.request``, ``http``; las líneas de ``logging`` estándar llevan
``logger``. Una llamada que pase ``version=``, ``http=`` o ``logger=`` como
argumento la pisaría la cadena, o pisaría a la cadena.

El tipo de un error va en ``error_kind=`` (contrato ``log-record.md`` §2), que
la cadena lleva a ``error.kind``. Con ``error=type(exc).__name__`` el tipo
acaba en ``error.message`` y ``error.kind`` dice el evento; con
``error_type=``, ``exc_type=`` o ``reason=`` queda en un campo suelto que
nadie agrupa.

El barrido ve los argumentos de la llamada y las claves de un ``**{...}``
literal. No sigue un nombre guardado antes en una variable ni un diccionario
armado en otra función: los dos que había (``_meta_error`` de las plantillas de
reservas y ``_log_call`` de Amigable) los cubren sus propias pruebas.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

from tests.isolation._event_sweep import log_calls, source_files

RESERVED = frozenset({"version", "http", "logger"})

# Nombres que nunca llevan el tipo de un error: ``error_kind`` es el bueno.
TYPE_NAMES = frozenset({"error_type", "exc_type"})

# Llevan el nombre de un tipo que no es de un error. ``got_type``: qué forma
# tenía el cuerpo de una respuesta de WooCommerce (lista u objeto).
NOT_AN_ERROR = frozenset({"got_type"})


def _offenders() -> list[str]:
    out: list[str] = []
    for path, where in source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in log_calls(tree):
            for kw in call.keywords:
                if kw.arg in RESERVED:
                    out.append(f"{where}:{call.lineno} {kw.arg}=")
    return out


def test_no_log_call_passes_a_reserved_name() -> None:
    offenders = _offenders()
    assert not offenders, "llamadas de log con un nombre reservado:\n" + "\n".join(
        f"  - {o}" for o in offenders
    )


def _is_type_name(node: ast.AST) -> bool:
    """``type(x).__name__`` o ``x.__class__.__name__``, en cualquier parte."""
    for sub in ast.walk(node):
        if not (isinstance(sub, ast.Attribute) and sub.attr == "__name__"):
            continue
        inner = sub.value
        if (
            isinstance(inner, ast.Call)
            and isinstance(inner.func, ast.Name)
            and inner.func.id == "type"
        ):
            return True
        if isinstance(inner, ast.Attribute) and inner.attr == "__class__":
            return True
    return False


def _arguments(call: ast.Call) -> Iterator[tuple[str, ast.AST]]:
    """Cada argumento con nombre, también las claves de un ``**{...}`` literal."""
    for kw in call.keywords:
        if kw.arg is not None:
            yield kw.arg, kw.value
        elif isinstance(kw.value, ast.Dict):
            for key, value in zip(kw.value.keys, kw.value.values, strict=True):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    yield key.value, value


def _kind_offenders(source: str, where: str) -> list[str]:
    out: list[str] = []
    for call in log_calls(ast.parse(source)):
        for name, value in _arguments(call):
            if name in TYPE_NAMES:
                out.append(f"{where}:{call.lineno} {name}=")
            elif name not in NOT_AN_ERROR and name != "error_kind" and _is_type_name(value):
                out.append(f"{where}:{call.lineno} {name}={ast.unparse(value)}")
    return out


def test_the_type_of_an_error_goes_in_error_kind() -> None:
    offenders: list[str] = []
    for path, where in source_files():
        offenders += _kind_offenders(path.read_text(encoding="utf-8"), where)
    assert not offenders, (
        f"{len(offenders)} llamadas de log pasan el tipo de un error fuera de "
        "``error_kind=``:\n" + "\n".join(f"  - {o}" for o in offenders)
    )


def test_the_sweep_sees_every_shape() -> None:
    """Control positivo: lo que el barrido tiene que ver, y lo que no."""
    seen = _kind_offenders(
        "\n".join(
            [
                "log.warning('a', error=type(exc).__name__)",
                "log.warning('b', error_type=name)",
                "log.warning('c', exc_type=type(exc).__name__)",
                "log.warning('d', reason=exc.__class__.__name__)",
                "log.warning('e', **{'error_type': type(exc).__name__})",
                "log.warning('f', error=type(exc).__name__ if exc else None)",
                "log.warning('ok', error_kind=type(exc).__name__)",
                "log.warning('ok', got_type=type(body).__name__)",
                "log.warning('ok', error=exc)",
            ]
        ),
        "x.py",
    )
    assert [line.split()[0] for line in seen] == [f"x.py:{n}" for n in range(1, 7)], seen

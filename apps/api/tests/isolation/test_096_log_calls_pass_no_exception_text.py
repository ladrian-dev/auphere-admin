"""Ninguna llamada de log pasa el texto de una excepción (spec 096, T019).

Requisitos 1.7 y 4.4. El mensaje de una excepción puede llevar lo que el
cliente escribió (el argumento de una herramienta, el cuerpo de una respuesta
de un proveedor, los parámetros de un ``INSERT``). La cadena de logs lo pone en
``error.message`` solo si recibe la excepción (``error=exc``), y lo deja vacío
si la excepción viene de una zona sin texto. Un ``str(exc)`` en origen se salta
las dos cosas.

Barrido por ``ast`` de ``apps/{api,worker,channels,mcp}/src``. Dentro de un
``except ... as e``, o de una función que recibe ``e`` con un tipo de
excepción anotado (``e: MetaAPIError``), ningún argumento de una llamada de log
puede contener, en ningún punto de su expresión:

- ``str(e)``, ``repr(e)`` o un f-string con ``e`` (también recortados o dentro
  de otra llamada: ``str(e)[:200]``, ``_short(str(e))``);
- la lectura de un atributo de texto de ``e`` (``TEXT_ATTRIBUTES``), también
  con ``getattr(e, "message", "")``;
- un nombre, atributo o elemento al que antes se le asignó ese texto en el
  mismo cuerpo, también en varios pasos (``text = str(e)``, ``msg.last_error =
  text`` y después ``error=msg.last_error``; o ``**motivo`` con el texto en un
  valor del diccionario).

``error=e``, ``exc_info=e``, ``type(e).__name__`` y los códigos (``e.code``,
``e.status_code``) no son texto. Es estática a propósito: la prueba de turnos
(T018) solo ve los caminos que recorre, y esta, todos. **Sin lista de
excepciones.**
"""

from __future__ import annotations

import ast

from tests.isolation._event_sweep import log_calls, source_files

TEXT_ATTRIBUTES = frozenset(
    {"message", "args", "reason", "detail", "text", "body", "response", "__cause__", "__context__"}
)


def _is_exc(node: ast.AST, names: frozenset[str]) -> bool:
    return isinstance(node, ast.Name) and node.id in names


def _text_of_exception(expr: ast.AST, names: frozenset[str]) -> str | None:
    """Qué forma de texto de la excepción lleva ``expr``, o ``None``."""
    for node in ast.walk(expr):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"str", "repr"}
            and node.args
            and _is_exc(node.args[0], names)
        ):
            return f"{node.func.id}()"
        if isinstance(node, ast.FormattedValue) and _is_exc(node.value, names):
            return "f-string"
        if (
            isinstance(node, ast.Attribute)
            and node.attr in TEXT_ATTRIBUTES
            and _is_exc(node.value, names)
        ):
            return f".{node.attr}"
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and _is_exc(node.args[0], names)
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in TEXT_ATTRIBUTES
        ):
            return f"getattr .{node.args[1].value}"
    return None


def _calls_in(body: list[ast.stmt]) -> list[ast.Call]:
    module = ast.Module(body=body, type_ignores=[])
    return list(log_calls(module))


def _is_exception_annotation(annotation: ast.expr | None) -> bool:
    """``ValueError``, ``meta.MetaAPIError``, ``BaseException | None``…"""
    if annotation is None:
        return False
    for node in ast.walk(annotation):
        name = (
            node.id
            if isinstance(node, ast.Name)
            else node.attr
            if isinstance(node, ast.Attribute)
            else ""
        )
        if name.endswith(("Error", "Exception")):
            return True
    return False


def _scopes(tree: ast.AST) -> list[tuple[str, list[ast.stmt]]]:
    """Cada nombre ligado a una excepción con el cuerpo donde vale: el de un
    ``except ... as e`` y el de una función con un parámetro de tipo excepción
    (el ayudante que registra el fallo que le pasan)."""
    out: list[tuple[str, list[ast.stmt]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.name:
            out.append((node.name, node.body))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            args = node.args
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
                if _is_exception_annotation(arg.annotation):
                    out.append((arg.arg, node.body))
    return out


def _assignments(body: list[ast.stmt]) -> list[tuple[list[ast.expr], ast.expr]]:
    out: list[tuple[list[ast.expr], ast.expr]] = []
    for node in ast.walk(ast.Module(body=body, type_ignores=[])):
        if isinstance(node, ast.Assign):
            out.append((node.targets, node.value))
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            out.append(([node.target], node.value))
    return out


def _references(expr: ast.AST) -> set[str]:
    return {
        ast.unparse(node)
        for node in ast.walk(expr)
        if isinstance(node, ast.Name | ast.Attribute | ast.Subscript)
    }


def _held_text(body: list[ast.stmt], names: frozenset[str]) -> frozenset[str]:
    """Lo que guarda el texto de la excepción en ese cuerpo, hasta que no
    cambie: lo asignado desde una forma de texto o desde algo que ya lo guarda."""
    held: set[str] = set()
    assignments = _assignments(body)
    grew = True
    while grew:
        grew = False
        for targets, value in assignments:
            if _text_of_exception(value, names) is None and not _references(value) & held:
                continue
            for target in targets:
                key = ast.unparse(target)
                if key not in held:
                    held.add(key)
                    grew = True
    return frozenset(held)


def _arguments(call: ast.Call) -> list[tuple[str, ast.AST]]:
    out: list[tuple[str, ast.AST]] = [(f"#{i}", arg) for i, arg in enumerate(call.args)]
    out += [(f"{kw.arg}=" if kw.arg else "**", kw.value) for kw in call.keywords]
    return out


def offenders_in(source: str, where: str) -> list[str]:
    """Las llamadas de un módulo que pasan texto de una excepción.

    Una llamada dentro de varios ``except`` anidados se mira contra todos los
    nombres ligados que la rodean, y sale una sola vez.
    """
    tree = ast.parse(source)
    bound: dict[int, set[str]] = {}
    held: dict[int, set[str]] = {}
    calls: dict[int, ast.Call] = {}
    for name, body in _scopes(tree):
        holding = _held_text(body, frozenset({name}))
        for call in _calls_in(body):
            bound.setdefault(id(call), set()).add(name)
            held.setdefault(id(call), set()).update(holding)
            calls[id(call)] = call
    out: list[str] = []
    for key, call in sorted(calls.items(), key=lambda kv: (kv[1].lineno, kv[1].col_offset)):
        names = frozenset(bound[key])
        for label, value in _arguments(call):
            shape = _text_of_exception(value, names)
            if shape is None and (holders := sorted(_references(value) & held[key])):
                shape = f"holds {holders[0]}"
            if shape is not None:
                out.append(f"{where}:{call.lineno} {label} {shape}")
    return out


def _offenders() -> list[str]:
    out: list[str] = []
    for path, where in source_files():
        out += offenders_in(path.read_text(encoding="utf-8"), where)
    return out


def test_the_sweep_sees_every_shape_of_exception_text() -> None:
    """Control positivo del barrido: cada forma prohibida se ve, y las
    permitidas no."""
    source = """
try:
    pass
except ValueError as exc:
    log.warning("a", error=str(exc))
    log.warning("b", reason=repr(exc))
    log.warning("c", detail=f"failed: {exc}")
    log.warning("d", error=str(exc)[:200])
    log.warning("e", why=_short(str(exc)))
    log.warning("f", error=exc.message)
    log.warning("g", cause=repr(exc.__cause__))
    log.warning("h %s", exc.args)
    log.warning(f"i {exc!r}")
    try:
        pass
    except OSError as inner:
        log.warning("j", error=str(exc), other=inner.reason)
    log.warning("ok", error=exc, error_kind=type(exc).__name__, error_code=exc.code)
    log.warning("ok", exc_info=exc, status=exc.status_code)
log.warning("fuera", error=str(exc))


def _log_failure(op: str, exc: MetaAPIError, *, code: int | None) -> None:
    log.warning("k", detail=exc.message, code=code)
    log.warning("ok", error=exc, op=op)
    log.warning("l", meta_message=str(getattr(exc, "message", ""))[:300])
    log.warning("ok", meta_code=getattr(exc, "code", None))


def _not_an_exception(exc: str) -> None:
    log.warning("ok", error=str(exc))


try:
    pass
except ValueError as exc:
    text = f"{type(exc).__name__}: {exc}"[:500]
    row.last_error = text
    motivo = {"message": str(exc), "code": exc.code}
    log.warning("m", error=row.last_error)
    log.warning("n", **motivo)
    log.warning("ok", row_id=str(row.id), error=exc, code=getattr(exc, "code", None))
"""
    found = offenders_in(source, "m.py")
    assert found == [
        "m.py:5 error= str()",
        "m.py:6 reason= repr()",
        "m.py:7 detail= f-string",
        "m.py:8 error= str()",
        "m.py:9 why= str()",
        "m.py:10 error= .message",
        "m.py:11 cause= .__cause__",
        "m.py:12 #1 .args",
        "m.py:13 #0 f-string",
        "m.py:17 error= str()",
        "m.py:17 other= .reason",
        "m.py:24 detail= .message",
        "m.py:26 meta_message= getattr .message",
        "m.py:40 error= holds row.last_error",
        "m.py:41 ** holds motivo",
    ]


def test_no_log_call_passes_the_text_of_an_exception() -> None:
    offenders = _offenders()
    assert not offenders, (
        f"{len(offenders)} argumentos de log con el texto de una excepción "
        "(pásala como error=exc):\n" + "\n".join(f"  - {o}" for o in offenders)
    )

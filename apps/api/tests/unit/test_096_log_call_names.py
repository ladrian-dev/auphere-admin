"""Nombres que la cadena de logs reserva (spec 096, research R10).

La cadena escribe ``version`` en toda línea, el objeto ``error`` y, en
``http.request``, ``http``; las líneas de ``logging`` estándar llevan
``logger``. Una llamada que pase ``version=``, ``http=`` o ``logger=`` como
argumento la pisaría la cadena, o pisaría a la cadena.
"""

from __future__ import annotations

import ast

from tests.isolation._event_sweep import log_calls, source_files

RESERVED = frozenset({"version", "http", "logger"})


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

"""Ningún log lleva las palabras del cliente final (spec 096, T018).

Requisitos 1.7, 4.3, 4.4, 8.3 y 8.4. Turnos de verdad por el camino de
producción (arnés de T016, con ventana), con un texto centinela único:

- en el mensaje entrante y en la respuesta del agente;
- en los argumentos de una herramienta, que falla con una excepción cuyo
  mensaje lo lleva (pasa por ``MCPRegistry.dispatch``, la zona sin texto);
- en el error del modelo: el proveedor falla con él;
- en los parámetros de una escritura en base que falla (``hide_parameters``).

El centinela no puede aparecer en ninguna línea, tampoco en las de fuera que
registran el fallo (``tool.call_complete``, ``handler.llm_failed``,
``turn.failed``, ``consumer.turn_failed``, ``consumer.dispatch_failed``).

Al sustituir ``_proxied_acompletion`` no corre ``raise_mapped_proxy_failure``:
no registra nada, solo rehace la excepción dentro de la zona del modelo, así
que no hay línea que se escape por ahí.

``schedule_turn.tool_failed`` y ``jobs.handler_failed`` no salen de un turno
de canal; lo que escriben lo cubre el barrido de T019 (ninguna llamada de log
pasa el texto de una excepción).
"""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest
import structlog
from nexus_mcp.servers.client.tools import GetHistory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.db.base import get_sessionmaker

from ._turn_world import (
    Entry,
    Turns,
    Wire,
    entry,
    make_shop,
    make_shops,
    run_turns,
    text_reply,
    tool_reply,
    whatsapp_phone,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

#: Sin dígitos ni forma de identificador: la red no lo toca, así que si sale,
#: sale tal cual.
SENTINEL = "centinela-QZXW-palabras-del-cliente"


def _role(kwargs: dict[str, Any]) -> str | None:
    role = (kwargs.get("metadata") or {}).get("role")
    return str(role) if role is not None else None


def _saw_tool_result(kwargs: dict[str, Any]) -> bool:
    return any(m.get("role") == "tool" for m in kwargs.get("messages") or [])


def _events(lines: list[dict[str, Any]]) -> set[str]:
    return {str(line.get("event")) for line in lines}


def _assert_no_text(turns: Turns) -> None:
    """Primero, qué eventos lo llevan (para que el rojo diga dónde mirar);
    después, el texto entero, por si alguna línea no fuera JSON."""
    leaking = sorted({str(line.get("event")) for line in turns.lines if SENTINEL in str(line)})
    assert leaking == [], f"llevan el texto del cliente: {leaking}"
    assert SENTINEL not in turns.text


async def test_the_customer_text_and_the_agent_answer_never_reach_a_line(
    db_session, fake_redis
) -> None:
    a, _ = await make_shops(db_session)
    answer = f"Claro: {SENTINEL}"
    wire = Wire(lambda kw: text_reply("info" if _role(kw) == "classify" else answer))

    turns = await run_turns(fake_redis, [entry(a, whatsapp_phone(), SENTINEL)], wire=wire)

    assert any(SENTINEL in str(c.get("messages")) for c in wire.calls), "el modelo lo leyó"
    assert any(SENTINEL in str(s) for s in turns.sent()), "la respuesta salió"
    _assert_no_text(turns)


async def test_a_failing_tool_with_the_text_in_its_arguments_leaves_no_text(
    db_session, fake_redis
) -> None:
    shop = await make_shop(db_session, name="Barbería Norte", tools=["client.get_history"])

    def respond(kw: dict[str, Any]) -> dict[str, Any]:
        if _role(kw) == "classify":
            return text_reply("info")
        if _saw_tool_result(kw):
            return text_reply("No he podido mirarlo ahora.")
        return tool_reply("client.get_history", {"limit": 3, "nota": SENTINEL})

    async def boom(_self: Any, args: Any) -> Any:
        raise ValueError(f"no encuentro {args!r}: {SENTINEL}")

    with mock.patch.object(GetHistory, "invoke", boom):
        turns = await run_turns(
            fake_redis, [entry(shop, whatsapp_phone(), "¿cuándo vine?")], wire=Wire(respond)
        )

    closings = [x for x in turns.lines if x.get("event") == "tool.call_complete"]
    assert [x["outcome"] for x in closings] == ["error"], "la herramienta falló de verdad"
    assert closings[0]["error"]["message"] == ""
    _assert_no_text(turns)


async def test_a_failing_model_with_the_text_in_its_error_leaves_no_text(
    db_session, fake_redis
) -> None:
    a, _ = await make_shops(db_session)

    def respond(kw: dict[str, Any]) -> dict[str, Any] | BaseException:
        if _role(kw) == "classify":
            return text_reply("info")
        return RuntimeError(f"el proveedor repitió el prompt: {SENTINEL}")

    turns = await run_turns(fake_redis, [entry(a, whatsapp_phone(), "hola")], wire=Wire(respond))

    failed = _events(turns.lines) & {"handler.llm_failed", "turn.failed", "consumer.turn_failed"}
    assert failed, "el fallo del modelo se registró en algún sitio"
    _assert_no_text(turns)


async def test_a_failing_write_with_the_text_in_its_parameters_leaves_no_text(
    db_session, fake_redis
) -> None:
    """``provider_message_id`` es ``String(512)``: uno más largo, con el
    centinela dentro, hace fallar el ``INSERT`` del mensaje entrante."""
    a, _ = await make_shops(db_session)
    person = whatsapp_phone()
    too_long = Entry(
        shop=a, person=person, content="hola", message_id=f"mid-{SENTINEL}-" + "x" * 600
    )

    turns = await run_turns(fake_redis, [too_long])

    assert turns.handled == [(too_long, False)], "la escritura falló y la entrada sigue pendiente"
    assert "consumer.dispatch_failed" in _events(turns.lines)
    _assert_no_text(turns)


async def test_a_database_error_that_repeats_the_row_leaves_no_text() -> None:
    """``hide_parameters`` no basta (enmienda del 2026-12-08). El valor rechazado
    vuelve en el texto de la excepción por tres caminos, y SQLAlchemy lo copia:

    - Postgres lo repite en ``DETAIL`` (``Key (k)=(…) already exists``);
    - o en la primera línea (``invalid input syntax for type uuid: "…"``);
    - y asyncpg, si no puede codificar el argumento, ni lo manda
      (``invalid input for query argument $1: '…'``).

    Por el motor de la aplicación, con el driver de verdad, registrado como lo
    registra el código (``error=exc``, con la traza)."""
    statements = {
        "INSERT INTO t096_rows (k) VALUES (:k)": "sqlstate=23505",
        "SELECT CAST(CAST(:k AS text) AS uuid)": "sqlstate=22P02",
        "SELECT CAST(:k AS uuid)": "sqlstate=22000",
    }
    seen: list[str] = []
    with capture_rendered() as out:
        async with get_sessionmaker()() as session:
            await session.execute(text("CREATE TEMP TABLE t096_rows (k text UNIQUE)"))
            await session.execute(text("INSERT INTO t096_rows (k) VALUES (:k)"), {"k": SENTINEL})
            for sql in statements:
                try:
                    async with session.begin_nested():
                        await session.execute(text(sql), {"k": SENTINEL})
                except DBAPIError as exc:
                    seen.append(str(exc))
                    structlog.get_logger().error("demo.write_failed", error=exc, exc_info=True)
    assert len(seen) == 3 and all(SENTINEL in s for s in seen), "el valor volvió en el texto"
    failed = [line for line in out.lines if line.get("event") == "demo.write_failed"]
    assert [line["error"]["message"].split()[1] for line in failed] == list(statements.values())
    assert SENTINEL not in out.text

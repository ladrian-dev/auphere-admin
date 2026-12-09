"""Cada línea de un turno dice de qué negocio es (spec 096, T028).

Requisitos 2.1, 2.2, 2.3, 8.2 y 8.4.

Muchas líneas ya pasan ``tenant_id`` a mano, así que mirar las que hay no
prueba nada. La prueba **sondea** desde dentro de cada unidad de trabajo con
líneas que no pasan ni negocio ni canal, una de structlog y otra de ``logging``
estándar:

- en cada llamada al modelo (el ``Wire``), que tiene que salir con el negocio y
  el canal de la entrada que la causó;
- en cada envío (el adaptador), con los del mensaje;
- en cada apertura de ``tenant_scoped_session``: el negocio de los logs tiene
  que ser el mismo que el de la base.

Turnos intercalados de dos negocios (y de canales distintos de un mismo
negocio) por el mismo ``_slot_worker``, con y sin ventana. Por tramo:

- ``entry`` (``handle_entry``): negocio y canal de la entrada, en todas;
- ``turn`` (``execute_due_turn``): negocio en todas; el canal se sabe al cargar
  el turno, y donde lo haya, es de su negocio (la sonda del modelo fija el
  exacto);
- ``deliver`` (``_drain_tenant``): negocio en todas; el canal, por mensaje.

**Barrido de 2.3.** Las tareas salen de los ``_spawn`` de ``bootstrap.py``:
cada una tiene aquí su caso (una entrada de cada negocio por la unidad que su
bucle llama) o su razón para no fijar negocio. Las periódicas del planificador
las cubre ``each_tenant`` en la Fase 7 (T042). Una tarea nueva que no esté en
ninguna lista pone la prueba en rojo.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
import json
import logging
import sys
import uuid
from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from unittest import mock

import pytest
import structlog
from nexus_worker import bootstrap
from nexus_worker.conversions import dispatcher as conversions
from nexus_worker.jobs import consumer as jobs
from nexus_worker.jobs.registry import JobRegistry
from nexus_worker.jobs.store import DbJobStore
from nexus_worker.metering import consumer as metering
from nexus_worker.push import dispatcher as push
from nexus_worker.streams import grade_consumer as grade
from nexus_worker.streams import meta_coexistence as coexistence
from nexus_worker.streams import meta_echoes_consumer as echoes
from nexus_worker.streams import meta_history_consumer as history
from nexus_worker.streams import meta_state_sync_consumer as state_sync
from nexus_worker.streams import outbound, owner_fanout, owner_outbox

from nexus_api.core import tenant_context
from nexus_api.core.log_pipeline import Rendered, capture_rendered
from nexus_api.db.base import get_sessionmaker

from ._turn_world import (
    TASK_KEY,
    Entry,
    RecordingAdapter,
    Shop,
    Wire,
    adapters,
    default_responder,
    entry,
    instagram,
    make_shops,
    messenger,
    run_turns,
    whatsapp_bsuid,
    whatsapp_phone,
)

pytestmark = [pytest.mark.isolation]

PROBE = "t096.probe"


# ── las sondas ──────────────────────────────────────────────────────────────


def probe(where: str, **marks: str) -> None:
    """Dos líneas que no pasan ni negocio ni canal."""
    structlog.get_logger(PROBE).info(PROBE, where=where, via="structlog", **marks)
    logging.getLogger(PROBE).info(PROBE, extra={"where": where, "via": "stdlib", **marks})


def probes(lines: list[dict[str, Any]], where: str) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == PROBE and line.get("where") == where]


@contextlib.contextmanager
def probing_sessions() -> Iterator[None]:
    """Cada ``tenant_scoped_session`` deja dos sondas con su negocio de la base.
    Se sustituye en todo módulo de Nexus que la importó, no solo en uno."""
    real = tenant_context.tenant_scoped_session

    @contextlib.asynccontextmanager
    async def probed(session: Any, tenant_id: uuid.UUID, *args: Any, **kwargs: Any) -> Any:
        probe("db", db_tenant=str(tenant_id))
        async with real(session, tenant_id, *args, **kwargs) as scoped:
            yield scoped

    with contextlib.ExitStack() as stack:
        for name, module in list(sys.modules.items()):
            if not name.startswith(("nexus_api", "nexus_worker")) or module is None:
                continue
            if vars(module).get("tenant_scoped_session") is real:
                stack.enter_context(mock.patch.object(module, "tenant_scoped_session", probed))
        yield


def assert_db_scope_is_log_scope(lines: list[dict[str, Any]]) -> None:
    """Al abrir la base de un negocio, los logs dicen ese negocio."""
    for line in probes(lines, "db"):
        assert line.get("tenant_id") == line["db_tenant"], line


def _letters() -> str:
    """Texto único sin dígitos: la red de dígitos de la cadena no lo toca."""
    return uuid.uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop"))


# ── turnos intercalados ─────────────────────────────────────────────────────


def _interleaved(a: Shop, b: Shop) -> list[Entry]:
    """A y B alternos, y dos turnos seguidos de un negocio nunca por el mismo
    canal: un canal que se quedara pegado se vería."""
    people = (
        (a, whatsapp_phone),
        (b, instagram),
        (a, messenger),
        (b, whatsapp_bsuid),
        (a, instagram),
        (b, messenger),
    )
    return [entry(shop, make(), f"hola {_letters()}") for shop, make in people]


def _channel_of(e: Entry) -> str:
    return str(e.shop.channels[e.person.channel])


def _probing_wire(batch: list[Entry]) -> Wire:
    answer = default_responder()

    def respond(kwargs: dict[str, Any]) -> dict[str, Any] | BaseException:
        said = str(kwargs.get("messages"))
        for n, e in enumerate(batch):
            if e.content in said:
                probe("llm", n=str(n))
                break
        return answer(kwargs)

    return Wire(respond)


@contextlib.contextmanager
def probing_sends(batch: list[Entry]) -> Iterator[None]:
    real = RecordingAdapter._ok

    def ok(self: RecordingAdapter, kwargs: dict[str, Any]) -> Any:
        sent = str(kwargs)
        for n, e in enumerate(batch):
            if any(ident in sent for ident in e.person.identifiers):
                probe("send", n=str(n))
                break
        return real(self, kwargs)

    with mock.patch.object(RecordingAdapter, "_ok", ok):
        yield


READER = "t096.reader"


@contextlib.contextmanager
def reader_writes(redis: Any) -> Iterator[None]:
    """El lector del consumidor escribe en cada lectura, sin negocio, mientras
    un ``_slot_worker`` procesa una entrada. Es lo que pasó en ``ci`` el
    2026-12-09: redis escribió al abrir una conexión desde el lector, y la
    línea cayó en el tramo de la entrada que corría. No es una línea de la
    entrada, y el arnés no se la atribuye."""
    real = redis.xreadgroup

    async def reading(*args: Any, **kwargs: Any) -> Any:
        got = await real(*args, **kwargs)
        logging.getLogger(READER).debug(READER)
        return got

    with mock.patch.object(redis, "xreadgroup", reading):
        yield


def _assert_probe_matches(line: dict[str, Any], batch: list[Entry]) -> None:
    e = batch[int(line["n"])]
    assert line.get("tenant_id") == str(e.shop.tenant_id), line
    assert line.get("channel_id") == _channel_of(e), line


@pytest.mark.parametrize("window_ms", [0, 3000], ids=["sin-ventana", "con-ventana"])
async def test_every_line_of_a_turn_carries_its_tenant_and_never_the_others(
    db_session, fake_redis, window_ms: int
) -> None:
    a, b = await make_shops(db_session)
    shops = {a.tenant_id: a, b.tenant_id: b}
    batch = _interleaved(a, b)

    with probing_sessions(), probing_sends(batch), reader_writes(fake_redis):
        turns = await run_turns(
            fake_redis, batch, wire=_probing_wire(batch), window_ms=window_ms, slots=1
        )

    assert [acked for _, acked in turns.handled] == [True] * len(batch)
    # El lector escribió, y con la marca del bucle: el arnés no se lo cuenta a
    # ninguna entrada (``lines_in``), sin tener que conocer la línea. Y el bucle
    # no hace trabajo de ningún negocio: ninguna de sus líneas lleva uno.
    readers = [line for line in turns.lines if line.get("event") == READER]
    assert readers, "el lector escribió"
    assert {line.get(TASK_KEY) for line in readers} == {"loop"}
    loop_with_tenant = [
        line for line in turns.lines if line.get(TASK_KEY) == "loop" and "tenant_id" in line
    ]
    assert not loop_with_tenant, loop_with_tenant

    # Las sondas: el negocio y el canal exactos de la entrada.
    for where in ("llm", "send"):
        found = probes(turns.lines, where)
        assert {int(line["n"]) for line in found} == set(range(len(batch))), where
        assert {line["via"] for line in found} == {"structlog", "stdlib"}, where
        for line in found:
            _assert_probe_matches(line, batch)
    assert probes(turns.lines, "db"), "la base se abrió durante los turnos"
    assert_db_scope_is_log_scope(turns.lines)

    # Por tramo.
    entry_segments = [s for s in turns.segments if s.kind == "entry"]
    assert len(entry_segments) == len(batch)
    channel_of_segment = {
        id(seg): _channel_of(e) for seg, (e, _) in zip(entry_segments, turns.handled, strict=True)
    }
    for seg in turns.segments:
        own = shops[seg.tenant_id]
        own_channels = {str(c) for c in own.channels.values()}
        for line in turns.lines_in(seg):
            assert line.get("tenant_id") == str(seg.tenant_id), (seg.kind, line)
            channel = line.get("channel_id")
            if seg.kind == "entry":
                assert channel == channel_of_segment[id(seg)], (seg.kind, line)
            elif channel is not None:
                assert channel in own_channels, (seg.kind, line)

    # Tras un tramo de A, la primera línea del de B no lleva nada de A.
    for before, after in zip(turns.segments, turns.segments[1:], strict=False):
        lines = turns.lines_in(after)
        if before.tenant_id == after.tenant_id or not lines:
            continue
        first = lines[0]
        previous = shops[before.tenant_id]
        assert first.get("tenant_id") == str(after.tenant_id), first
        assert first.get("channel_id") not in {str(c) for c in previous.channels.values()}

    assert "tenant_id" not in structlog.contextvars.get_contextvars()


# ── barrido de 2.3: las demás tareas del worker ─────────────────────────────


#: Las que no fijan negocio, con su razón (research R14).
NO_TENANT: dict[str, str] = {
    "heartbeat": "el latido del proceso: no trabaja para ningún negocio",
    "scheduler-leader": "el candado del planificador: arranca las periódicas, no atiende negocios",
    "promote-subscriber": (
        "invalida la caché de agentes: no abre la base ni corre trabajo del negocio, "
        "y su línea ya lleva el negocio del mensaje"
    ),
    "stream-claimer": (
        "devuelve cada entrada a handle_entry, que ya lo fija; sus líneas son del stream entero"
    ),
    "billing-event-consumer": (
        "trabaja por partner (créditos y cargos de Stripe) y lleva partner_id en cada línea"
    ),
}

Case = Callable[[Any, Shop, Shop], Awaitable[None]]


async def _xadd(redis: Any, stream: str, fields: dict[str, str]) -> None:
    await redis.xadd(stream, fields)


async def _outbound(redis: Any, a: Shop, b: Shop) -> None:
    for shop in (a, b):
        await outbound._drain_tenant(get_sessionmaker(), shop.tenant_id, adapters(), 10)  # type: ignore[arg-type]


async def _owner_outbox(redis: Any, a: Shop, b: Shop) -> None:
    for shop in (a, b):
        await owner_outbox._drain_tenant(get_sessionmaker(), shop.tenant_id, mock.AsyncMock(), 10)


async def _push(redis: Any, a: Shop, b: Shop) -> None:
    for shop in (a, b):
        await push.drain_tenant(
            shop.tenant_id, apns=mock.Mock(), fcm=mock.Mock(), send=mock.AsyncMock()
        )


async def _conversions(redis: Any, a: Shop, b: Shop) -> None:
    for shop in (a, b):
        await conversions.drain_tenant(shop.tenant_id, send=mock.AsyncMock())


async def _owner_fanout(redis: Any, a: Shop, b: Shop) -> None:
    for shop in (a, b):
        await owner_fanout.process_owner_fanout(
            pipeline=None, tenant_id=shop.tenant_id, consultation_id=uuid.uuid4()
        )


async def _jobs(redis: Any, a: Shop, b: Shop) -> None:
    for n, shop in enumerate((a, b)):
        await jobs.process_entry(
            redis,
            entry_id=f"0-{n + 1}",
            fields={"tenant_id": str(shop.tenant_id), "job_id": str(uuid.uuid4()), "kind": "t096"},
            registry=JobRegistry(),
            store=DbJobStore(),
        )


def _coexistence(stream: str, handler: Any, fields: Callable[[Shop], dict[str, str]]) -> Case:
    async def case(redis: Any, a: Shop, b: Shop) -> None:
        await coexistence.ensure_group(redis, stream)
        for shop in (a, b):
            await _xadd(redis, stream, {"tenant_id": str(shop.tenant_id), **fields(shop)})
        await coexistence.drain_once(redis, stream, handler, consumer_name="t096")

    return case


class _Grader:
    async def grade(self, **_: Any) -> Any:
        return mock.Mock(overall="pass", feedback="")


async def _grade(redis: Any, a: Shop, b: Shop) -> None:
    await grade.ensure_group(redis)
    for shop in (a, b):
        await _xadd(
            redis,
            grade.GRADE_STREAM,
            {
                "tenant_id": str(shop.tenant_id),
                "conversation_id": str(uuid.uuid4()),
                "message_id": str(uuid.uuid4()),
                "intent": "fallback",
                "user_message": "hola",
                "response": "hola",
                "tool_calls": "[]",
            },
        )
    await grade.drain_once(redis, grader=_Grader(), consumer_name="t096")


async def _metering(redis: Any, a: Shop, b: Shop) -> None:
    await metering.ensure_group(redis)
    for shop in (a, b):
        turn = uuid.uuid4().hex
        await _xadd(
            redis,
            metering.USAGE_STREAM,
            {
                "tenant_id": str(shop.tenant_id),
                "turn_id": turn,
                "events": json.dumps(
                    [
                        {
                            "meter": "llm.input_tokens",
                            "quantity": 100,
                            "idempotency_key": f"{turn}:1:llm.input_tokens",
                            "occurred_at": "2026-12-08T10:00:00+00:00",
                            "provider": "anthropic",
                            "model": "anthropic/claude-sonnet-4-6",
                        }
                    ]
                ),
            },
        )
    await metering.drain_once(redis, consumer_name="t096")


#: Una entrada (o una pasada) de cada negocio por la unidad que su bucle llama.
CASES: dict[str, Case] = {
    "outbound-dispatcher": _outbound,
    "owner-outbox-dispatcher": _owner_outbox,
    "push-dispatcher": _push,
    "conversion-events-dispatcher": _conversions,
    "owner-fanout-consumer": _owner_fanout,
    "jobs-consumer": _jobs,
    "meta-echoes-consumer": _coexistence(
        echoes.STREAM,
        echoes.handle_echo,
        lambda shop: {
            "provider_message_id": f"wamid.{_letters()}",
            "recipient_identifier": shop.accounts["whatsapp"],
        },
    ),
    "meta-history-consumer": _coexistence(
        history.STREAM,
        history.handle_history,
        lambda shop: {"raw_value": "{}", "phone_number_id": _letters()},
    ),
    "meta-state-sync-consumer": _coexistence(
        state_sync.STREAM, state_sync.handle_state_sync, lambda shop: {"raw_value": "{}"}
    ),
    "grade-consumer": _grade,
    "metering-consumer": _metering,
}
#: Las del turno, que prueba la de arriba.
TURN_TASKS = frozenset({"inbound-consumer"})
#: Los lotes que mezclan negocios cierran con una línea del lote entero.
BATCH_LINES = {"grade-consumer": "grade.deferred_batch", "metering-consumer": "metering.ingested"}


def _spawned() -> set[str]:
    """Los nombres de los ``_spawn("…", …)`` de ``bootstrap.py``."""
    tree = ast.parse(inspect.getsource(bootstrap))
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_spawn"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }


def test_every_task_the_worker_starts_is_classified() -> None:
    spawned = _spawned()
    assert "inbound-consumer" in spawned and "heartbeat" in spawned, spawned
    classified = CASES.keys() | TURN_TASKS | NO_TENANT.keys()
    assert not (CASES.keys() & NO_TENANT.keys())
    # Las periódicas del planificador: ``each_tenant`` (Fase 7, T042).
    periodic = bootstrap.SCHEDULER_TASK_NAMES - classified
    unclassified = spawned - classified - periodic
    assert not unclassified, (
        f"tareas nuevas sin caso ni razón: {sorted(unclassified)}. Si atienden a un "
        "negocio, un caso en CASES y tenant_log_scope en su unidad; si no, su razón en NO_TENANT"
    )
    assert not (classified - spawned), f"nombres que ya no arrancan: {classified - spawned}"


@pytest.mark.parametrize("task", sorted(CASES))
async def test_each_consumer_logs_the_tenant_of_its_entry(
    db_session, fake_redis, task: str
) -> None:
    a, b = await make_shops(db_session)

    out: Rendered
    with probing_sessions(), capture_rendered() as out:
        await CASES[task](fake_redis, a, b)

    db = probes(out.lines, "db")
    assert {line["db_tenant"] for line in db} == {str(a.tenant_id), str(b.tenant_id)}, (
        f"{task}: la unidad abre la base de cada negocio"
    )
    assert {line["via"] for line in db} == {"structlog", "stdlib"}
    assert_db_scope_is_log_scope(out.lines)
    if task in BATCH_LINES:
        closing = [line for line in out.lines if line.get("event") == BATCH_LINES[task]]
        assert closing, f"{task}: la línea del lote"
        for line in closing:
            assert "tenant_id" not in line, f"{task}: el lote no es de ningún negocio: {line}"
    assert "tenant_id" not in structlog.contextvars.get_contextvars(), task

"""Spec 096, T042 (criterios 7.4 y 7.7): toda tarea periódica pasa por ``run_periodic``.

Tres cosas:

- cada nombre periódico de ``SCHEDULER_TASK_NAMES`` arranca una corrutina que
  llama a ``run_periodic`` con ese mismo nombre. Periódico es todo nombre del
  planificador salvo ``NOT_PERIODIC``, igual que en T028
  (``test_096_turn_logs_carry_their_tenant.py``): un nombre nuevo que no pase
  por ``run_periodic`` pone esta prueba en rojo, y uno que sea un consumidor va
  a ``NOT_PERIODIC`` y a un caso de T028;
- las dos que se pueden apagar (``tiktok-token-refresh-cron`` y
  ``continuous-eval-cron``) apagadas no llaman a ``run_periodic``: escriben
  ``<p>.disabled`` y vuelven (research R15, nota 4);
- en los ficheros de las tareas ya no se escriben los cierres y fallos de pasada
  de antes (R15, nota 9): ``run_periodic`` escribe ``cron.run_complete``.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import structlog
from nexus_api.core import periodic

from nexus_worker import bootstrap
from nexus_worker.config import get_worker_settings

#: Las del planificador que no son periódicas (R15, notas 1 y 2): el latido de
#: vida del proceso y el consumidor del stream de notas. Las mismas que T028
#: clasifica dentro de ``SCHEDULER_TASK_NAMES``.
NOT_PERIODIC = frozenset({"heartbeat", "grade-consumer"})

PERIODIC = bootstrap.SCHEDULER_TASK_NAMES - NOT_PERIODIC

#: Sufijos de cierre y fallo de pasada que ya no escribe ninguna tarea: los
#: escribe ``run_periodic`` (``.start``, ``.stopped``, ``cron.run_complete``).
GONE_SUFFIXES = (
    ".start",
    ".stopped",
    ".tick",
    ".swept",
    ".tick_failed",
    ".ok",
    ".done",
    ".pass",
    ".tick_done",
)

#: Cierres y fallos de pasada con otro sufijo (R15, nota 9). ``.failed`` y
#: ``.fired`` no se barren por sufijo: ``connector_reconcile.failed``,
#: ``tiktok_token_refresh.failed``, ``schedule_dispatch.failed`` y
#: ``workflow_cron.fired`` son detalle y se quedan.
GONE_NAMES = frozenset(
    {
        "schedule_dispatch_cron.fired",
        "partition_maintenance.failed",
        "checkpoint_retention.failed",
        "data_retention.failed",
        "memory_versions_retention.error",
        "support.lifecycle.pass",
        "model_lifecycle.tick",
        "membership.tick_failed",
        "cobranza_reminder_cron.swept",
    }
)

_API = Path(periodic.__file__).resolve().parents[1]

#: Código de la API que corre dentro de una pasada y escribía su cierre o su
#: fallo por negocio (R15, nota 9).
API_FILES = (
    _API / "services" / "model_lifecycle.py",
    _API / "services" / "support_tickets" / "lifecycle.py",
    _API / "services" / "service_memberships.py",
    _API / "packs" / "cron.py",
)


def _ctx(*, continuous_eval: bool) -> SimpleNamespace:
    ws = get_worker_settings().model_copy(update={"continuous_eval_enabled": continuous_eval})
    stop = asyncio.Event()
    # Con ``stop`` puesto, el bucle de antes sale sin hacer ninguna pasada: la
    # prueba en rojo no toca la base.
    stop.set()
    return SimpleNamespace(
        service_name="nexus-test",
        worker_settings=ws,
        redis=object(),
        stop=stop,
        loader=object(),
        channel_adapters={},
        meta_client=object(),
        outcome_grader=None,
    )


def _spawned(monkeypatch: pytest.MonkeyPatch, *, continuous_eval: bool) -> dict[str, Any]:
    """Las corrutinas de ``scheduler_tasks`` por nombre, sin arrancarlas."""
    monkeypatch.setattr(bootstrap, "_spawn", lambda name, coro: (name, coro))
    pairs: list[tuple[str, Any]] = bootstrap.scheduler_tasks(  # type: ignore[assignment]
        _ctx(continuous_eval=continuous_eval)
    )
    coros = dict(pairs)
    assert len(coros) == len(pairs), "dos tareas con el mismo nombre"
    return coros


def _record_run_periodic(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Sustituye ``run_periodic`` en todo módulo que la importó por nombre."""
    calls: list[str] = []
    original = periodic.run_periodic

    async def recorder(
        name: str, every: float, stop: asyncio.Event, pass_fn: Any, **_: Any
    ) -> None:
        assert every > 0
        assert isinstance(stop, asyncio.Event)
        assert callable(pass_fn)
        calls.append(name)

    for module in list(sys.modules.values()):
        if isinstance(module, ModuleType) and getattr(module, "run_periodic", None) is original:
            monkeypatch.setattr(module, "run_periodic", recorder)
    return calls


def _tiktok(monkeypatch: pytest.MonkeyPatch, *, enabled: bool) -> None:
    from nexus_worker.streams import tiktok_token_refresh_cron as tiktok

    real = tiktok.get_settings()
    monkeypatch.setattr(
        tiktok,
        "get_settings",
        lambda: real.model_copy(update={"tiktok_enabled": enabled}),
    )


async def _drive(coro: Any) -> None:
    await asyncio.wait_for(coro, timeout=10)


def _close(coros: dict[str, Any]) -> None:
    for coro in coros.values():
        coro.close()


def test_the_periodic_set_is_the_scheduler_but_two() -> None:
    assert NOT_PERIODIC <= bootstrap.SCHEDULER_TASK_NAMES
    # 43 desde que las rutinas se apagaron en main (d7350401): el barrido que
    # las dispara, ``schedule-dispatch-cron``, ya no arranca.
    assert len(PERIODIC) == 43, sorted(PERIODIC)
    assert "schedule-dispatch-cron" not in bootstrap.SCHEDULER_TASK_NAMES


async def test_every_periodic_task_goes_through_run_periodic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _record_run_periodic(monkeypatch)
    _tiktok(monkeypatch, enabled=True)
    coros = _spawned(monkeypatch, continuous_eval=True)
    assert set(coros) == bootstrap.SCHEDULER_TASK_NAMES

    wrong: dict[str, list[str]] = {}
    try:
        for name in sorted(PERIODIC):
            calls.clear()
            await _drive(coros.pop(name))
            if calls != [name]:
                wrong[name] = list(calls)
    finally:
        _close(coros)
    assert not wrong, (
        "tareas periódicas que no pasan por run_periodic con su nombre de "
        f"SCHEDULER_TASK_NAMES (tarea: llamadas): {wrong}"
    )


@pytest.mark.parametrize(
    ("task", "event"),
    [
        ("tiktok-token-refresh-cron", "tiktok_token_refresh_cron.disabled"),
        ("continuous-eval-cron", "continuous_eval_cron.disabled"),
    ],
)
async def test_a_switched_off_cron_writes_no_closing(
    monkeypatch: pytest.MonkeyPatch, task: str, event: str
) -> None:
    calls = _record_run_periodic(monkeypatch)
    _tiktok(monkeypatch, enabled=False)
    coros = _spawned(monkeypatch, continuous_eval=False)
    try:
        with structlog.testing.capture_logs() as logs:
            await _drive(coros.pop(task))
    finally:
        _close(coros)
    assert calls == []
    assert [line["event"] for line in logs] == [event]


def _source_files(monkeypatch: pytest.MonkeyPatch) -> set[Path]:
    """Los ficheros de las corrutinas periódicas y el código de la API de arriba."""
    _record_run_periodic(monkeypatch)
    coros = _spawned(monkeypatch, continuous_eval=True)
    try:
        files = {Path(coros[name].cr_code.co_filename).resolve() for name in PERIODIC}
    finally:
        _close(coros)
    return files | {path.resolve() for path in API_FILES}


def _event_names(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """El primer argumento de texto de cada llamada; de un f-string, su cola fija
    (``f"{name}.tick_failed"`` → ``.tick_failed``)."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            yield node.lineno, first.value
        elif isinstance(first, ast.JoinedStr) and first.values:
            tail = first.values[-1]
            if isinstance(tail, ast.Constant) and isinstance(tail.value, str):
                yield node.lineno, tail.value


def _gone(event: str) -> bool:
    return event in GONE_NAMES or (
        "." in event and " " not in event and event.endswith(GONE_SUFFIXES)
    )


def test_no_task_writes_its_own_pass_events(monkeypatch: pytest.MonkeyPatch) -> None:
    files = _source_files(monkeypatch)
    assert Path(inspect.getfile(periodic)).resolve() not in files
    found = [
        f"{path.name}:{line} {event}"
        for path in sorted(files)
        for line, event in _event_names(ast.parse(path.read_text()))
        if _gone(event)
    ]
    assert not found, (
        "cierres y fallos de pasada que ya escribe run_periodic (cron.run_complete):\n"
        + "\n".join(found)
    )


def test_a_task_that_opens_a_tenant_session_names_the_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requisito 2.3 en las tareas periódicas: un fichero que abre una
    ``tenant_scoped_session`` fija también ese negocio en los logs, con
    ``each_tenant`` o ``tenant_log_scope``. Es un barrido por fichero (no mira qué
    sesión va dentro de qué ámbito), pero un fichero nuevo que se olvida del
    todo sale en rojo."""
    missing = [
        path.name
        for path in sorted(_source_files(monkeypatch))
        if "tenant_scoped_session(" in (source := path.read_text())
        and "each_tenant(" not in source
        and "tenant_log_scope(" not in source
    ]
    assert not missing, f"abren la sesión de un negocio sin fijarlo en los logs: {missing}"

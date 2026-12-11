"""El bucle común de las tareas periódicas (spec 096, T041).

Requisitos 2.3, 7.4 y 7.5; escenario 5.3. Se lee la salida de la cadena real
(``capture_rendered``). El reloj y la espera entre pasadas son falsos: la espera
adelanta el reloj lo que tocaba esperar, así que doce pasadas de un minuto son
doce minutos de reloj sin esperar ninguno.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import structlog

from nexus_api.core import periodic
from nexus_api.core.log_pipeline import capture_rendered

NAME = "demo-cron"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[Clock]:
    fake = Clock()

    async def wait(stop: asyncio.Event, seconds: float) -> None:
        if not stop.is_set():
            fake.now += seconds
        await asyncio.sleep(0)

    monkeypatch.setattr(periodic, "_clock", fake)
    monkeypatch.setattr(periodic, "_wait", wait)
    yield fake


def _closings(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") == "cron.run_complete"]


def _passes(
    stop: asyncio.Event,
    clock: Clock,
    *,
    total: int,
    took: float = 2.0,
    fail_on: frozenset[int] = frozenset(),
) -> Any:
    """Una ``pass_fn`` que tarda ``took`` s, devuelve ``sent=n`` y para tras ``total``."""
    done = 0

    async def pass_fn() -> dict[str, int]:
        nonlocal done
        done += 1
        clock.now += took + done / 1000  # cada una un poco más larga
        if done >= total:
            stop.set()
        if done in fail_on:
            raise RuntimeError("password authentication failed for user nexus")
        return {"sent": done}

    return pass_fn


async def test_a_slow_task_writes_one_closing_per_pass(clock: Clock) -> None:
    stop = asyncio.Event()
    with capture_rendered() as out:
        await periodic.run_periodic(NAME, 600, stop, _passes(stop, clock, total=3))

    closings = _closings(out.lines)
    assert [c["counts"] for c in closings] == [{"sent": 1}, {"sent": 2}, {"sent": 3}]
    for c in closings:
        assert c["cron"] == NAME
        assert c["outcome"] == "ok"
        assert c["passes"] == 1
        assert isinstance(c["duration_ms"], int)
        assert 2000 <= c["duration_ms"] <= 2010
        assert "tenant_id" not in c


async def test_a_fast_task_groups_its_good_passes_every_300_seconds(clock: Clock) -> None:
    stop = asyncio.Event()
    with capture_rendered() as out:
        await periodic.run_periodic(NAME, 60, stop, _passes(stop, clock, total=12, took=0.5))

    closings = _closings(out.lines)
    # Doce pasadas, una cada 60,5 s. La ventana de 300 s, contada desde el
    # arranque, se pasa al acabar la 6.ª (303 s); la siguiente, al acabar la
    # 11.ª; la última sale al parar.
    assert [c["passes"] for c in closings] == [6, 5, 1]
    assert closings[0]["counts"] == {"sent": 1 + 2 + 3 + 4 + 5 + 6}
    assert closings[0]["duration_ms"] == 506, "la más larga de la ventana"
    assert all(c["outcome"] == "ok" for c in closings)


async def test_a_failed_pass_writes_at_once_and_the_loop_goes_on(clock: Clock) -> None:
    stop = asyncio.Event()
    pass_fn = _passes(stop, clock, total=4, took=0.5, fail_on=frozenset({2}))
    with capture_rendered() as out:
        await periodic.run_periodic(NAME, 60, stop, pass_fn)

    closings = _closings(out.lines)
    [failed] = [c for c in closings if c["outcome"] == "failed"]
    assert failed["cron"] == NAME
    assert failed["passes"] == 1
    assert failed["level"] == "error"
    assert failed["error"]["kind"] == "RuntimeError"
    # La alarma de la base busca este texto en el mensaje (research R8).
    assert "password authentication failed" in failed["error"]["message"]
    assert "RuntimeError" in failed["error"]["stack"]
    assert "counts" not in failed
    good = [c for c in closings if c["outcome"] == "ok"]
    assert sum(c["passes"] for c in good) == 3, "las buenas siguen su ventana"
    assert closings.index(failed) < closings.index(good[-1])


async def test_start_and_stopped_carry_the_prefix_of_the_task(clock: Clock) -> None:
    stop = asyncio.Event()
    with capture_rendered() as out:
        await periodic.run_periodic(
            NAME, 600, stop, _passes(stop, clock, total=1), start_fields={"keep": 7}
        )

    events = [line["event"] for line in out.lines]
    assert events[0] == "demo_cron.start"
    assert events[-1] == "demo_cron.stopped"
    start = out.lines[0]
    assert start["every"] == 600
    assert start["keep"] == 7


async def test_a_cancelled_task_flushes_what_it_had_and_writes_no_closing_for_the_cut_pass(
    clock: Clock,
) -> None:
    stop = asyncio.Event()
    cut = asyncio.Event()
    done = 0

    async def pass_fn() -> dict[str, int]:
        nonlocal done
        done += 1
        if done == 3:
            cut.set()
            await asyncio.Event().wait()  # la pasada que se corta
        clock.now += 0.5
        return {"sent": 1}

    with capture_rendered() as out:
        task = asyncio.create_task(periodic.run_periodic(NAME, 60, stop, pass_fn))
        await cut.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    closings = _closings(out.lines)
    assert [(c["outcome"], c["passes"]) for c in closings] == [("ok", 2)]
    assert out.lines[-1]["event"] == "demo_cron.stopped"


async def test_a_pass_that_returns_nothing_has_no_counts(clock: Clock) -> None:
    stop = asyncio.Event()

    async def pass_fn() -> None:
        stop.set()

    with capture_rendered() as out:
        await periodic.run_periodic(NAME, 600, stop, pass_fn)

    [closing] = _closings(out.lines)
    assert "counts" not in closing


async def test_each_tenant_scopes_every_tenant_and_survives_one_that_fails() -> None:
    tenants = [uuid.uuid4() for _ in range(3)]
    seen: list[str] = []

    async def fn(tenant_id: uuid.UUID) -> dict[str, int]:
        structlog.get_logger("t096").info("demo.inside")
        seen.append(str(tenant_id))
        if tenant_id == tenants[1]:
            raise ValueError("este negocio falla")
        return {"sent": 2}

    with capture_rendered() as out:
        counts = await periodic.each_tenant(NAME, tenants, fn)

    assert seen == [str(t) for t in tenants]
    assert counts == {"tenants": 3, "tenant_failed": 1, "sent": 4}
    inside = [line for line in out.lines if line["event"] == "demo.inside"]
    assert [line["tenant_id"] for line in inside] == [str(t) for t in tenants]
    [failed] = [line for line in out.lines if line["event"] == "demo_cron.tenant_failed"]
    assert failed["tenant_id"] == str(tenants[1])
    assert failed["error"]["kind"] == "ValueError"
    assert failed["level"] == "error"
    after = [line for line in out.lines if "tenant_id" in line and line["event"] != "demo.inside"]
    assert after == [failed], "fuera de cada negocio no queda negocio en el contexto"


async def test_each_tenant_ignores_what_is_not_a_count_and_stops_when_asked() -> None:
    tenants = [uuid.uuid4() for _ in range(3)]
    stop = asyncio.Event()

    async def fn(tenant_id: uuid.UUID) -> object:
        stop.set()
        return 5  # un ``int`` suelto no es un recuento con nombre

    counts = await periodic.each_tenant(NAME, tenants, fn, stop=stop)
    assert counts == {"tenants": 1, "tenant_failed": 0}


def test_the_prefix_is_the_name_with_underscores() -> None:
    assert periodic.log_prefix("reminder-cron") == "reminder_cron"

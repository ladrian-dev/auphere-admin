"""El bucle común de las tareas periódicas (spec 096, research R15).

Cada tarea periódica del ``scheduler`` (y los bucles periódicos de la API, como
el drenador de eventos de aislamiento) pasa por ``run_periodic``, que:

- escribe ``<p>.start`` al arrancar y ``<p>.stopped`` al acabar, con
  ``p = log_prefix(name)``;
- mide cada pasada y escribe ``cron.run_complete`` (contrato ``events.md`` §4):
  uno por pasada con ``every >= 300``; con ``every < 300``, uno ``ok`` cada
  300 s con las pasadas buenas de la ventana (criterio 7.5);
- una pasada que lanza escribe en el momento un ``failed`` con el objeto
  ``error`` y el bucle sigue: nunca muere en silencio.

``each_tenant`` recorre negocios dentro de una pasada, cada uno con su negocio
en el contexto de logs (requisito 2.3) y sin que uno que falle tumbe al resto.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

import structlog

from nexus_api.core.logging_context import tenant_log_scope

log = structlog.get_logger(__name__)

PassCounts = Mapping[str, int]

# Con pasadas más seguidas que esto, las buenas se agrupan (criterio 7.5).
GROUP_SECONDS = 300.0

# Reloj y espera, a nivel de módulo para que una prueba los sustituya.
_clock: Callable[[], float] = time.monotonic


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    """Espera ``seconds`` o hasta que ``stop`` se ponga, lo que llegue antes."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


def log_prefix(name: str) -> str:
    """``reminder-cron`` → ``reminder_cron``: el prefijo de sus eventos."""
    return name.replace("-", "_")


def _add(into: dict[str, int], counts: object) -> None:
    """Suma los recuentos enteros de ``counts``; lo demás no cuenta."""
    if not isinstance(counts, Mapping):
        return
    for key, value in counts.items():
        if isinstance(key, str) and isinstance(value, int) and not isinstance(value, bool):
            into[key] = into.get(key, 0) + value


class _Window:
    """Las pasadas buenas que aún no se han escrito."""

    def __init__(self, started: float) -> None:
        self.started = started
        self.passes = 0
        self.longest_ms = 0
        self.counts: dict[str, int] = {}
        self.has_counts = False

    def add(self, duration_ms: int, counts: object) -> None:
        self.passes += 1
        self.longest_ms = max(self.longest_ms, duration_ms)
        if isinstance(counts, Mapping):
            self.has_counts = True
            _add(self.counts, counts)


def _write_ok(name: str, window: _Window) -> None:
    if window.has_counts:
        log.info(
            "cron.run_complete",
            cron=name,
            outcome="ok",
            passes=window.passes,
            duration_ms=window.longest_ms,
            counts=window.counts,
        )
    else:
        log.info(
            "cron.run_complete",
            cron=name,
            outcome="ok",
            passes=window.passes,
            duration_ms=window.longest_ms,
        )


async def run_periodic(
    name: str,
    every: float,
    stop: asyncio.Event,
    pass_fn: Callable[[], Awaitable[PassCounts | None]],
    *,
    start_fields: Mapping[str, Any] | None = None,
) -> None:
    """Corre ``pass_fn`` al arrancar y después cada ``every`` segundos (retardo
    fijo, tras acabar la pasada) hasta que ``stop`` se ponga o la cancelen.

    ``name`` es el de la tarea en ``SCHEDULER_TASK_NAMES``. No hace E/S al
    construir la corrutina.
    """
    prefix = log_prefix(name)
    grouped = every < GROUP_SECONDS
    log.info(f"{prefix}.start", every=every, **dict(start_fields or {}))
    window = _Window(_clock())
    try:
        while not stop.is_set():
            began = _clock()
            try:
                counts = await pass_fn()
            except asyncio.CancelledError:
                raise
            except Exception:
                # ``exception``: con la excepción viva, ``error`` lleva la traza.
                log.exception(
                    "cron.run_complete",
                    cron=name,
                    outcome="failed",
                    passes=1,
                    duration_ms=int((_clock() - began) * 1000),
                )
            else:
                window.add(int((_clock() - began) * 1000), counts)
                if not grouped or _clock() - window.started >= GROUP_SECONDS:
                    _write_ok(name, window)
                    window = _Window(_clock())
            if stop.is_set():
                break
            await _wait(stop, every)
    finally:
        if window.passes:
            _write_ok(name, window)
        log.info(f"{prefix}.stopped")


async def each_tenant(
    name: str,
    tenant_ids: Iterable[uuid.UUID],
    fn: Callable[[uuid.UUID], Awaitable[object]],
    *,
    stop: asyncio.Event | None = None,
) -> dict[str, int]:
    """``fn`` para cada negocio, con su negocio en los logs (requisito 2.3).

    Un negocio que lanza escribe ``<p>.tenant_failed`` con el objeto ``error`` y
    los demás siguen; ``CancelledError`` sube. Con ``stop`` puesto, corta antes
    del siguiente. Devuelve ``tenants`` (visitados), ``tenant_failed`` y la suma
    de los recuentos enteros que ``fn`` devuelva en un ``Mapping``. No abre la
    sesión: eso es cosa de ``fn``.
    """
    prefix = log_prefix(name)
    out: dict[str, int] = {"tenants": 0, "tenant_failed": 0}
    sums: dict[str, int] = {}
    for tenant_id in tenant_ids:
        if stop is not None and stop.is_set():
            break
        out["tenants"] += 1
        with tenant_log_scope(tenant_id):
            try:
                result = await fn(tenant_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                out["tenant_failed"] += 1
                log.exception(f"{prefix}.tenant_failed", tenant_id=str(tenant_id))
                continue
        _add(sums, result)
    return {**out, **sums}

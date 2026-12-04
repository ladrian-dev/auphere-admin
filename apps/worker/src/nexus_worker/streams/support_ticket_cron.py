"""Spec 087 — ``support-ticket-lifecycle``: the tickets that do not hang.

Every 15 minutes, one pass of ``services/support_tickets/lifecycle.py``: the
reminder after 3 days waiting on the partner, resolved after 7, closed 7 days
after that, the screenshots deleted 90 days after a ticket closes, and the
images waiting to be attached for more than a day. In the scheduler family,
under the ``nexus:scheduler`` leader lock; each pass is idempotent.

Declared in three places at once: ``SCHEDULER_TASK_NAMES`` and ``_spawn`` in
``bootstrap.py``, and ``ALL_EXPECTED`` in ``tests/unit/test_bootstrap_split.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from nexus_api.services.support_tickets.lifecycle import run_lifecycle_once

log = structlog.get_logger(__name__)

TICK_SECONDS = 15 * 60.0


async def run_support_ticket_cron(
    *,
    stop: asyncio.Event,
    tick_seconds: float = TICK_SECONDS,
    tick: Callable[[], Awaitable[Any]] = run_lifecycle_once,
) -> None:
    log.info("support_ticket_cron.start", tick_seconds=tick_seconds)
    while not stop.is_set():
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("support_ticket_cron.tick_failed", error=str(exc)[:200])
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=tick_seconds)
    log.info("support_ticket_cron.stopped")

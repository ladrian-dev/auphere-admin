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
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from nexus_api.core.periodic import run_periodic
from nexus_api.services.support_tickets.lifecycle import run_lifecycle_once

log = structlog.get_logger(__name__)

TICK_SECONDS = 15 * 60.0


async def run_support_ticket_cron(
    *,
    stop: asyncio.Event,
    tick_seconds: float = TICK_SECONDS,
    tick: Callable[[], Awaitable[Any]] = run_lifecycle_once,
) -> None:
    async def one_pass() -> dict[str, int] | None:
        out = await tick()
        return out if isinstance(out, dict) else None

    await run_periodic("support-ticket-lifecycle", tick_seconds, stop, one_pass)

"""Existing scheduler: tick workflow_crons. Dead crons do not fire."""

from __future__ import annotations

import asyncio

import structlog
from nexus_api.core.periodic import run_periodic
from nexus_api.packs.cron import process_due_workflow_crons

log = structlog.get_logger(__name__)

DEFAULT_TICK_SECONDS = 30.0


async def run_workflow_pack_cron(
    *,
    stop: asyncio.Event,
    tick_seconds: float = DEFAULT_TICK_SECONDS,
) -> None:
    async def one_pass() -> dict[str, int]:
        return {"fired": await process_due_workflow_crons()}

    await run_periodic("workflow-pack-cron", tick_seconds, stop, one_pass)

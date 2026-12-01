"""Spec 087 T056 — the ``support-ticket-lifecycle`` loop."""

from __future__ import annotations

import asyncio

import pytest

from nexus_worker.streams.support_ticket_cron import run_support_ticket_cron

pytestmark = pytest.mark.asyncio


async def test_it_ticks_until_stopped_and_survives_a_failing_pass() -> None:
    stop = asyncio.Event()
    calls: list[int] = []

    async def tick() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("db down")
        if len(calls) >= 3:
            stop.set()

    await asyncio.wait_for(
        run_support_ticket_cron(stop=stop, tick_seconds=0.01, tick=tick), timeout=2
    )
    assert len(calls) == 3

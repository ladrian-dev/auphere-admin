"""Spec 091, T011.2 — el segundo aviso entra en el medidor como el primero (5.3).

Los dos avisos de una reserva salen por el mismo remitente: cada uno crea su
``Message`` saliente, y el despachador de salida lo mide como un ``channel.message``
del cliente. Ese es el contador de mensajes salientes que el partner ya ve en
Consumo del cliente: el segundo aviso no necesita un camino propio.
"""

from __future__ import annotations

from datetime import UTC, timedelta
from typing import Any

import pytest
from nexus_worker.streams.reservation_outbox_cron import process_tenant as send_outbox
from nexus_worker.streams.reservations_cron import process_tenant as reservations_tick

from nexus_api.db.models import MessageDirection, MessageStatus
from nexus_api.services.reservations import automation
from tests.conftest import future_day
from tests.integration.reservas import test_worker_outbox as _outbox
from tests.integration.reservas._worker import book, local, messages, outbox, scoped

# Las mismas piezas de las pruebas del remitente: la salita, las plantillas aprobadas.
salon = _outbox.salon
templates = _outbox.templates

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def test_the_second_notice_creates_its_outgoing_message_like_the_first(
    salon, templates, monkeypatch
) -> None:
    from nexus_worker.streams import outbound

    from nexus_api.db.base import get_sessionmaker
    from tests.integration.channels.conftest import FakeWhatsAppAdapter

    metered: list[dict[str, Any]] = []

    async def _message(**kw: Any) -> None:
        metered.append(kw)

    monkeypatch.setattr(outbound, "record_channel_message", _message)

    tid = salon["tenant_id"]
    day = future_day(3)
    rid = await book(tid, day=day, at="16:00", staff=salon["marcos"], service=salon["corte"])
    start = local(day, "16:00")
    first = start.astimezone(UTC) - timedelta(hours=24)
    second = start.astimezone(UTC) - timedelta(hours=6)

    async def _round(now: Any) -> None:
        async with scoped(tid) as s:
            await reservations_tick(s, tid, now)
        async with scoped(tid) as s:
            assert await send_outbox(s, tid, now) == 1

    await _round(first)
    assert len(await messages(tid)) == 1
    await _round(second)

    sent = await messages(tid)
    assert len(sent) == 2
    one, two = sent
    assert one.id != two.id
    for msg in sent:
        assert msg.direction == MessageDirection.OUTBOUND
        assert msg.status == MessageStatus.PENDING
        assert msg.actor_kind == "system"
        assert msg.template_payload["name"] == "reserva_recordatorio"
    assert one.conversation_id == two.conversation_id

    rows = {r.notice: r for r in await outbox(tid)}
    assert rows[1].dedupe_key == automation.notice_key(1, rid, start)
    assert rows[2].dedupe_key == automation.notice_key(2, rid, start)
    assert (rows[1].status, rows[1].message_id) == ("sent", one.id)
    assert (rows[2].status, rows[2].message_id) == ("sent", two.id)

    adapter = FakeWhatsAppAdapter()
    await outbound._drain_tenant(get_sessionmaker(), tid, {"meta": adapter}, batch_size=10)
    assert len(adapter.template_calls) == 2
    assert len(metered) == 2, metered
    assert {m["provider_message_id"] for m in metered} == {
        msg.provider_message_id for msg in await messages(tid)
    }
    assert all(m["tenant_id"] == tid for m in metered)

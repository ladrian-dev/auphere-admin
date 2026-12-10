"""Las dos métricas del autoescalado, directas a CloudWatch (spec 099, historia 4).

Criterios 6.1 a 6.3 y 6.5: el espacio propio ``Nexus/Scaling`` (no se mezcla
con la serie de ADOT mientras se comparan), los mismos nombres y dimensiones
que leen la política y la alarma, nada antes de la primera medición (un cero
temprano diría «no hay trabajo») y un fallo que no tumba nada y avisa una vez
cada cinco minutos como mucho.
"""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from typing import Any

import pytest
from structlog.testing import capture_logs

from nexus_api.config import settings
from nexus_api.core import otel_metrics, scaling_metrics


class FakeCloudWatch:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = fail

    def put_metric_data(self, **kwargs: Any) -> None:
        if self.fail:
            raise RuntimeError("AccessDenied")
        self.calls.append(kwargs)


@pytest.fixture(autouse=True)
def _clean() -> Generator[None]:
    otel_metrics.reset_for_tests()
    yield
    otel_metrics.reset_for_tests()


def _publisher(kind: scaling_metrics.Kind, client: FakeCloudWatch, clock: list[float]) -> Any:
    return scaling_metrics.ScalingPublisher(kind, client=client, clock=lambda: clock[0])


def test_nothing_is_published_before_the_first_measurement() -> None:
    for kind in ("queue", "outbound"):
        client = FakeCloudWatch()
        assert asyncio.run(_publisher(kind, client, [0.0]).publish_once()) == 0
        assert client.calls == []


def test_the_queue_age_goes_by_environment_and_stream_to_its_own_namespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Enmienda del 2026-12-10: staging y prod comparten cuenta y región; sin el
    # entorno, sus series se mezclaban y cada autoescalado leía la cola del otro.
    from nexus_api.config import settings

    monkeypatch.setattr(settings, "environment", "staging")
    otel_metrics.set_queue_lag("nexus:inbound:standard", entries=3, oldest_pending_s=12.5)
    otel_metrics.set_queue_lag("nexus:inbound:priority", entries=0, oldest_pending_s=0.0)
    client = FakeCloudWatch()
    assert asyncio.run(_publisher("queue", client, [0.0]).publish_once()) == 2
    (call,) = client.calls
    assert call["Namespace"] == "Nexus/Scaling"
    assert call["MetricData"] == [
        {
            "MetricName": "queue_oldest_pending_seconds",
            "Dimensions": [
                {"Name": "environment", "Value": "staging"},
                {"Name": "stream", "Value": "nexus:inbound:priority"},
            ],
            "Value": 0.0,
        },
        {
            "MetricName": "queue_oldest_pending_seconds",
            "Dimensions": [
                {"Name": "environment", "Value": "staging"},
                {"Name": "stream", "Value": "nexus:inbound:standard"},
            ],
            "Value": 12.5,
        },
    ]


def test_the_outbound_backlog_goes_by_environment_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_api.config import settings

    monkeypatch.setattr(settings, "environment", "production")
    otel_metrics.set_outbound_backlog(pending=4, oldest_pending_s=1.0)
    client = FakeCloudWatch()
    assert asyncio.run(_publisher("outbound", client, [0.0]).publish_once()) == 1
    assert client.calls[0]["MetricData"] == [
        {
            "MetricName": "outbound_pending_messages",
            "Dimensions": [{"Name": "environment", "Value": "production"}],
            "Value": 4.0,
        }
    ]


def test_a_failure_never_raises_and_warns_once_every_five_minutes() -> None:
    otel_metrics.set_outbound_backlog(pending=4, oldest_pending_s=1.0)
    clock = [1000.0]
    publisher = _publisher("outbound", FakeCloudWatch(fail=True), clock)
    with capture_logs() as logs:
        assert asyncio.run(publisher.publish_once()) == 0
        clock[0] += 120
        assert asyncio.run(publisher.publish_once()) == 0
        clock[0] += 200
        assert asyncio.run(publisher.publish_once()) == 0
    warnings = [e for e in logs if e["event"] == "scaling_metrics.publish_failed"]
    assert len(warnings) == 2
    assert warnings[0]["kind"] == "outbound"


def test_the_publisher_only_starts_where_the_task_asks_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "scaling_metrics", False)

    async def start() -> object:
        return scaling_metrics.start_scaling_publisher("queue")

    assert asyncio.run(start()) is None

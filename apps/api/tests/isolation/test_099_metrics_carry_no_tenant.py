"""Ninguna métrica lleva una etiqueta por negocio, usuario o tarea (spec 099).

Garantía 6 y criterios 5.1 a 5.3 y 12.2. Las métricas de la app van a un tercero
(Datadog) y cada combinación de etiquetas es una serie que se paga: el
``tenant_id`` va en los logs, como atributo, y nunca como etiqueta de métrica.
Se ejercitan todos los helpers de ``otel_metrics`` con un lector en memoria y
se mira cada punto que sale.
"""

from __future__ import annotations

import logging
from collections.abc import Generator

import pytest
from opentelemetry.sdk.metrics import Counter, Histogram, ObservableCounter
from opentelemetry.sdk.metrics.export import AggregationTemporality, InMemoryMetricReader
from pydantic import SecretStr

from nexus_api.config import settings
from nexus_api.core import otel_metrics

FORBIDDEN = {
    "tenant",
    "tenant_id",
    "partner",
    "partner_id",
    "user",
    "user_id",
    "thread_id",
    "phone",
    "intent",
    "role",
    "route",
    "task_arn",
    "container_id",
    "host",
}
# Lo que el SDK pone siempre y lo que pone ``build_resource``. Datadog convierte
# en etiqueta los atributos de ECS, contenedor y host: ninguno puede estar.
RESOURCE_KEYS = {
    "service.name",
    "service.version",
    "deployment.environment",
    "telemetry.sdk.language",
    "telemetry.sdk.name",
    "telemetry.sdk.version",
}


@pytest.fixture
def reader() -> Generator[InMemoryMetricReader]:
    otel_metrics.reset_for_tests()
    in_memory = InMemoryMetricReader()
    otel_metrics.install_metrics("nexus-t099", extra_reader=in_memory)
    yield in_memory
    otel_metrics.reset_for_tests()


def _exercise() -> None:
    otel_metrics.record_turn(duration_ms=10.0, channel="meta")
    otel_metrics.record_turn_error(stage="turn")
    otel_metrics.record_llm_call(
        model="anthropic/claude-haiku-5-5",
        duration_ms=5.0,
        usage={
            "prompt_tokens": 3,
            "completion_tokens": 2,
            "cache_read_input_tokens": 1,
            "cache_creation_input_tokens": 1,
        },
    )
    otel_metrics.record_webhook_ack(provider="meta", duration_ms=1.0)
    otel_metrics.record_outbound_delivery(provider="meta", duration_ms=1.0)
    otel_metrics.record_meta_send_failure(code="131047")
    for name in (*otel_metrics.COMPANION_COUNTERS, *otel_metrics.COMPANION_OPS_COUNTERS):
        otel_metrics.record_companion(name)
    otel_metrics.record_companion_turn(billable_tokens=10, cost_usd=0.01, steps=2)
    otel_metrics.record_rate_limit_rejection(surface="v1", degraded=False)
    otel_metrics.record_rate_limit_degraded(surface="v1")
    otel_metrics.ensure_queue_gauges()
    otel_metrics.set_queue_lag("nexus:inbound:standard", entries=1, oldest_pending_s=2.0)
    otel_metrics.ensure_outbound_gauges()
    otel_metrics.set_outbound_backlog(pending=1, oldest_pending_s=1.0)


def _points(reader: InMemoryMetricReader) -> dict[str, list[dict[str, object]]]:
    data = reader.get_metrics_data()
    assert data is not None
    out: dict[str, list[dict[str, object]]] = {}
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for metric in sm.metrics:
                out[metric.name] = [dict(p.attributes or {}) for p in metric.data.data_points]
    return out


def test_every_label_is_in_the_allowed_set(reader: InMemoryMetricReader) -> None:
    _exercise()
    points = _points(reader)
    assert {"turn_latency_ms", "turn_errors_total", "llm_call_ms", "llm_tokens_total"} <= set(
        points
    )
    for name, attributes in points.items():
        for attrs in attributes:
            keys = set(attrs)
            assert keys <= otel_metrics.ALLOWED_LABELS, (name, keys)
            assert not keys & FORBIDDEN, (name, keys)


def test_turns_and_llm_calls_carry_the_coarse_labels_only(reader: InMemoryMetricReader) -> None:
    _exercise()
    points = _points(reader)
    assert points["turn_latency_ms"] == [{"channel": "meta"}]
    assert points["turn_errors_total"] == [{"stage": "turn"}]
    assert points["llm_call_ms"] == [{"provider": "anthropic"}]


def test_the_resource_carries_nothing_per_task(reader: InMemoryMetricReader) -> None:
    _exercise()
    data = reader.get_metrics_data()
    assert data is not None
    for rm in data.resource_metrics:
        assert set(rm.resource.attributes) <= RESOURCE_KEYS, set(rm.resource.attributes)


def test_the_datadog_exporter_goes_to_eu1_with_its_key_and_in_delta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "datadog_metrics", True)
    monkeypatch.setattr(settings, "datadog_api_key", SecretStr("t099-fake-key"))
    exporter = otel_metrics.datadog_exporter()
    assert exporter is not None
    assert exporter._endpoint == "https://otlp.datadoghq.eu/v1/metrics"
    assert exporter._headers["dd-api-key"] == "t099-fake-key"
    # Datadog descarta en silencio los contadores e histogramas acumulados.
    for kind in (Counter, Histogram, ObservableCounter):
        assert exporter._preferred_temporality[kind] is AggregationTemporality.DELTA


def test_without_its_key_nothing_goes_to_datadog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "datadog_metrics", True)
    monkeypatch.setattr(settings, "datadog_api_key", None)
    assert otel_metrics.datadog_exporter() is None


def test_export_warnings_leave_once_every_five_minutes() -> None:
    clock = [1000.0]
    gate = otel_metrics.EveryFiveMinutes(clock=lambda: clock[0])
    record = logging.LogRecord("otlp", logging.WARNING, __file__, 1, "export failed", None, None)
    assert gate.filter(record) is True
    clock[0] += 299
    assert gate.filter(record) is False
    clock[0] += 2
    assert gate.filter(record) is True


def test_automatic_metrics_keep_only_allowed_labels() -> None:
    """Las métricas de FastAPI y SQLAlchemy no pasan por ``ALLOWED_LABELS``: la
    vista del SDK quita lo demás, como ``http.host``, que manda el cliente
    (revisión de seguridad del 2026-12-09)."""
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader

    from nexus_api.core import otel_metrics

    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader], views=otel_metrics.metric_views())
    counter = provider.get_meter("opentelemetry.instrumentation.fastapi").create_counter(
        "http.server.active_requests"
    )
    counter.add(
        1,
        {
            "http.method": "GET",
            "http.status_code": 200,
            "http.host": "evil.example",
            "http.target": "/v1/tenants/t-123",
            "tenant_id": "t-123",
        },
    )
    data = reader.get_metrics_data()
    assert data is not None
    points = [
        dict(point.attributes or {})
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
        for point in metric.data.data_points
    ]
    assert points == [{"http.method": "GET", "http.status_code": 200}]

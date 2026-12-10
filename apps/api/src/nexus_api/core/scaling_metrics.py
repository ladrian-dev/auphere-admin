"""Las dos métricas del autoescalado, directas a CloudWatch (spec 099, historia 4).

Hasta ahora llegaban por el sidecar ADOT (OTLP → EMF → CloudWatch). Para
retirarlo, el proceso que las mide las publica él mismo con ``PutMetricData``:

- el ``runner`` publica ``queue_oldest_pending_seconds`` por ``stream`` (lo que
  mide el claimer en cada vuelta);
- ``egress`` publica ``outbound_pending_messages``, solo por entorno (lo que mide
  el despachador en cada barrido).

**Espacio propio**, ``Nexus/Scaling``: durante un día conviven con las de ADOT
(espacio ``Nexus``) y se comparan; después, la política y la alarma pasan a leer
estas, y ADOT se retira (criterio 6.4).

**Por entorno** (enmienda del 2026-12-10). Staging y prod comparten cuenta y
región, y ADOT publicaba las dos en las mismas series: cada autoescalado leía
también la cola del otro. Todas llevan la dimensión ``environment``
(``NEXUS_ENVIRONMENT``: ``staging`` o ``production``).

Los valores son los mismos que alimentan los medidores de OTel
(``otel_metrics.queue_lag_snapshot`` y ``outbound_backlog_snapshot``): nada
antes de la primera medición, porque un cero temprano diría «no hay trabajo».
Un fallo nunca lanza y avisa como mucho una vez cada cinco minutos (6.5).
``boto3`` es síncrono: la llamada va en un hilo, fuera del bucle de eventos.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections.abc import Callable
from typing import Any, Literal

import structlog

from nexus_api.core import otel_metrics

log = structlog.get_logger(__name__)

Kind = Literal["queue", "outbound"]

NAMESPACE = "Nexus/Scaling"
QUEUE_METRIC = "queue_oldest_pending_seconds"
OUTBOUND_METRIC = "outbound_pending_messages"
PERIOD_S = 60.0
WARN_EVERY_S = 300.0


def metric_data(kind: Kind) -> list[dict[str, Any]]:
    """Lo que toca publicar ahora; vacío si aún no se ha medido nada."""
    from nexus_api.config import settings

    environment = {"Name": "environment", "Value": settings.environment}
    if kind == "queue":
        return [
            {
                "MetricName": QUEUE_METRIC,
                "Dimensions": [environment, {"Name": "stream", "Value": stream}],
                "Value": float(oldest),
            }
            for stream, (_entries, oldest) in sorted(otel_metrics.queue_lag_snapshot().items())
        ]
    backlog = otel_metrics.outbound_backlog_snapshot()
    if backlog is None:
        return []
    return [
        {"MetricName": OUTBOUND_METRIC, "Dimensions": [environment], "Value": float(backlog[0])}
    ]


def _cloudwatch() -> Any:
    import boto3

    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
    return boto3.client("cloudwatch", region_name=region)


class ScalingPublisher:
    """Publica cada minuto lo que haya medido el proceso."""

    def __init__(
        self,
        kind: Kind,
        *,
        client: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.kind: Kind = kind
        # ``Any``: el cliente de boto3 no tiene tipos; ``None`` hasta el primer uso.
        self._client: Any = client
        self._clock = clock
        self._last_warning: float | None = None

    async def publish_once(self) -> int:
        """Publica y devuelve cuántos puntos salieron. Nunca lanza."""
        data = metric_data(self.kind)
        if not data:
            return 0
        try:
            if self._client is None:
                self._client = await asyncio.to_thread(_cloudwatch)
            await asyncio.to_thread(
                self._client.put_metric_data, Namespace=NAMESPACE, MetricData=data
            )
        except Exception as exc:
            now = self._clock()
            if self._last_warning is None or now - self._last_warning >= WARN_EVERY_S:
                self._last_warning = now
                log.warning("scaling_metrics.publish_failed", kind=self.kind, error=exc)
            return 0
        return len(data)

    async def run(self) -> None:
        while True:
            await self.publish_once()
            await asyncio.sleep(PERIOD_S)


def start_scaling_publisher(kind: Kind) -> asyncio.Task[None] | None:
    """Arranca la publicación si la tarea la pide (``NEXUS_SCALING_METRICS``).

    Solo la piden ``runner`` (``queue``) y ``egress`` (``outbound``) en AWS; en
    desarrollo y en las pruebas no sale nada."""
    from nexus_api.config import settings

    if not settings.scaling_metrics:
        return None
    log.info("scaling_metrics.started", kind=kind, namespace=NAMESPACE)
    return asyncio.create_task(ScalingPublisher(kind).run(), name=f"scaling-metrics-{kind}")


async def stop_scaling_publisher(task: asyncio.Task[None] | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


__all__ = [
    "NAMESPACE",
    "OUTBOUND_METRIC",
    "QUEUE_METRIC",
    "Kind",
    "ScalingPublisher",
    "metric_data",
    "start_scaling_publisher",
    "stop_scaling_publisher",
]

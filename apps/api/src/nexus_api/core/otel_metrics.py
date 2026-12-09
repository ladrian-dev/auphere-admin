"""OTel metrics — the SLIs of Fase 0 (WP-05, plataforma v2).

One module owns every instrument so the metric names, units and label sets
live in exactly one place. Recording helpers are cheap no-ops until
``install_metrics`` runs (the SDK hands out noop instruments), and recording
NEVER raises — instrumentation must not break a turn or a webhook ack.

Instruments (labels):
- ``turn_latency_ms``        histogram (channel)
- ``turn_errors_total``      counter   (stage)
- ``queue_lag_entries``      obs. gauge (stream)
- ``queue_oldest_pending_seconds`` obs. gauge (stream)
- ``outbound_pending_messages``    obs. gauge (sin labels)
- ``outbound_oldest_pending_seconds`` obs. gauge (sin labels)
- ``llm_call_ms``            histogram (provider)
- ``llm_tokens_total``       counter   (type=input|output|cache_read|cache_write, model)
- ``webhook_ack_ms``         histogram (provider)
- ``outbound_delivery_ms``   histogram (provider)
- ``meta_send_failures_total`` counter (code)

``llm_cache_read_ratio`` is deliberately NOT an instrument: it is derived in
the dashboard as ``cache_read / input`` over ``llm_tokens_total``. ``input`` is
``prompt_tokens``, which already includes the cached tokens, so the cache is
not added to the denominator again (bug ``cache-ratio-cuenta-la-cache-dos-veces``).
Deriving it at query time keeps the raw counters usable for cost math too.

**Sin etiquetas por negocio, usuario ni tarea** (spec 099, criterios 5.1 a 5.3;
garantía 6). Las métricas van a Datadog, que es un tercero, y cada combinación
de etiquetas es una serie que se paga. El ``tenant_id`` va en los logs, como
atributo; aquí, solo las claves de :data:`ALLOWED_LABELS`, y la prueba de
aislamiento ``test_099_metrics_carry_no_tenant.py`` mira cada punto que sale.

**Exportación.** Con ``NEXUS_DATADOG_METRICS`` (y su clave), directo a la
entrada OTLP de Datadog EU1, en delta. Si no, como antes: al endpoint de
``OTEL_EXPORTER_OTLP_ENDPOINT`` cuando ``NEXUS_OTEL_ENABLED``.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import structlog
from opentelemetry import metrics as otel_metrics_api

log = structlog.get_logger(__name__)

#: Las únicas claves de etiqueta que una métrica puede llevar. Todas de pocos
#: valores: canal, etapa, proveedor, tipo de token, modelo, código de error,
#: superficie de la API pública y cola.
ALLOWED_LABELS: frozenset[str] = frozenset(
    {"channel", "stage", "provider", "type", "model", "code", "surface", "degraded", "stream"}
)

#: Las etiquetas de las métricas automáticas (FastAPI, SQLAlchemy) que pueden
#: salir además de ``ALLOWED_LABELS``. ``http.host`` y ``http.target`` no: el
#: primero lo manda el cliente y el segundo puede llevar un identificador.
INSTRUMENTATION_LABELS: frozenset[str] = frozenset({"http.method", "http.status_code", "state"})


def metric_views() -> list[Any]:
    """Una vista para todo instrumento: solo salen las etiquetas permitidas.

    Las métricas propias ya solo usan ``ALLOWED_LABELS``; la vista lo hace
    cumplir también a las de las instrumentaciones (revisión de seguridad del
    2026-12-09). ADOT solo declara ``stream``, ``provider`` y ``stage``.
    """
    from opentelemetry.sdk.metrics.view import View

    return [View(instrument_name="*", attribute_keys=set(ALLOWED_LABELS | INSTRUMENTATION_LABELS))]


#: La entrada de métricas OTLP de Datadog EU1 (research R16).
DATADOG_OTLP_METRICS_ENDPOINT = "https://otlp.datadoghq.eu/v1/metrics"

# Los loggers por los que el SDK avisa de una exportación fallida.
_EXPORT_LOGGERS = (
    "opentelemetry.exporter.otlp.proto.http.metric_exporter",
    "opentelemetry.sdk.metrics._internal.export",
)


class EveryFiveMinutes(logging.Filter):
    """Deja pasar un aviso cada cinco minutos como mucho (criterio 5.5).

    Con Datadog caído o la clave rechazada, el exportador avisaría en cada
    intento: una línea por minuto y por tarea, que no dice nada nuevo."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__()
        self._clock = clock
        self._last: float | None = None

    def filter(self, record: logging.LogRecord) -> bool:
        now = self._clock()
        if self._last is not None and now - self._last < 300:
            return False
        self._last = now
        return True


_lock = threading.Lock()
_installed = False
_provider: Any | None = None
_instruments: dict[str, Any] = {}

# Latest backlog measurements per stream, read by the observable-gauge
# callbacks (OTel callbacks are sync; the claimer updates these async).
_queue_lag: dict[str, tuple[int, float]] = {}


def set_queue_lag(stream: str, *, entries: int, oldest_pending_s: float) -> None:
    """Called by the stream claimer on every tick (WP-04 hook)."""
    _queue_lag[stream] = (entries, oldest_pending_s)


def queue_lag_snapshot() -> dict[str, tuple[int, float]]:
    """``stream → (entradas, antigüedad)`` de la última medición (spec 099)."""
    return dict(_queue_lag)


def _lag_entries_callback(_options: Any) -> list[Any]:
    from opentelemetry.metrics import Observation

    return [
        Observation(entries, {"stream": stream})
        for stream, (entries, _oldest) in _queue_lag.items()
    ]


def _lag_oldest_callback(_options: Any) -> list[Any]:
    from opentelemetry.metrics import Observation

    return [
        Observation(oldest, {"stream": stream}) for stream, (_entries, oldest) in _queue_lag.items()
    ]


# Profundidad de la cola de SALIDA (``messages`` pending outbound), medida
# por el sweep del dispatcher de egress. Es una cuenta GLOBAL, no por
# tenant: es la señal de autoescalado del servicio egress (WP-24) y el
# número por tenant ni escala ni cabe como dimensión de CloudWatch.
#
# ``None`` = todavía no se ha medido nada en este proceso; el callback no
# emite observación, que es distinto de emitir un 0. Un 0 falso al arrancar
# le diría al autoescalado "no hay trabajo" antes de mirar la base.
_outbound_backlog: tuple[int, float] | None = None


def set_outbound_backlog(*, pending: int, oldest_pending_s: float) -> None:
    """Called by the outbound dispatcher on every sweep (WP-24 hook)."""
    global _outbound_backlog
    _outbound_backlog = (pending, oldest_pending_s)


def outbound_backlog_snapshot() -> tuple[int, float] | None:
    """``(pendientes, antigüedad)`` de la última medición, o ``None`` (spec 099)."""
    return _outbound_backlog


def _outbound_pending_callback(_options: Any) -> list[Any]:
    from opentelemetry.metrics import Observation

    if _outbound_backlog is None:
        return []
    return [Observation(_outbound_backlog[0])]


def _outbound_oldest_callback(_options: Any) -> list[Any]:
    from opentelemetry.metrics import Observation

    if _outbound_backlog is None:
        return []
    return [Observation(_outbound_backlog[1])]


def datadog_exporter() -> Any | None:
    """El exportador a Datadog EU1, o ``None`` si no toca (apagado o sin clave).

    Delta explícito para contadores e histogramas, sin fiarse de la variable de
    entorno: Datadog descarta en silencio los acumulados (research R16). Los
    medidores (gauges) van como estén; para ellos la temporalidad no importa.
    """
    from nexus_api.config import settings

    if not settings.datadog_metrics or settings.datadog_api_key is None:
        return None
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.sdk.metrics import (
        Counter,
        Histogram,
        ObservableCounter,
        ObservableGauge,
        ObservableUpDownCounter,
        UpDownCounter,
    )
    from opentelemetry.sdk.metrics.export import AggregationTemporality

    delta, cumulative = AggregationTemporality.DELTA, AggregationTemporality.CUMULATIVE
    return OTLPMetricExporter(
        endpoint=DATADOG_OTLP_METRICS_ENDPOINT,
        headers={"dd-api-key": settings.datadog_api_key.get_secret_value()},
        preferred_temporality={
            Counter: delta,
            Histogram: delta,
            ObservableCounter: delta,
            UpDownCounter: cumulative,
            ObservableUpDownCounter: cumulative,
            ObservableGauge: cumulative,
        },
    )


def install_metrics(service_name: str, *, extra_reader: Any | None = None) -> None:
    """Install the global MeterProvider. Exports to Datadog with
    ``NEXUS_DATADOG_METRICS`` (spec 099); otherwise over OTLP/HTTP when
    ``NEXUS_OTEL_ENABLED`` + ``OTEL_EXPORTER_OTLP_ENDPOINT`` are set (same
    contract as tracing); otherwise instruments exist but nothing leaves the
    process. ``extra_reader`` is for tests (InMemoryMetricReader)."""
    global _installed
    import os

    from opentelemetry.sdk.metrics import MeterProvider

    from nexus_api.config import settings
    from nexus_api.core.otel import build_resource

    with _lock:
        if _installed:
            return
        readers = []
        if extra_reader is not None:
            readers.append(extra_reader)
        to_datadog = datadog_exporter()
        if to_datadog is not None:
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

            readers.append(PeriodicExportingMetricReader(to_datadog))
            for name in _EXPORT_LOGGERS:
                logger = logging.getLogger(name)
                if not any(isinstance(f, EveryFiveMinutes) for f in logger.filters):
                    logger.addFilter(EveryFiveMinutes())
        # Además, no en lugar de: hasta T024 el autoescalado y la alarma de la
        # cola leen lo que llega por ADOT. Sin la variable, no sale nada por aquí.
        if settings.otel_enabled and os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
                OTLPMetricExporter,
            )
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

            readers.append(PeriodicExportingMetricReader(OTLPMetricExporter()))
        global _provider
        _provider = MeterProvider(
            resource=build_resource(service_name), metric_readers=readers, views=metric_views()
        )
        # Best-effort global registration; the SDK only honours the FIRST
        # call per process, which is why ``_meter`` below resolves through
        # the module's own reference instead of the global API — reinstalls
        # (tests, dev all-in-one process) keep working.
        with contextlib.suppress(Exception):
            otel_metrics_api.set_meter_provider(_provider)
        _installed = True
        _instruments.clear()
        log.info(
            "otel.metrics_installed",
            service=service_name,
            exporters=len(readers),
            destination="datadog" if to_datadog is not None else "otlp_env",
        )


def _meter() -> Any:
    if _provider is not None:
        return _provider.get_meter("nexus")
    return otel_metrics_api.get_meter("nexus")


def _instrument(name: str, kind: str, *, unit: str = "", description: str = "") -> Any:
    inst = _instruments.get(name)
    if inst is not None:
        return inst
    meter = _meter()
    if kind == "histogram":
        inst = meter.create_histogram(name, unit=unit, description=description)
    elif kind == "counter":
        inst = meter.create_counter(name, unit=unit, description=description)
    else:  # pragma: no cover - guarded by callers
        raise ValueError(kind)
    _instruments[name] = inst
    return inst


def ensure_queue_gauges() -> None:
    """Register the queue-lag observable gauges (idempotent)."""
    if "queue_lag_entries" in _instruments:
        return
    meter = _meter()
    _instruments["queue_lag_entries"] = meter.create_observable_gauge(
        "queue_lag_entries",
        callbacks=[_lag_entries_callback],
        description="Pending entries (PEL) per stream consumer group",
    )
    _instruments["queue_oldest_pending_seconds"] = meter.create_observable_gauge(
        "queue_oldest_pending_seconds",
        callbacks=[_lag_oldest_callback],
        unit="s",
        description="Age of the oldest pending entry per stream",
    )


def ensure_outbound_gauges() -> None:
    """Register the outbound-backlog observable gauges (idempotent).

    Deliberately SIN labels: la política de autoescalado de egress
    (``20-services/autoscaling.tf``) declara la métrica sin dimensiones, y
    el collector ADOT corre con ``NoDimensionRollup`` — un atributo aquí
    crearía una serie que la política nunca encontraría. Cada réplica de
    egress publica la misma cuenta global, por eso la política agrega con
    ``Maximum``.
    """
    if "outbound_pending_messages" in _instruments:
        return
    meter = _meter()
    _instruments["outbound_pending_messages"] = meter.create_observable_gauge(
        "outbound_pending_messages",
        callbacks=[_outbound_pending_callback],
        description="Outbound messages waiting to be sent, across all tenants",
    )
    _instruments["outbound_oldest_pending_seconds"] = meter.create_observable_gauge(
        "outbound_oldest_pending_seconds",
        callbacks=[_outbound_oldest_callback],
        unit="s",
        description="Age of the oldest outbound message still pending",
    )


def record_turn(*, duration_ms: float, channel: str) -> None:
    """Spec 099 (5.1): por canal. El negocio y la intención van en los logs."""
    with contextlib.suppress(Exception):
        _instrument("turn_latency_ms", "histogram", unit="ms").record(
            duration_ms, {"channel": channel}
        )


def record_turn_error(*, stage: str) -> None:
    with contextlib.suppress(Exception):
        _instrument("turn_errors_total", "counter").add(1, {"stage": stage})


def record_llm_call(*, model: str, duration_ms: float, usage: dict[str, int]) -> None:
    """La latencia, por proveedor (spec 099, 5.2: con modelo y papel no se cabe
    en 300 series); los tokens, por tipo y modelo, que es lo que cuesta."""
    from nexus_api.core.llm_call import provider_of

    with contextlib.suppress(Exception):
        _instrument("llm_call_ms", "histogram", unit="ms").record(
            duration_ms, {"provider": provider_of(model) or "unknown"}
        )
        tokens = _instrument("llm_tokens_total", "counter")
        for usage_key, label in (
            ("prompt_tokens", "input"),
            ("completion_tokens", "output"),
            ("cache_read_input_tokens", "cache_read"),
            ("cache_creation_input_tokens", "cache_write"),
        ):
            value = usage.get(usage_key)
            if value:
                tokens.add(value, {"type": label, "model": model})


def record_webhook_ack(*, provider: str, duration_ms: float) -> None:
    with contextlib.suppress(Exception):
        _instrument("webhook_ack_ms", "histogram", unit="ms").record(
            duration_ms, {"provider": provider}
        )


def record_outbound_delivery(*, provider: str, duration_ms: float) -> None:
    with contextlib.suppress(Exception):
        _instrument("outbound_delivery_ms", "histogram", unit="ms").record(
            duration_ms, {"provider": provider}
        )


def record_meta_send_failure(*, code: str) -> None:
    with contextlib.suppress(Exception):
        _instrument("meta_send_failures_total", "counter").add(1, {"code": code})


# ── el Companion (CO-08, §11 de CONTRACT-V2 / §17 de la investigación) ──
#
# Los nombres los FIJA el contrato para que no se renombren a mitad del
# piloto y la serie se parta en dos. Son contadores crudos y las razones se
# derivan en la consulta, igual que ``llm_cache_read_ratio``: guardar el
# ratio perdería los numeradores, que sirven para otras preguntas.
#
# **Sin etiquetas, a propósito.** Ni partner, ni rol, ni ``kind``. La
# campaña de carga WP-15 dejó la lección escrita: una dimensión de más en
# CloudWatch parte la serie y deja ciega la alarma que la usaba. El corte
# por partner sale de ``scripts/companion_pilot_metrics.py``, que es donde
# tiene sentido mirarlo — una vez, al cerrar el piloto.
#
# La razón que MANDA es cancelled/proposed, con objetivo < 15 %: un
# Companion que propone cosas que la gente cancela es peor que no tener
# Companion, porque enseña a desconfiar.

COMPANION_COUNTERS: tuple[str, ...] = (
    "companion.thread.opened",
    "companion.task.completed",
    "companion.hitl.proposed",
    "companion.hitl.cancelled",
    "companion.turn.total",
    "companion.turn.unsupported",
    "companion.verify.total",
    "companion.verify.failed",
)

#: Contadores de **salud operativa**, fuera del contrato del piloto.
#:
#: Van en su propia tupla y no mezclados con los de arriba a propósito. Los del
#: §11 son el vocabulario que se congeló para que las razones del piloto no se
#: renombren a mitad y la serie se parta en dos; ``test_companion_pilot_guarantees``
#: comprueba esa lista por igualdad exacta. Meter aquí una métrica de salud
#: convertiría ese guardián en un test que hay que editar cada vez que se
#: instrumenta algo — y un guardián que se edita por rutina deja de guardar.
COMPANION_OPS_COUNTERS: tuple[str, ...] = (
    # El compare-and-swap que se apaga solo. Cuando la relectura del
    # ``state_hash`` falla, la confirmación **sigue adelante** —es una decisión
    # de disponibilidad: convertir una caída parcial en un bloqueo total de la
    # escritura sería peor, y el 409/422 del router de destino sigue detrás—.
    # Pero eso deja el control anti-deriva desactivado para todo el mundo, y
    # hasta ahora solo lo decía un ``log.warning``, que no despierta a nadie.
    # Un guardarraíl que se apaga solo tiene que hacer ruido al hacerlo.
    "companion.cas.revalidate_failed",
)


#: Histogramas del turno. Contestan la pregunta que los contadores de arriba
#: no pueden: **cuánto cuesta un turno del Companion**.
#:
#: No duplican ``llm_tokens_total``. Aquel cuenta tokens por LLAMADA, con
#: etiqueta de modelo y rol, y sirve para vigilar el proveedor. Estos miden el
#: TURNO completo —la unidad que el partner consume y sobre la que se fija la
#: cuota—, y su distribución es lo que dice si 500.000 tokens al mes son
#: trescientos turnos o son cuatro. Con los contadores solos esa pregunta se
#: responde dividiendo dos series y suponiendo la correlación.
#:
#: Sin etiquetas, por la misma razón que los contadores: WP-15 dejó escrito
#: que una dimensión de más parte la serie en CloudWatch y ciega la alarma que
#: la usaba. El corte por partner sale de ``companion_pilot_metrics.py``.
COMPANION_HISTOGRAMS: dict[str, str] = {
    "companion_turn_tokens": "tokens",
    "companion_turn_cost_usd": "usd",
    "companion_turn_steps": "steps",
}


def record_companion_turn(
    *,
    billable_tokens: int,
    cost_usd: float | None,
    steps: int,
) -> None:
    """Cierra la medición de un turno. Nunca lanza.

    ``cost_usd`` es ``None`` cuando el modelo no está en ``model_profiles`` o
    la fila no trae tarifa: entonces **no se emite**, en vez de emitir cero.
    Un cero aquí sería indistinguible de un turno que de verdad salió gratis, y
    se sumaría en silencio en cualquier panel de margen — el mismo criterio que
    ``usage_records.cost_usd``, que deja NULL antes que mentir.
    """
    with contextlib.suppress(Exception):
        _instrument("companion_turn_tokens", "histogram", unit="tokens").record(billable_tokens)
        _instrument("companion_turn_steps", "histogram", unit="steps").record(steps)
        if cost_usd is not None:
            _instrument("companion_turn_cost_usd", "histogram", unit="usd").record(cost_usd)


def record_companion(name: str, *, value: int = 1) -> None:
    """Suma uno a un contador del Companion. Nunca lanza.

    ``name`` tiene que estar en :data:`COMPANION_COUNTERS`: un nombre suelto
    crearía una serie que ningún panel busca, y el fallo sería silencioso.
    Aquí se registra y se sigue — la instrumentación no tumba un turno.
    """
    if name not in COMPANION_COUNTERS and name not in COMPANION_OPS_COUNTERS:
        # pragma: no cover - error de programación
        log.warning("otel.companion_counter_unknown", counter=name)
        return
    with contextlib.suppress(Exception):
        _instrument(name, "counter").add(value)


def record_rate_limit_rejection(*, surface: str, degraded: bool) -> None:
    """Una petición de partner rechazada por el limitador.

    ``degraded`` distingue el rechazo normal (el partner se pasó de su
    límite) del rechazo con Redis caído, que se atiende con el cubo en
    memoria por réplica. Son la misma métrica con dimensión distinta
    porque el operador quiere ver los dos en el mismo panel: un pico de
    rechazos degradados es una incidencia de infraestructura, no un
    partner portándose mal.
    """
    with contextlib.suppress(Exception):
        _instrument("partner_rate_limit_rejections_total", "counter").add(
            1, {"surface": surface, "degraded": str(degraded).lower()}
        )


def record_rate_limit_degraded(*, surface: str) -> None:
    """El limitador perdió Redis y está corriendo en memoria.

    Se cuenta APARTE de los rechazos: mientras Redis esté caído el
    límite efectivo es por réplica, así que el número real que se está
    aplicando ya no es el configurado. Esta es la señal que debe
    alarmar, y tiene que verse aunque no se rechace ni una petición.
    """
    with contextlib.suppress(Exception):
        _instrument("partner_rate_limit_degraded_total", "counter").add(1, {"surface": surface})


def reset_for_tests() -> None:
    global _installed, _provider, _outbound_backlog
    with _lock:
        _installed = False
        _provider = None
        _instruments.clear()
        _queue_lag.clear()
        _outbound_backlog = None

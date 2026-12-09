from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from nexus_api import __version__
from nexus_api.api import (
    admin,
    app_public,
    console,
    device_bridge,
    messages,
    partners,
    partners_clients,
    qa,
    webhooks,
)
from nexus_api.api import connectors as connectors_public
from nexus_api.api.versioning import deprecation_middleware, mount_versioned
from nexus_api.config import settings
from nexus_api.core import isolation_enforcer, otel, otel_metrics
from nexus_api.core.logging_context import LoggingContextMiddleware
from nexus_api.core.metrics import isolation_event_drainer
from nexus_api.core.qa_checkpointer import close_qa_checkpointer, init_qa_checkpointer
from nexus_api.core.redis_client import close_redis
from nexus_api.db.base import dispose_engine, get_engine
from nexus_api.health import router as health_router
from nexus_api.logging import configure_logging

configure_logging()
log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = get_engine()
    isolation_enforcer.install(engine)
    otel.install(app, engine)
    # WP-05: SLI instruments (exports only when NEXUS_OTEL_ENABLED + endpoint).
    otel_metrics.install_metrics("nexus-api")

    # Block H: drainer that persists ``isolation.*`` events to the
    # ``isolation_events`` table. Best-effort; shutdown signals it to
    # finish the in-flight batch and exits within ``poll_seconds``.
    drainer_stop = asyncio.Event()
    drainer_task = asyncio.create_task(
        isolation_event_drainer(drainer_stop), name="isolation-event-drainer"
    )

    # ADR-021 Fase 1: open the QA Playground's LangGraph checkpointer
    # pool and run setup() once. The checkpointer is shared across all
    # qa.* turns and persists state in the ``langgraph`` schema
    # (migration 0029). If setup() fails we log and continue so the
    # rest of the API stays up — qa endpoints will surface the error
    # on the first call instead of crashing the whole API.
    try:
        await init_qa_checkpointer()
    except Exception:
        log.exception("qa.checkpointer.init_failed")

    # CO-01: cerrar los runs del Companion que quedaron en ``running`` de un
    # proceso que ya no existe. Sin esto, un despliegue a mitad de turno deja
    # el hilo "trabajando" para siempre: el cajón que reconecta espera
    # eventos que nadie va a escribir y el tope mensual no cuenta esos
    # tokens. Best-effort — que la API arranque manda sobre la limpieza.
    try:
        from nexus_api.api.console.companion import reap_stale_runs

        await reap_stale_runs()
    except Exception:
        log.exception("companion.reaper.failed")

    # Spec 047 (T139): the offer and what a hop may run are data
    # (``model_profiles``), not constants. Read them once at start; without the
    # database the boot seed stays, which is today's catalogue. Best-effort.
    try:
        from nexus_api.core import respond_catalog
        from nexus_api.db.base import get_sessionmaker

        async with get_sessionmaker()() as session:
            await respond_catalog.refresh_from_db(session)
    except Exception:
        log.exception("respond_catalog.refresh_failed")

    log.info("api.startup", env=settings.environment, app_version=__version__)
    from nexus_api.services.email import log_delivery_mode

    log_delivery_mode("api")
    try:
        yield
    finally:
        log.info("api.shutdown")
        drainer_stop.set()
        try:
            await asyncio.wait_for(drainer_task, timeout=3.0)
        except (TimeoutError, asyncio.CancelledError):
            drainer_task.cancel()
        await close_qa_checkpointer()
        await close_redis()
        await dispose_engine()


app = FastAPI(
    title="Nexus API",
    version=__version__,
    description="Auphere agent factory backend",
    lifespan=lifespan,
    docs_url="/docs" if settings.is_dev else None,
    redoc_url=None,
)

app.add_middleware(LoggingContextMiddleware)

app.middleware("http")(
    deprecation_middleware(
        deprecation_date=settings.api_v1_deprecation_date,
        sunset_date=settings.api_v1_sunset_date or None,
    )
)


@app.middleware("http")
async def _webhook_ack_timing(request, call_next):  # type: ignore[no-untyped-def]
    """WP-05: ``webhook_ack_ms`` — how long a provider waits for our 200.

    Meta retries (and eventually disables) webhooks that answer slowly, so
    this is the SLI that says whether the webhook stays on the happy path.
    Only measures ``/webhook/*`` to keep the hot path of every other route
    untouched.
    """
    if not request.url.path.startswith("/webhook/"):
        return await call_next(request)
    import time as _time

    started = _time.perf_counter()
    response = await call_next(request)
    provider = request.url.path.removeprefix("/webhook/").split("/")[0] or "unknown"
    otel_metrics.record_webhook_ack(
        provider=provider, duration_ms=(_time.perf_counter() - started) * 1000
    )
    return response


# No CORS layer on purpose: every surface of this API is
# server-to-server (admin token, partner secret key, tenant key or
# webhook signature). Nothing is called from a browser, so allowing an
# origin would only widen the attack surface.
app.include_router(health_router)
app.include_router(admin.router)
# PLAN-CONSOLE-V1: partner console, BFF-only, 60 s EdDSA tokens. Unversioned
# like ``/admin`` — see ``api/console/__init__.py`` for why not ``/v1``.
app.include_router(console.router)
app.include_router(webhooks.router)
app.include_router(connectors_public.router)
app.include_router(qa.router)
app.include_router(device_bridge.router)
# Spec 031: lo público de la app Auphere Customers (canje, renovación, config).
app.include_router(app_public.router)
app.add_exception_handler(device_bridge.DeviceRefused, device_bridge.device_refused_handler)  # type: ignore[arg-type]
# ADR-028 + WP-28: superficie pública de partners (clave secreta,
# servidor a servidor), montada una vez por versión viva. `/v1` está
# congelada y responde con cabeceras de obsolescencia; `/v2` es la
# recomendada. Ver ``api/versioning.py``.
mount_versioned(
    app,
    [
        partners.router,
        partners_clients.router,
        # Envíos salientes directos para claves con tenant (n8n, cron, scripts).
        messages.router,
    ],
)

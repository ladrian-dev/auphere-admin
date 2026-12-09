"""Worker logging configuration.

La cadena es la común de la API y el worker (``nexus_api.core.log_pipeline``,
spec 096): consola en dev, JSON en el resto; versión, objeto ``error``,
seudónimo y red en toda línea, también en las de ``logging`` estándar.

Esta configuración no liga nada por sí misma. El negocio y el canal de un turno
los fija ``tenant_log_scope`` donde empieza el trabajo de cada negocio (el
consumidor, el despachador, cada tarea periódica), sobre
``structlog.contextvars``, así que cualquier logger de cualquier módulo los
hereda sin pasarlos.
"""

from __future__ import annotations

import logging

from nexus_api.config import settings
from nexus_api.core import log_pipeline


def configure_logging() -> None:
    """Idempotent — safe to call from worker ``main`` and from tests."""
    log_pipeline.configure(dev=settings.environment == "dev", level=settings.log_level)
    # A token in a query string ends up in the log line httpx writes at
    # INFO ("HTTP Request: GET https://…?access_token=…"). The Meta client
    # sends it in a header now (2026-09-30), and this keeps httpx quiet
    # unless something is actually wrong.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

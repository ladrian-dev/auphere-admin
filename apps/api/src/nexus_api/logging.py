import logging

from nexus_api.config import settings
from nexus_api.core import log_pipeline
from nexus_api.core.logging_context import RedactAccessLog


def configure_logging() -> None:
    """La cadena común (``core/log_pipeline.py``, spec 096) y los ajustes de la API."""
    log_pipeline.configure(dev=settings.environment == "dev", level=settings.log_level)
    # A token in a query string ends up in the log line httpx writes at
    # INFO ("HTTP Request: GET https://…?access_token=…"). The Meta client
    # sends it in a header now (2026-09-30), and this keeps httpx quiet
    # unless something is actually wrong.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # Spec 052 (CE-005): abrir un enlace con token no lo deja en el registro.
    access = logging.getLogger("uvicorn.access")
    # Spec 096 (3.5): la línea de cada petición es ``http.request``; la de acceso
    # de uvicorn se apaga en el arranque (``--no-access-log``), y esto la calla
    # si alguien arranca sin el flag.
    access.setLevel(logging.WARNING)
    if not any(isinstance(f, RedactAccessLog) for f in access.filters):
        access.addFilter(RedactAccessLog())

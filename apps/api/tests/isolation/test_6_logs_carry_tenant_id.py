"""Garantía 6 — Log + trace tagging.

Once a request resolves a tenant, structlog binds tenant_id; every subsequent
log call within the request carries it. structlog's ConsoleRenderer (dev) and
JSONRenderer (prod) both pull from contextvars via the merge_contextvars
processor.
"""

from __future__ import annotations

import io
import uuid
from datetime import timedelta

import pytest
import structlog

from nexus_api.core.logging_context import bind_tenant

pytestmark = [pytest.mark.isolation]


@pytest.fixture(autouse=True)
def _restore_structlog_config():
    """Devolver structlog EXACTAMENTE como estaba, no a la config de prod.

    Estos tests reconfiguran structlog para leer su salida. La versión
    anterior restauraba llamando a ``configure_logging()``, que impone la
    configuración de producción — y con ella
    ``cache_logger_on_first_use=True`` — al resto del proceso. A partir de
    ahí, ``structlog.testing.capture_logs()`` de cualquier test posterior
    no intercepta nada (el logger ya está cacheado en su proxy) y el test
    ve una lista vacía: eso hacía fallar
    ``test_direct_message_log_trail`` cuando CI corre aislamiento e
    integración en el MISMO proceso, que es lo que hace.
    """
    saved = structlog.get_config()
    try:
        yield
    finally:
        structlog.contextvars.clear_contextvars()
        structlog.configure(**saved)


def _fresh_capture():
    """Reconfigure structlog to write into a StringIO and return it.

    We rebuild the configuration from scratch (cache_logger_on_first_use is
    OFF here) so each test gets a clean buffer.
    """
    buffer = io.StringIO()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(10),
        logger_factory=structlog.PrintLoggerFactory(file=buffer),
        cache_logger_on_first_use=False,
    )
    return buffer


def _restore_default_logging():
    """No-op: la restauración la hace el fixture ``_restore_structlog_config``,
    que devuelve la configuración previa en vez de imponer la de producción.
    Se conserva la llamada en los ``finally`` para no tocar la forma de los
    tests."""


def test_bind_tenant_attaches_to_log_records():
    structlog.contextvars.clear_contextvars()
    buffer = _fresh_capture()
    try:
        tid = uuid.uuid4()
        bind_tenant(tid, channel_id=uuid.uuid4())
        log = structlog.get_logger()
        log.info("test.event", foo="bar")
        output = buffer.getvalue()
        assert "tenant_id" in output
        assert str(tid) in output
        assert "channel_id" in output
    finally:
        structlog.contextvars.clear_contextvars()
        _restore_default_logging()


def test_bind_tenant_with_no_tenant_is_noop():
    structlog.contextvars.clear_contextvars()
    buffer = _fresh_capture()
    try:
        bind_tenant(None)
        log = structlog.get_logger()
        log.info("test.no_tenant")
        output = buffer.getvalue()
        assert "tenant_id" not in output
    finally:
        structlog.contextvars.clear_contextvars()
        _restore_default_logging()


def test_distinct_tenants_log_distinct_ids():
    """Repeated bind_tenant calls update the binding (last writer wins per request)."""
    structlog.contextvars.clear_contextvars()
    buffer = _fresh_capture()
    try:
        a = uuid.uuid4()
        b = uuid.uuid4()
        bind_tenant(a)
        log = structlog.get_logger()
        log.info("event_a")
        structlog.contextvars.clear_contextvars()
        bind_tenant(b)
        log.info("event_b")
        output = buffer.getvalue()
        a_line = next(line for line in output.splitlines() if "event_a" in line)
        b_line = next(line for line in output.splitlines() if "event_b" in line)
        assert str(a) in a_line
        assert str(b) in b_line
        assert str(b) not in a_line
        assert str(a) not in b_line
    finally:
        structlog.contextvars.clear_contextvars()
        _restore_default_logging()


# ── spec 091 (T010): el aviso que se salta se registra con su negocio ───────


@pytest.fixture
async def _salon(db_session, console_world):
    from tests.conftest import make_reservas

    w = console_world["a"]
    return await make_reservas(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])


@pytest.mark.integration
async def test_a_skipped_notice_logs_its_tenant_and_nothing_personal(_salon):
    """``request_confirmations`` que salta un aviso emite ``reservas.notice.skipped``
    con ``tenant_id`` (garantía 6) y sin teléfono, nombre ni texto del cliente.

    El archivo no barre todos los eventos de un módulo: es un caso nuevo, no un
    barrido que incluya ``reservations/automation.py``."""
    import sqlalchemy as sa
    from structlog.testing import capture_logs

    from nexus_api.db.models import Reservation
    from nexus_api.services.reservations import automation, core
    from tests.conftest import future_day
    from tests.integration.reservas._worker import PHONE, book, local, scoped

    tid = _salon["tenant_id"]
    day = future_day(3)
    rid = await book(
        tid,
        day=day,
        at="16:00",
        name="Ximena Quispe",
        staff=_salon["marcos"],
        service=_salon["corte"],
    )
    start = local(day, "16:00")
    # Hecha 10 h antes de la cita: el primer aviso (24 h antes) ya no cabe.
    async with scoped(tid) as s:
        await s.execute(
            sa.update(Reservation)
            .where(Reservation.id == rid)
            .values(created_at=start - timedelta(hours=10))
        )
    now = start - timedelta(hours=9)

    structlog.contextvars.clear_contextvars()
    with capture_logs() as logs:
        async with scoped(tid) as s:
            ctx = await core.load_ctx(s, tid)
            assert ctx is not None
            await automation.request_confirmations(s, ctx, now)

    skipped = [e for e in logs if e["event"] == "reservas.notice.skipped"]
    assert skipped, logs
    for entry in skipped:
        assert entry["tenant_id"] == str(tid)
        assert entry["reservation_id"] == str(rid)
        assert entry["why"] == "booked_after"
        flat = repr(entry)
        assert PHONE not in flat and PHONE.lstrip("+") not in flat
        assert "Ximena" not in flat and "Quispe" not in flat
        assert "Te esperamos" not in flat

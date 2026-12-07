"""La cadena común de logs de la API y del worker (spec 096).

La llaman las dos ``configure_logging()``. Toda línea —de structlog o de
``logging`` estándar— pasa por los mismos pasos::

    merge_contextvars → add_log_level → TimeStamper → add_version
      → error_fields → coerce_values → pseudonymize → mask_identifiers
      → JSON (consola en dev)

El contrato de lo que sale es ``specs/096-logs-limpios/contracts/log-record.md``
y la guía para quien escribe logs, ``docs/logs.md``.

**Zona sin texto** (criterio 4.4). Mientras se ejecuta una herramienta, se
validan sus argumentos o se llama a un modelo, el texto de un error puede ser
el del cliente final: dentro de ``no_text_zone()`` los errores salen sin
mensaje y con la traza reducida a marcos y tipos. La excepción que sale de la
zona queda marcada, y cualquier log posterior que la registre —o registre otra
que la encadene— la trata igual.
"""

from __future__ import annotations

import io
import json
import logging
import os
import sys
import traceback
import weakref
from collections import OrderedDict
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from types import TracebackType
from typing import Any, TextIO

import structlog
from structlog.types import EventDict, Processor, WrappedLogger

# ── zona sin texto ──────────────────────────────────────────────────────────

#: Profundidad, no un booleano con su ``Token``: un flujo de Companion abre la
#: zona dentro de un generador asíncrono, que comparte el contexto de quien lo
#: consume, así que sus entradas y salidas se intercalan con las de fuera. Un
#: contador lo aguanta; ``reset(token)`` no.
_NO_TEXT: ContextVar[int] = ContextVar("nexus_no_text_zone", default=0)

#: Excepciones marcadas que no admiten atributos nuevos (una dataclass
#: congelada, por ejemplo). Las que tampoco admiten referencias débiles van a
#: ``_MARKED_IDS``, acotado: un ``id`` reutilizado solo quita texto de más.
_MARKED: weakref.WeakSet[BaseException] = weakref.WeakSet()
_MARKED_IDS: OrderedDict[int, None] = OrderedDict()
_MARKED_IDS_MAX = 1024
_MARK = "_nexus_no_text"


def in_no_text_zone() -> bool:
    return _NO_TEXT.get() > 0


def mark_no_text(exc: BaseException) -> None:
    """Marca ``exc`` para que ningún log posterior escriba su texto."""
    try:
        setattr(exc, _MARK, True)
        return
    except Exception:  # dataclass congelada, ``__slots__``…
        pass
    try:
        _MARKED.add(exc)
        return
    except TypeError:
        pass
    _MARKED_IDS[id(exc)] = None
    while len(_MARKED_IDS) > _MARKED_IDS_MAX:
        _MARKED_IDS.popitem(last=False)


def _is_marked(exc: BaseException) -> bool:
    if getattr(exc, _MARK, False) is True:
        return True
    try:
        if exc in _MARKED:
            return True
    except TypeError:
        pass
    return id(exc) in _MARKED_IDS


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """``exc`` y todo lo que encadena (``__cause__``, ``__context__``)."""
    seen: set[int] = set()
    pending: list[BaseException | None] = [exc]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        pending += [current.__cause__, current.__context__]


def chain_is_marked(exc: BaseException) -> bool:
    return any(_is_marked(e) for e in _chain(exc))


class _NoTextZone:
    """Una clase y no ``@contextmanager``: ``contextlib`` reasigna
    ``__traceback__`` a la excepción que sale, y una dataclass congelada lo
    rechaza; la zona cambiaría el tipo del error."""

    __slots__ = ()

    def __enter__(self) -> None:
        _NO_TEXT.set(_NO_TEXT.get() + 1)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        _NO_TEXT.set(max(_NO_TEXT.get() - 1, 0))
        if exc is not None:
            mark_no_text(exc)


def no_text_zone() -> _NoTextZone:
    """Mientras dura, los errores se registran sin texto (criterio 4.4)."""
    return _NoTextZone()


# ── los pasos ───────────────────────────────────────────────────────────────

_VERSION: list[str] = ["unknown"]


def add_version(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """``version``: el commit de la imagen (``NEXUS_GIT_SHA``), o ``unknown``."""
    event_dict["version"] = _VERSION[0]
    return event_dict


def _kind(exc_type: type[BaseException]) -> str:
    if exc_type.__module__ == "builtins":
        return exc_type.__qualname__
    return f"{exc_type.__module__}.{exc_type.__qualname__}"


def _skeleton(exc: BaseException) -> str:
    """La traza con sus marcos y tipos, sin ningún mensaje."""
    out: list[str] = []
    seen: set[int] = set()

    def walk(e: BaseException) -> None:
        if id(e) in seen:
            return
        seen.add(id(e))
        if e.__cause__ is not None:
            walk(e.__cause__)
            out.append("\nThe above exception was the direct cause of the following exception:\n\n")
        elif e.__context__ is not None and not e.__suppress_context__:
            walk(e.__context__)
            out.append("\nDuring handling of the above exception, another exception occurred:\n\n")
        if e.__traceback__ is not None:
            # Sin las líneas de código: un literal del ``raise`` también es texto.
            out.append("Traceback (most recent call last):\n")
            for frame, lineno in traceback.walk_tb(e.__traceback__):
                code = frame.f_code
                out.append(f'  File "{code.co_filename}", line {lineno}, in {code.co_name}\n')
        out.append(_kind(type(e)) + "\n")

    walk(exc)
    return "".join(out)


def _live_exception(value: Any) -> BaseException | None:
    """La excepción de ``exc_info``: ``True``, una tupla o la excepción."""
    if isinstance(value, BaseException):
        return value
    if isinstance(value, tuple) and len(value) == 3 and isinstance(value[1], BaseException):
        return value[1]
    if value is True:
        return sys.exc_info()[1]
    return None


def error_fields(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """El objeto ``error`` (contrato §2). Sustituye a ``format_exc_info``."""
    live = _live_exception(event_dict.pop("exc_info", None))
    given = event_dict.pop("error", None)
    kind_arg = event_dict.pop("error_kind", None)
    code = event_dict.pop("error_code", None)
    if live is None and given is None and kind_arg is None and code is None:
        return event_dict

    exc = live if live is not None else given if isinstance(given, BaseException) else None
    no_text = in_no_text_zone() or (exc is not None and chain_is_marked(exc))

    if exc is not None:
        kind = _kind(type(exc))
    elif kind_arg is not None:
        kind = str(kind_arg)
    else:
        kind = str(event_dict.get("event", ""))

    if no_text:
        message = ""
    elif given is not None and not isinstance(given, BaseException):
        message = str(given)
    elif exc is not None:
        message = str(exc)
    else:
        message = ""

    if live is None:
        stack = ""
    elif no_text:
        stack = _skeleton(live)
    else:
        stack = "".join(traceback.format_exception(type(live), live, live.__traceback__))

    error: dict[str, Any] = {"kind": kind, "message": message, "stack": stack}
    if code is not None:
        error["code"] = str(code)
    event_dict["error"] = error
    return event_dict


_META_KEYS = frozenset({"_record", "_from_structlog"})


def _coerce(value: Any, no_text: bool) -> Any:
    if value is None or isinstance(value, str | bool | int | float):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _coerce(v, no_text) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_coerce(v, no_text) for v in value]
    if isinstance(value, BaseException) and (no_text or chain_is_marked(value)):
        return _kind(type(value))
    return str(value)


def coerce_values(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """A texto todo lo que no sea JSON nativo, antes del seudónimo y de la red
    (research R1); un ``Decimal``, a número."""
    no_text = in_no_text_zone()
    for key, value in event_dict.items():
        if key not in _META_KEYS:
            event_dict[key] = _coerce(value, no_text)
    return event_dict


def pseudonymize(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """Los campos del cliente final por su nombre. Lo llena la Historia 1."""
    return event_dict


def mask_identifiers(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """La red sobre todo texto. La llena la Historia 1."""
    return event_dict


def _shared_chain() -> list[Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        add_version,
        error_fields,
        coerce_values,
        pseudonymize,
        mask_identifiers,
    ]


# ── montaje ─────────────────────────────────────────────────────────────────


class _NexusHandler(logging.StreamHandler[TextIO]):
    """El manejador raíz de la cadena; se reconoce para no duplicarlo."""


def _level(level: int | str) -> int:
    if isinstance(level, int):
        return level
    return getattr(logging, level.upper(), logging.INFO)


def configure(*, dev: bool, level: int | str = "INFO", stream: TextIO | None = None) -> None:
    """Monta la cadena para structlog y para ``logging`` estándar. Idempotente.

    ``cache_logger_on_first_use`` va apagado: un logger de módulo cacheado se
    queda con la configuración del momento, y la cadena que leen las pruebas
    (``capture_rendered``) no le llegaría. Montar el logger en cada llamada
    cuesta un par de microsegundos.
    """
    out = stream if stream is not None else sys.stdout
    numeric = _level(level)
    _VERSION[0] = os.environ.get("NEXUS_GIT_SHA") or "unknown"

    renderer: Processor = (
        structlog.dev.ConsoleRenderer() if dev else structlog.processors.JSONRenderer()
    )
    structlog.configure(
        processors=[*_shared_chain(), renderer],
        wrapper_class=structlog.make_filtering_bound_logger(numeric),
        logger_factory=structlog.PrintLoggerFactory(file=out),
        cache_logger_on_first_use=False,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
        foreign_pre_chain=[
            structlog.stdlib.add_logger_name,
            structlog.stdlib.ExtraAdder(),
            *_shared_chain(),
        ],
    )
    handler = _NexusHandler(out)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    for old in [h for h in root.handlers if isinstance(h, _NexusHandler)]:
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(numeric)
    # uvicorn monta sus propios manejadores, que no propagan: sin esto, sus
    # líneas se saltarían la cadena.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv = logging.getLogger(name)
        uv.handlers.clear()
        uv.propagate = True


# ── para las pruebas ────────────────────────────────────────────────────────


@dataclass
class Rendered:
    """Lo que la cadena real escribió mientras duró ``capture_rendered``."""

    buffer: io.StringIO = field(default_factory=io.StringIO)

    @property
    def text(self) -> str:
        return self.buffer.getvalue()

    @property
    def lines(self) -> list[dict[str, Any]]:
        return [json.loads(raw) for raw in self.text.splitlines() if raw.strip()]


@contextmanager
def capture_rendered(level: int | str = logging.DEBUG) -> Generator[Rendered]:
    """Monta la cadena real, en JSON, sobre un búfer, y deja leer sus líneas.

    Al salir restaura **exactamente** la configuración anterior de structlog y
    de los manejadores del logger raíz: un test que dejara la de prod puesta
    rompería los ``capture_logs()`` de los tests que vinieran detrás (el porqué,
    en el fixture de ``tests/isolation/test_6_logs_carry_tenant_id.py``).
    """
    saved = structlog.get_config()
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    uv_saved = {
        name: (list(logging.getLogger(name).handlers), logging.getLogger(name).propagate)
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access")
    }
    saved_version = _VERSION[0]
    rendered = Rendered()
    configure(dev=False, level=level, stream=rendered.buffer)
    try:
        yield rendered
    finally:
        structlog.configure(**saved)
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
        for name, (handlers, propagate) in uv_saved.items():
            uv = logging.getLogger(name)
            uv.handlers[:] = handlers
            uv.propagate = propagate
        _VERSION[0] = saved_version


__all__ = [
    "Rendered",
    "capture_rendered",
    "chain_is_marked",
    "configure",
    "in_no_text_zone",
    "mark_no_text",
    "no_text_zone",
]

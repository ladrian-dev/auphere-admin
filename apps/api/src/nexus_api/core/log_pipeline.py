"""La cadena común de logs de la API y del worker (spec 096).

La llaman las dos ``configure_logging()``. Toda línea —de structlog o de
``logging`` estándar— pasa por los mismos pasos::

    merge_contextvars → add_log_level → TimeStamper → add_version
      → error_fields → coerce_values → strip_url_secrets → pseudonymize
      → mask_identifiers → JSON (consola en dev)

Los avisos de ``warnings`` también entran (``logging.captureWarnings``): salen
con ``logger = "py.warnings"`` (spec 099, criterio 2.1).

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

import hashlib
import hmac
import io
import json
import logging
import os
import re
import sys
import traceback
import warnings
import weakref
from collections import OrderedDict
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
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


# Clases de SQLSTATE cuyo mensaje no repite valores de una fila, y que se
# registran tal cual: conexión (08), autorización (28: el filtro de prod busca
# ``password authentication failed``, research R8), transacción (40), recursos
# (53), intervención del operador (57) y sistema (58).
_DB_TEXT_KEPT = frozenset({"08", "28", "40", "53", "57", "58"})
_DB_NAMED = ("constraint_name", "table_name", "column_name")


def _database_summary(exc: BaseException) -> str | None:
    """Lo que se dice de un error de Postgres que puede repetir la fila.

    ``hide_parameters`` oculta los parámetros, pero Postgres repite el valor
    rechazado en su propio mensaje (``DETAIL: Key (phone)=(…)``, ``Failing row
    contains (…)``, ``invalid input syntax for type uuid: "…"``), y SQLAlchemy
    lo copia. Si algo de la cadena trae un ``sqlstate`` de otra clase que las de
    ``_DB_TEXT_KEPT``, se queda lo que el driver da con nombre: su tipo, el
    ``sqlstate``, la restricción, la tabla y la columna. ``None`` si no.
    """
    sqlstate: str | None = None
    driver: BaseException | None = None
    named: dict[str, str] = {}
    for e in _chain(exc):
        state = getattr(e, "sqlstate", None)
        if not isinstance(state, str) or not state:
            continue
        if state[:2] in _DB_TEXT_KEPT:
            return None
        sqlstate = sqlstate or state
        if driver is None or not type(e).__module__.startswith("sqlalchemy"):
            driver = e
        for attr in _DB_NAMED:
            value = getattr(e, attr, None)
            if isinstance(value, str) and value and attr not in named:
                named[attr] = value
    if driver is None:
        return None
    parts = [_kind(type(driver)), f"sqlstate={sqlstate}"]
    parts += [f"{attr.removesuffix('_name')}={named[attr]}" for attr in _DB_NAMED if attr in named]
    return " ".join(parts)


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
    database = None if exc is None or no_text else _database_summary(exc)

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
    elif database is not None:
        message = database
    elif exc is not None:
        message = str(exc)
    else:
        message = ""

    if live is None:
        stack = ""
    elif no_text or database is not None:
        # ``exc`` es ``live`` cuando hay una viva: el resumen ya es el suyo.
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
    if isinstance(value, BaseException) and (
        no_text or chain_is_marked(value) or _database_summary(value) is not None
    ):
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


# ── las URL (spec 099, criterio 2.2) ────────────────────────────────────────

# Un esquema, las credenciales opcionales (``usuario:clave@``), el host y la
# ruta, y la consulta o el fragmento. Las URL de los medios de Meta llevan la
# firma en la consulta (``oh``, ``oe``) y abren el fichero del cliente final;
# un error de ``httpx`` cita la URL entera; una cadena de conexión lleva la
# contraseña. Queda el host y la ruta; la consulta se cambia por ``?…``.
_URL = re.compile(
    r"(?P<scheme>\b[a-zA-Z][a-zA-Z0-9+.\-]*://)"
    r"(?:[^\s\"'<>]*@)?"
    r"(?P<rest>[^\s?#\"'<>]*)"
    r"(?P<tail>[?#][^\s\"'<>]*)?"
)


def _strip_url(match: re.Match[str]) -> str:
    return match.group("scheme") + match.group("rest") + ("?…" if match.group("tail") else "")


def redact_url(text: str) -> str:
    """El texto con cada URL sin credenciales, consulta ni fragmento."""
    return _URL.sub(_strip_url, text) if "://" in text else text


def _strip(value: Any) -> Any:
    if isinstance(value, str):
        return redact_url(value)
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def strip_url_secrets(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """Detrás de ``coerce_values``, que ya ha pasado a texto los objetos (una
    ``httpx.URL``, una excepción), y en todos los campos, ``event`` incluido."""
    for key, value in event_dict.items():
        if key not in _META_KEYS:
            event_dict[key] = _strip(value)
    return event_dict


# ── el seudónimo (contrato §4, ``data-model.md`` §1 y §2) ───────────────────

#: Los campos que llevan el identificador del cliente final: el valor entero se
#: sustituye por su seudónimo, y si es una lista, cada elemento. Copia literal
#: de la tabla de ``data-model.md`` §1 (una prueba las compara).
PSEUDONYM_FIELDS: frozenset[str] = frozenset(
    {
        "recipient",
        "to",
        "phone",
        "owner_phone",
        "wamid",
        "provider_message_id",
        "prior_provider_message_id",
        "mid",
        "provider_conversation_id",
        "external_customer_id",
        "user_id",
        "wa_id",
        "psid",
        "igsid",
        "open_id",
        "sender_id",
        "customer_identifier",
    }
)

#: Los campos en los que la red no entra: del negocio, técnicos y códigos.
#: Copia literal de la tabla de ``data-model.md`` §2. ``error.code`` es una
#: ruta: el campo ``code`` dentro del objeto ``error``. ``event`` no está: en
#: ``logging`` estándar es el mensaje formateado.
EXEMPT_FIELDS: frozenset[str] = frozenset(
    {
        # del negocio en Meta y TikTok
        "waba_id",
        "phone_number_id",
        "tenant_phone_number_id",
        "connected_phone_number_id",
        "business_id",
        "identifier",
        "identifiers",
        "chosen_identifier",
        "provider_identifier",
        "display_phone",
        "from_phone",
        "channel_phone",
        "account_id",
        "catalog_id",
        "media_id",
        # técnicos
        "timestamp",
        "version",
        "level",
        "logger",
        "request_id",
        "trace_id",
        "fbtrace_id",
        "entry_id",
        "new_entry_id",
        "tenant_id",
        "channel_id",
        "conversation_id",
        "message_id",
        "turn_id",
        "job_id",
        "agent_id",
        "partner_id",
        # códigos
        "code",
        "error_code",
        "meta_code",
        "subcode",
        "error.code",
    }
)

#: La clave del HMAC, fijada por ``configure()``. Sin configurar, la de
#: ``Settings`` en el momento de la primera llamada.
_KEY: list[bytes | None] = [None]

#: Un teléfono escrito como tal: solo dígitos, ``+``, espacios, guiones,
#: puntos y paréntesis. Se normaliza a sus dígitos; todo lo demás (un BSUID,
#: un ``wamid``, un identificador de Instagram) entra tal cual.
_PHONE_LIKE = re.compile(r"\+?[\d\s().-]{8,}")
#: Lo que va detrás de ``:user:`` en un ``thread_id``.
_THREAD_USER = re.compile(r"(:user:)([A-Za-z0-9.+@_-]+)")
#: La red (contrato §4.3): 8 a 20 dígitos, con ``+`` o el prefijo de país de un
#: BSUID delante o sin nada, que no estén pegados a una letra, a otro dígito,
#: a ``-`` ni a ``_``.
_DIGIT_RUN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:(?P<bsuid>[A-Z]{2}\.\d{8,20})|\+?(?P<digits>\d{8,20}))(?![A-Za-z0-9_-])"
)
#: El identificador de un mensaje de WhatsApp: lleva el número en base64.
_WAMID = re.compile(r"wamid\.[A-Za-z0-9+/=_-]+")
_PSEUDONYM_VALUE = re.compile(r"p_[0-9a-f]{16}")


def _key() -> bytes:
    key = _KEY[0]
    if key is None:
        from nexus_api.config import get_settings

        key = get_settings().log_pseudonym_key.encode()
        _KEY[0] = key
    return key


@lru_cache(maxsize=8192)
def _hmac(key: bytes, normalized: str) -> str:
    return "p_" + hmac.new(key, normalized.encode(), hashlib.sha256).hexdigest()[:16]


def _normalize(value: str) -> str:
    stripped = value.strip()
    if _PHONE_LIKE.fullmatch(stripped):
        return re.sub(r"\D", "", stripped)
    return stripped


def pseudonym(value: str) -> str:
    """``p_`` y 16 hexadecimales: el HMAC-SHA256 del identificador normalizado.

    El teléfono, a sus dígitos; un BSUID, un ``wamid`` o un identificador de
    Instagram, Messenger o TikTok, tal cual. Un valor que ya es un seudónimo
    se queda como está."""
    if _PSEUDONYM_VALUE.fullmatch(value):
        return value
    return _hmac(_key(), _normalize(value))


def _thread_user(match: re.Match[str]) -> str:
    ident = match.group(2)
    tail = ""
    while ident.endswith("."):
        ident, tail = ident[:-1], tail + "."
    if not ident:
        return match.group(0)
    return match.group(1) + pseudonym(ident) + tail


def _digit_run(match: re.Match[str]) -> str:
    bsuid = match.group("bsuid")
    return _hmac(_key(), bsuid if bsuid else match.group("digits"))


def _mask_text(text: str) -> str:
    """Las tres reglas de texto: ``:user:`` de un ``thread_id``, el ``wamid``
    entero y la red de dígitos. En ese orden: lo que ya es un seudónimo no lo
    vuelve a tocar la red (va pegado a ``_``)."""
    text = _THREAD_USER.sub(_thread_user, text)
    text = _WAMID.sub(lambda m: _hmac(_key(), m.group(0)), text)
    return _DIGIT_RUN.sub(_digit_run, text)


def _pseudonym_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str | int | float):
        return pseudonym(str(value))
    if isinstance(value, list):
        return [_pseudonym_value(v) for v in value]
    return value


def _mask(value: Any, path: str) -> Any:
    if isinstance(value, str):
        return _mask_text(value)
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            sub = f"{path}.{k}"
            if sub in EXEMPT_FIELDS:
                out[k] = v
            elif k in PSEUDONYM_FIELDS:
                out[k] = _pseudonym_value(v)
            else:
                out[k] = _mask(v, sub)
        return out
    if isinstance(value, list):
        return [_mask(v, path) for v in value]
    return value


def pseudonymize(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """Los campos del cliente final, por su nombre (contrato §4.1)."""
    for key in PSEUDONYM_FIELDS.intersection(event_dict):
        event_dict[key] = _pseudonym_value(event_dict[key])
    return event_dict


def mask_identifiers(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """La red sobre todo texto que no esté exento (contrato §4.2 a §4.4), también
    dentro de ``error``, listas y diccionarios anidados. Los números no se
    tocan: no son texto."""
    for key, value in event_dict.items():
        if key in _META_KEYS or key in EXEMPT_FIELDS or key in PSEUDONYM_FIELDS:
            continue
        event_dict[key] = _mask(value, key)
    return event_dict


def _shared_chain() -> list[Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        add_version,
        error_fields,
        coerce_values,
        strip_url_secrets,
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


def configure(
    *,
    dev: bool,
    level: int | str = "INFO",
    stream: TextIO | None = None,
    pseudonym_key: str | None = None,
) -> None:
    """Monta la cadena para structlog y para ``logging`` estándar. Idempotente.

    ``cache_logger_on_first_use`` va apagado: un logger de módulo cacheado se
    queda con la configuración del momento, y la cadena que leen las pruebas
    (``capture_rendered``) no le llegaría. Montar el logger en cada llamada
    cuesta un par de microsegundos.
    """
    out = stream if stream is not None else sys.stdout
    numeric = _level(level)
    _VERSION[0] = os.environ.get("NEXUS_GIT_SHA") or "unknown"
    # La clave se lee una vez, aquí. Sin pasarla, la de ``Settings``.
    if pseudonym_key is None:
        from nexus_api.config import get_settings

        pseudonym_key = get_settings().log_pseudonym_key
    _KEY[0] = pseudonym_key.encode()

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
    # Spec 099 (2.1): un ``warnings.warn`` de una librería saldría a stderr sin
    # formato; así entra en la cadena por el logger ``py.warnings``.
    # Apagar y encender: ``captureWarnings(True)`` no hace nada si ya se llamó,
    # aunque alguien haya devuelto después ``showwarning`` a su sitio (pytest al
    # cerrar cada prueba). Así queda puesto siempre que se configura.
    logging.captureWarnings(False)
    logging.captureWarnings(True)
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
def capture_rendered(
    level: int | str = logging.DEBUG, *, pseudonym_key: str | None = None
) -> Generator[Rendered]:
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
    saved_key = _KEY[0]
    saved_showwarning = warnings.showwarning
    warnings_were_captured = logging._warnings_showwarning is not None  # type: ignore[attr-defined]
    rendered = Rendered()
    configure(dev=False, level=level, stream=rendered.buffer, pseudonym_key=pseudonym_key)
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
        _KEY[0] = saved_key
        if not warnings_were_captured:
            logging.captureWarnings(False)
        warnings.showwarning = saved_showwarning


__all__ = [
    "EXEMPT_FIELDS",
    "PSEUDONYM_FIELDS",
    "Rendered",
    "capture_rendered",
    "chain_is_marked",
    "configure",
    "in_no_text_zone",
    "mark_no_text",
    "no_text_zone",
    "pseudonym",
    "redact_url",
    "strip_url_secrets",
]

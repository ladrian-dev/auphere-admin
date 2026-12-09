"""La cadena común de logs (spec 096, ``contracts/log-record.md``).

Todas las pruebas leen la **salida renderizada** de la cadena real
(``capture_rendered``), nunca ``structlog.testing.capture_logs()``, que
sustituye la cadena y aprobaría aunque no hiciera nada (research R9).
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import io
import logging
import re
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import sqlalchemy.exc as sa_exc
import structlog
from pydantic import BaseModel

from nexus_api.core import log_pipeline
from nexus_api.core.log_pipeline import capture_rendered, no_text_zone, pseudonym

SECRET = "palabra-del-cliente"


def _boom(message: str = SECRET) -> None:
    raise ValueError(message)


# ── campos de toda línea (§1) ───────────────────────────────────────────────


def test_every_line_has_event_level_timestamp_and_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_GIT_SHA", "abc1234")
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event", count=3)
    line = out.lines[-1]
    assert line["event"] == "demo.event"
    assert line["level"] == "info"
    assert line["timestamp"].endswith("Z")
    assert line["version"] == "abc1234"
    assert line["count"] == 3


def test_version_is_unknown_without_the_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_GIT_SHA", raising=False)
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event")
    assert out.lines[-1]["version"] == "unknown"


def test_context_vars_reach_the_line() -> None:
    tenant = str(uuid.uuid4())
    with capture_rendered() as out, structlog.contextvars.bound_contextvars(tenant_id=tenant):
        structlog.get_logger().info("demo.event")
    assert out.lines[-1]["tenant_id"] == tenant


# ── el objeto error (§2) ────────────────────────────────────────────────────


def test_exc_info_gives_kind_message_and_full_stack() -> None:
    with capture_rendered() as out:
        try:
            _boom("algo falló")
        except ValueError:
            structlog.get_logger().exception("demo.failed")
    line = out.lines[-1]
    assert line["error"]["kind"] == "ValueError"
    assert line["error"]["message"] == "algo falló"
    assert "Traceback" in line["error"]["stack"]
    assert "_boom" in line["error"]["stack"]
    assert "algo falló" in line["error"]["stack"]
    assert "exception" not in line
    assert "exc_info" not in line


def test_error_exc_gives_kind_and_message_without_stack() -> None:
    with capture_rendered() as out:
        try:
            _boom("algo falló")
        except ValueError as exc:
            structlog.get_logger().warning("demo.failed", error=exc)
    error = out.lines[-1]["error"]
    assert error == {"kind": "ValueError", "message": "algo falló", "stack": ""}


def test_the_kind_is_qualified_outside_builtins() -> None:
    with capture_rendered() as out:
        structlog.get_logger().error("demo.failed", error=asyncpg.InterfaceError("x"))
    assert out.lines[-1]["error"]["kind"] == "asyncpg.exceptions._base.InterfaceError"


def test_error_kind_alone() -> None:
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.failed", error_kind="Timeout")
    line = out.lines[-1]
    assert line["error"] == {"kind": "Timeout", "message": "", "stack": ""}
    assert "error_kind" not in line


def test_error_text_without_exception() -> None:
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.rejected", error="sin plantilla aprobada")
    assert out.lines[-1]["error"] == {
        "kind": "demo.rejected",
        "message": "sin plantilla aprobada",
        "stack": "",
    }


def test_error_code_goes_inside_error() -> None:
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.rejected", error_kind="MetaError", error_code="131026")
    line = out.lines[-1]
    assert line["error"]["code"] == "131026"
    assert line["error"]["kind"] == "MetaError"
    assert "error_code" not in line


def test_a_line_without_error_has_no_error_object() -> None:
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event")
    assert "error" not in out.lines[-1]


# ── zona sin texto (criterio 4.4) ───────────────────────────────────────────


def test_inside_the_zone_message_is_empty_and_stack_has_only_frames_and_types() -> None:
    with capture_rendered() as out, no_text_zone():
        try:
            try:
                raise KeyError("otra-palabra")
            except KeyError as inner:
                raise ValueError(SECRET) from inner
        except ValueError:
            try:
                raise RuntimeError("palabra-del-contexto")
            except RuntimeError:
                structlog.get_logger().exception("demo.failed")
    error = out.lines[-1]["error"]
    assert error["kind"] == "RuntimeError"
    assert error["message"] == ""
    stack = error["stack"]
    assert "File " in stack
    for kind in ("KeyError", "ValueError", "RuntimeError"):
        assert kind in stack
    for text in (SECRET, "otra-palabra", "palabra-del-contexto"):
        assert text not in stack, text


def test_inside_the_zone_error_text_is_dropped_too() -> None:
    with capture_rendered() as out, no_text_zone():
        structlog.get_logger().warning("demo.failed", error=f"texto {SECRET}")
    assert out.lines[-1]["error"]["message"] == ""


def test_an_exception_that_left_the_zone_stays_without_text() -> None:
    log = structlog.get_logger()
    with capture_rendered() as out:
        try:
            with no_text_zone():
                _boom()
        except ValueError as exc:
            log.warning("demo.failed", error=exc)
            try:
                raise RuntimeError("envoltorio") from exc
            except RuntimeError:
                log.exception("demo.wrapped")
            try:
                raise RuntimeError("en el except")
            except RuntimeError:
                log.exception("demo.context")
    first, wrapped, context = out.lines[-3:]
    assert first["error"]["message"] == ""
    for line in (wrapped, context):
        assert line["error"]["message"] == "", line["event"]
        assert SECRET not in line["error"]["stack"], line["event"]
        assert "envoltorio" not in line["error"]["stack"]
    assert "ValueError" in wrapped["error"]["stack"]


@dataclasses.dataclass(frozen=True)
class FrozenError(Exception):
    """Rechaza ``setattr``: la marca tiene que vivir en otro sitio."""

    detail: str


def test_an_exception_that_refuses_attributes_is_still_marked() -> None:
    with capture_rendered() as out:
        try:
            with no_text_zone():
                raise FrozenError(SECRET)
        except FrozenError as exc:
            structlog.get_logger().warning("demo.failed", error=exc)
    error = out.lines[-1]["error"]
    assert error["kind"].endswith("FrozenError")
    assert error["message"] == ""


def test_outside_any_zone_the_text_stays() -> None:
    with capture_rendered() as out:
        try:
            _boom("visible")
        except ValueError as exc:
            structlog.get_logger().warning("demo.failed", error=exc)
    assert out.lines[-1]["error"]["message"] == "visible"


# ── coerce_values (R1) ──────────────────────────────────────────────────────


class Sample(BaseModel):
    name: str


def test_non_json_values_become_text_and_decimal_becomes_a_number() -> None:
    ident = uuid.uuid4()
    with capture_rendered() as out:
        structlog.get_logger().info(
            "demo.event",
            ident=ident,
            model=Sample(name="x"),
            detail=ValueError("y"),
            amount=Decimal("12.50"),
            items=[ident],
        )
    line = out.lines[-1]
    assert line["ident"] == str(ident)
    assert isinstance(line["model"], str) and "x" in line["model"]
    assert line["detail"] == "y"
    assert line["amount"] == 12.5
    assert line["items"] == [str(ident)]
    assert '"amount": 12.5' in out.text


def test_an_exception_in_another_field_inside_the_zone_keeps_only_its_type() -> None:
    with capture_rendered() as out, no_text_zone():
        structlog.get_logger().info("demo.event", detail=ValueError(SECRET))
    assert out.lines[-1]["detail"] == "ValueError"


# ── logging estándar (R1) ───────────────────────────────────────────────────


def test_a_standard_logging_line_goes_through_the_same_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_GIT_SHA", "abc1234")
    tenant = str(uuid.uuid4())
    with capture_rendered() as out, structlog.contextvars.bound_contextvars(tenant_id=tenant):
        logging.getLogger("nexus.demo").warning("algo con %s", "formato", extra={"attempt": 2})
    line = out.lines[-1]
    assert line["event"] == "algo con formato"
    assert line["level"] == "warning"
    assert line["logger"] == "nexus.demo"
    assert line["version"] == "abc1234"
    assert line["tenant_id"] == tenant
    assert line["attempt"] == 2
    assert "timestamp" in line


def test_a_standard_logging_exception_has_the_error_object() -> None:
    with capture_rendered() as out:
        try:
            _boom("de logging")
        except ValueError:
            logging.getLogger("nexus.demo").exception("falló")
    line = out.lines[-1]
    assert line["error"]["kind"] == "ValueError"
    assert "Traceback" in line["error"]["stack"]
    assert "exc_info" not in line


def test_a_standard_logging_error_in_extra_becomes_the_error_object() -> None:
    """``extra={"error": exc}`` (``multimodal/processor.py``) llega por
    ``ExtraAdder`` y sale como el objeto ``error``, no como texto suelto."""
    with capture_rendered() as out:
        logging.getLogger("nexus.demo").warning(
            "media_processor.unexpected_error", extra={"media_kind": "audio", "error": _exc()}
        )
    line = out.lines[-1]
    assert line["error"]["kind"] == "ValueError"
    assert line["error"]["message"] == SECRET
    assert line["media_kind"] == "audio"


def _exc() -> ValueError:
    try:
        _boom()
    except ValueError as exc:
        return exc
    raise AssertionError("unreachable")


def test_uvicorn_lines_reach_the_chain() -> None:
    with capture_rendered() as out:
        logging.getLogger("uvicorn.error").warning("arranque raro")
    assert out.lines[-1]["logger"] == "uvicorn.error"


# ── lo que leen las alarmas (R8) ────────────────────────────────────────────


def test_the_database_password_failure_text_stays_in_the_line() -> None:
    """El filtro de métricas de prod busca ``password authentication failed``."""
    exc = asyncpg.InvalidPasswordError('password authentication failed for user "nexus"')
    with capture_rendered() as out:
        structlog.get_logger().error("db.connect_failed", error=exc)
    assert "password authentication failed" in out.text


def test_a_wrapped_database_password_failure_keeps_its_text_too() -> None:
    """La conexión llega envuelta por SQLAlchemy: la clase 28 no se resume."""
    inner = asyncpg.InvalidPasswordError('password authentication failed for user "nexus"')
    exc = sa_exc.OperationalError("SELECT 1", None, inner, hide_parameters=True)
    with capture_rendered() as out:
        structlog.get_logger().error("db.connect_failed", error=exc)
    assert "password authentication failed" in out.text


# ── errores de la base que repiten la fila (enmienda del 2026-12-08) ────────


def _unique_violation() -> asyncpg.UniqueViolationError:
    """Lo que manda Postgres: el valor rechazado va en ``DETAIL``, y asyncpg lo
    pone en ``str()``."""
    return asyncpg.UniqueViolationError.new(
        {
            "S": "ERROR",
            "C": "23505",
            "M": 'duplicate key value violates unique constraint "customers_phone_key"',
            "D": f"Key (phone)=({SECRET}) already exists.",
            "n": "customers_phone_key",
            "t": "customers",
        }
    )


def _raise_integrity_error() -> None:
    inner = _unique_violation()
    try:
        raise inner
    except asyncpg.UniqueViolationError as exc:
        # Lo que hace SQLAlchemy: la envuelve y la encadena.
        raise sa_exc.IntegrityError(
            "INSERT INTO customers (phone) VALUES ($1)", None, exc, hide_parameters=True
        ) from exc


def test_hide_parameters_does_not_hide_what_postgres_repeats() -> None:
    """El punto de partida: el valor de la fila llega en el texto de la excepción."""
    with pytest.raises(sa_exc.IntegrityError) as caught:
        _raise_integrity_error()
    assert SECRET in str(caught.value)


def test_a_database_error_keeps_only_what_the_driver_names() -> None:
    with capture_rendered() as out:
        try:
            _raise_integrity_error()
        except sa_exc.IntegrityError as exc:
            structlog.get_logger().error("demo.write_failed", error=exc, exc_info=True)
    error = out.lines[-1]["error"]
    assert SECRET not in out.text
    assert error["kind"] == "sqlalchemy.exc.IntegrityError"
    assert "UniqueViolationError" in error["message"]
    assert "sqlstate=23505" in error["message"]
    assert "constraint=customers_phone_key" in error["message"]
    assert "table=customers" in error["message"]
    assert "_raise_integrity_error" in error["stack"]
    assert "asyncpg.exceptions.UniqueViolationError" in error["stack"]


def test_a_value_postgres_could_not_read_does_not_reach_the_line() -> None:
    """``invalid input syntax for type uuid: "…"``: el valor va en la primera
    línea, no solo en ``DETAIL``."""
    exc = asyncpg.InvalidTextRepresentationError.new(
        {"S": "ERROR", "C": "22P02", "M": f'invalid input syntax for type uuid: "{SECRET}"'}
    )
    with capture_rendered() as out:
        structlog.get_logger().warning("demo.read_failed", error=exc)
    assert SECRET not in out.text
    assert "sqlstate=22P02" in out.lines[-1]["error"]["message"]


def test_an_error_raised_from_a_database_error_leaves_no_row_in_the_stack() -> None:
    with capture_rendered() as out:
        try:
            try:
                _raise_integrity_error()
            except sa_exc.IntegrityError as exc:
                raise RuntimeError("no se pudo guardar") from exc
        except RuntimeError as exc:
            structlog.get_logger().error("demo.save_failed", error=exc, exc_info=True)
    error = out.lines[-1]["error"]
    assert SECRET not in out.text
    assert error["kind"] == "RuntimeError"
    assert "sqlstate=23505" in error["message"]


def test_a_database_error_in_another_field_keeps_only_its_type() -> None:
    with capture_rendered() as out:
        structlog.get_logger().info("demo.event", detail=_unique_violation())
    assert SECRET not in out.text
    assert out.lines[-1]["detail"] == "asyncpg.exceptions.UniqueViolationError"


def test_capture_restores_the_previous_configuration() -> None:
    before = structlog.get_config()
    with capture_rendered():
        pass
    assert structlog.get_config() == before


# ── el seudónimo (T020, ``log-record.md`` §4) ───────────────────────────────

KEY = "clave-de-prueba-" + "7" * 48
PHONE = "+34 600-111-222"
PHONE_DIGITS = "34600111222"
BSUID = "ES.100000000000000001"
WAMID = "wamid.HBgLMzQ2MDAxMTEyMjIVAgASGBQzQTdC"
DATA_MODEL = Path(__file__).resolve().parents[4] / "specs" / "096-logs-limpios" / "data-model.md"


def _p(normalized: str) -> str:
    """El seudónimo calculado aparte, con la fórmula del contrato."""
    digest = hmac.new(KEY.encode(), normalized.encode(), hashlib.sha256).hexdigest()
    return "p_" + digest[:16]


def _one(**fields: Any) -> dict[str, Any]:
    with capture_rendered(pseudonym_key=KEY) as out:
        structlog.get_logger().info("demo.event", **fields)
    line: dict[str, Any] = out.lines[-1]
    assert KEY not in out.text
    return line


def _table_fields(section: str) -> set[str]:
    """Los nombres entre comillas invertidas de una tabla de ``data-model.md``:
    §1, su primera columna (sin la sección de ``thread_id``); §2, la segunda."""
    text = DATA_MODEL.read_text(encoding="utf-8")
    body = re.search(rf"^## {section}\..*?$(.*?)^(?:### |## )", text, re.M | re.S)
    assert body
    names: set[str] = set()
    for row in re.finditer(r"^\|([^|\n]*)\|([^|\n]*)\|", body.group(1), re.M):
        cell = row.group(1) if section == "1" else row.group(2)
        names.update(re.findall(r"`([^`]+)`", cell))
    return names


def test_the_pseudonym_is_p_and_16_hex_of_the_keyed_hmac() -> None:
    line = _one(phone=PHONE)
    assert re.fullmatch(r"p_[0-9a-f]{16}", line["phone"])
    assert line["phone"] == _p(PHONE_DIGITS), "el teléfono se normaliza a dígitos"
    assert _one(phone=PHONE_DIGITS)["phone"] == line["phone"], "misma entrada, mismo valor"
    assert _one(phone="+" + PHONE_DIGITS)["phone"] == line["phone"]


def test_the_public_function_gives_the_same_value() -> None:
    with capture_rendered(pseudonym_key=KEY):
        assert pseudonym(PHONE) == _p(PHONE_DIGITS)
        assert pseudonym(BSUID) == _p(BSUID)


@pytest.mark.parametrize(
    "value",
    [BSUID, "17841400000000001", "24023456789012345", "-000xyzOpenIdTikTok", WAMID],
    ids=["bsuid", "instagram", "messenger", "tiktok", "wamid"],
)
def test_other_identifiers_go_in_as_they_are(value: str) -> None:
    assert _one(user_id=value)["user_id"] == _p(value)


def test_the_field_list_is_the_one_of_the_data_model() -> None:
    assert set(log_pipeline.PSEUDONYM_FIELDS) == _table_fields("1")
    assert set(log_pipeline.EXEMPT_FIELDS) == _table_fields("2")


@pytest.mark.parametrize("name", sorted(_table_fields("1")))
def test_every_field_of_the_list_gets_the_pseudonym_also_inside_lists(name: str) -> None:
    assert _one(**{name: PHONE_DIGITS})[name] == _p(PHONE_DIGITS)
    assert _one(**{name: [PHONE_DIGITS, BSUID]})[name] == [_p(PHONE_DIGITS), _p(BSUID)]


def test_thread_id_keeps_everything_but_the_user() -> None:
    tenant, channel = uuid.uuid4(), uuid.uuid4()
    head = f"tenant:{tenant}:channel:{channel}:user:"
    assert _one(thread_id=head + PHONE_DIGITS)["thread_id"] == head + _p(PHONE_DIGITS)
    assert _one(thread_id=head + BSUID)["thread_id"] == head + _p(BSUID)
    inside = _one(detail=f"Checkpointer could not load {head}{BSUID} (missing)")
    assert inside["detail"] == f"Checkpointer could not load {head}{_p(BSUID)} (missing)"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("llamar al 34600111222 mañana", f"llamar al {_p(PHONE_DIGITS)} mañana"),
        ("llamar al +34600111222.", f"llamar al {_p(PHONE_DIGITS)}."),
        (f"bsuid {BSUID} visto", f"bsuid {_p(BSUID)} visto"),
        (
            "ocho 12345678 y veinte 12345678901234567890",
            f"ocho {_p('12345678')} y veinte {_p('12345678901234567890')}",
        ),
    ],
)
def test_the_net_catches_8_to_20_digits_with_plus_or_bsuid_prefix(text: str, expected: str) -> None:
    assert _one(detail=text)["detail"] == expected


@pytest.mark.parametrize(
    "text",
    [
        "siete 1234567 no",
        "veintiuno 123456789012345678901 no",
        "pegado a letra a34600111222 o 34600111222b",
        "pegado a guion 1765152489000-0 o id-34600111222",
        "pegado a barra baja x_34600111222 o 34600111222_y",
        "un uuid 12345678-1234-1234-1234-123456789012",
    ],
)
def test_the_net_leaves_what_is_glued_to_letters_digits_dash_or_underscore(text: str) -> None:
    assert _one(detail=text)["detail"] == text


def test_the_same_bsuid_in_a_field_and_in_a_text_gives_the_same_pseudonym() -> None:
    line = _one(user_id=BSUID, detail=f"sin teléfono: {BSUID}")
    assert line["detail"] == f"sin teléfono: {line['user_id']}"


def test_a_phone_inside_the_error_message_and_stack_is_replaced() -> None:
    with capture_rendered(pseudonym_key=KEY) as out:
        try:
            _boom(f"no se pudo enviar a {PHONE_DIGITS}")
        except ValueError:
            structlog.get_logger().exception("demo.failed")
    error = out.lines[-1]["error"]
    assert PHONE_DIGITS not in out.text
    assert error["message"] == f"no se pudo enviar a {_p(PHONE_DIGITS)}"
    assert _p(PHONE_DIGITS) in error["stack"]


def test_a_wamid_inside_a_text_is_replaced_whole() -> None:
    line = _one(detail=f"Meta dice que {WAMID} no existe", wamid=WAMID)
    assert line["detail"] == f"Meta dice que {_p(WAMID)} no existe"
    assert line["wamid"] == _p(WAMID)


def test_a_phone_in_a_standard_logging_message_is_replaced() -> None:
    """``event`` no está exento (enmienda del 2026-12-08): en ``logging``
    estándar es el mensaje formateado."""
    with capture_rendered(pseudonym_key=KEY) as out:
        logging.getLogger("nexus.demo").warning("enviado a %s", PHONE_DIGITS)
    assert out.lines[-1]["event"] == f"enviado a {_p(PHONE_DIGITS)}"
    assert PHONE_DIGITS not in out.text


def test_exempt_fields_and_numbers_do_not_change() -> None:
    business = "34911222333"
    line = _one(
        display_phone=business,
        phone_number_id="106540352242922",
        entry_id="1765152489000-0",
        count=34600111222,
        amount=Decimal("34600111222"),
        meta_code="131026",
        error_code="131026",
    )
    assert line["display_phone"] == business
    assert line["phone_number_id"] == "106540352242922"
    assert line["entry_id"] == "1765152489000-0"
    assert line["count"] == 34600111222
    assert line["amount"] == 34600111222.0
    assert line["meta_code"] == "131026"
    assert line["error"]["code"] == "131026"


def test_without_an_explicit_key_the_settings_key_is_used() -> None:
    from nexus_api.config import get_settings

    with capture_rendered():
        value = pseudonym(PHONE_DIGITS)
    digest = hmac.new(
        get_settings().log_pseudonym_key.encode(), PHONE_DIGITS.encode(), hashlib.sha256
    ).hexdigest()
    assert value == "p_" + digest[:16]


# ── velocidad (criterio 1.5; plan, «Objetivos de rendimiento») ──────────────

SPEED_LINES = 10_000
SPEED_ROUNDS = 5
#: Cuántas veces la cadena de antes puede costar una línea de la nueva. Medido
#: el 2026-12-09 en local (ARM): 2,7 veces con Python 3.11 y con 3.12, también
#: con la máquina cargada. En el runner (x86) está por ver: la prueba deja la
#: cifra en el junit (``log_line_ratio``) y el tope se ajusta con ella (T064).
SPEED_RATIO_LIMIT = 4.0


def _typical_error(n: int) -> ValueError:
    try:
        raise ValueError(f"Meta rejected the send to +34600{n:03d}222: re-engagement window closed")
    except ValueError as exc:
        return exc


def _previous_chain(buffer: io.StringIO) -> Any:
    """La cadena de antes de la spec (``nexus_api/logging.py`` en c64d2439):
    structlog con JSON, sin limpieza."""
    return structlog.wrap_logger(
        structlog.PrintLogger(file=buffer),
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.DEBUG),
    )


def test_a_typical_line_costs_under_four_times_the_previous_chain(
    record_property: Callable[[str, object], None],
) -> None:
    """10.000 líneas típicas por la cadena completa cuestan menos de
    ``SPEED_RATIO_LIMIT`` veces lo que costaban por la de antes (T057, T064).

    Típica: dentro de un turno (negocio, canal y turno en el contexto), con un
    ``thread_id``, un error con un teléfono en su mensaje y un texto de 200
    caracteres que también lleva uno; 100 clientes distintos, para que la caché
    del HMAC no lo resuelva todo.

    Las dos cadenas se miden en el mismo proceso, por rondas alternas, con el
    tiempo de CPU del hilo; de cada una, la mejor de cinco. Un tope absoluto
    de reloj falla a ratos en una máquina compartida: el de 50 µs se cumplía en
    el Mac (18,4) y no en el runner (69,3, ``ci``, 2026-12-09). Las dos cifras
    quedan en el junit para calibrar con datos.
    """
    import time

    tenant, channel = uuid.uuid4(), uuid.uuid4()
    users = [f"+34600{n:03d}222" for n in range(100)]
    errors = [_typical_error(n) for n in range(100)]
    filler = (
        "El cliente pidió cambiar la cita del martes al jueves por la tarde; el agente "
        "propuso dos huecos y quedó a la espera de que confirme cuál le viene mejor "
        "antes de reservar. Teléfono: "
    )

    def write(log: Any, n: int) -> None:
        user = users[n % 100]
        log.warning(
            "demo.tool_failed",
            thread_id=f"tenant:{tenant}:channel:{channel}:user:{user}",
            error=errors[n % 100],
            detail=(filler + user)[:200],
            attempt=n % 3,
        )

    def round_us(log: Any, buffer: io.StringIO) -> float:
        buffer.seek(0)
        buffer.truncate()
        started = time.thread_time()
        for n in range(SPEED_LINES):
            write(log, n)
        return (time.thread_time() - started) / SPEED_LINES * 1e6

    before_buffer = io.StringIO()
    before_log = _previous_chain(before_buffer)
    new_us = before_us = float("inf")
    with capture_rendered(pseudonym_key=KEY) as out:
        log = structlog.get_logger("speed")
        with structlog.contextvars.bound_contextvars(
            tenant_id=str(tenant), channel_id=str(channel), turn_id=str(uuid.uuid4())
        ):
            for n in range(200):
                write(log, n)
                write(before_log, n)
            for _ in range(SPEED_ROUNDS):
                before_us = min(before_us, round_us(before_log, before_buffer))
                new_us = min(new_us, round_us(log, out.buffer))
        lines = out.lines

    ratio = new_us / before_us
    record_property("log_line_us", round(new_us, 1))
    record_property("log_line_previous_us", round(before_us, 1))
    record_property("log_line_ratio", round(ratio, 2))

    # La medida vale si las líneas son las que dice: todas escritas y pasadas
    # por la cadena entera, y las de antes, sin limpiar.
    assert len(lines) == SPEED_LINES
    last = lines[-1]
    assert last["tenant_id"] == str(tenant)
    assert last["error"]["kind"] == "ValueError"
    assert ":user:p_" in last["thread_id"]
    assert "+34600" not in out.text
    assert len(before_buffer.getvalue().splitlines()) == SPEED_LINES
    assert "+34600" in before_buffer.getvalue()
    assert ratio < SPEED_RATIO_LIMIT, (
        f"{ratio:.2f} veces la cadena de antes: {new_us:.1f} µs por línea, "
        f"frente a {before_us:.1f} (tiempo de CPU)"
    )

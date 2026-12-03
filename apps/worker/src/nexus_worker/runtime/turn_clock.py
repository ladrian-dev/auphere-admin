"""Qué hora es, dicho al modelo — spec 015, Requisito 5.

Vivía dentro de ``pipeline.py``, que es el grafo entero del agente de canal, y
**lo usan dos agentes**: el de canal desde 2026-08-19 y el teammate desde la
spec 015. Se movió aquí en vez de copiarse: una tercera copia del mismo texto es
exactamente el defecto que la 015 viene a cerrar, y ``pipeline`` lo sigue
re-exportando para que nadie de fuera se entere del cambio.

**Por qué existe, con su fecha.** Sin esto el modelo no sabe qué día es y
contesta a las preguntas de fecha desde lo que aprendió al entrenarse. No es
teórico: el 2026-08-19 el agente de cobranza ofreció ``(ejemplo: 2025-08-30)``
como formato de vencimiento, quien administraba copió el ejemplo, y se creó una
cuenta real **con un año de retraso** — lo que además dejó sus ventanas de
recordatorio permanentemente en el pasado.

**La zona importa y no es UTC.** Es la única forma de que «hoy», «mañana» o «el
viernes» signifiquen lo que quiso decir quien los escribió. Para un negocio en
``America/Caracas``, la fecha UTC ya es mañana a partir de las 20:00 locales.

**El formato de la hora es el del negocio** (spec 091, research D4). En 12 h la
hora se dice «3:00 p. m.» y la nota lleva la frase de formato **dentro de sí
misma**: se escribe en cada turno, así que llega a todos los agentes a la vez,
también a los de modo «instrucciones», sin recompilar nada. En 24 h la nota es
byte a byte la de antes (``tests/fixtures/091_now_note_24h.json``).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from nexus_api.services.business.clock import time_said
from nexus_api.services.business.profile import ClockFormat

log = structlog.get_logger(__name__)

_WEEKDAYS_ES = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)

#: De quién es la zona horaria, en genitivo y dentro de la frase.
#:
#: El agente de canal trabaja para un negocio y el teammate para una persona, y
#: decir «la zona horaria del negocio» a quien está hablando con su teammate
#: sería mentir por descuido. El valor por defecto es el del canal **para que su
#: texto siga siendo byte a byte el de antes del movimiento**.
OWNER_BUSINESS = "del negocio"

#: Spec 047 (T085, requisito 20.2): la hora simulada del playground y de las
#: pruebas. Fuera de una simulación no hay ninguna y manda el reloj.
_SIMULATED_NOW: ContextVar[datetime | None] = ContextVar("nexus_simulated_now", default=None)


def current_now() -> datetime:
    """La hora del turno: la simulada si la hay, si no la de verdad (UTC)."""
    return _SIMULATED_NOW.get() or datetime.now(UTC)


@contextmanager
def simulated_clock(at: datetime) -> Iterator[None]:
    """Todo lo que corre dentro ve ``at`` como «ahora»."""
    token = _SIMULATED_NOW.set(at.astimezone(UTC))
    try:
        yield
    finally:
        _SIMULATED_NOW.reset(token)


OWNER_PERSON = "de la persona con la que hablas"


#: Spec 091 (research D4): cómo pedirle al modelo que diga las horas en 12 h, y
#: cómo leer las que le escriban. Va dentro de la nota de la hora, no en el prompt
#: compilado. «{example}» es «3:00 p. m.», dicho con el mismo formateador.
_FORMAT_12H = (
    "Di las horas en formato de 12 horas, como «{example}». Entiende cualquier forma "
    "(«3pm», «3 de la tarde», «15:00»); si no dice mañana o tarde, quédate con la que cae "
    "en el horario, y si caben las dos, pregunta."
)


def now_note(
    timezone_name: str,
    *,
    clock: ClockFormat = "24h",
    now: datetime | None = None,
    owner: str = OWNER_BUSINESS,
) -> str:
    """Una instrucción de sistema que dice qué día y qué hora es.

    Pura: misma zona, mismo formato y mismo ``now`` producen siempre el mismo
    texto. Eso importa más de lo que parece — dos representaciones distintas del
    mismo instante serían dos entradas de caché distintas para nada.

    ``clock`` es el formato **efectivo** del negocio (``AgentBundle.clock``). En
    «24h», la nota de siempre, byte a byte. En «12h», la hora dicha en 12 h y la
    frase de formato al final de la misma nota. La nota está en español para
    todos los negocios, así que las marcas son las españolas («p. m.»).
    """
    # Una cadena vacía **no lanza**: `ZoneInfo("" or "UTC")` resuelve a UTC sin
    # error, y el nombre se quedaba vacío — la nota decía «en la zona horaria
    # de la persona ():». Se normaliza antes, para que el repliegue quede
    # marcado igual que cuando la zona es inválida.
    timezone_name = (timezone_name or "").strip() or "UTC"
    try:
        tz = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        # Una zona malformada no puede matar el turno. UTC **con marca
        # visible** es mejor que fingir en silencio que sabemos la local.
        log.warning("pipeline.now_note.unknown_timezone", timezone=timezone_name)
        tz = ZoneInfo("UTC")
        timezone_name = "UTC"
    local = (now or current_now()).astimezone(tz)
    weekday = _WEEKDAYS_ES[local.weekday()]
    if clock == "12h":
        # «3:00 p. m.» ya acaba en punto: sin otro detrás.
        hour = time_said(local.hour, local.minute, clock="12h", language="es")
        format_rule = "\n" + _FORMAT_12H.format(
            example=time_said(15, 0, clock="12h", language="es")
        )
    else:
        hour, format_rule = f"{local.strftime('%H:%M')}.", ""
    return (
        "Fecha y hora actuales en la zona horaria "
        f"{owner} ({timezone_name}): {weekday} {local.strftime('%d/%m/%Y')}, "
        f"{hour} En formato ISO, hoy es "
        f"{local.date().isoformat()}.\n"
        "Usa SIEMPRE esta fecha para resolver referencias relativas ('hoy', "
        "'mañana', 'el viernes', 'fin de mes', 'en 15 días') y para decidir si "
        "algo está vencido. NUNCA deduzcas el año ni la fecha de tu propio "
        "conocimiento: la de arriba es la única correcta." + format_rule
    )


def turn_environment(
    *,
    timezone_name: str | None,
    machine_present: bool,
    client_timezone: str | None = None,
    now: datetime | None = None,
) -> str:
    """El bloque de entorno de un turno de teammate — spec 015, Requisito 5.

    Va **lo último antes del mensaje de la persona**, no junto a la identidad:
    cambia cada minuto, y arriba invalidaría el punto de corte del caché en
    cada turno.

    ``timezone_name`` es la de **la persona que escribe**, que la manda la
    aplicación. Se eligió así porque el partner no tiene columna de zona
    horaria y la persona tampoco: la única que existe en la base es la del
    cliente final, y «el viernes» lo dice quien escribe, no el negocio del que
    se habla.

    ``client_timezone`` se nombra **además**, cuando el turno va de un cliente
    concreto, y nunca en lugar de la otra: son dos datos distintos y el
    requisito pide los dos.
    """
    partes = [now_note(timezone_name or "", now=now, owner=OWNER_PERSON)]
    if client_timezone and client_timezone != timezone_name:
        partes.append(
            f"El cliente del que estáis hablando opera en {client_timezone}; "
            "tenlo en cuenta al hablar de sus horarios, sin cambiar la tuya."
        )
    partes.append(
        "Tu máquina está conectada: puedes ejecutar ahora."
        if machine_present
        else "Tu máquina no está conectada ahora mismo, así que no puedes "
        "ejecutar nada en ella. Sigue con lo que no la necesite y dilo."
    )
    return "\n".join(partes)


__all__ = ["OWNER_BUSINESS", "OWNER_PERSON", "now_note", "turn_environment"]

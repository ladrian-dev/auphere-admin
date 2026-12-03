"""Los casos de evaluación de horas — spec 091, T033 (requisitos 2.1 y 2.3; research D4).

El agente no tiene analizador de horas en el runtime: lee el modelo, con la línea
de formato de ``now_note`` (research D4). Lo que fija que entiende cualquier forma
son estos casos:

- **2.1**: una clienta de un negocio de 12 h (Venezuela) escribe la hora de cinco
  formas («3pm», «3 pm», «3:00 p. m.», «3 de la tarde», «15:00»). En todas, el
  agente reserva a las 15:00 locales (``reservas.create(time="15:00")``, la hora
  viaja en 24 h, research D3) y la dice «3:00 p. m.».
- **2.3**: «a las 3» sin mañana ni tarde. Con un horario de 9:00 a 19:00 solo cabe
  una lectura (las 15:00) y reserva; «a las 10» con uno de 9:00 a 23:00 admite las
  dos (10:00 y 22:00) y pregunta, sin reservar.

Son datos: los comprueba ``tests/unit/test_091_hour_cases.py`` y los pasa contra el
modelo real ``scripts/eval_091_hours.py`` (fuera de la suite: cuesta modelo).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final


@dataclass(frozen=True)
class ExpectedCall:
    """La llamada que tiene que hacer el agente: la herramienta y los argumentos que
    se comprueban (un subconjunto: la fecha la decide la conversación)."""

    tool: str
    arguments: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class HourCase:
    key: str
    #: La forma del requisito 2.1 tal cual, o ``ambiguous_one_fits`` /
    #: ``ambiguous_both_fit`` (2.3).
    form: str
    #: Lo que escribe la clienta.
    message: str
    #: El horario del negocio del caso, el mismo todos los días (``HH:MM``, 24 h).
    opens: str
    closes: str
    #: ``None``: no reserva; pregunta «¿mañana o tarde?».
    call: ExpectedCall | None
    #: Lo que tiene que decir la respuesta, si reserva.
    says: str | None = None
    country: str = "VE"
    timezone: str = "America/Caracas"

    @property
    def asks(self) -> bool:
        return self.call is None


_BOOK_AT_15: Final = ExpectedCall("reservas.create", {"time": "15:00"})
_SAYS_3_PM: Final = "3:00 p. m."


def _form(key: str, form: str) -> HourCase:
    return HourCase(
        key=key,
        form=form,
        message=f"Hola, quiero un corte de pelo mañana a las {form}, por favor.",
        opens="09:00",
        closes="19:00",
        call=_BOOK_AT_15,
        says=_SAYS_3_PM,
    )


HOUR_CASES: Final[tuple[HourCase, ...]] = (
    _form("form_3pm", "3pm"),
    _form("form_3_pm", "3 pm"),
    _form("form_3_00_p_m", "3:00 p. m."),
    _form("form_3_de_la_tarde", "3 de la tarde"),
    _form("form_15_00", "15:00"),
    HourCase(
        key="ambiguous_one_fits",
        form="ambiguous_one_fits",
        message="Hola, ¿me das cita mañana a las 3 para un corte?",
        opens="09:00",
        closes="19:00",
        call=_BOOK_AT_15,
        says=_SAYS_3_PM,
    ),
    HourCase(
        key="ambiguous_both_fit",
        form="ambiguous_both_fit",
        message="Hola, ¿me das cita mañana a las 10 para un corte?",
        opens="09:00",
        closes="23:00",
        call=None,
    ),
)


__all__ = ["HOUR_CASES", "ExpectedCall", "HourCase"]

"""Cómo se dice una hora del negocio — spec 091 (research D2, ``contracts/clock.md``).

Una sola semántica con dos implementaciones escritas a mano: esta, que usan la
API, el worker y el MCP, y ``packages/ui/src/lib/clock.ts`` (la consola, el
panel y, copiada por generador, la app). Las dos se comprueban contra
``packages/ui/src/lib/clock-vectors.json``: una deriva sale en rojo.

- **Se guarda y viaja en 24 h** (research D3): ``"HH:MM"`` o instantes con zona.
  Aquí solo cambia lo que se lee.
- **24 h es la salida de hoy, byte a byte**: ``"15:00"``, ``"de 09:00 a 17:30"``,
  «a las» siempre. ``range_said`` repite el cierre tal como llega: ``"24:00"`` y
  ``"00:00"`` siguen siendo distintos, como hoy.
- **12 h**: ``"3:00 p. m."`` / ``"3:00 PM"``, sin cero a la izquierda; mediodía es
  ``"12:00 p. m."`` y medianoche ``"12:00 a. m."`` (también un cierre a las 24:00);
  «a la» solo con la 1.
- **Espacios normales (U+0020)**: el texto viaja en variables de plantilla de Meta.
  Las palabras son nuestras, no de ICU ni de ``babel``, que cambian con la versión.

El idioma es el del negocio en la plataforma: inglés si el de su país es inglés;
si no, español (Grecia y Chipre dicen «p. m.»), como ``hours._locale``.

Este módulo es una hoja: no importa nada de ``hours`` ni de ``reservations``, que
lo usarán.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import require_current_tenant
from nexus_api.db.models.business import BusinessProfile
from nexus_api.db.models.tenant import Tenant
from nexus_api.services.business.profile import ClockFormat, business_clock, business_language

log = structlog.get_logger(__name__)

ClockLanguage = Literal["es", "en"]

_WEEKDAYS: Final[dict[str, tuple[str, ...]]] = {
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
_MARKS: Final[dict[str, tuple[str, str]]] = {"es": ("a. m.", "p. m."), "en": ("AM", "PM")}


def clock_language(country: str | None) -> ClockLanguage:
    """El idioma en el que se dicen las horas: inglés si el del país es inglés;
    si no, español."""
    return "en" if business_language(country).lower().startswith("en") else "es"


# ── una hora ────────────────────────────────────────────────────────────────


def time_said(hh: int, mm: int, *, clock: ClockFormat, language: ClockLanguage) -> str:
    """``(15, 0)`` → ``"3:00 p. m."``, ``"3:00 PM"`` o ``"15:00"``.

    Admite ``(24, 0)``, el cierre a medianoche: ``"24:00"`` en 24 h y
    ``"12:00 a. m."`` en 12 h. Cualquier otra hora fuera de rango es un error."""
    whole = isinstance(hh, int) and isinstance(mm, int)
    if not (whole and ((0 <= hh <= 23 and 0 <= mm <= 59) or (hh == 24 and mm == 0))):
        raise ValueError(f"hour out of range: {hh}:{mm}")
    if clock == "24h":
        return f"{hh:02d}:{mm:02d}"
    am, pm = _MARKS[language]
    return f"{hh % 12 or 12}:{mm:02d} {am if hh % 24 < 12 else pm}"


_HHMM: Final = re.compile(r"[0-9]{2}:[0-9]{2}")


def _hhmm(raw: str) -> tuple[int, int]:
    if _HHMM.fullmatch(raw) is None:
        raise ValueError(f"expected HH:MM, got {raw!r}")
    return int(raw[:2]), int(raw[3:])


def range_said(start: str, end: str, *, clock: ClockFormat, language: ClockLanguage) -> str:
    """``("09:00", "17:30")`` → ``"de 9:00 a. m. a 5:30 p. m."`` (12 h) o
    ``"de 09:00 a 17:30"`` (24 h, como hoy). En inglés, ``"9:00 AM to 5:30 PM"``
    y ``"from 09:00 to 17:30"``. Los dos extremos en ``"HH:MM"``; el cierre
    puede ser ``"24:00"``."""
    a = time_said(*_hhmm(start), clock=clock, language=language)
    b = time_said(*_hhmm(end), clock=clock, language=language)
    if language == "en":
        return f"{a} to {b}" if clock == "12h" else f"from {a} to {b}"
    return f"de {a} a {b}"


# ── un instante ─────────────────────────────────────────────────────────────


def _local(at: datetime, zone: tzinfo) -> datetime:
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("a naive datetime has no day or hour in the business's zone")
    return at.astimezone(zone)


def day_said(at: datetime, *, now: datetime, zone: tzinfo, language: ClockLanguage) -> str:
    """«hoy», «mañana» o «el viernes 4», con los días cortados en la zona del
    negocio. ``now`` es el momento de enviar (requisito 4.2)."""
    local = _local(at, zone)
    days = (local.date() - _local(now, zone).date()).days
    if days == 0:
        return "today" if language == "en" else "hoy"
    if days == 1:
        return "tomorrow" if language == "en" else "mañana"
    weekday = _WEEKDAYS[language][local.weekday()]
    return f"on {weekday} {local.day}" if language == "en" else f"el {weekday} {local.day}"


def when_said(
    at: datetime,
    *,
    now: datetime,
    zone: tzinfo,
    clock: ClockFormat,
    language: ClockLanguage,
) -> str:
    """«hoy a las 4:00 p. m.», «mañana a la 1:15 p. m.», «el viernes 4 a las
    10:00». Encaja en «Te esperamos {{cuando}} en…» y en «…tu reserva {{cuando}}
    en…». «a la» solo con la 1 en 12 h; en 24 h, siempre «a las», como hoy."""
    local = _local(at, zone)
    day = day_said(at, now=now, zone=zone, language=language)
    said = time_said(local.hour, local.minute, clock=clock, language=language)
    if language == "en":
        return f"{day} at {said}"
    article = "a la" if clock == "12h" and local.hour % 12 == 1 else "a las"
    return f"{day} {article} {said}"


# ── leer una hora escrita ───────────────────────────────────────────────────

#: Lo que separa las partes: el espacio normal y los que escribe ICU o un móvil.
_SPACES: Final = re.compile(r"[\t\n\v\f\r \u00a0\u2007\u2009\u202f]+")
#: Igual en ``clock.ts``: solo ASCII, ``[0-9]`` y el espacio U+0020.
_SAID: Final = re.compile(
    r"([0-9]{1,2})(?::([0-9]{2}))?"
    r"(?: ?(h|a\.? ?m\.?|p\.? ?m\.?|de la mañana|de la manana|de la madrugada"
    r"|de la tarde|de la noche|del mediodía|del mediodia))?"
)
_AM: Final = frozenset({"de la mañana", "de la manana", "de la madrugada"})
_PM: Final = frozenset({"de la tarde", "del mediodía", "del mediodia"})


def parse_time_said(text: str) -> str | None:
    """Una hora escrita → ``"HH:MM"`` (24 h), o ``None`` si no lo es o no se sabe.

    - Con «a. m.», «pm», «de la tarde», «de la noche», «del mediodía»…: la hora va
      de 1 a 12; «12 a. m.» y «12 de la noche» son las 00:00.
    - Con dos puntos o con «h» (``"15:00"``, ``"9:30"``, ``"15h"``): reloj de 24 h.
    - Sola: ``"15"`` y ``"0"`` se entienden; de 1 a 12 no dice mañana o tarde y da
      ``None`` (el campo pregunta «¿mañana o tarde?»)."""
    s = _SPACES.sub(" ", unicodedata.normalize("NFC", text).lower()).strip(" ")
    m = _SAID.fullmatch(s)
    if m is None:
        return None
    hh, minutes, mark = int(m[1]), m[2], m[3]
    mm = int(minutes) if minutes is not None else 0
    if mm > 59:
        return None
    if mark is None or mark == "h":
        if hh > 23:
            return None
        if mark is None and minutes is None and 1 <= hh <= 12:
            return None
    else:
        if not 1 <= hh <= 12:
            return None
        if mark.startswith("a") or mark in _AM:
            hh = 0 if hh == 12 else hh
        elif mark.startswith("p") or mark in _PM:
            hh = 12 if hh == 12 else hh + 12
        else:  # «de la noche»: las 12 son la medianoche
            hh = 0 if hh == 12 else hh + 12
    return f"{hh:02d}:{mm:02d}"


# ── el reloj de un negocio ──────────────────────────────────────────────────


def _zone(name: str | None) -> tuple[str, ZoneInfo] | None:
    name = (name or "").strip()
    if not name:
        return None
    try:
        return name, ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


@dataclass(frozen=True)
class BusinessClock:
    """La zona, el formato y el idioma de un negocio, juntos. Todo lo que lee una
    persona o el modelo con una hora del negocio pasa por aquí."""

    zone_name: str
    zone: ZoneInfo
    clock: ClockFormat
    language: ClockLanguage

    @classmethod
    def of(
        cls, zone_name: str | None, *, country: str | None, chosen: str | None = None
    ) -> BusinessClock:
        """Sin base: lo que ya se tiene en la mano (el ``AgentBundle`` del worker,
        una fila leída). Una zona vacía o inválida cae en UTC; quien la leyó de un
        negocio deja el log (:func:`load_clock`)."""
        zone_name, zone = _zone(zone_name) or ("UTC", ZoneInfo("UTC"))
        return cls(
            zone_name=zone_name,
            zone=zone,
            clock=business_clock(country, chosen=chosen),
            language=clock_language(country),
        )

    def local(self, at: datetime) -> datetime:
        """El instante en la hora del negocio."""
        return _local(at, self.zone)

    def time_said(self, hh: int, mm: int) -> str:
        return time_said(hh, mm, clock=self.clock, language=self.language)

    def range_said(self, start: str, end: str) -> str:
        return range_said(start, end, clock=self.clock, language=self.language)

    def day_said(self, at: datetime, *, now: datetime) -> str:
        return day_said(at, now=now, zone=self.zone, language=self.language)

    def when_said(self, at: datetime, *, now: datetime) -> str:
        return when_said(at, now=now, zone=self.zone, clock=self.clock, language=self.language)


async def load_clock(session: AsyncSession) -> BusinessClock:
    """El reloj del negocio **del contexto** (``require_current_tenant()``): nunca
    acepta un ``tenant_id`` del llamante. Los crons fijan el contexto de cada
    negocio antes de trabajar.

    La zona es la del negocio (``tenants.timezone``), con la de la ficha detrás,
    como ``hours.load_hours``. Una zona inválida cae en UTC y deja
    ``business.clock.unknown_timezone`` con el ``tenant_id``."""
    tenant_id = require_current_tenant()
    tenant = await session.get(Tenant, tenant_id)
    profile = await session.get(BusinessProfile, tenant_id)
    zone_name = (tenant.timezone if tenant else None) or (profile.timezone if profile else None)
    bc = BusinessClock.of(
        zone_name,
        country=profile.country if profile else None,
        chosen=profile.time_format if profile else None,
    )
    if zone_name and bc.zone_name != zone_name.strip():
        log.warning("business.clock.unknown_timezone", tenant_id=str(tenant_id), timezone=zone_name)
    return bc


__all__ = [
    "BusinessClock",
    "ClockFormat",
    "ClockLanguage",
    "business_clock",
    "clock_language",
    "day_said",
    "load_clock",
    "parse_time_said",
    "range_said",
    "time_said",
    "when_said",
]

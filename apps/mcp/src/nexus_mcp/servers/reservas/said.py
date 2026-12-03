"""Las horas del negocio en lo que una herramienta devuelve — spec 091 (research D5).

Contrato en ``specs/091-horas-y-recordatorios/contracts/tool-outputs.md``:

- **3.3.** Una hora va en la zona del negocio (``HH:MM`` o un instante con su
  desfase) y, al lado, el texto con el que se dice en su formato (``*_said``). El
  texto se omite cuando es el mismo ``HH:MM`` (negocios en 24 h): reciben lo de
  siempre, sin claves de más.
- **3.4.** Un instante sin desfase que llega como argumento es hora del negocio,
  nunca UTC.
- **3.5.** Un día se corta en la zona del negocio.

El reloj (``BusinessClock``) lo da ``load_clock``, que resuelve el negocio del
contexto: ninguna herramienta acepta un ``tenant_id``.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nexus_api.services.business.clock import BusinessClock


def said(clock: BusinessClock, hhmm: str) -> str | None:
    """``"15:00"`` → ``"3:00 p. m."`` en 12 h; ``None`` en 24 h, donde se dice igual."""
    text = clock.time_said(int(hhmm[:2]), int(hhmm[3:5]))
    return None if text == hhmm else text


def said_at(clock: BusinessClock, at: datetime) -> str | None:
    """La hora de un instante, dicha en la zona y el formato del negocio."""
    return said(clock, clock.local(at).strftime("%H:%M"))


def in_zone(at: datetime, clock: BusinessClock) -> datetime:
    """Requisito 3.4: sin desfase, la hora es la del negocio; con desfase, se respeta."""
    return at.replace(tzinfo=clock.zone) if at.tzinfo is None else at


def day_bounds(clock: BusinessClock, first: date, last: date) -> tuple[datetime, datetime]:
    """Requisito 3.5: de las 00:00 de ``first`` a las 00:00 del día siguiente a
    ``last``, en la zona del negocio. Se usa como ``>= desde`` y ``< hasta``."""
    return (
        datetime.combine(first, time.min, tzinfo=clock.zone),
        datetime.combine(last + timedelta(days=1), time.min, tzinfo=clock.zone),
    )


__all__ = ["day_bounds", "in_zone", "said", "said_at"]

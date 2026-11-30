"""De qué rutina viene lo que se está haciendo — spec 082 (requisitos 13.1 a 13.3).

Una rutina escribe en los mismos sitios que una conversación: con las mismas
herramientas y con el mismo agente. Lo que cambia es **quién lo pidió**, y eso
tiene que poder leerse después: «esto lo movió la rutina de las nueve que puso
Pedro» no es lo mismo que «esto lo movió el agente hablando con alguien».

Va en un contexto y no en un parámetro porque el camino hasta la escritura pasa
por el modelo y por una herramienta cualquiera: pedirle a cada una que lo lleve
de la mano sería pedirle a cada una que se acuerde, y la que se olvidara dejaría
la fila indistinguible sin que nada fallara.

Lo pone el trabajo de la ejecución, alrededor del turno; lo lee el apuntador de
``audit_log``, que lo estampa en cada fila.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class RoutineOrigin:
    """La rutina que originó esto, y la persona que la dejó puesta."""

    schedule_id: uuid.UUID
    created_by: str
    run_id: uuid.UUID | None = None

    def as_dict(self) -> dict[str, str]:
        out = {"schedule_id": str(self.schedule_id), "created_by": self.created_by}
        if self.run_id is not None:
            out["run_id"] = str(self.run_id)
        return out


_current: ContextVar[RoutineOrigin | None] = ContextVar("current_routine", default=None)


def current_routine() -> RoutineOrigin | None:
    return _current.get()


@contextmanager
def routine_context(origin: RoutineOrigin) -> Iterator[RoutineOrigin]:
    token = _current.set(origin)
    try:
        yield origin
    finally:
        _current.reset(token)


__all__ = ["RoutineOrigin", "current_routine", "routine_context"]

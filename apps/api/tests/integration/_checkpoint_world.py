"""Un grafo de mentira que guarda la respuesta con el ``checkpoint`` de verdad.

Spec 102 (fase 5): lo que pasa al guardar la respuesta (una persona tomó el
control, llegó un mensaje nuevo, se editó o se borró uno del turno) se decide
en el nodo ``checkpoint``. Aquí el modelo es de mentira y el nodo es el de
verdad, contra la base de verdad. ``during`` corre en mitad del turno, antes de
guardar: ahí la prueba toma el control, pausa algo o manda otro mensaje.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nexus_worker.runtime.pipeline import make_checkpoint_node

During = Callable[[dict[str, Any]], Awaitable[None]]


class CheckpointPipeline:
    def __init__(
        self,
        *,
        during: During | None = None,
        response: str = "Te espero el martes a las cinco.",
        tool_calls: list[dict[str, Any]] | None = None,
        **extra: Any,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.during = during
        self.response = response
        self.tool_calls = list(tool_calls or [])
        self.extra = extra
        self.node = make_checkpoint_node()

    async def ainvoke(
        self, state: dict[str, Any], config: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.calls.append(dict(state))
        if self.during is not None:
            during, self.during = self.during, None
            await during(state)
        merged: dict[str, Any] = {
            **state,
            "intent": "info",
            "response": self.response,
            "tool_calls": list(self.tool_calls),
            **self.extra,
        }
        update = await self.node(merged)  # type: ignore[arg-type]
        return {**merged, **(update or {})}

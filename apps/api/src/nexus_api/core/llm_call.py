"""Una llamada lógica al modelo (spec 096).

Todo lo que habla con un modelo pasa por aquí: el router del worker (su cadena
de modelos con reintentos), los flujos de Companion y las llamadas directas a
LiteLLM de la API y del worker. Vive en ``nexus_api`` porque cuatro de esas
llamadas están en la API, que no puede importar ``nexus_worker``.

El gestor hace dos cosas:

- abre la **zona sin texto** (criterio 4.4): lo que falle dentro puede llevar
  el prompt o la respuesta en el mensaje, y ningún log lo escribe;
- mide la llamada entera, para su evento de cierre ``llm.call_complete``
  (``contracts/events.md`` §5).

Uso::

    with llm_call(tenant_id=tenant_id, role="respond", model=model) as call:
        for model in chain:
            call.attempt(model)
            ...
        call.answered(model=model, usage=usage)
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from types import TracebackType

from nexus_api.core.log_pipeline import no_text_zone


class LLMCall:
    """Lo que se sabe de una llamada mientras dura."""

    __slots__ = (
        "_started",
        "answered_by",
        "attempts",
        "chain",
        "elapsed_ms",
        "has_tools",
        "model",
        "role",
        "task",
        "tenant_id",
        "usage",
    )

    def __init__(
        self,
        *,
        tenant_id: uuid.UUID | str | None,
        role: str,
        model: str,
        task: str | None,
        has_tools: bool,
        chain: bool,
    ) -> None:
        self.tenant_id = tenant_id
        self.role = role
        self.model = model
        self.task = task
        self.has_tools = has_tools
        #: Una cadena con reintentos (el router): agotarla es ``exhausted``. Una
        #: llamada de un solo intento que falla es ``failed``.
        self.chain = chain
        self.attempts = 0
        self.answered_by: str | None = None
        self.usage: dict[str, int] = {}
        self.elapsed_ms = 0
        self._started = time.perf_counter()

    def attempt(self, model: str) -> None:
        """Un intento más, contra ``model``."""
        self.attempts += 1
        self.model = model

    def answered(self, *, model: str, usage: Mapping[str, int] | None = None) -> None:
        """El modelo ``model`` respondió; ``usage`` son los tokens de ese intento."""
        self.model = model
        self.answered_by = model
        if usage:
            self.usage = dict(usage)

    def finish(self) -> None:
        self.elapsed_ms = int((time.perf_counter() - self._started) * 1000)


class _LLMCallScope:
    __slots__ = ("_call", "_zone")

    def __init__(self, call: LLMCall) -> None:
        self._call = call
        self._zone = no_text_zone()

    def __enter__(self) -> LLMCall:
        self._zone.__enter__()
        return self._call

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._call.finish()
        self._zone.__exit__(exc_type, exc, tb)


def llm_call(
    *,
    tenant_id: uuid.UUID | str | None,
    role: str,
    model: str,
    task: str | None = None,
    has_tools: bool = False,
    chain: bool = False,
) -> _LLMCallScope:
    """Abre una llamada lógica al modelo: zona sin texto y medida."""
    return _LLMCallScope(
        LLMCall(
            tenant_id=tenant_id,
            role=role,
            model=model,
            task=task,
            has_tools=has_tools,
            chain=chain,
        )
    )


__all__ = ["LLMCall", "llm_call"]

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

import asyncio
import contextlib
import contextvars
import time
import uuid
from collections.abc import Mapping
from types import TracebackType

import structlog

from nexus_api.core.log_pipeline import no_text_zone

log = structlog.get_logger(__name__)

#: Los cuatro recuentos de tokens del cierre (contrato ``events.md`` §5).
TOKEN_FIELDS = (
    "prompt_tokens",
    "completion_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


def provider_of(model: str) -> str | None:
    """``anthropic/claude-haiku-5-5`` → ``anthropic``; sin prefijo, ``None``.

    La misma regla que ``nexus_worker.metering.collector.provider_of``: la API
    no puede importar el worker."""
    return model.split("/", 1)[0] if "/" in model else None


class LLMCall:
    """Lo que se sabe de una llamada mientras dura."""

    __slots__ = (
        "_started",
        "answered_by",
        "attempts",
        "chain",
        "elapsed_ms",
        "first_model",
        "has_tools",
        "model",
        "provider",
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
        #: El primer modelo intentado: responder con otro es ``fell_back``.
        self.first_model: str | None = None
        #: El proveedor real del despliegue, si quien llama lo sabe.
        self.provider: str | None = None
        self.answered_by: str | None = None
        self.usage: dict[str, int] = {}
        self.elapsed_ms = 0
        self._started = time.perf_counter()

    def attempt(self, model: str) -> None:
        """Un intento más, contra ``model``."""
        self.attempts += 1
        self.model = model
        if self.first_model is None:
            self.first_model = model

    def served(
        self,
        *,
        provider: str | None = None,
        usage: Mapping[str, int] | None = None,
        has_tools: bool | None = None,
        task: str | None = None,
    ) -> None:
        """Lo que el proveedor dijo del intento en curso (``_record_call`` del
        worker): el proveedor real, sus tokens y si llevaba herramientas."""
        if provider:
            self.provider = provider
        if usage:
            self.usage = dict(usage)
        if has_tools is not None:
            self.has_tools = has_tools
        if task is not None:
            self.task = task

    def answered(self, *, model: str, usage: Mapping[str, int] | None = None) -> None:
        """El modelo ``model`` respondió; ``usage`` son los tokens de ese intento."""
        self.model = model
        self.answered_by = model
        if usage:
            self.usage = dict(usage)

    def finish(self) -> None:
        self.elapsed_ms = int((time.perf_counter() - self._started) * 1000)

    def outcome(self, exc: BaseException | None) -> str:
        if self.answered_by is not None:
            first = self.first_model or self.answered_by
            return "ok" if self.answered_by == first else "fell_back"
        return "exhausted" if self.chain else "failed"


_current: contextvars.ContextVar[LLMCall | None] = contextvars.ContextVar(
    "nexus_llm_call", default=None
)


def current_llm_call() -> LLMCall | None:
    """La llamada lógica abierta en este contexto, si la hay."""
    return _current.get()


def _error_code(exc: BaseException) -> str | None:
    for attr in ("status_code", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int | str) and not isinstance(value, bool) and value != "":
            return str(value)
    return None


def _write_closing(call: LLMCall, exc: BaseException | None) -> None:
    """``llm.call_complete`` (contrato ``events.md`` §5): uno por llamada
    lógica. Se escribe dentro de la zona sin texto: el error no lleva mensaje."""
    outcome = call.outcome(exc)
    tokens = {name: int(call.usage.get(name, 0) or 0) for name in TOKEN_FIELDS}
    provider = call.provider or provider_of(call.model) or "unknown"
    tenant_id = str(call.tenant_id) if call.tenant_id is not None else None
    if outcome in ("ok", "fell_back") or exc is None:
        log.info(
            "llm.call_complete",
            tenant_id=tenant_id,
            role=call.role,
            task=call.task,
            provider=provider,
            model=call.model,
            outcome=outcome,
            attempts=call.attempts,
            elapsed_ms=call.elapsed_ms,
            has_tools=call.has_tools,
            prompt_tokens=tokens["prompt_tokens"],
            completion_tokens=tokens["completion_tokens"],
            cache_read_input_tokens=tokens["cache_read_input_tokens"],
            cache_creation_input_tokens=tokens["cache_creation_input_tokens"],
        )
        return
    # Una llamada cortada (el turno o el flujo se cancelan) no es un fallo del
    # modelo: aviso, no error.
    write = log.warning if isinstance(exc, asyncio.CancelledError) else log.error
    write(
        "llm.call_complete",
        tenant_id=tenant_id,
        role=call.role,
        task=call.task,
        provider=provider,
        model=call.model,
        outcome=outcome,
        attempts=call.attempts,
        elapsed_ms=call.elapsed_ms,
        has_tools=call.has_tools,
        prompt_tokens=tokens["prompt_tokens"],
        completion_tokens=tokens["completion_tokens"],
        cache_read_input_tokens=tokens["cache_read_input_tokens"],
        cache_creation_input_tokens=tokens["cache_creation_input_tokens"],
        error=exc,
        error_code=_error_code(exc),
    )


class _LLMCallScope:
    __slots__ = ("_call", "_token", "_zone")

    def __init__(self, call: LLMCall) -> None:
        self._call = call
        self._zone = no_text_zone()
        self._token: contextvars.Token[LLMCall | None] | None = None

    def __enter__(self) -> LLMCall:
        self._zone.__enter__()
        self._token = _current.set(self._call)
        return self._call

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._call.finish()
        try:
            if self._token is not None:
                # Un flujo (generador asíncrono) que se cierra desde otro
                # contexto no puede devolver el suyo: no es motivo para perder
                # el cierre.
                with contextlib.suppress(ValueError):
                    _current.reset(self._token)
                self._token = None
            # Dentro de la zona: el ``error`` del cierre sale sin mensaje.
            _write_closing(self._call, exc)
        finally:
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


__all__ = ["LLMCall", "current_llm_call", "llm_call", "provider_of"]

"""El arnés de turnos de la spec 096 (T016).

Turnos de prueba por el camino de verdad: el consumidor
(``run_inbound_consumer`` y su ``_slot_worker``), el despachador
(``process_inbound`` → ``run_turn``), el grafo compilado y el transporte de
LiteLLM, contra la base de verdad. Lo único de mentira es lo que sale del
proceso:

- la petición al proveedor del modelo (``_proxied_acompletion``), que contesta
  un :class:`Wire` según el papel de la llamada, o falla si se le pide;
- el envío al canal, que apunta un :class:`RecordingAdapter`.

Dos negocios, cada uno con WhatsApp, Instagram y Messenger, y personas de cada
canal: en WhatsApp, con teléfono, con BSUID solo, y con los dos. Todo lo que se
escribe mientras dura :func:`run_turns` sale por la cadena real de logs
(``capture_rendered``), también lo de ``logging`` estándar: las pruebas leen lo
que leería un operador, nunca ``capture_logs()`` (research R9).

Lo usan T017 (ningún identificador en claro), T018 (ningún texto del cliente)
y T028 (cada línea con su negocio).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import json
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any
from unittest import mock

import structlog
from langgraph.checkpoint.memory import MemorySaver
from nexus_channels.base import SendResult, SendStatus
from nexus_worker.runtime import llm as llm_mod
from nexus_worker.runtime import turns as turns_mod
from nexus_worker.runtime.agent_loader import AgentLoader
from nexus_worker.runtime.llm import LiteLLMProvider, LLMRouter
from nexus_worker.runtime.pipeline import build_pipeline
from nexus_worker.streams import consumer as consumer_mod
from nexus_worker.streams.outbound import _drain_tenant

from nexus_api.core.log_pipeline import Rendered, capture_rendered
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    AgentConfig,
    AgentConfigStatus,
    Channel,
    ChannelStatus,
    ChannelType,
    Tenant,
    TenantPlan,
)

STREAM = "nexus:inbound:test096"
GROUP = "nexus-worker-test096"

CHANNELS: tuple[str, ...] = ("whatsapp", "instagram", "messenger")
_TYPE = {
    "whatsapp": ChannelType.WHATSAPP,
    "instagram": ChannelType.INSTAGRAM,
    "messenger": ChannelType.MESSENGER,
}
#: El ``provider`` del canal y de la entrada del stream, como lo ponen los webhooks.
PROVIDER = {"whatsapp": "meta", "instagram": "meta_instagram", "messenger": "meta_messenger"}


def _digits(n: int) -> str:
    """``n`` dígitos al azar; el primero nunca es cero."""
    return str(uuid.uuid4().int)[:n]


# ── personas ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Person:
    """Quien escribe, con los identificadores que Meta da de su canal."""

    channel: str
    user_id: str
    phone: str | None = None
    bsuid: str | None = None

    @property
    def identifiers(self) -> tuple[str, ...]:
        """Todo lo que la identifica y no puede salir en claro en un log."""
        return tuple(dict.fromkeys(v for v in (self.user_id, self.phone, self.bsuid) if v))


def whatsapp_phone() -> Person:
    """Con teléfono: el webhook lo da en dígitos, sin ``+``, y es el ``user_id``."""
    phone = "346" + _digits(8)
    return Person("whatsapp", user_id=phone, phone=phone)


def whatsapp_bsuid() -> Person:
    """Solo con BSUID (spec 050): el BSUID es el ``user_id``."""
    bsuid = "ES." + _digits(18)
    return Person("whatsapp", user_id=bsuid, bsuid=bsuid)


def whatsapp_both() -> Person:
    """Con teléfono y BSUID: el teléfono manda como ``user_id``."""
    phone = "346" + _digits(8)
    return Person("whatsapp", user_id=phone, phone=phone, bsuid="ES." + _digits(18))


def instagram() -> Person:
    return Person("instagram", user_id=_digits(17))


def messenger() -> Person:
    return Person("messenger", user_id=_digits(16))


def wamid_for(person: Person) -> str:
    """Un ``wamid`` como los de Meta: base64 que lleva dentro el número."""
    inner = f"\x15\x02\x00\x12{person.phone or person.user_id}{uuid.uuid4().hex}"
    return "wamid." + base64.b64encode(inner.encode()).decode().rstrip("=")


def social_mid() -> str:
    return "m_" + base64.urlsafe_b64encode(uuid.uuid4().bytes).decode().rstrip("=")


# ── negocios ────────────────────────────────────────────────────────────────


@dataclass
class Shop:
    tenant_id: uuid.UUID
    agent_id: uuid.UUID
    channels: dict[str, uuid.UUID]
    #: El identificador de la cuenta del negocio en cada canal.
    accounts: dict[str, str]


async def make_shop(
    db_session: Any,
    *,
    name: str,
    tools: Sequence[str] = (),
    policies: dict[str, Any] | None = None,
) -> Shop:
    """Un negocio activo con su agente publicado y sus tres canales."""
    tenant_id = uuid.uuid4()
    db_session.add(
        Tenant(
            id=tenant_id,
            name=name,
            slug=f"t096-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
        )
    )
    await db_session.commit()
    channels: dict[str, uuid.UUID] = {}
    accounts: dict[str, str] = {}
    async with get_sessionmaker()() as s, tenant_scoped_session(s, tenant_id):
        agent = Agent(id=uuid.uuid4(), tenant_id=tenant_id, name="Recepción")
        s.add(agent)
        await s.flush()
        s.add(
            AgentConfig(
                tenant_id=tenant_id,
                agent_id=agent.id,
                version=1,
                status=AgentConfigStatus.ACTIVE,
                system_prompt_rendered=f"Eres la recepción de {name}.",
                tools=list(tools),
                channels=[],
                policies=dict(policies or {}),
                created_by="test",
            )
        )
        for kind in CHANNELS:
            account = ("346" + _digits(8)) if kind == "whatsapp" else _digits(15)
            config: dict[str, Any] = (
                {"phone_number_id": _digits(15)} if kind == "whatsapp" else {"page_id": account}
            )
            channel = Channel(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                type=_TYPE[kind],
                provider=PROVIDER[kind],
                provider_identifier=account,
                config=config,
                status=ChannelStatus.ACTIVE,
                agent_id=agent.id,
            )
            s.add(channel)
            channels[kind] = channel.id
            accounts[kind] = account
        await s.commit()
    return Shop(tenant_id=tenant_id, agent_id=agent.id, channels=channels, accounts=accounts)


async def make_shops(db_session: Any, **kw: Any) -> tuple[Shop, Shop]:
    """Los dos negocios de toda prueba de aislamiento."""
    return (
        await make_shop(db_session, name="Barbería Norte", **kw),
        await make_shop(db_session, name="Clínica Sur", **kw),
    )


# ── entradas del stream ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Entry:
    shop: Shop
    person: Person
    content: str
    message_id: str

    def fields(self) -> dict[str, str]:
        """Los campos que el webhook de su canal pone en el stream."""
        out = {
            "tenant_id": str(self.shop.tenant_id),
            "channel_id": str(self.shop.channels[self.person.channel]),
            "user_id": self.person.user_id,
            "content": self.content,
            "provider": PROVIDER[self.person.channel],
            "provider_message_id": self.message_id,
            "kind": "text",
        }
        if self.person.phone:
            out["customer_phone"] = self.person.phone
        if self.person.bsuid:
            out["customer_bsuid"] = self.person.bsuid
        return out


def entry(shop: Shop, person: Person, content: str = "hola") -> Entry:
    message_id = wamid_for(person) if person.channel == "whatsapp" else social_mid()
    return Entry(shop=shop, person=person, content=content, message_id=message_id)


# ── el modelo ───────────────────────────────────────────────────────────────


def text_reply(text: str, *, tokens: tuple[int, int] = (100, 5)) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": text, "tool_calls": []}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
    }


def tool_reply(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """El modelo pide una herramienta (nombre con puntos: el transporte de
    verdad los reescribe en ``_proxied_acompletion``, que aquí no corre)."""
    return {
        "choices": [
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": f"call_{uuid.uuid4().hex[:12]}",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(arguments)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 5},
    }


#: Lo que decide la respuesta: recibe los ``kwargs`` de la llamada y devuelve la
#: respuesta del proveedor, o una excepción que se lanza.
Responder = Callable[[dict[str, Any]], dict[str, Any] | BaseException]


def default_responder(answer: str = "Perfecto, te lo miro.") -> Responder:
    def respond(kwargs: dict[str, Any]) -> dict[str, Any] | BaseException:
        role = (kwargs.get("metadata") or {}).get("role")
        return text_reply("info" if role == "classify" else answer)

    return respond


class Wire:
    """El proveedor del modelo. Apunta cada llamada y contesta con ``responder``."""

    def __init__(self, responder: Responder | None = None) -> None:
        self.responder = responder or default_responder()
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, _litellm: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(kwargs)
        out = self.responder(kwargs)
        if isinstance(out, BaseException):
            raise out
        return out


def pipeline() -> Any:
    """El grafo de verdad con el transporte de verdad (``LiteLLMProvider``)."""
    router = LLMRouter(
        provider=LiteLLMProvider(context_management=None),
        classify_model="t/c",
        respond_model="t/r",
        fallback_model="t/f",
    )
    return build_pipeline(
        agent_loader=AgentLoader(),
        llm_router=router,
        checkpointer=MemorySaver(),
        use_ucm_formatter=False,
    )


# ── el canal ────────────────────────────────────────────────────────────────


@dataclass
class RecordingAdapter:
    """El envío al canal: apunta y contesta que salió."""

    provider: str
    sent: list[dict[str, Any]] = field(default_factory=list)

    def _ok(self, kwargs: dict[str, Any]) -> SendResult:
        self.sent.append(kwargs)
        mid = "wamid." + uuid.uuid4().hex if self.provider == "meta" else social_mid()
        return SendResult(provider_message_id=mid, status=SendStatus.SENT)

    async def send_text(self, **kwargs: Any) -> SendResult:
        return self._ok(kwargs)

    async def send_interactive(self, **kwargs: Any) -> SendResult:
        return self._ok(kwargs)

    async def send_template(self, **kwargs: Any) -> SendResult:
        return self._ok(kwargs)

    async def send_reaction(self, **kwargs: Any) -> SendResult:
        return self._ok(kwargs)


def adapters() -> dict[str, RecordingAdapter]:
    return {p: RecordingAdapter(provider=p) for p in PROVIDER.values()}


# ── los turnos ──────────────────────────────────────────────────────────────


#: Quién escribe cada línea, en el contexto de logs: ``loop`` el bucle del
#: consumidor (el lector, el sondeo de turnos, los ``_slot_worker``) y, dentro,
#: cada unidad su ``Segment.unit``.
TASK_KEY = "t096_task"


@dataclass(frozen=True)
class Segment:
    """Un tramo de la salida: lo que se escribió mientras duró una unidad de
    trabajo de un negocio. ``kind`` es ``entry`` (``handle_entry``: guardar y
    programar; sin ventana, también el turno), ``turn`` (``execute_due_turn``)
    o ``deliver`` (``_drain_tenant``).

    Los tramos pueden solaparse. Mientras corre una entrada, el lector del
    consumidor y el sondeo de turnos siguen en marcha y también escriben:
    redis, por ejemplo, al abrir una conexión (``ci``, 2026-12-09). Y el sondeo
    corre un turno que venza durante el consumo. Por eso cada unidad lleva en
    el contexto de logs su ``unit`` (``TASK_KEY``), y ``lines_in`` solo cuenta
    las líneas del tramo con esa marca o sin ninguna. Una línea de la unidad
    que perdiera el contexto (un hilo, ``clear_contextvars``) no lleva marca, así
    que sí cuenta."""

    kind: str
    tenant_id: uuid.UUID
    start: int
    end: int
    unit: str


@dataclass
class Turns:
    """Lo que pasó: las líneas renderizadas, las llamadas al modelo y los envíos."""

    rendered: Rendered
    wire: Wire
    adapters: dict[str, RecordingAdapter]
    #: Lo que devolvió ``handle_entry`` por entrada, en orden de proceso.
    handled: list[tuple[Entry, bool]]
    #: Los tramos de trabajo, en orden.
    segments: list[Segment]

    @property
    def lines(self) -> list[dict[str, Any]]:
        return self.rendered.lines

    @property
    def text(self) -> str:
        return self.rendered.text

    def lines_in(self, segment: Segment) -> list[dict[str, Any]]:
        """Las líneas del tramo que escribió su unidad: las de su marca y las
        que no llevan ninguna. Las del bucle y las de otra unidad, no."""
        chunk = self.text[segment.start : segment.end]
        lines = [json.loads(raw) for raw in chunk.splitlines() if raw.strip()]
        return [line for line in lines if line.get(TASK_KEY) in (segment.unit, None)]

    def sent(self) -> list[dict[str, Any]]:
        return [call for a in self.adapters.values() for call in a.sent]


class _Recorder:
    """Envuelve las unidades de trabajo para apuntar su tramo de salida y
    marcar sus líneas."""

    def __init__(self, out: Rendered) -> None:
        self.out = out
        self.segments: list[Segment] = []
        self._units = itertools.count(1)

    @contextlib.contextmanager
    def segment(self, kind: str, tenant_id: uuid.UUID) -> Iterator[None]:
        unit = f"{kind}-{next(self._units)}"
        start = len(self.out.text)
        try:
            with structlog.contextvars.bound_contextvars(**{TASK_KEY: unit}):
                yield
        finally:
            self.segments.append(Segment(kind, tenant_id, start, len(self.out.text), unit))

    def turns(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        """``execute_due_turn`` con su tramo ``turn``."""

        async def recorded(*args: Any, **kwargs: Any) -> Any:
            tenant_id, _ = turns_mod.parse_member(kwargs["member"])
            with self.segment("turn", tenant_id):
                return await real(*args, **kwargs)

        return recorded


async def _consume(
    redis: Any,
    pipe: Any,
    entries: Sequence[Entry],
    *,
    recorder: _Recorder,
    slots: int,
    window_ms: int,
    timeout: float,
) -> list[tuple[Entry, bool]]:
    """El consumidor de verdad hasta que cada entrada pasó una vez por
    ``handle_entry``, haya ido bien o no (una que falla no llama a
    ``on_processed`` y queda pendiente: se para igual)."""
    by_id: dict[str, Entry] = {}
    with contextlib.suppress(Exception):
        await redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    for e in entries:
        entry_id = await redis.xadd(STREAM, e.fields())
        by_id[entry_id.decode() if isinstance(entry_id, bytes) else str(entry_id)] = e

    handled: list[tuple[Entry, bool]] = []
    stop = asyncio.Event()
    real = consumer_mod.handle_entry

    async def counted(*args: Any, **kwargs: Any) -> bool:
        raw = kwargs["entry_id"]
        current = by_id[raw.decode() if isinstance(raw, bytes) else str(raw)]
        acked = False
        try:
            with recorder.segment("entry", current.shop.tenant_id):
                acked = await real(*args, **kwargs)
            return acked
        finally:
            handled.append((current, acked))
            if len(handled) >= len(entries):
                stop.set()

    # El bucle y todo lo que arranca (lector, sondeo, ``_slot_worker``) heredan
    # la marca; cada unidad la cambia por la suya. Un turno que venza durante
    # el consumo lo corre el sondeo: también es una unidad, con su tramo.
    with (
        mock.patch.object(consumer_mod, "handle_entry", counted),
        mock.patch.object(
            consumer_mod, "execute_due_turn", recorder.turns(consumer_mod.execute_due_turn)
        ),
        structlog.contextvars.bound_contextvars(**{TASK_KEY: "loop"}),
    ):
        await asyncio.wait_for(
            consumer_mod.run_inbound_consumer(
                redis,
                pipe,
                stream=STREAM,
                group=GROUP,
                consumer_name="c096",
                block_ms=10,
                stop=stop,
                slots=slots,
                max_inflight=max(slots, 1),
                coalesce_window_ms=window_ms,
            ),
            timeout=timeout,
        )
    return handled


async def _run_due_turns(
    redis: Any, pipe: Any, *, recorder: _Recorder, window_ms: int, timeout: float
) -> None:
    """Los turnos programados, por ``execute_due_turn`` de verdad y de uno en
    uno (``limit=1``), con el reloj una hora por delante para que venzan ya. Un
    turno que falla se reprograma más allá de ese reloj: la vuelta termina."""
    recorded = recorder.turns(consumer_mod.execute_due_turn)
    ran = 0

    async def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal ran
        ran += 1
        return await recorded(*args, **kwargs)

    now_ms = int(time.time() * 1000) + 3_600_000
    queue = turns_mod.due_queue(STREAM)
    with mock.patch.object(consumer_mod, "execute_due_turn", counted):
        async with asyncio.timeout(timeout):
            while True:
                before = ran
                await consumer_mod.drain_due_turns(
                    redis,
                    queues=[queue],
                    pipeline=pipe,
                    now_ms=now_ms,
                    limit=1,
                    window_ms=window_ms,
                )
                if ran == before:
                    return


async def run_turns(
    redis: Any,
    entries: Iterable[Entry],
    *,
    wire: Wire | None = None,
    window_ms: int = 3000,
    slots: int = 1,
    deliver: bool = True,
    timeout: float = 60.0,
) -> Turns:
    """Procesa ``entries`` por el consumidor de verdad y, con ``deliver``, envía
    lo que quedó en la bandeja de salida de cada negocio.

    - ``window_ms`` > 0 (por defecto, la ventana de producción): el consumidor
      guarda y programa, y luego cada turno corre por ``execute_due_turn``;
      los mensajes de una misma conversación se juntan en un turno.
    - ``window_ms=0``: el turno corre dentro de ``handle_entry``. Con
      ``slots=1`` todas las entradas pasan, en orden, por el mismo
      ``_slot_worker`` (turnos intercalados).

    ``redis`` es el de la prueba (``fake_redis``): el mismo que ve el resto del
    proceso por ``get_redis()``."""
    batch = list(entries)
    wire = wire or Wire()
    registry = adapters()
    shops = list({e.shop.tenant_id: e.shop for e in batch}.values())
    pipe = pipeline()
    with mock.patch.object(llm_mod, "_proxied_acompletion", wire), capture_rendered() as out:
        recorder = _Recorder(out)
        handled = await _consume(
            redis, pipe, batch, recorder=recorder, slots=slots, window_ms=window_ms, timeout=timeout
        )
        if window_ms > 0:
            await _run_due_turns(
                redis, pipe, recorder=recorder, window_ms=window_ms, timeout=timeout
            )
        if deliver:
            for shop in shops:
                with recorder.segment("deliver", shop.tenant_id):
                    await _drain_tenant(
                        get_sessionmaker(),
                        shop.tenant_id,
                        registry,  # type: ignore[arg-type]
                        batch_size=50,
                    )
    return Turns(
        rendered=out,
        wire=wire,
        adapters=registry,
        handled=handled,
        segments=recorder.segments,
    )


__all__ = [
    "CHANNELS",
    "PROVIDER",
    "TASK_KEY",
    "Entry",
    "Person",
    "RecordingAdapter",
    "Segment",
    "Shop",
    "Turns",
    "Wire",
    "default_responder",
    "entry",
    "instagram",
    "make_shop",
    "make_shops",
    "messenger",
    "pipeline",
    "run_turns",
    "social_mid",
    "text_reply",
    "tool_reply",
    "wamid_for",
    "whatsapp_both",
    "whatsapp_bsuid",
    "whatsapp_phone",
]

"""Bug ``ubicacion-sale-como-texto`` (2026-12-10).

A «¿Dónde están ubicados?», el cliente de Jemma's Hair Salón recibió el texto
literal ``[location:lat=10.492600,lon=-66.852800]Jemma's Hair Salón — Chacao``:

- ``notification.send_location`` guardaba esa marca;
- el despachador no sabe mandar una ubicación y la mandaba como texto;
- y las coordenadas las escribía el modelo.

Decisión de Luis: la dirección de la ficha, en texto, sin pin. Con varias sedes,
el agente pregunta cuál, y una regla del agente manda.

Estas pruebas fijan tres cosas:

1. la herramienta no se le ofrece al modelo;
2. cada turno lleva la nota de la ubicación;
3. ninguna marca interna sale hacia el cliente, ni como texto ni como pie.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from nexus_api.db.models import Message, MessageDirection, MessageStatus

from nexus_worker.runtime.agent_loader import AgentBundle
from nexus_worker.runtime.pipeline import (
    _INTENT_CATEGORIES,
    _build_handler_messages,
    _filter_tools_for_intent_with_composio,
)
from nexus_worker.streams import outbound
from nexus_worker.streams.outbound import InternalMarkerError, _dispatch_message

pytestmark = [pytest.mark.unit]

_LOCATION_TOOL = "notification.send_location"


def _bundle(tools: frozenset[str]) -> AgentBundle:
    return AgentBundle(
        tenant_id=uuid.uuid4(),
        version=1,
        version_id=uuid.uuid4(),
        system_prompt="Eres Sofía.\nSedes:\n- Chacao: Local 3, Residencias Chacao, C. Sucre.",
        tools=tools,
    )


# ── 1. La herramienta no se ofrece ──────────────────────────────────────────


@pytest.mark.parametrize("intent", sorted(_INTENT_CATEGORIES))
def test_send_location_is_never_offered_even_when_whitelisted(intent: str) -> None:
    bundle = _bundle(frozenset({_LOCATION_TOOL, "notification.send_image"}))
    offered = _filter_tools_for_intent_with_composio(bundle, intent)
    assert _LOCATION_TOOL not in offered


def test_the_other_native_tools_are_still_offered() -> None:
    bundle = _bundle(frozenset({_LOCATION_TOOL, "notification.send_image"}))
    assert "notification.send_image" in _filter_tools_for_intent_with_composio(bundle, "info")


# ── 2. La nota de la ubicación ──────────────────────────────────────────────


def _systems() -> list[str]:
    state = {"tenant_id": str(uuid.uuid4()), "channel_type": "whatsapp", "user_message": "hola"}
    msgs = _build_handler_messages(state, _bundle(frozenset()), intent="info", kg_snapshot="")  # type: ignore[arg-type]
    return [m["content"] for m in msgs if m["role"] == "system"]


def test_every_turn_carries_the_location_note() -> None:
    [note] = [c for c in _systems() if "Sedes" in c and "address" in c]
    assert "ask which one" in note
    assert "rules" in note
    assert "Never invent" in note
    # Sin sedes, la dirección puede estar escrita en la información del negocio.
    assert "If no location is registered" in note
    assert "business information" in note


def test_the_location_note_goes_before_the_turn_clock_so_it_stays_cached() -> None:
    systems = _systems()
    location = next(i for i, c in enumerate(systems) if "Sedes" in c and "address" in c)
    clock = next(i for i, c in enumerate(systems) if "zona horaria del negocio" in c)
    assert location < clock


# ── 3. Ninguna marca interna sale hacia el cliente ──────────────────────────


class _Recording:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        if not name.startswith("send_"):
            raise AttributeError(name)

        async def _record(**kwargs: Any) -> Any:
            self.calls.append((name, kwargs))
            return type("R", (), {"provider_message_id": "wamid.T", "cost_usd_estimate": None})()

        return _record


def _row(**overrides: Any) -> Message:
    row = Message(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        direction=MessageDirection.OUTBOUND,
        status=MessageStatus.PENDING,
        content=overrides.pop("content", "hola"),
        tool_calls=[],
    )
    for column in (
        "template_payload",
        "interactive_payload",
        "reaction_emoji",
        "reaction_target_wamid",
        "media_kind",
        "media_s3_key",
        "media_filename",
        "context_message_id",
    ):
        setattr(row, column, None)
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


async def _dispatch(msg: Message) -> _Recording:
    adapter = _Recording()
    await _dispatch_message(
        adapter=adapter,
        msg=msg,
        from_phone="+584249018017",
        recipient="584241234567",
        tenant_id=uuid.uuid4(),
        channel_id=uuid.uuid4(),
    )
    return adapter


async def test_a_location_marker_never_reaches_the_customer() -> None:
    msg = _row(content="[location:lat=10.492600,lon=-66.852800]Jemma's Hair Salón — Chacao")
    adapter = _Recording()
    with pytest.raises(InternalMarkerError):
        await _dispatch_message(
            adapter=adapter,
            msg=msg,
            from_phone="+584249018017",
            recipient="584241234567",
            tenant_id=uuid.uuid4(),
            channel_id=uuid.uuid4(),
        )
    assert adapter.calls == []


async def test_a_media_row_without_its_file_does_not_send_its_marker() -> None:
    """``send_audio`` guarda ``[audio]``; sin archivo, la fila caía al texto."""
    adapter = _Recording()
    with pytest.raises(InternalMarkerError):
        await _dispatch_message(
            adapter=adapter,
            msg=_row(content="[audio]", media_kind="audio"),
            from_phone="+584249018017",
            recipient="584241234567",
            tenant_id=uuid.uuid4(),
            channel_id=uuid.uuid4(),
        )
    assert adapter.calls == []


async def test_products_without_catalog_never_fall_back_to_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un componente sin cuerpo guarda ``[interactive]``; sin catálogo, iba como texto."""
    monkeypatch.setattr(outbound, "products_without_catalog", lambda *_: True)
    adapter = _Recording()
    with pytest.raises(InternalMarkerError):
        await _dispatch_message(
            adapter=adapter,
            msg=_row(content="[interactive]", interactive_payload={"products": ["sku-1"]}),
            from_phone="+584249018017",
            recipient="584241234567",
            tenant_id=uuid.uuid4(),
            channel_id=uuid.uuid4(),
        )
    assert adapter.calls == []


async def test_text_that_only_looks_like_a_marker_goes_out_intact() -> None:
    adapter = await _dispatch(_row(content="[Nota] mañana cerramos a las 5"))
    [(method, kwargs)] = adapter.calls
    assert (method, kwargs["text"]) == ("send_text", "[Nota] mañana cerramos a las 5")


class _Storage:
    async def presign_get(self, key: str) -> str:
        return f"https://media.example/{key}"


@pytest.mark.parametrize("marker", ["[image]", "[video]", "[media:image]"])
async def test_a_marker_caption_is_sent_as_no_caption(
    monkeypatch: pytest.MonkeyPatch, marker: str
) -> None:
    monkeypatch.setattr(outbound, "get_media_storage", lambda: _Storage())
    kind = "video" if "video" in marker else "image"
    adapter = await _dispatch(_row(content=marker, media_kind=kind, media_s3_key="t/x"))
    [(method, kwargs)] = adapter.calls
    assert method == f"send_{kind}"
    assert kwargs["caption"] is None


async def test_a_real_caption_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbound, "get_media_storage", lambda: _Storage())
    adapter = await _dispatch(
        _row(content="Nuestra lista de precios", media_kind="image", media_s3_key="t/x")
    )
    [(_, kwargs)] = adapter.calls
    assert kwargs["caption"] == "Nuestra lista de precios"


def test_a_refused_marker_is_parked_failed_with_its_own_code() -> None:
    msg = _row(content="[location:lat=1.000000,lon=2.000000]X")
    outbound._fail_internal_marker(msg, uuid.uuid4())
    assert msg.status == MessageStatus.FAILED
    assert msg.failure_code == "internal_marker"
    assert msg.failed_at is not None

"""Spec 102 (T046, requisitos 8.1 a 8.3 y 4.5a): lo que el agente no puede leer.

Sin base: cómo se lee cada mensaje del turno (``dispatcher.content_facts``), la nota
de sistema que recibe el manejador y que el ilegible repetido calla sin modelo. La
marca en la fila saliente y la búsqueda del aviso anterior leen la base: están en
``apps/api/tests/integration/test_102_unreadable.py``.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from nexus_worker.runtime import pipeline
from nexus_worker.runtime.agent_loader import AgentBundle
from nexus_worker.runtime.dispatcher import content_facts


def _row(content: str = "", **kw: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": uuid.uuid4(),
        "content": content,
        "kind": "text",
        "details": None,
        "media_kind": None,
        "media_s3_key": None,
        "reaction_emoji": None,
    }
    row.update(kw)
    return row


UNSUPPORTED = {"kind": "unsupported", "details": {"platform_type": "poll"}}
VIEW_ONCE = {
    "kind": "unsupported",
    "details": {"platform_type": "unsupported", "subtype": "view_once"},
}


# ── qué es ilegible ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "rows",
    [
        [_row("[unsupported:poll]", **UNSUPPORTED)],
        [_row("[unsupported:unsupported]", **VIEW_ONCE)],
        # La descarga falló: hay tipo de archivo y no hay archivo.
        [_row("[media:image]", kind="image", media_kind="image")],
        # Se descargó y no se pudo leer.
        [_row("[media:audio]", kind="audio", media_kind="audio", media_s3_key="k/a.ogg")],
        # Una fila de antes de la 102, sin tipo.
        [_row("[unsupported:poll]", kind=None)],
        [_row("[unsupported:poll]", **UNSUPPORTED), _row("[media:video]", media_kind="video")],
    ],
)
def test_a_turn_of_only_unreadable_content(rows: list[dict[str, Any]]) -> None:
    facts = content_facts(rows, notes={})
    assert facts["unreadable"] == "only"
    assert facts["media"] is False


def test_a_read_file_is_readable_and_vetoes_the_silence() -> None:
    row = _row("[media:image]", kind="image", media_kind="image", media_s3_key="k/i.jpg")
    facts = content_facts([row], notes={row["id"]: "[descripción de imagen]: una factura"})
    assert facts["unreadable"] is None
    assert facts["media"] is True


def test_a_processing_error_is_unreadable() -> None:
    row = _row("[media:document]", kind="document", media_kind="document", media_s3_key="k/d")
    facts = content_facts([row], notes={row["id"]: "[media-processing-error]: unsupported"})
    assert facts["unreadable"] == "only"


def test_text_and_something_unreadable_is_a_mixed_turn() -> None:
    facts = content_facts(
        [_row("Te mando la foto"), _row("[unsupported:unsupported]", **VIEW_ONCE)], notes={}
    )
    assert facts["unreadable"] == "mixed"


def test_a_caption_is_readable_even_if_its_file_is_not() -> None:
    row = _row("[media:image]¿esto se puede arreglar?", kind="image", media_kind="image")
    facts = content_facts([row], notes={})
    assert facts["unreadable"] == "mixed"
    assert facts["question"] is True


@pytest.mark.parametrize(
    "row",
    [
        _row("[sticker]", kind="sticker", media_kind="sticker", media_s3_key="k/s.webp"),
        _row("[media:sticker]", kind="sticker", media_kind="sticker"),
        _row("👍"),
        _row("[reaction:👍:on=wamid.x]", kind="reaction", reaction_emoji="👍"),
    ],
)
def test_stickers_reactions_and_emojis_are_neither_unreadable_nor_media(
    row: dict[str, Any],
) -> None:
    facts = content_facts([row], notes={})
    assert facts == {"media": False, "question": False, "unreadable": None}


@pytest.mark.parametrize(
    "row",
    [
        _row("[location:lat=40.4,lon=-3.7]Sol", kind="location"),
        _row("[contacts]Ana +34600000000", kind="contacts"),
        _row("Sí", kind="interactive_reply"),
        _row("[order]", kind="order"),
        _row("[shared]https://instagram.com/p/x", kind="shared"),
    ],
)
def test_other_content_is_readable_and_never_silenced(row: dict[str, Any]) -> None:
    facts = content_facts([row], notes={})
    assert facts["unreadable"] is None
    assert facts["media"] is True


@pytest.mark.parametrize("text", ["gracias, ¿cuánto es?", "ok?", "¿y el sábado"])
def test_a_question_mark_is_a_question(text: str) -> None:
    assert content_facts([_row(text)], notes={})["question"] is True


# ── la nota del manejador ────────────────────────────────────────────────────


def _bundle() -> AgentBundle:
    return AgentBundle(
        tenant_id=uuid.uuid4(),
        version=1,
        version_id=uuid.uuid4(),
        system_prompt="Eres la recepción.",
        tools=frozenset(),
        policies={},
    )


def _messages(unreadable: str | None) -> list[dict[str, Any]]:
    state: dict[str, Any] = {"user_message": "[unsupported:poll]", "history": []}
    if unreadable is not None:
        state["turn_content"] = {"mode": "off", "unreadable": unreadable}
    return pipeline._build_handler_messages(
        state,  # type: ignore[arg-type]
        _bundle(),
        intent="fallback",
        kg_snapshot="",
    )


def test_only_unreadable_asks_to_say_so_and_not_to_guess() -> None:
    systems = [m["content"] for m in _messages("only") if m["role"] == "system"]
    assert pipeline.UNREADABLE_NOTE in systems
    assert pipeline.UNREADABLE_MIXED_NOTE not in systems
    assert "never guess" in pipeline.UNREADABLE_NOTE.lower()
    assert "write it" in pipeline.UNREADABLE_NOTE.lower()
    # La regla de idioma sigue siendo la última de sistema (spec 063).
    roles = [m["role"] for m in _messages("only")]
    assert roles[-1] == "user"
    assert systems[-1] != pipeline.UNREADABLE_NOTE


def test_a_mixed_turn_asks_to_answer_the_rest_and_mention_it() -> None:
    systems = [m["content"] for m in _messages("mixed") if m["role"] == "system"]
    assert pipeline.UNREADABLE_MIXED_NOTE in systems
    assert pipeline.UNREADABLE_NOTE not in systems


def test_a_readable_turn_carries_no_note() -> None:
    for unreadable in (None, "repeat"):
        systems = [m["content"] for m in _messages(unreadable) if m["role"] == "system"]
        assert pipeline.UNREADABLE_NOTE not in systems
        assert pipeline.UNREADABLE_MIXED_NOTE not in systems


def test_the_note_is_not_an_addendum() -> None:
    """El addendum cuenta como efecto (``_turn_had_effect``): con la nota en el
    addendum, un turno ilegible nunca se podría descartar."""
    from nexus_worker.runtime.state import new_state

    state = new_state(
        tenant_id=uuid.uuid4(),
        channel_id=uuid.uuid4(),
        user_id="u",
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        inbound_message_id=uuid.uuid4(),
        user_message="[unsupported:poll]",
        turn_content={"mode": "off", "unreadable": "only"},
    )
    assert state["system_addendum"] == ""
    assert state["turn_content"]["unreadable"] == "only"

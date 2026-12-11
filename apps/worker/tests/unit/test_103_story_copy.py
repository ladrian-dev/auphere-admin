"""Spec 103 (T015, D8): la copia de una historia es para la Bandeja, no para el modelo.

La mención en una historia y la respuesta a una historia guardan su foto o su vídeo
(``media_kind`` ``image`` o ``video``, por el mime de la descarga). Esa copia:

- no pasa por visión ni por transcripción, ni registra ``media.<tipo>``: la 103 no
  añade llamadas de modelo;
- no cambia lo que el turno lee (``_user_message``) ni cómo se lee
  (``content_facts``): una historia sigue siendo lo que era en la 102, con copia o
  sin ella.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from nexus_worker.runtime import dispatcher

MENTION = "[unsupported:story_mention]"


class _Processor:
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def process(self, *, s3_key: str, media_kind: str, **_kw: Any) -> Any:
        self.seen.append(media_kind)
        return SimpleNamespace(kind=media_kind, text=None, error="sin leer", duration_seconds=None)


@pytest.fixture
def processor(monkeypatch: pytest.MonkeyPatch) -> _Processor:
    proc = _Processor()
    monkeypatch.setattr(dispatcher, "get_media_processor", lambda: proc)
    return proc


@pytest.fixture
def units(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    recorded: list[str] = []

    async def record(*, kind: str, **_kw: Any) -> None:
        recorded.append(kind)

    monkeypatch.setattr(dispatcher, "record_media_unit", record)
    return recorded


def _story(content: str, relation: str, media_kind: str | None) -> dict[str, Any]:
    """Una fila ``story``; con ``media_kind``, con su copia guardada."""
    return {
        "id": uuid.uuid4(),
        "content": content,
        "kind": "story",
        "details": {"url": "https://lookaside.fbsbx.com/x", "relation": relation},
        "media_kind": media_kind,
        "media_s3_key": f"k/{uuid.uuid4().hex}" if media_kind else None,
        "media_mime": {"image": "image/jpeg", "video": "video/mp4"}.get(media_kind or ""),
        "media_filename": None,
        "media_transcript": None,
        "provider_message_id": f"m_{uuid.uuid4().hex}",
        "reaction_emoji": None,
    }


def _turn(*rows: dict[str, Any]) -> Any:
    return SimpleNamespace(
        messages=list(rows),
        ref=SimpleNamespace(tenant_id=uuid.uuid4()),
        channel_provider="meta_instagram",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("media_kind", ["image", "video", "document"])
@pytest.mark.parametrize(
    ("content", "relation"),
    [(MENTION, "mention"), ("mira esto", "mention"), ("¡qué lindo!", "reply")],
)
async def test_a_story_copy_never_reaches_a_model(
    processor: _Processor, units: list[str], content: str, relation: str, media_kind: str
) -> None:
    turn = _turn(_story(content, relation, media_kind))
    notes = await dispatcher._process_media(turn)
    assert processor.seen == [], "ni visión ni transcripción"
    assert units == [], f"ni media.{media_kind}"
    assert notes == {}
    assert dispatcher._user_message(turn, notes) == content


@pytest.mark.asyncio
async def test_a_photo_beside_a_story_is_still_described(
    processor: _Processor, units: list[str]
) -> None:
    photo = _story("[media:image]", "mention", "image") | {"kind": "image", "details": None}
    turn = _turn(_story("¡qué lindo!", "reply", "video"), photo)
    await dispatcher._process_media(turn)
    assert processor.seen == ["image"], "la imagen de siempre sí se describe"
    assert units == ["image"]


@pytest.mark.parametrize("media_kind", ["image", "video", "document"])
@pytest.mark.parametrize(
    ("content", "relation"),
    [
        (MENTION, "mention"),
        ("mira esto", "mention"),
        ("¡qué lindo!", "reply"),
        ("¿abren?", "reply"),
    ],
)
def test_the_copy_does_not_change_how_the_turn_reads(
    content: str, relation: str, media_kind: str
) -> None:
    """Lo mismo que en la 102: con copia o sin ella, una historia con texto es
    contenido nuevo y legible, y una mención sin texto, ilegible."""
    without = dispatcher.content_facts([_story(content, relation, None)], notes={})
    with_copy = dispatcher.content_facts([_story(content, relation, media_kind)], notes={})
    assert with_copy == without

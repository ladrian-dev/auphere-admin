"""Spec 102, T025: ningún sticker pasa por visión (3.3).

Un sticker vale lo que un 👍 (decisión 3 de Luis): describirlo no aporta y cuesta
una llamada. Ni solo ni con otros mensajes llama al procesador ni registra
``media.sticker``; el modelo lo lee como ``[sticker]``. Una imagen sí pasa,
como siempre.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from nexus_worker.runtime import dispatcher

pytestmark = pytest.mark.asyncio


class _Processor:
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def process(self, *, s3_key: str, media_kind: str, **_kw: Any) -> Any:
        self.seen.append(media_kind)
        # Sin texto: guardar la transcripción pediría la base, que aquí no hay.
        return SimpleNamespace(kind=media_kind, text=None, error="sin leer", duration_seconds=None)


def _row(content: str, media_kind: str | None) -> dict[str, Any]:
    return {
        "id": uuid.uuid4(),
        "content": content,
        "media_kind": media_kind,
        "media_s3_key": f"k/{uuid.uuid4().hex}" if media_kind else None,
        "media_mime": "image/webp" if media_kind else None,
        "media_filename": None,
        "media_transcript": None,
        "provider_message_id": f"wamid.{uuid.uuid4().hex}",
        "kind": media_kind or "text",
    }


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


def _turn(*rows: dict[str, Any]) -> Any:
    return SimpleNamespace(
        messages=list(rows),
        ref=SimpleNamespace(tenant_id=uuid.uuid4()),
        channel_provider="meta",
    )


async def test_a_lone_sticker_is_not_described(processor: _Processor, units: list[str]) -> None:
    turn = _turn(_row("[media:sticker]", "sticker"))
    notes = await dispatcher._process_media(turn)
    assert processor.seen == []
    assert units == [], "ni media.sticker"
    assert dispatcher._user_message(turn, notes) == "[sticker]"


async def test_a_sticker_with_text_and_a_photo(processor: _Processor, units: list[str]) -> None:
    turn = _turn(
        _row("[media:sticker]", "sticker"),
        _row("mira este corte", None),
        _row("[media:image]", "image"),
    )
    notes = await dispatcher._process_media(turn)
    assert processor.seen == ["image"], "la imagen sí se describe"
    assert units == ["image"]
    said = dispatcher._user_message(turn, notes)
    assert said.startswith("[sticker]\nmira este corte\n[media:image]")

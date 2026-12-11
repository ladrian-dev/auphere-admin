"""Spec 103 (T015, D8): la historia trae su archivo para la descarga de siempre.

Una mención en una historia y una respuesta a una historia llevan la URL del
CDN de Meta, que caduca. El adaptador la entrega como ``media`` (``url:…``, como
los adjuntos), con el texto de la persona de pie, para que la copia se guarde
por la misma descarga. Solo una URL ``https`` de un host de Meta: cualquier otra
se queda en ``details`` y no se descarga nunca. El tipo, los datos y el texto
no cambian.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from nexus_channels.base import InboundMessageKind
from nexus_channels.meta_social.webhook_adapter import URL_MEDIA_PREFIX, iter_events

_CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures/kinds_102/meta_social.json").read_text()
)
_CDN = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id="


def _inbound(case: dict[str, Any]) -> Any:
    payload = {"object": "instagram", "entry": [{"id": "IGACC1", "time": 1, "messaging": [case]}]}
    (event,) = iter_events(payload)
    return event.inbound


def _mention(url: str, text: str | None = None) -> dict[str, Any]:
    case = copy.deepcopy(_CASES["story_mention"])
    case["message"]["attachments"][0]["payload"]["url"] = url
    if text is not None:
        case["message"]["text"] = text
    return case


def _reply(url: str) -> dict[str, Any]:
    case = copy.deepcopy(_CASES["story_reply"])
    case["message"]["reply_to"]["story"]["url"] = url
    return case


def test_a_story_mention_hands_its_file_to_the_usual_download() -> None:
    inbound = _inbound(_CASES["story_mention"])
    assert inbound.kind is InboundMessageKind.STORY
    assert inbound.media is not None
    assert inbound.media.provider_media_id == URL_MEDIA_PREFIX + _CDN + "13"
    assert inbound.media.caption is None
    assert inbound.details == {"url": _CDN + "13", "relation": "mention"}
    assert inbound.text is None


def test_a_story_reply_hands_its_file_and_keeps_what_was_said() -> None:
    inbound = _inbound(_CASES["story_reply"])
    assert inbound.kind is InboundMessageKind.STORY
    assert inbound.media is not None
    assert inbound.media.provider_media_id == URL_MEDIA_PREFIX + _CDN + "14"
    assert inbound.media.caption == "¡qué lindo!"
    assert inbound.text == "¡qué lindo!"
    assert inbound.details == {"url": _CDN + "14", "relation": "reply"}


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/story.jpg",
        "http://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1",
        "https://lookaside.fbsbx.com.evil.example/x",
        "https://evilfbcdn.net/x.mp4",
        "https://scontent.cdninstagram.com@evil.example/x.jpg",
        "ftp://lookaside.fbsbx.com/x",
    ],
)
def test_a_url_outside_meta_is_never_downloaded(url: str) -> None:
    for case in (_mention(url), _reply(url)):
        inbound = _inbound(case)
        assert inbound.kind is InboundMessageKind.STORY
        assert inbound.media is None, url


@pytest.mark.parametrize(
    "url",
    [
        "https://scontent-mad1-1.cdninstagram.com/v/t51/story.jpg?x=1",
        "https://video.xx.fbcdn.net/v/t42/story.mp4",
    ],
)
def test_every_meta_cdn_is_accepted(url: str) -> None:
    inbound = _inbound(_mention(url, text="mira"))
    assert inbound.media is not None
    assert inbound.media.provider_media_id == URL_MEDIA_PREFIX + url
    assert inbound.media.caption == "mira"

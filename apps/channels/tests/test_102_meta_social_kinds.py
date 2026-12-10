"""Spec 102, T005: cada tipo de Instagram y Messenger entra con su tipo y sus datos (1.1, 1.4).

Un ejemplo por tipo, de ``fixtures/kinds_102/meta_social.json``. Las formas de
``ig_reel``, ``story_mention``, la respuesta a una historia, ``fallback`` y
``message_edit`` salen de la documentación de Meta y se comprueban en staging.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nexus_channels.base import InboundMessageKind
from nexus_channels.message_kinds import stored_kind
from nexus_channels.meta_social.webhook_adapter import SocialEvent, iter_events

_CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures/kinds_102/meta_social.json").read_text()
)
_CDN = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id="


def _event(name: str) -> SocialEvent:
    payload = {
        "object": "instagram",
        "entry": [{"id": "IGACC1", "time": 1, "messaging": [_CASES[name]]}],
    }
    (event,) = iter_events(payload)
    return event


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("text", "text"),
        ("text_quoting", "text"),
        ("image", "image"),
        ("image_with_text", "image"),
        ("video", "video"),
        ("audio", "audio"),
        ("file", "document"),
        ("sticker", "sticker"),
        ("animated_image", "image"),
        ("share", "shared"),
        ("share_with_text", "shared"),
        ("ig_reel", "shared"),
        ("fallback", "shared"),
        ("story_mention", "story"),
        ("story_reply", "story"),
        ("unknown_attachment", "unsupported"),
        ("quick_reply", "interactive_reply"),
        ("postback", "interactive_reply"),
        ("reaction", "reaction"),
        ("unreact", "reaction"),
    ],
)
def test_each_type_gets_its_stored_kind(name: str, kind: str) -> None:
    event = _event(name)
    assert event.kind == "message"
    assert event.inbound is not None
    assert stored_kind(event.inbound.kind.value) == kind


def test_text_with_a_share_keeps_both() -> None:
    inbound = _event("share_with_text").inbound
    assert inbound is not None
    assert inbound.text == "mira esto"
    assert inbound.details == {"url": "https://www.instagram.com/p/ABC/", "platform_type": "share"}


@pytest.mark.parametrize(
    ("name", "details"),
    [
        ("share", {"url": "https://www.instagram.com/p/ABC/", "platform_type": "share"}),
        ("ig_reel", {"url": _CDN + "12", "platform_type": "ig_reel"}),
        ("fallback", {"url": "https://example.com/x", "platform_type": "fallback"}),
        ("story_mention", {"url": _CDN + "13", "relation": "mention"}),
        ("story_reply", {"url": _CDN + "14", "relation": "reply"}),
        ("quick_reply", {"reply_id": "DAY_TOMORROW", "title": "Mañana", "source": "quick_reply"}),
        ("postback", {"reply_id": "BOOK", "title": "Reservar", "source": "postback"}),
        ("reaction", {"opens_turn": False}),
    ],
)
def test_details_by_type(name: str, details: dict[str, Any]) -> None:
    inbound = _event(name).inbound
    assert inbound is not None
    assert inbound.details == details


def test_a_story_reply_keeps_its_text() -> None:
    inbound = _event("story_reply").inbound
    assert inbound is not None
    assert inbound.text == "¡qué lindo!"


def test_a_link_that_is_not_http_is_not_kept() -> None:
    item = json.loads(json.dumps(_CASES["share"]))
    item["message"]["attachments"][0]["payload"]["url"] = "javascript:alert(1)"
    _CASES["_bad"] = item
    try:
        inbound = _event("_bad").inbound
    finally:
        del _CASES["_bad"]
    assert inbound is not None
    assert inbound.details == {"url": None, "platform_type": "share"}


def test_an_unknown_attachment_keeps_what_it_was() -> None:
    inbound = _event("unknown_attachment").inbound
    assert inbound is not None
    assert inbound.details is not None
    assert inbound.details["platform_type"] == "template"
    assert json.loads(inbound.details["raw"])["mid"] == "m_K16"


@pytest.mark.parametrize("name", ["text", "image", "video", "audio", "file", "sticker"])
def test_plain_and_media_types_carry_no_details(name: str) -> None:
    inbound = _event(name).inbound
    assert inbound is not None
    assert inbound.details is None


def test_an_edit_is_its_own_event_with_the_new_text() -> None:
    event = _event("message_edit")
    assert event.kind == "edit"
    assert event.detail == "m_K1"
    assert event.inbound is not None
    assert event.inbound.kind is InboundMessageKind.EDIT
    assert event.inbound.text == "hola, ¿abren el domingo?"
    assert event.inbound.details == {"target_provider_id": "m_K1", "num_edit": 1}


def test_a_delete_is_still_its_own_event() -> None:
    event = _event("deleted")
    assert event.kind == "deleted"
    assert event.detail == "m_K1"

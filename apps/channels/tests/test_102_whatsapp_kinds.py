"""Spec 102, T004: cada tipo de WhatsApp entra con su tipo y sus datos (1.1, 1.2, 1.4).

Un ejemplo por tipo, de ``fixtures/kinds_102/whatsapp.json``. El tipo del cable se
convierte en el de la base con ``stored_kind``; ningún tipo documentado cae a
``unsupported`` salvo lo que de verdad no se puede leer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nexus_channels.base import InboundMessage, InboundMessageKind
from nexus_channels.message_kinds import RAW_LIMIT_BYTES, stored_kind
from nexus_channels.whatsapp_meta.webhook_adapter import iter_inbound_messages

_CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures/kinds_102/whatsapp.json").read_text()
)


def _parse(name: str) -> InboundMessage:
    envelope = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "34600000001",
                                "phone_number_id": "1065",
                            },
                            "messages": [_CASES[name]],
                        },
                    }
                ],
            }
        ],
    }
    (msg,) = list(iter_inbound_messages(envelope))
    return msg


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("text", "text"),
        ("text_quoting", "text"),
        ("image", "image"),
        ("sticker", "sticker"),
        ("voice", "audio"),
        ("video", "video"),
        ("document", "document"),
        ("location", "location"),
        ("location_out_of_range", "unsupported"),
        ("contacts", "contacts"),
        ("button_reply", "interactive_reply"),
        ("list_reply", "interactive_reply"),
        ("template_button", "interactive_reply"),
        ("order", "order"),
        ("reaction", "reaction"),
        ("reaction_removed", "reaction"),
        ("unsupported_edit", "edit"),
        ("unsupported_other", "unsupported"),
        ("unsupported_bare", "unsupported"),
    ],
)
def test_each_type_gets_its_stored_kind(name: str, kind: str) -> None:
    assert stored_kind(_parse(name).kind.value) == kind


@pytest.mark.parametrize(
    "name", ["text", "text_quoting", "image", "sticker", "voice", "video", "document"]
)
def test_plain_and_media_types_carry_no_details(name: str) -> None:
    assert _parse(name).details is None


def test_a_quote_keeps_its_target() -> None:
    assert _parse("text_quoting").context_message_id == "wamid.PREV"


def test_a_location_keeps_what_arrived() -> None:
    assert _parse("location").details == {
        "lat": 10.4926,
        "lon": -66.8528,
        "name": "Casa",
        "address": "Av. Principal 1",
    }


def test_coordinates_out_of_range_are_not_a_location() -> None:
    msg = _parse("location_out_of_range")
    assert msg.kind is InboundMessageKind.UNSUPPORTED
    assert msg.location is None
    assert msg.details is not None
    assert msg.details["platform_type"] == "location"


def test_contacts_keep_names_and_phones() -> None:
    assert _parse("contacts").details == {
        "contacts": [{"name": "Luis P", "phones": ["+34 600 111 222"]}]
    }


@pytest.mark.parametrize(
    ("name", "details"),
    [
        ("button_reply", {"reply_id": "yes", "title": "Sí", "source": "button"}),
        ("list_reply", {"reply_id": "slot_1", "title": "10:00", "source": "list"}),
        (
            "template_button",
            {"reply_id": "CONFIRM", "title": "Confirmar", "source": "template_button"},
        ),
    ],
)
def test_a_reply_keeps_the_option_chosen(name: str, details: dict[str, str]) -> None:
    assert _parse(name).details == details


def test_an_order_keeps_its_items_and_the_text_the_model_reads() -> None:
    msg = _parse("order")
    assert msg.kind is InboundMessageKind.ORDER
    assert msg.details == {
        "catalog_id": "CAT1",
        "items": [{"product_id": "2291", "quantity": 2, "price": "10.5", "currency": "EUR"}],
    }
    assert msg.text is not None and msg.text.startswith("[PEDIDO_WHATSAPP]")


def test_a_reaction_does_not_open_a_turn_by_itself() -> None:
    assert _parse("reaction").details == {"opens_turn": False}


def test_an_edit_arrives_without_its_target_or_new_text() -> None:
    """Meta manda ``unsupported`` con ``type=edit``: ni el original ni el texto."""
    msg = _parse("unsupported_edit")
    assert msg.kind is InboundMessageKind.EDIT
    assert msg.text is None
    assert msg.details == {"target_provider_id": None, "has_target": False}


@pytest.mark.parametrize(
    ("name", "subtype"), [("unsupported_other", "view_once"), ("unsupported_bare", None)]
)
def test_unsupported_keeps_what_it_was(name: str, subtype: str | None) -> None:
    details = _parse(name).details
    assert details is not None
    assert details["platform_type"] == "unsupported"
    assert details["subtype"] == subtype
    assert json.loads(details["raw"])["id"] == _CASES[name]["id"]


def test_raw_is_capped() -> None:
    big = dict(_CASES["unsupported_other"], padding="x" * (RAW_LIMIT_BYTES * 2))
    _CASES["_big"] = big
    try:
        details = _parse("_big").details
    finally:
        del _CASES["_big"]
    assert details is not None
    assert len(details["raw"].encode()) <= RAW_LIMIT_BYTES


def test_every_wire_kind_has_a_stored_kind() -> None:
    assert all(stored_kind(k.value) is not None for k in InboundMessageKind)

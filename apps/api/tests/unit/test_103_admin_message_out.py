"""Spec 103 (T007, 9.1): el panel lee cada mensaje como lo que es.

``MessageOut`` del panel gana ``format`` y ``readable`` (la vista de
``message_view``), y ``content`` sigue siendo el texto en crudo, para
diagnosticar.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from nexus_api.db.models import Message, MessageDirection, MessageStatus
from nexus_api.schemas.conversation import MessageOut


def _row(**kw: Any) -> Message:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "conversation_id": uuid.uuid4(),
        "created_at": datetime.now(UTC),
        "direction": MessageDirection.INBOUND,
        "status": MessageStatus.DELIVERED,
        "content": "",
        "tool_calls": [],
        "attempts": 0,
    }
    return Message(**{**base, **kw})


@pytest.mark.parametrize(
    ("row", "fmt", "readable"),
    [
        ({"content": "hola"}, "text", "hola"),
        ({"content": "[media:image]", "kind": "image", "media_kind": "image"}, "image", ""),
        (
            {"content": "[location:lat=10.492600,lon=-66.852800]Casa", "kind": "location"},
            "location",
            "Ubicación: Casa",
        ),
        (
            {
                "content": "[reaction:❤:on=wamid.X]",
                "kind": "reaction",
                "reaction_emoji": "❤",
                "reaction_target_wamid": "wamid.X",
            },
            "reaction",
            "Reaccionó ❤ a un mensaje",
        ),
        (
            {"content": "[unsupported:unsupported]"},
            "unsupported",
            "Mensaje no compatible (no se puede ver aquí)",
        ),
        (
            {
                "content": "[template:cita_recordatorio]",
                "direction": MessageDirection.OUTBOUND,
                "template_payload": {"name": "cita_recordatorio", "parameters": []},
            },
            "template",
            "Plantilla «cita_recordatorio»",
        ),
    ],
)
def test_the_panel_gets_the_format_and_a_text_without_marks(
    row: dict[str, Any], fmt: str, readable: str
) -> None:
    out = MessageOut.model_validate(_row(**row))
    assert out.format == fmt
    assert out.readable == readable
    assert out.content == row["content"]
    assert "[" not in (out.readable or "")


def test_a_deleted_message_reads_as_deleted_and_keeps_its_content() -> None:
    out = MessageOut.model_validate(
        _row(content="lo que dijo", deleted_at=datetime.now(UTC), kind="text")
    )
    assert out.readable == "El cliente eliminó este mensaje"
    assert out.content == "lo que dijo"


def test_a_plain_dict_gets_its_view_too() -> None:
    row = _row(content="[media:document]", media_kind="document", media_filename="menu.pdf")
    data = {name: getattr(row, name, None) for name in MessageOut.model_fields}
    data.pop("format", None)
    data.pop("readable", None)
    out = MessageOut.model_validate(data)
    assert out.format == "document"
    assert out.content == "[media:document]"


def test_the_panel_schema_declares_both_fields() -> None:
    props = MessageOut.model_json_schema()["properties"]
    assert {"format", "readable", "content"} <= set(props)

"""Spec 102 (1.1): el tipo de un entrante tal como se guarda, y sus datos.

El adaptador dice qué llegó con :class:`InboundMessageKind` (el tipo «del cable»).
La base lo guarda en ``messages.kind`` con la lista de ``ck_messages_kind``, que
dice ``interactive_reply`` donde el cable dice ``interactive``. Esta es la única
conversión entre las dos: la usan el worker al guardar y las pruebas de paridad.

Los datos (``details``) viajan por el stream como un único campo JSON. Son del
cliente final: el campo nunca va a los registros, y uno roto se descarta sin
perder el mensaje.
"""

from __future__ import annotations

import json
from typing import Any, Final

from nexus_channels.base import InboundMessageKind

#: Los valores de ``ck_messages_kind`` (``data-model.md`` de la 102).
STORED_KINDS: Final[tuple[str, ...]] = (
    "text",
    "image",
    "sticker",
    "audio",
    "video",
    "document",
    "location",
    "contacts",
    "reaction",
    "interactive_reply",
    "edit",
    "delete",
    "order",
    "shared",
    "story",
    "unsupported",
)

_WIRE_TO_STORED: Final[dict[str, str]] = {
    **{kind.value: kind.value for kind in InboundMessageKind},
    InboundMessageKind.INTERACTIVE.value: "interactive_reply",
}

#: Campo del stream que lleva ``details``.
DETAILS_STREAM_FIELD: Final = "details"
#: Tope del JSON original de lo no soportado (``details.raw``).
RAW_LIMIT_BYTES: Final = 8192
#: Tope del campo entero en el stream.
_DETAILS_LIMIT_BYTES: Final = 16384
#: Tope de una URL guardada.
URL_LIMIT: Final = 2048


def stored_kind(wire_kind: str | None) -> str | None:
    """El tipo que se guarda para un tipo del cable, o ``None`` si no se conoce.

    ``None`` deja la columna vacía, como en las filas antiguas: un valor que la
    restricción no conoce nunca hace fallar el guardado de un entrante.
    """
    if wire_kind is None:
        return None
    kind = _WIRE_TO_STORED.get(wire_kind)
    return kind if kind in STORED_KINDS else None


def raw_json(value: Any) -> str:
    """El JSON original de un evento, cortado a ``RAW_LIMIT_BYTES``."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    data = text.encode()
    if len(data) <= RAW_LIMIT_BYTES:
        return text
    return data[:RAW_LIMIT_BYTES].decode(errors="ignore")


def safe_url(value: Any) -> str | None:
    """Una URL ``http(s)`` tal como llegó, o ``None``. Se guarda y no se abre."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url.lower().startswith(("https://", "http://")) or len(url) > URL_LIMIT:
        return None
    return url


def unsupported_details(platform_type: str, subtype: str | None, raw: Any) -> dict[str, Any]:
    return {"platform_type": platform_type, "subtype": subtype, "raw": raw_json(raw)}


def details_to_stream(details: dict[str, Any] | None) -> str | None:
    """``details`` como un único campo del stream, o ``None`` si no hay o no cabe."""
    if not details:
        return None
    text = json.dumps(details, ensure_ascii=False, separators=(",", ":"), default=str)
    return text if len(text.encode()) <= _DETAILS_LIMIT_BYTES else None


def details_from_stream(value: str | None) -> dict[str, Any] | None:
    """El campo del stream de vuelta. Uno ausente o roto da ``None`` y no lanza."""
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None

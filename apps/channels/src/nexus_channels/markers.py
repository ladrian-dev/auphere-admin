"""Las marcas internas del contenido de un mensaje.

Un mensaje guarda en ``content`` un texto que lee el modelo y el panel. Cuando no
es texto del cliente ni del agente, ese texto es una **marca** entre corchetes:
``[media:image]``, ``[location:lat=…,lon=…]Nombre``, ``[template:x] k='v'``,
``[image]``… La escriben el webhook de entrada (``api/webhooks/meta*.py``) y las
herramientas de envío (``nexus_mcp.servers.notification``).

Una marca **nunca** sale hacia el cliente final: ni como texto ni como pie de un
archivo. El bug ``ubicacion-sale-como-texto`` (2026-12-10) mandó
``[location:lat=…]`` a un cliente porque el despachador no sabía qué era. Saber qué
es una marca vive aquí, en un solo sitio, para la API y el worker.

Se reconoce por **prefijo exacto** o por **ficha exacta**, nunca por «empieza por
``[``»: una persona puede escribir «[Nota] mañana cerramos a las 5».
"""

from __future__ import annotations

from typing import Final

#: Marcas que llevan datos detrás: se reconocen por su prefijo.
MARKER_PREFIXES: Final[tuple[str, ...]] = (
    "[location:",
    "[media:",
    "[template:",
    "[interactive:",
    "[reaction:",
    "[unsupported:",
    "[contacts]",
)

#: Marcas que son el contenido entero de la fila: un archivo enviado sin pie, un
#: componente sin cuerpo (``[interactive]``) o el comprobante de un pago.
MARKER_TOKENS: Final[frozenset[str]] = frozenset(
    {
        "[image]",
        "[video]",
        "[audio]",
        "[document]",
        "[sticker]",
        "[interactive]",
        "[comprobante]",
    }
)


def is_internal_marker(text: str | None) -> bool:
    """``True`` si ``text`` es una marca interna y no texto de una persona."""
    if not text:
        return False
    stripped = text.strip()
    return stripped in MARKER_TOKENS or stripped.startswith(MARKER_PREFIXES)


def caption_or_none(text: str | None) -> str | None:
    """El pie de un archivo que se envía: el texto tal cual, o ``None`` si está
    vacío o es una marca."""
    if not text or is_internal_marker(text):
        return None
    return text

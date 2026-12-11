"""Cómo lee una persona un mensaje guardado — spec 103 (D2).

Un mensaje guarda en ``content`` lo que lee el modelo: el texto del cliente o del
agente, o una **marca** entre corchetes (``[media:image]``, ``[location:…]``,
``[template:x] k='v'``…). La Bandeja, el aviso push y el panel no enseñan nunca
esa marca: enseñan lo que sale de aquí.

- Con ``kind`` y ``details`` (la 102), el formato y los datos salen de ellos.
- Sin ``kind`` (las filas de antes de la 102 y las salientes), se traduce la marca
  al leer, sin migrar datos (5.1). La lista es la R12 de ``research.md``, y se
  reconoce por prefijo exacto o por la ficha entera, nunca por «empieza por
  ``[``»: una persona puede escribir «[Nota] mañana cerramos a las 5».

Funciones puras, sin base de datos: quien llama pasa los datos de la fila
(:meth:`MessageFacts.of`) y el idioma de quien lo lee.

**Lo que nunca sale de aquí**: el JSON original de lo no soportado
(``details.raw``), los ids de la plataforma (el mensaje al que apunta una
reacción, ``reply_id``, ``catalog_id``), las coordenadas en crudo (solo dentro del
enlace al mapa, construido con números validados), las instrucciones de un
pedido para el modelo y el código de un OTP.
"""

from __future__ import annotations

import ast
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal

#: Los formatos de un mensaje (``contracts/inbox-thread.md``). ``kind`` del hilo
#: es el tipo de **evento**; el del mensaje se llama ``format`` (D1).
MessageFormat = Literal[
    "text",
    "image",
    "sticker",
    "audio",
    "video",
    "document",
    "location",
    "contacts",
    "interactive_reply",
    "order",
    "shared",
    "story",
    "edit",
    "delete",
    "unsupported",
    "template",
    "interactive",
    "reaction",
]
FORMATS: Final[tuple[str, ...]] = (
    "text",
    "image",
    "sticker",
    "audio",
    "video",
    "document",
    "location",
    "contacts",
    "interactive_reply",
    "order",
    "shared",
    "story",
    "edit",
    "delete",
    "unsupported",
    "template",
    "interactive",
    "reaction",
)
#: Los formatos que son un archivo: el archivo se enseña solo, sin pie inventado.
MEDIA_FORMATS: Final = frozenset({"image", "sticker", "audio", "video", "document"})
#: Lo más largo del resumen de la lista y de la cita.
PREVIEW_CHARS: Final = 140

_TIMES = "\u00d7"

#: ``clave → (español, inglés)``.
_WORDS: Final[dict[str, tuple[str, str]]] = {
    "image": ("Foto", "Photo"),
    "sticker": ("Sticker", "Sticker"),
    "audio": ("Nota de voz", "Voice note"),
    "video": ("Vídeo", "Video"),
    "document": ("Documento", "Document"),
    "location": ("Ubicación", "Location"),
    "contact": ("Contacto", "Contact"),
    "contacts": ("Contactos", "Contacts"),
    "interactive_reply": ("Respuesta", "Reply"),
    "order": ("Pedido", "Order"),
    "order_note": ("Nota del cliente", "Customer note"),
    "more": ("y {n} más", "and {n} more"),
    "shared": ("Publicación compartida", "Shared post"),
    "story_mention": ("Te mencionó en una historia", "Mentioned you in a story"),
    "story_reply": ("Respondió a tu historia", "Replied to your story"),
    "edit": ("El cliente editó un mensaje", "The customer edited a message"),
    "delete": ("El cliente eliminó un mensaje", "The customer deleted a message"),
    "deleted": ("El cliente eliminó este mensaje", "The customer deleted this message"),
    "erased": ("Mensaje borrado", "Message erased"),
    "template": ("Plantilla", "Template"),
    "template_named": ("Plantilla «{name}»", "Template “{name}”"),
    "interactive": ("Mensaje con opciones", "Message with options"),
    "reaction": ("Reacción", "Reaction"),
    "reacted": ("Reaccionó {emoji} a un mensaje", "Reacted {emoji} to a message"),
    "unreacted": ("Quitó su reacción a un mensaje", "Removed their reaction to a message"),
    "receipt": ("Comprobante de pago", "Payment receipt"),
    "unsupported": ("{what} (no se puede ver aquí)", "{what} (can't be shown here)"),
}

#: Lo no soportado, en palabras: por subtipo de WhatsApp o por tipo de la plataforma.
_WHAT: Final[dict[str, tuple[str, str]]] = {
    "view_once": ("Foto o vídeo de ver una vez", "View-once photo or video"),
    "poll": ("Encuesta", "Poll"),
    "poll_creation": ("Encuesta", "Poll"),
    "ephemeral": ("Mensaje temporal", "Disappearing message"),
    "system": ("Aviso de WhatsApp", "WhatsApp notice"),
    "location": ("Ubicación no válida", "Invalid location"),
    "order": ("Pedido", "Order"),
    "template": ("Plantilla", "Template"),
    "button": ("Botón", "Button"),
    "request_welcome": ("Inicio de conversación", "Conversation start"),
    "mensaje": ("Mensaje sin contenido", "Message without content"),
    "text": ("Mensaje sin contenido", "Message without content"),
    "revoked": ("Mensaje eliminado", "Deleted message"),
    "event": ("Evento", "Event"),
}
_WHAT_DEFAULT: Final = ("Mensaje no compatible", "Unsupported message")

#: Instagram y Messenger: adjuntos que son algo compartido (``webhook_adapter``).
_SHARED_TYPES: Final = frozenset({"share", "ig_reel", "reel", "ig_post", "fallback"})
#: Fichas enteras del historial importado (``meta_history_consumer``: ``[<tipo>]``)
#: y de las herramientas de envío. Una lista cerrada: ``[hola]`` es texto.
_TOKENS: Final[dict[str, str]] = {
    "image": "image",
    "video": "video",
    "audio": "audio",
    "document": "document",
    "sticker": "sticker",
    "location": "location",
    "contacts": "contacts",
    "interactive": "interactive",
    "button": "interactive_reply",
    "reaction": "reaction",
    "order": "order",
    "comprobante": "receipt",
    "borrado": "erased",
    **{
        name: "unsupported"
        for name in (
            "mensaje",
            "text",
            "system",
            "unsupported",
            "unknown",
            "ephemeral",
            "request_welcome",
            "revoked",
            "poll",
            "event",
        )
    },
}

_MEDIA_MARK = re.compile(r"^\[media:(?P<kind>image|sticker|audio|video|document)\]", re.DOTALL)
_LOCATION_MARK = re.compile(
    r"^\[location:lat=(?P<lat>[^,\]]*),lon=(?P<lon>[^\]]*)\](?P<rest>.*)$", re.DOTALL
)
_INTERACTIVE_MARK = re.compile(r"^\[interactive:[^:\]]*:[^\]]*\](?P<rest>.*)$", re.DOTALL)
_REACTION_MARK = re.compile(r"^\[reaction:(?P<emoji>.*?):on=[^\]]*\]$", re.DOTALL)
_UNSUPPORTED_MARK = re.compile(r"^\[unsupported:(?P<type>[^\]]*)\]$")
_TEMPLATE_MARK = re.compile(r"^\[template:(?P<name>[^\]]*)\]\s?(?P<rest>.*)$", re.DOTALL)
_ORDER_PREFIX = "[PEDIDO_WHATSAPP]"
_ORDER_LINE = re.compile(r"^- product_id=(?P<id>\S+) x(?P<qty>\S*) \(precio unit (?P<price>.*)\)$")
_ORDER_NOTE = "Nota del cliente: "
_TOKEN = re.compile(r"^\[(?P<name>[a-z_]+)\]$")
#: ``_summarise_template`` de la herramienta de envío: ``k='v', k2=3``.
_TEMPLATE_ITEM = r"(\w+)=('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|[^,'\"]*)"
_TEMPLATE_ITEMS = re.compile(rf"^{_TEMPLATE_ITEM}(?:, {_TEMPLATE_ITEM})*$", re.DOTALL)

_MAX_CONTACTS = 10
_MAX_PHONES = 5
_MAX_OPTIONS = 10
_MAX_ITEMS = 50
_MAX_VALUES = 20
_SHORT = 1024


@dataclass(frozen=True)
class MessageFacts:
    """Lo que hace falta de una fila para leerla. Sin ORM: se prueba sin base."""

    direction: str
    content: str
    kind: str | None = None
    details: Mapping[str, Any] | None = None
    media_kind: str | None = None
    media_filename: str | None = None
    reaction_emoji: str | None = None
    reaction_target: str | None = None
    interactive_payload: Mapping[str, Any] | None = None
    template_payload: Mapping[str, Any] | None = None
    deleted: bool = False

    @classmethod
    def of(cls, msg: Any) -> MessageFacts:
        """Los datos de una fila de ``messages`` (o de cualquier objeto con sus
        atributos). El borrado es ``deleted_at`` o el ``unsent`` de antes (102, 2.7)."""
        raw_direction = getattr(msg, "direction", None)
        direction = str(getattr(raw_direction, "value", raw_direction) or "inbound")
        payload = getattr(msg, "interactive_payload", None)
        payload = payload if isinstance(payload, Mapping) else None
        unsent = bool(payload and payload.get("unsent"))
        details = getattr(msg, "details", None)
        template = getattr(msg, "template_payload", None)
        return cls(
            direction=direction,
            content=str(getattr(msg, "content", None) or ""),
            kind=getattr(msg, "kind", None),
            details=details if isinstance(details, Mapping) else None,
            media_kind=getattr(msg, "media_kind", None),
            media_filename=getattr(msg, "media_filename", None),
            reaction_emoji=getattr(msg, "reaction_emoji", None),
            reaction_target=getattr(msg, "reaction_target_wamid", None),
            # Un entrante no lleva componentes: su ``interactive_payload`` solo
            # podía ser la marca ``unsent`` de Instagram y Messenger.
            interactive_payload=payload if direction == "outbound" else None,
            template_payload=template if isinstance(template, Mapping) else None,
            deleted=getattr(msg, "deleted_at", None) is not None or unsent,
        )


@dataclass(frozen=True)
class MessageView:
    """Un mensaje como lo lee una persona.

    - ``format``: qué es (``MessageFormat``).
    - ``readable``: el texto legible, sin marcas. Vacío cuando el archivo se
      enseña solo (un archivo sin pie).
    - ``details``: lo que se puede enseñar, según el formato (contrato).
    - ``preview``: una línea para la lista y para la cita.
    - ``notice``: la línea del aviso push. Nunca el nombre de un archivo,
      coordenadas, teléfonos de una tarjeta ni las instrucciones de un pedido.
    - ``label``: el nombre del formato en palabras.
    """

    format: str
    readable: str
    details: dict[str, Any] | None
    preview: str
    notice: str
    label: str
    deleted: bool = False


def view_of(msg: Any, locale: str = "es") -> MessageView:
    """La vista de una fila guardada."""
    return view(MessageFacts.of(msg), locale)


def view(facts: MessageFacts, locale: str = "es") -> MessageView:
    """La vista de un mensaje en ``locale`` (``es`` o ``en``; otro idioma, ``es``)."""
    lang = 1 if locale == "en" else 0
    fmt = _format(facts)
    content = facts.content or ""
    if facts.deleted:
        said = _WORDS["deleted"][lang]
        return MessageView(fmt, said, None, said, said, said, deleted=True)
    if content.strip() == "[borrado]":
        # La retención de Instagram y Messenger vació el texto (spec 049, 5.3).
        said = _WORDS["erased"][lang]
        return MessageView(fmt, said, None, said, said, said)
    readable, details, label, own = _render(fmt, facts, lang)
    preview = _one_line(readable)
    if not preview:
        preview = label
        if fmt == "document" and facts.media_filename:
            preview = f"{label} · {facts.media_filename}"
        preview = _one_line(preview)
    notice = _one_line(own or "") or label
    return MessageView(fmt, readable, details, preview, notice, label)


def reaction_emoji(facts: MessageFacts) -> str | None:
    """El emoji de una reacción, o ``None`` si se quitó."""
    emoji = facts.reaction_emoji
    if emoji is None:
        mark = _REACTION_MARK.match(facts.content or "")
        emoji = mark["emoji"] if mark else None
    if not emoji or emoji == "(removed)":
        return None
    return emoji


def format_of(facts: MessageFacts) -> str:
    """Solo el formato, sin componer textos."""
    return _format(facts)


def is_reaction(facts: MessageFacts) -> bool:
    return _format(facts) == "reaction"


# ── el formato ────────────────────────────────────────────────────────────────


def _format(facts: MessageFacts) -> str:
    content = (facts.content or "").strip()
    if facts.direction != "outbound" and facts.kind in FORMATS:
        return str(facts.kind)
    if facts.direction == "outbound":
        if facts.template_payload is not None or content.startswith("[template:"):
            return "template"
        if facts.interactive_payload is not None and not set(facts.interactive_payload) <= {
            "unsent"
        }:
            return "interactive"
    if facts.reaction_target or _REACTION_MARK.match(content):
        return "reaction"
    if _LOCATION_MARK.match(content):
        return "location"
    media = _MEDIA_MARK.match(content)
    if media:
        return media["kind"]
    if _INTERACTIVE_MARK.match(content):
        return "interactive_reply"
    if content.startswith("[contacts]"):
        return "contacts"
    if content.startswith(_ORDER_PREFIX):
        return "order"
    unsupported = _UNSUPPORTED_MARK.match(content)
    if unsupported:
        return _unsupported_format(unsupported["type"])
    token = _TOKEN.match(content)
    if token and token["name"] in _TOKENS:
        target = _TOKENS[token["name"]]
        if target == "receipt":
            return facts.media_kind if facts.media_kind in MEDIA_FORMATS else "document"
        if target == "erased":
            return "text"
        if target == "interactive" and facts.direction != "outbound":
            return "interactive_reply"
        return target
    if facts.media_kind in MEDIA_FORMATS:
        return str(facts.media_kind)
    return "text"


def _unsupported_format(kind: str) -> str:
    if kind in _SHARED_TYPES:
        return "shared"
    if kind == "story_mention":
        return "story"
    if kind in {"edit", "message_edit"}:
        return "edit"
    return "unsupported"


# ── el texto y los datos de cada formato ─────────────────────────────────────


def _render(
    fmt: str, facts: MessageFacts, lang: int
) -> tuple[str, dict[str, Any] | None, str, str | None]:
    """``(readable, details, label, own)``: ``own`` son las palabras del autor,
    lo que el aviso push puede enseñar en vez del nombre del formato."""
    words = _WORDS
    content = facts.content or ""
    details = facts.details if facts.direction != "outbound" else None
    if fmt == "text":
        return content, None, "", content
    if fmt in MEDIA_FORMATS:
        label = words[fmt][lang]
        caption = _caption(content)
        if content.strip() == "[comprobante]":
            caption = words["receipt"][lang]
        # Sin archivo (el historial importado), el texto dice qué era.
        readable = caption or ("" if facts.media_kind else label)
        return readable, None, label, caption
    if fmt == "location":
        return _location(content, details, lang)
    if fmt == "contacts":
        return _contacts(content, details, lang)
    if fmt == "interactive_reply":
        title = _text(details.get("title")) if details else None
        title = title or _caption(content) or None
        label = words["interactive_reply"][lang]
        return title or label, {"title": title}, label, title
    if fmt == "order":
        return _order(content, details, lang)
    if fmt in {"shared", "story"}:
        said = _caption(content) or None
        url = _url(details.get("url")) if details else None
        if fmt == "shared":
            label = words["shared"][lang]
            return said or label, {"url": url, "caption": said}, label, said
        relation = details.get("relation") if details else None
        if relation not in {"mention", "reply"}:
            relation = "reply" if said else "mention"
        label = words[f"story_{relation}"][lang]
        return (
            said or label,
            {"url": url, "relation": relation, "caption": said},
            label,
            said,
        )
    if fmt in {"edit", "delete"}:
        said = words[fmt][lang]
        return said, None, said, None
    if fmt == "unsupported":
        what = _what(content, details, lang)
        return words["unsupported"][lang].format(what=what), {"what": what}, what, None
    if fmt == "template":
        return _template(content, facts.template_payload, lang)
    if fmt == "interactive":
        return _interactive(content, facts.interactive_payload, lang)
    if fmt == "reaction":
        emoji = reaction_emoji(facts)
        said = words["reacted"][lang].format(emoji=emoji) if emoji else words["unreacted"][lang]
        return said, None, said, said
    return content, None, "", content  # pragma: no cover - FORMATS es cerrado


def _caption(content: str) -> str:
    """El texto del autor que acompaña a una marca, o el contenido si no es una."""
    text = content.strip()
    for pattern in (_MEDIA_MARK,):
        found = pattern.match(text)
        if found:
            return text[found.end() :].strip()
    for pattern in (_LOCATION_MARK, _INTERACTIVE_MARK, _TEMPLATE_MARK):
        found = pattern.match(text)
        if found:
            return found["rest"].strip()
    if text.startswith("[contacts]"):
        return text.removeprefix("[contacts]").strip()
    if (
        text.startswith(_ORDER_PREFIX)
        or _REACTION_MARK.match(text)
        or _UNSUPPORTED_MARK.match(text)
        or (_TOKEN.match(text) and text.strip("[]") in _TOKENS)
    ):
        return ""
    return text


def _location(
    content: str, details: Mapping[str, Any] | None, lang: int
) -> tuple[str, dict[str, Any], str, None]:
    lat: Any
    lon: Any
    if details:
        lat, lon = details.get("lat"), details.get("lon")
        name, address = _text(details.get("name")), _text(details.get("address"))
    else:
        found = _LOCATION_MARK.match(content.strip())
        lat, lon = (found["lat"], found["lon"]) if found else (None, None)
        name, address = (found["rest"].strip() or None) if found else None, None
    label = _WORDS["location"][lang]
    data = {"name": name, "address": address, "map_url": _map_url(lat, lon)}
    return (f"{label}: {name}" if name else label), data, label, None


def _coordinate(value: Any, bound: float) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and -bound <= number <= bound else None


def _map_url(lat: Any, lon: Any) -> str | None:
    """D6: el mapa se construye con números validados, nunca con texto."""
    la, lo = _coordinate(lat, 90.0), _coordinate(lon, 180.0)
    if la is None or lo is None:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={la:.6f},{lo:.6f}"


def _contacts(
    content: str, details: Mapping[str, Any] | None, lang: int
) -> tuple[str, dict[str, Any], str, None]:
    cards: list[dict[str, Any]] = []
    raw = details.get("contacts") if details else None
    if isinstance(raw, list):
        for card in raw[:_MAX_CONTACTS]:
            if not isinstance(card, Mapping):
                continue
            phones = card.get("phones")
            cards.append(
                {
                    "name": _text(card.get("name")),
                    "phones": [p for p in phones if isinstance(p, str) and p][:_MAX_PHONES]
                    if isinstance(phones, list)
                    else [],
                }
            )
    elif not details:
        # ``[contacts]Nombre · +34… · +34…``, una tarjeta por línea (spec 050).
        for line in _caption(content).splitlines()[:_MAX_CONTACTS]:
            parts = [p.strip() for p in line.split(" · ") if p.strip()]
            if not parts:
                continue
            name = parts[0] if parts[0] != "?" else None
            cards.append({"name": name, "phones": parts[1:][:_MAX_PHONES]})
    label = _WORDS["contacts" if len(cards) > 1 else "contact"][lang]
    said = "; ".join(" · ".join([c["name"] or "", *c["phones"]]).strip(" ·") for c in cards)
    return (f"{label}: {said}" if said else label), {"contacts": cards}, label, None


def _order(
    content: str, details: Mapping[str, Any] | None, lang: int
) -> tuple[str, dict[str, Any], str, None]:
    items: list[dict[str, Any]] = []
    raw = details.get("items") if details else None
    if isinstance(raw, list):
        for item in raw[:_MAX_ITEMS]:
            if not isinstance(item, Mapping) or not _text(item.get("product_id")):
                continue
            qty = item.get("quantity")
            items.append(
                {
                    "product_id": str(item["product_id"]),
                    "quantity": qty if isinstance(qty, int) and not isinstance(qty, bool) else None,
                    "price": _text(item.get("price")),
                    "currency": _text(item.get("currency")),
                }
            )
    elif not details:
        for line in content.splitlines():
            found = _ORDER_LINE.match(line.strip())
            if not found:
                continue
            price, _, currency = found["price"].strip().partition(" ")
            qty = found["qty"]
            items.append(
                {
                    "product_id": found["id"],
                    "quantity": int(qty) if qty.isdigit() else None,
                    "price": price if price and price != "None" else None,
                    "currency": currency.strip() or None,
                }
            )
            if len(items) == _MAX_ITEMS:
                break
    data: dict[str, Any] = {"items": items}
    total = _total(items)
    if total is not None:
        data["total"] = total
    label = _WORDS["order"][lang]
    shown = [
        f"{i['quantity']} {_TIMES} {i['product_id']}" if i["quantity"] else i["product_id"]
        for i in items[:3]
    ]
    said = ", ".join(shown)
    if len(items) > 3:
        said += " " + _WORDS["more"][lang].format(n=len(items) - 3)
    readable = f"{label}: {said}" if said else label
    note = _order_note(content)
    if note:
        readable += f"\n{_WORDS['order_note'][lang]}: {note}"
        # Aparte también, para quien pinta el pedido sin leer ``text``.
        data["note"] = note
    return readable, data, label, None


def _order_note(content: str) -> str | None:
    """La nota que el cliente escribió con el carrito, que el adaptador deja en
    la última línea. El resto del texto es para el modelo y no se enseña."""
    if not content.startswith(_ORDER_PREFIX):
        return None
    for line in reversed(content.splitlines()):
        if line.startswith(_ORDER_NOTE):
            return line.removeprefix(_ORDER_NOTE).strip() or None
    return None


def _total(items: list[dict[str, Any]]) -> dict[str, str] | None:
    if not items:
        return None
    currencies = {i["currency"] for i in items}
    if len(currencies) != 1 or None in currencies:
        return None
    total = Decimal(0)
    for item in items:
        if item["price"] is None or item["quantity"] is None:
            return None
        try:
            total += Decimal(item["price"]) * item["quantity"]
        except (InvalidOperation, ValueError):
            return None
    return {"amount": str(total), "currency": str(next(iter(currencies)))}


def _what(content: str, details: Mapping[str, Any] | None, lang: int) -> str:
    keys: list[Any] = []
    if details:
        keys = [details.get("subtype"), details.get("platform_type")]
    found = _UNSUPPORTED_MARK.match(content.strip())
    if found:
        keys.append(found["type"])
    token = _TOKEN.match(content.strip())
    if token:
        keys.append(token["name"])
    for key in keys:
        if isinstance(key, str) and key in _WHAT:
            return _WHAT[key][lang]
    return _WHAT_DEFAULT[lang]


def _template(
    content: str, payload: Mapping[str, Any] | None, lang: int
) -> tuple[str, dict[str, Any], str, None]:
    found = _TEMPLATE_MARK.match(content.strip())
    name = _text(payload.get("name")) if payload else None
    name = name or (found["name"] if found else None) or ""
    values: list[dict[str, Any]] = []
    if payload is not None:
        # Spec 077 (R4.6): el código de un OTP no se enseña nunca. Ni el de la
        # fila mientras se envía, ni el texto de la marca.
        if not (payload.get("otp") or payload.get("category") == "AUTHENTICATION"):
            params = payload.get("params")
            body = params.get("body") if isinstance(params, Mapping) else None
            if isinstance(body, Mapping):
                values = [{"name": str(k), "value": _value(v)} for k, v in body.items()]
            elif isinstance(body, list):
                values = [{"name": None, "value": _value(v)} for v in body]
    elif found and found["rest"].strip():
        values = _template_values(found["rest"].strip())
    values = values[:_MAX_VALUES]
    label = _WORDS["template"][lang]
    said = _WORDS["template_named"][lang].format(name=name) if name else label
    shown = ", ".join(v["value"] for v in values if v["value"])
    return (f"{said}: {shown}" if shown else said), {"name": name, "values": values}, label, None


def _value(value: Any) -> str:
    return "" if value is None else str(value)[:_SHORT]


def _template_values(rest: str) -> list[dict[str, Any]]:
    """Las filas de antes, sin ``template_payload``: ``k='v', k2=3`` (lo que
    escribe la herramienta de envío) o un texto legible (los recordatorios)."""
    if not _TEMPLATE_ITEMS.match(rest):
        return [{"name": None, "value": rest[:_SHORT]}]
    out: list[dict[str, Any]] = []
    for key, raw in re.findall(_TEMPLATE_ITEM, rest):
        value = raw
        if raw[:1] in {"'", '"'}:
            try:
                value = str(ast.literal_eval(raw))
            except (ValueError, SyntaxError):
                value = raw.strip("'\"")
        out.append({"name": key, "value": value[:_SHORT]})
    return out


def _interactive(
    content: str, payload: Mapping[str, Any] | None, lang: int
) -> tuple[str, dict[str, Any], str, str | None]:
    """Botones, lista o enlace del agente. ``interactive_payload`` guarda los
    argumentos del modelo sin validar: todo se comprueba al leer."""
    data = payload or {}
    body = _text(data.get("body")) or _caption(content) or ""
    options: list[str] = []
    buttons = data.get("buttons")
    if isinstance(buttons, list):
        options += [b["title"] for b in buttons if isinstance(b, Mapping) and _text(b.get("title"))]
    listing = data.get("list")
    if isinstance(listing, Mapping):
        rows: list[Any] = []
        if isinstance(listing.get("items"), list):
            rows += listing["items"]
        for section in listing.get("sections") or []:
            if isinstance(section, Mapping) and isinstance(section.get("rows"), list):
                rows += section["rows"]
        options += [r["title"] for r in rows if isinstance(r, Mapping) and _text(r.get("title"))]
    options = [str(o)[:_SHORT] for o in options[:_MAX_OPTIONS]]
    cta_raw = data.get("cta_url")
    cta: dict[str, str] | None = None
    if isinstance(cta_raw, Mapping):
        cta_text, cta_url = _text(cta_raw.get("text")), _url(cta_raw.get("url"))
        if cta_text and cta_url:
            cta = {"text": cta_text, "url": cta_url}
    details = {
        "body": body[: _SHORT * 4],
        "header": _text(data.get("header")),
        "footer": _text(data.get("footer")),
        "options": options,
        "cta": cta,
    }
    label = _WORDS["interactive"][lang]
    lines = [body] if body else []
    if options:
        lines.append(" · ".join(options))
    if cta:
        lines.append(cta["text"])
    return ("\n".join(lines) or label), details, label, body or None


# ── utilidades ───────────────────────────────────────────────────────────────


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _url(value: Any) -> str | None:
    """Solo ``http(s)`` (6.4): lo demás no se da como enlace."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url.lower().startswith(("https://", "http://")) or len(url) > 2048:
        return None
    if any(c.isspace() or ord(c) < 32 for c in url):
        return None
    return url


def _one_line(text: str) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[: PREVIEW_CHARS - 1].rstrip() + "…"


__all__ = [
    "FORMATS",
    "MEDIA_FORMATS",
    "PREVIEW_CHARS",
    "MessageFacts",
    "MessageFormat",
    "MessageView",
    "format_of",
    "is_reaction",
    "reaction_emoji",
    "view",
    "view_of",
]

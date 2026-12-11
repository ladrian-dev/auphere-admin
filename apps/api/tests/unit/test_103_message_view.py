"""Spec 103, T001 y T002: cómo se lee cada mensaje en la Bandeja (1.1, 1.2, 2.2, 2.3, 5.1).

``message_view`` decide, para cada mensaje guardado, su formato, un texto legible,
los datos que se pueden enseñar, el resumen de la lista y la línea del aviso push.

- **T001**: con el tipo y los datos de la 102 (``kind`` y ``details``), cada
  formato sale con su forma y nunca con una marca entre corchetes. Los ejemplos
  son los de ``channels/tests/fixtures/kinds_102``, pasados por los adaptadores y
  por el mismo texto que lee el modelo (``_render_content``), como en la foto de
  la 102.
- **T002**: sin columnas (las filas de antes de la 102), cada marca de la lista
  R12 se traduce al leer, sin migrar datos.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from nexus_channels.message_kinds import stored_kind
from nexus_channels.meta_social.webhook_adapter import iter_events
from nexus_channels.whatsapp_meta.webhook_adapter import iter_inbound_messages

from nexus_api.api.webhooks.meta import _render_content as render_whatsapp
from nexus_api.api.webhooks.meta_social import _render_content as render_social
from nexus_api.db.models import Message, MessageDirection
from nexus_api.services.message_view import FORMATS, MessageFacts, view, view_of

_FIXTURES = Path(__file__).resolve().parents[3] / "channels/tests/fixtures/kinds_102"
_MEDIA = {"image", "sticker", "audio", "video", "document"}
#: Lo que nunca sale en ``details``: el JSON original, ids internos, coordenadas.
_NEVER_IN_DETAILS = {
    "raw",
    "reply_id",
    "lat",
    "lon",
    "catalog_id",
    "target_provider_id",
    "platform_type",
    "subtype",
    "has_target",
    "opens_turn",
}


def _whatsapp_envelope(message: dict[str, Any]) -> dict[str, Any]:
    return {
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
                            "contacts": [{"profile": {"name": "Ana"}, "wa_id": "34611000001"}],
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def _facts(inbound: Any, content: str, *, with_columns: bool = True) -> MessageFacts:
    """Lo que el worker guarda de un entrante: el texto, el tipo, los datos y el
    archivo (con su tipo, como ``media_kind``)."""
    kind = stored_kind(inbound.kind.value)
    media = inbound.media if kind in _MEDIA else None
    reaction = inbound.reaction
    return MessageFacts(
        direction="inbound",
        content=content,
        kind=kind if with_columns else None,
        details=inbound.details if with_columns else None,
        media_kind=kind if media is not None else None,
        media_filename=media.filename if media is not None else None,
        reaction_emoji=reaction.emoji if reaction is not None else None,
        reaction_target=reaction.target_message_id if reaction is not None else None,
    )


def _cases() -> dict[str, MessageFacts]:
    out: dict[str, MessageFacts] = {}
    whatsapp = json.loads((_FIXTURES / "whatsapp.json").read_text())
    for name, message in whatsapp.items():
        (inbound,) = list(iter_inbound_messages(_whatsapp_envelope(message)))
        out[f"whatsapp/{name}"] = _facts(inbound, render_whatsapp(inbound))
    social = json.loads((_FIXTURES / "meta_social.json").read_text())
    for name, item in social.items():
        payload = {
            "object": "instagram",
            "entry": [{"id": "IGACC1", "time": 1, "messaging": [item]}],
        }
        events = [e for e in iter_events(payload) if e.kind == "message" and e.inbound]
        if events:
            inbound = events[0].inbound
            out[f"social/{name}"] = _facts(inbound, render_social(inbound))
    return out


CASES = _cases()

#: El formato de cada ejemplo, y lo que dice en palabras (``readable``) en español.
EXPECTED: dict[str, tuple[str, str]] = {
    "whatsapp/text": ("text", "hola, ¿abren el sábado?"),
    "whatsapp/text_quoting": ("text", "sí, esa"),
    "whatsapp/image": ("image", "así lo quiero"),
    "whatsapp/sticker": ("sticker", ""),
    "whatsapp/voice": ("audio", ""),
    "whatsapp/video": ("video", ""),
    "whatsapp/document": ("document", ""),
    "whatsapp/location": ("location", "Ubicación: Casa"),
    "whatsapp/location_out_of_range": ("unsupported", "Ubicación no válida (no se puede ver aquí)"),
    "whatsapp/contacts": ("contacts", "Contacto: Luis P · +34 600 111 222"),
    "whatsapp/button_reply": ("interactive_reply", "Sí"),
    "whatsapp/list_reply": ("interactive_reply", "10:00"),
    "whatsapp/template_button": ("interactive_reply", "Confirmar"),
    "whatsapp/order": ("order", "Pedido: 2 \u00d7 2291\nNota del cliente: urgente"),
    "whatsapp/reaction": ("reaction", "Reaccionó 👍 a un mensaje"),
    "whatsapp/reaction_removed": ("reaction", "Quitó su reacción a un mensaje"),
    "whatsapp/unsupported_edit": ("edit", "El cliente editó un mensaje"),
    "whatsapp/unsupported_other": (
        "unsupported",
        "Foto o vídeo de ver una vez (no se puede ver aquí)",
    ),
    "whatsapp/unsupported_bare": ("unsupported", "Mensaje no compatible (no se puede ver aquí)"),
    "social/text": ("text", "hola"),
    "social/text_quoting": ("text", "esa misma"),
    "social/image": ("image", ""),
    "social/image_with_text": ("image", "así"),
    "social/video": ("video", ""),
    "social/audio": ("audio", ""),
    "social/file": ("document", ""),
    "social/sticker": ("sticker", ""),
    "social/animated_image": ("image", ""),
    "social/share": ("shared", "Publicación compartida"),
    "social/share_with_text": ("shared", "mira esto"),
    "social/ig_reel": ("shared", "Publicación compartida"),
    "social/fallback": ("shared", "Publicación compartida"),
    "social/story_mention": ("story", "Te mencionó en una historia"),
    "social/story_reply": ("story", "¡qué lindo!"),
    "social/unknown_attachment": ("unsupported", "Plantilla (no se puede ver aquí)"),
    "social/quick_reply": ("interactive_reply", "Mañana"),
    "social/postback": ("interactive_reply", "Reservar"),
    "social/reaction": ("reaction", "Reaccionó ❤️ a un mensaje"),
    "social/unreact": ("reaction", "Quitó su reacción a un mensaje"),
}


def _strings(value: Any) -> list[str]:
    """Every string inside a value (the ``details`` of a view)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _no_marks(*texts: Any) -> None:
    for text in [s for t in texts for s in _strings(t)]:
        assert "[" not in text and "]" not in text, text


def test_every_example_has_an_expectation() -> None:
    assert set(CASES) == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_each_format_reads_as_what_it_is(name: str) -> None:
    v = view(CASES[name])
    fmt, readable = EXPECTED[name]
    assert v.format == fmt
    assert v.format in FORMATS
    assert v.readable == readable
    _no_marks(v.readable, v.preview, v.notice, v.details)
    assert v.preview, "la lista siempre dice algo"
    assert v.notice, "el aviso siempre dice algo"
    assert not (set(v.details or {}) & _NEVER_IN_DETAILS)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_english_has_no_marks_either(name: str) -> None:
    v = view(CASES[name], locale="en")
    _no_marks(v.readable, v.preview, v.notice, v.details)


def test_the_list_names_the_format_and_its_short_datum() -> None:
    assert view(CASES["whatsapp/image"]).preview == "así lo quiero"
    assert view(CASES["social/image"]).preview == "Foto"
    assert view(CASES["whatsapp/sticker"]).preview == "Sticker"
    assert view(CASES["whatsapp/voice"]).preview == "Nota de voz"
    assert view(CASES["whatsapp/video"]).preview == "Vídeo"
    assert view(CASES["whatsapp/document"]).preview == "Documento · presupuesto.pdf"
    assert view(CASES["whatsapp/location"]).preview == "Ubicación: Casa"
    assert view(CASES["social/share"]).preview == "Publicación compartida"
    assert view(CASES["whatsapp/document"], locale="en").preview == "Document · presupuesto.pdf"


def test_the_notice_never_carries_a_filename_coordinates_or_instructions() -> None:
    assert view(CASES["whatsapp/document"]).notice == "Documento"
    assert view(CASES["whatsapp/location"]).notice == "Ubicación"
    assert view(CASES["whatsapp/contacts"]).notice == "Contacto"
    order = view(CASES["whatsapp/order"]).notice
    assert order == "Pedido"
    assert view(CASES["whatsapp/image"]).notice == "así lo quiero"
    assert view(CASES["social/image"], locale="en").notice == "Photo"


def test_details_by_format() -> None:
    assert view(CASES["whatsapp/location"]).details == {
        "name": "Casa",
        "address": "Av. Principal 1",
        "map_url": "https://www.google.com/maps/search/?api=1&query=10.492600,-66.852800",
    }
    assert view(CASES["whatsapp/contacts"]).details == {
        "contacts": [{"name": "Luis P", "phones": ["+34 600 111 222"]}]
    }
    assert view(CASES["whatsapp/button_reply"]).details == {"title": "Sí"}
    assert view(CASES["whatsapp/order"]).details == {
        "items": [{"product_id": "2291", "quantity": 2, "price": "10.5", "currency": "EUR"}],
        "total": {"amount": "21.0", "currency": "EUR"},
        # La nota del cliente, también aparte del texto (sin ella, no hay clave).
        "note": "urgente",
    }
    assert view(CASES["social/share_with_text"]).details == {
        "url": "https://www.instagram.com/p/ABC/",
        "caption": "mira esto",
    }
    assert view(CASES["social/share"]).details == {
        "url": "https://www.instagram.com/p/ABC/",
        "caption": None,
    }
    assert view(CASES["social/story_mention"]).details == {
        "url": "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=13",
        "relation": "mention",
        "caption": None,
    }
    assert view(CASES["whatsapp/unsupported_other"]).details == {
        "what": "Foto o vídeo de ver una vez"
    }
    assert view(CASES["whatsapp/unsupported_other"], locale="en").details == {
        "what": "View-once photo or video"
    }
    for name in ("whatsapp/text", "whatsapp/image", "whatsapp/reaction", "social/sticker"):
        assert view(CASES[name]).details is None


def test_a_location_without_valid_coordinates_has_no_map() -> None:
    v = view(
        MessageFacts(
            direction="inbound",
            content="[location:lat=10.000000,lon=-66.000000]Casa",
            kind="location",
            details={"lat": "x", "lon": 500, "name": "Casa", "address": None},
        )
    )
    assert v.format == "location"
    assert v.details == {"name": "Casa", "address": None, "map_url": None}


def test_a_link_that_is_not_http_is_not_given() -> None:
    v = view(
        MessageFacts(
            direction="inbound",
            content="[unsupported:share]",
            kind="shared",
            details={"url": "javascript:alert(1)", "platform_type": "share"},
        )
    )
    assert v.details == {"url": None, "caption": None}


def test_an_order_with_many_products_reads_the_first_three() -> None:
    items = [
        {"product_id": str(i), "quantity": 1, "price": None, "currency": None} for i in range(5)
    ]
    v = view(
        MessageFacts(
            direction="inbound",
            content="[PEDIDO_WHATSAPP] instrucciones",
            kind="order",
            details={"catalog_id": "C", "items": items},
        )
    )
    assert v.readable == "Pedido: 1 \u00d7 0, 1 \u00d7 1, 1 \u00d7 2 y 2 más"
    assert "total" not in (v.details or {})
    assert "note" not in (v.details or {})
    assert "instrucciones" not in v.readable + v.preview + v.notice


# ── lo que envía el agente (2.1 a 2.4) ──────────────────────────────────────────


def _out(content: str, **kw: Any) -> MessageFacts:
    return MessageFacts(direction="outbound", content=content, **kw)


@pytest.mark.parametrize("token", ["[image]", "[video]", "[audio]", "[document]", "[sticker]"])
def test_a_file_the_agent_sent_without_caption_has_no_text(token: str) -> None:
    kind = token.strip("[]")
    v = view(_out(token, media_kind=kind, media_filename="x.bin"))
    assert v.format == kind
    assert v.readable == ""
    _no_marks(v.preview, v.notice)


def test_a_file_the_agent_sent_with_caption_reads_its_caption() -> None:
    v = view(_out("Aquí tienes el menú", media_kind="document", media_filename="menu.pdf"))
    assert (v.format, v.readable) == ("document", "Aquí tienes el menú")


def test_buttons_and_lists_show_their_text_and_options() -> None:
    buttons = view(
        _out(
            "¿Te viene bien el lunes?",
            interactive_payload={
                "body": "¿Te viene bien el lunes?",
                "footer": "Barbería Demo",
                "buttons": [{"id": "si", "title": "Sí"}, {"id": "no", "title": "No"}],
            },
        )
    )
    assert buttons.format == "interactive"
    assert buttons.details == {
        "body": "¿Te viene bien el lunes?",
        "header": None,
        "footer": "Barbería Demo",
        "options": ["Sí", "No"],
        "cta": None,
    }
    assert buttons.readable == "¿Te viene bien el lunes?\nSí · No"
    listed = view(
        _out(
            "[interactive]",
            interactive_payload={
                "body": "Elige hora",
                "list": {"button": "Ver", "items": [{"id": "1", "title": "10:00"}]},
                "cta_url": {"text": "Pagar", "url": "javascript:alert(1)"},
            },
        )
    )
    assert listed.details is not None
    assert listed.details["options"] == ["10:00"]
    assert listed.details["cta"] is None
    cta = view(
        _out(
            "Paga aquí",
            interactive_payload={
                "body": "Paga aquí",
                "cta_url": {"text": "Pagar", "url": "https://pagos.example.com/x"},
            },
        )
    )
    assert cta.details is not None
    assert cta.details["cta"] == {"text": "Pagar", "url": "https://pagos.example.com/x"}


def test_a_malformed_interactive_payload_does_not_break_the_view() -> None:
    v = view(_out("hola", interactive_payload={"body": 3, "buttons": "x", "list": [1]}))
    assert v.format == "interactive"
    assert v.details == {"body": "hola", "header": None, "footer": None, "options": [], "cta": None}


def test_a_template_says_its_name_and_values() -> None:
    v = view(
        _out(
            "[template:recordatorio] fecha='mañana', nombre='Ana'",
            template_payload={
                "name": "recordatorio",
                "language": "es",
                "params": {"body": {"nombre": "Ana", "fecha": "mañana"}},
            },
        )
    )
    assert v.format == "template"
    assert v.details == {
        "name": "recordatorio",
        "values": [{"name": "nombre", "value": "Ana"}, {"name": "fecha", "value": "mañana"}],
    }
    assert v.readable == "Plantilla «recordatorio»: Ana, mañana"
    positional = view(
        _out("[template:aviso]", template_payload={"name": "aviso", "params": {"body": ["1", 2]}})
    )
    assert positional.details == {
        "name": "aviso",
        "values": [{"name": None, "value": "1"}, {"name": None, "value": "2"}],
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "codigo", "otp": True, "params": {"body": ["123456"]}},
        {"name": "codigo", "category": "AUTHENTICATION", "params": {"body": ["123456"]}},
    ],
)
def test_a_one_time_code_is_never_shown(payload: dict[str, Any]) -> None:
    v = view(_out("[template:codigo] code='123456'", template_payload=payload))
    assert v.format == "template"
    assert v.details == {"name": "codigo", "values": []}
    everything = v.readable + v.preview + v.notice + json.dumps(v.details)
    assert "123456" not in everything


def test_the_agents_reaction_reads_in_words() -> None:
    v = view(_out("[reaction:👍:on=wamid.X]", reaction_emoji="👍", reaction_target="wamid.X"))
    assert (v.format, v.readable) == ("reaction", "Reaccionó 👍 a un mensaje")
    assert "wamid" not in v.readable + v.preview + v.notice


def test_the_agents_location_reads_in_words() -> None:
    v = view(_out("[location:lat=40.416775,lon=-3.703790]Barbería Demo"))
    assert v.format == "location"
    assert v.readable == "Ubicación: Barbería Demo"
    assert v.details is not None
    assert v.details["map_url"] == (
        "https://www.google.com/maps/search/?api=1&query=40.416775,-3.703790"
    )


def test_a_payment_receipt_reads_in_words() -> None:
    v = view(_out("[comprobante]", media_kind="image", media_filename="recibo.jpg"))
    assert (v.format, v.readable) == ("image", "Comprobante de pago")


# ── borrados y ediciones (1.1) ────────────────────────────────────────────────


def test_a_deleted_message_says_so_and_nothing_else() -> None:
    for facts in (
        MessageFacts(direction="inbound", content="", kind="text", deleted=True),
        MessageFacts(direction="inbound", content="", kind="image", media_kind=None, deleted=True),
    ):
        v = view(facts)
        assert v.deleted
        assert v.readable == "El cliente eliminó este mensaje"
        assert v.preview == "El cliente eliminó este mensaje"
        assert v.details is None
    assert view(
        MessageFacts(direction="inbound", content="", deleted=True), locale="en"
    ).readable == ("The customer deleted this message")


def test_the_change_rows_read_in_words() -> None:
    edit = view(
        MessageFacts(direction="inbound", content="", kind="edit", details={"has_target": True})
    )
    delete = view(MessageFacts(direction="inbound", content="", kind="delete"))
    assert (edit.format, edit.readable) == ("edit", "El cliente editó un mensaje")
    assert (delete.format, delete.readable) == ("delete", "El cliente eliminó un mensaje")
    assert edit.details is None and delete.details is None


def test_view_of_reads_a_stored_row() -> None:
    row = Message(
        direction=MessageDirection.INBOUND,
        content="[media:image]así",
        kind="image",
        media_kind="image",
        media_s3_key="k",
        deleted_at=None,
        interactive_payload={"unsent": True},
    )
    v = view_of(row)
    assert v.deleted and v.readable == "El cliente eliminó este mensaje"
    row.interactive_payload = None
    row.deleted_at = None
    assert view_of(row).readable == "así"
    row.deleted_at = datetime.now(UTC)
    assert view_of(row).deleted


# ── T002: las marcas de antes, sin columnas (5.1) ─────────────────────────────

#: Cada marca de la lista R12 de ``research.md``, con su formato y su texto.
LEGACY: list[tuple[str, str, dict[str, Any], str, str]] = [
    # (dirección, contenido, columnas, formato, texto legible)
    ("inbound", "[media:image]", {"media_kind": "image"}, "image", ""),
    ("inbound", "[media:image]así", {"media_kind": "image"}, "image", "así"),
    ("inbound", "[media:audio]", {"media_kind": "audio"}, "audio", ""),
    ("inbound", "[media:sticker]", {"media_kind": "sticker"}, "sticker", ""),
    ("inbound", "[media:document]", {"media_kind": "document"}, "document", ""),
    ("inbound", "[media:video]", {"media_kind": "video"}, "video", ""),
    ("inbound", "[location:lat=10.492600,lon=-66.852800]Casa", {}, "location", "Ubicación: Casa"),
    ("inbound", "[location:lat=10.492600,lon=-66.852800]", {}, "location", "Ubicación"),
    ("inbound", "[interactive:button:yes]Sí", {}, "interactive_reply", "Sí"),
    ("inbound", "[interactive:list:slot_1]10:00", {}, "interactive_reply", "10:00"),
    ("inbound", "[reaction:❤:on=wamid.X]", {}, "reaction", "Reaccionó ❤ a un mensaje"),
    (
        "inbound",
        "[reaction:(removed):on=wamid.X]",
        {},
        "reaction",
        "Quitó su reacción a un mensaje",
    ),
    (
        "inbound",
        "[contacts]Luis P · +34 600 111 222\nEva · +34 600 333 444 · +34 600 555 666",
        {},
        "contacts",
        "Contactos: Luis P · +34 600 111 222; Eva · +34 600 333 444 · +34 600 555 666",
    ),
    (
        "inbound",
        "[unsupported:unsupported]",
        {},
        "unsupported",
        "Mensaje no compatible (no se puede ver aquí)",
    ),
    ("inbound", "[unsupported:edit]", {}, "edit", "El cliente editó un mensaje"),
    ("inbound", "[unsupported:share]", {}, "shared", "Publicación compartida"),
    ("inbound", "[unsupported:ig_reel]", {}, "shared", "Publicación compartida"),
    ("inbound", "[unsupported:story_mention]", {}, "story", "Te mencionó en una historia"),
    ("inbound", "[unsupported:template]", {}, "unsupported", "Plantilla (no se puede ver aquí)"),
    (
        "inbound",
        "[PEDIDO_WHATSAPP] El cliente armó un carrito. Resume y genera el link:\n"
        "- product_id=2291 x2 (precio unit 10.5 EUR)\nNota del cliente: urgente",
        {},
        "order",
        "Pedido: 2 \u00d7 2291\nNota del cliente: urgente",
    ),
    ("inbound", "[borrado]", {}, "text", "Mensaje borrado"),
    ("inbound", "[mensaje]", {}, "unsupported", "Mensaje sin contenido (no se puede ver aquí)"),
    # Del historial importado (``meta_history_consumer``): sin archivo.
    ("inbound", "[image]", {}, "image", "Foto"),
    ("inbound", "[audio]", {}, "audio", "Nota de voz"),
    ("inbound", "[location]", {}, "location", "Ubicación"),
    ("inbound", "[system]", {}, "unsupported", "Aviso de WhatsApp (no se puede ver aquí)"),
    # Salientes.
    ("outbound", "[template:bienvenida]", {}, "template", "Plantilla «bienvenida»"),
    (
        "outbound",
        "[template:recordatorio] fecha='mañana', nombre='Ana'",
        {},
        "template",
        "Plantilla «recordatorio»: mañana, Ana",
    ),
    (
        "outbound",
        "[template:reserva_recordatorio] Te esperamos mañana a las 10:00",
        {},
        "template",
        "Plantilla «reserva_recordatorio»: Te esperamos mañana a las 10:00",
    ),
    ("outbound", "[image]", {"media_kind": "image"}, "image", ""),
    ("outbound", "[video]", {"media_kind": "video"}, "video", ""),
    ("outbound", "[audio]", {"media_kind": "audio"}, "audio", ""),
    ("outbound", "[document]", {"media_kind": "document"}, "document", ""),
    ("outbound", "[interactive]", {}, "interactive", "Mensaje con opciones"),
    ("outbound", "[comprobante]", {"media_kind": "image"}, "image", "Comprobante de pago"),
    ("outbound", "[reaction:👍:on=wamid.X]", {}, "reaction", "Reaccionó 👍 a un mensaje"),
    (
        "outbound",
        "[location:lat=40.416775,lon=-3.703790]Barbería",
        {},
        "location",
        "Ubicación: Barbería",
    ),
]


@pytest.mark.parametrize(("direction", "content", "columns", "fmt", "readable"), LEGACY)
def test_legacy_markers(
    direction: str, content: str, columns: dict[str, Any], fmt: str, readable: str
) -> None:
    v = view(MessageFacts(direction=direction, content=content, **columns))
    assert (v.format, v.readable) == (fmt, readable)
    _no_marks(v.readable, v.preview, v.notice, v.details)
    assert v.preview


def test_legacy_rows_read_like_the_new_ones() -> None:
    """Donde el contenido lo dice todo, la fila de antes (sin ``kind`` ni
    ``details``) se lee igual que la de ahora."""
    same = [
        name
        for name, facts in CASES.items()
        if facts.content.startswith(
            (
                "[media:",
                "[location:",
                "[interactive:",
                "[reaction:",
                "[contacts]",
                "[PEDIDO_WHATSAPP]",
            )
        )
    ]
    assert len(same) >= 15
    for name in same:
        new = view(CASES[name])
        old_facts = CASES[name]
        old = view(
            MessageFacts(
                direction=old_facts.direction,
                content=old_facts.content,
                media_kind=old_facts.media_kind,
                media_filename=old_facts.media_filename,
            )
        )
        assert (old.format, old.readable, old.preview, old.notice) == (
            new.format,
            new.readable,
            new.preview,
            new.notice,
        ), name


def test_a_person_writing_brackets_is_not_a_marker() -> None:
    for text in ("[Nota] mañana cerramos a las 5", "[hola]", "[image] mira"):
        v = view(MessageFacts(direction="inbound", content=text))
        assert (v.format, v.readable) == ("text", text)

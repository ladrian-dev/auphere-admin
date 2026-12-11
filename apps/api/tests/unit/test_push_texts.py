"""Spec 031 · R8.1, R8.11, R9.1, R9.2 — el texto de cada aviso (T084).

Avisos normales: el aviso viaja con su título y su texto, compuestos en el
servidor en el idioma del teléfono, y el sistema los muestra tal cual. Por el
camino de Apple y Google va **solo lo mínimo** (R9.2):

- el nombre del contacto, y si no tiene nombre «Un contacto», **nunca** su
  número;
- el motivo del agente o el principio del mensaje, en 100 caracteres como
  mucho;
- el estado del saldo.

Las funciones de aquí son puras: el reparto les pasa los datos ya leídos.
"""

from __future__ import annotations

from typing import Any

import pytest

from nexus_api.services import push_texts as pt


@pytest.mark.parametrize("locale", ["es", "en"])
def test_waiting_names_the_contact_and_the_reason(locale: str) -> None:
    text = pt.waiting(
        contact="Martín Ruiz", reason="Pide un reembolso por el pedido #4821.", locale=locale
    )

    assert "Martín Ruiz" in text.title
    assert text.body == "Pide un reembolso por el pedido #4821."
    assert text.title == (
        "Martín Ruiz espera a una persona"
        if locale == "es"
        else "Martín Ruiz is waiting for a person"
    )


def test_waiting_without_reason_still_says_what_to_do() -> None:
    text = pt.waiting(contact="Martín Ruiz", reason="", locale="es")
    assert text.body == "Abre la conversación para ver qué necesita."


@pytest.mark.parametrize(
    "name", [None, "", "   ", "+34 600 123 456", "34600123456", "+54 9 11 6120-3381"]
)
def test_a_contact_without_a_real_name_is_never_its_number(name: str | None) -> None:
    text = pt.waiting(contact=name, reason="x", locale="es")
    assert text.title == "Un contacto espera a una persona"
    for digits in ("600", "6120", "3381"):
        assert digits not in text.title


def test_long_texts_are_cut_at_100_characters() -> None:
    reason = "palabra " * 40
    text = pt.waiting(contact="Ana", reason=reason, locale="es")
    assert len(text.body) <= 100
    assert text.body.endswith("…")


def test_a_message_preview_is_its_start() -> None:
    text = pt.message(
        contact="Lucía", content="Hola, ¿mañana abren a las 9?", media_kind=None, locale="es"
    )
    assert text.title == "Lucía"
    assert text.body == "Hola, ¿mañana abren a las 9?"


@pytest.mark.parametrize(
    ("media", "es", "en"),
    [
        ("image", "Foto", "Photo"),
        ("document", "Documento", "Document"),
        ("audio", "Nota de voz", "Voice note"),
    ],
)
def test_a_file_says_what_it_is_never_its_name(media: str, es: str, en: str) -> None:
    assert pt.message(contact="Lucía", content="", media_kind=media, locale="es").body == es
    assert pt.message(contact="Lucía", content="", media_kind=media, locale="en").body == en


def test_a_file_with_a_caption_shows_the_caption() -> None:
    text = pt.message(contact="Lucía", content="Así llegó", media_kind="image", locale="es")
    assert text.body == "Así llegó"


def test_balance_low_says_how_many_days() -> None:
    text = pt.balance(kind="client.balance_low", days_left=3, contact="Auphere", locale="es")
    assert text.title == "Tu saldo se está agotando"
    assert text.body == "Te alcanza para unos 3 días."


def test_balance_out_says_who_to_ask() -> None:
    es = pt.balance(kind="client.balance_out", days_left=None, contact="Demo Partner", locale="es")
    en = pt.balance(kind="client.balance_out", days_left=None, contact="Demo Partner", locale="en")
    assert es.title == "Te quedaste sin saldo"
    assert es.body == "Pide más saldo a Demo Partner."
    assert en.title == "You're out of balance"
    assert en.body == "Ask Demo Partner for more balance."


def test_one_day_is_singular() -> None:
    assert pt.balance(kind="client.balance_low", days_left=1, contact="x", locale="es").body == (
        "Te alcanza para un día más."
    )
    assert pt.balance(kind="client.balance_low", days_left=1, contact="x", locale="en").body == (
        "Enough for one more day."
    )


def test_an_unknown_locale_falls_back_to_spanish() -> None:
    assert pt.waiting(contact="Ana", reason="x", locale="pt").title == "Ana espera a una persona"


@pytest.mark.parametrize(
    "text",
    [
        "Llamar al +34 611 222 333 mañana",
        "Mi número es 611222333",
        "WhatsApp: (11) 6120-3381",
        "+54 9 11 6120-3381 urgente",
    ],
)
def test_a_phone_written_inside_a_free_text_never_travels(text: str) -> None:
    for body in (
        pt.waiting(contact="Ana", reason=text, locale="es").body,
        pt.message(contact="Ana", content=text, media_kind=None, locale="es").body,
    ):
        assert "•••" in body
        assert sum(c.isdigit() for c in body) < 7


def test_short_numbers_are_kept() -> None:
    body = pt.waiting(contact="Ana", reason="Pedido #4821 del día 12", locale="es").body
    assert body == "Pedido #4821 del día 12"


# ── Spec 103 (T005, 3.2): lo que guarda la base, nunca sus marcas ─────────────


@pytest.mark.parametrize(
    ("content", "media_kind", "es", "en"),
    [
        ("[media:image]", "image", "Foto", "Photo"),
        ("[media:image]así lo quiero", "image", "así lo quiero", "así lo quiero"),
        ("[media:sticker]", "sticker", "Sticker", "Sticker"),
        ("[media:video]", "video", "Vídeo", "Video"),
        ("[media:document]", "document", "Documento", "Document"),
        ("[location:lat=10.492600,lon=-66.852800]Casa", None, "Ubicación", "Location"),
        ("[contacts]Luis P · +34 600 111 222", None, "Contacto", "Contact"),
        (
            "[PEDIDO_WHATSAPP] El cliente armó un carrito desde el catálogo de WhatsApp y "
            "lo envió. Resume con los nombres reales, confirma, y al confirmar genera el "
            "link de pago con build_checkout_link:\n- product_id=2291 x2 (precio unit 10.5 EUR)",
            None,
            "Pedido",
            "Order",
        ),
        ("[interactive:button:yes]Sí", None, "Sí", "Sí"),
        ("[unsupported:unsupported]", None, "Mensaje no compatible", "Unsupported message"),
        (
            "[unsupported:story_mention]",
            None,
            "Te mencionó en una historia",
            "Mentioned you in a story",
        ),
    ],
)
def test_a_stored_message_reaches_the_phone_without_marks(
    content: str, media_kind: str | None, es: str, en: str
) -> None:
    for locale, expected in (("es", es), ("en", en)):
        body = pt.message(
            contact="Lucía", content=content, media_kind=media_kind, locale=locale
        ).body
        assert body == expected
        assert "[" not in body and "]" not in body
        for leak in ("10.4926", "66.85", "product_id", "build_checkout_link", "wamid", "2291"):
            assert leak not in body


def test_a_reaction_never_carries_the_id_it_points_at() -> None:
    body = pt.message(
        contact="Lucía", content="[reaction:❤:on=wamid.HBgLMzQ2MDAx]", media_kind=None, locale="es"
    ).body
    assert body == "Reaccionó ❤ a un mensaje"


async def _compose_for(scoped_session_factory, tenant_id, conv_id, me, trigger) -> Any:
    """El aviso tal como lo deja el worker (``push_events.enqueue_message_for_you``,
    con el id del entrante), compuesto como lo compone el envío."""
    import sqlalchemy as sa

    from nexus_api.db.models import ClientPushEvent, Conversation
    from nexus_api.services import push_events, push_fanout

    session = await scoped_session_factory(tenant_id)
    try:
        conv = await session.get(Conversation, conv_id)
        assert await push_events.enqueue_message_for_you(session, conv, inbound_id=trigger)
        event = await session.scalar(
            sa.select(ClientPushEvent).where(
                ClientPushEvent.conversation_id == conv_id,
                ClientPushEvent.kind == "inbox.message_for_you",
                ClientPushEvent.dedupe_key.like(f"%{trigger}"),
            )
        )
        assert event is not None and event.target_principal_id == me
        return await push_fanout.compose(session, None, event, locale="es")  # type: ignore[arg-type]
    finally:
        await session.rollback()
        await session.close()


@pytest.mark.asyncio
async def test_a_reaction_an_edit_or_a_delete_never_notifies(
    db_session, scoped_session_factory, console_world
) -> None:
    """Una reacción, una edición o un borrado no generan aviso (3.2), y el aviso
    de un mensaje dice ese mensaje aunque después llegue una reacción (D7)."""
    import uuid
    from datetime import UTC, datetime, timedelta

    import sqlalchemy as sa

    from nexus_api.db.models import Conversation, Message, MessageDirection, MessageStatus
    from tests.conftest import make_inbox

    w = console_world["a"]
    box = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    conv = box["conversations"][0]
    me = box["member"]["user_id"]
    await db_session.execute(
        sa.update(Conversation)
        .where(Conversation.id == conv)
        .values(agent_active=False, assigned_user_id=me)
    )
    now = datetime.now(UTC)
    ids = {name: uuid.uuid4() for name in ("text", "reaction", "edit", "delete", "legacy")}

    def _in(name: str, seconds: int, **kw: Any) -> Message:
        return Message(
            id=ids[name],
            tenant_id=w["tenant_id"],
            conversation_id=conv,
            direction=MessageDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            created_at=now + timedelta(seconds=seconds),
            **kw,
        )

    db_session.add_all(
        [
            _in("text", 1, content="¿Mañana a las 10?", kind="text", provider_message_id="wamid.T"),
            _in(
                "reaction",
                2,
                content="[reaction:👍:on=wamid.T]",
                kind="reaction",
                reaction_emoji="👍",
                reaction_target_wamid="wamid.T",
            ),
            _in("edit", 3, content="", kind="edit", no_reply_reason="edit"),
            _in("delete", 4, content="", kind="delete", no_reply_reason="delete"),
            # Una reacción de antes de la 102: sin ``kind``.
            _in(
                "legacy",
                5,
                content="[reaction:❤:on=wamid.T]",
                reaction_emoji="❤",
                reaction_target_wamid="wamid.T",
            ),
        ]
    )
    await db_session.commit()

    for quiet in ("reaction", "edit", "delete", "legacy"):
        assert (
            await _compose_for(scoped_session_factory, w["tenant_id"], conv, me, ids[quiet])
        ) is None, quiet
    notice = await _compose_for(scoped_session_factory, w["tenant_id"], conv, me, ids["text"])
    assert notice is not None
    assert notice.body == "¿Mañana a las 10?"

"""Spec 102 (requisito 2): el cliente edita o borra un mensaje.

Llegan como un entrante más (``kind`` ``edit`` o ``delete``), de las tres
plataformas, y se aplican aquí y solo aquí:

- **Dónde se busca el original.** Solo entre los entrantes de la conversación de
  quien manda el cambio: mismo negocio (RLS), mismo canal y mismo cliente final
  (garantía 8, 2.8). El id del original llega de fuera; uno que apunta a otra
  conversación, a un saliente o a otro cambio no toca nada.
- **Qué se escribe.** Una edición guarda el texto nuevo, el anterior
  (``previous_content``) y la fecha (``edited_at``). Un borrado vacía el
  contenido, los datos y el archivo, y pone ``deleted_at`` (y la marca
  ``unsent`` de siempre, que el código de antes sigue leyendo).
- **El archivo del almacén** se borra tras el commit solo si ninguna otra fila
  del negocio usa su clave: la copia «[comprobante]» que una revisión de pago
  reenvía al revisor (``payment_reviews``) comparte la del original.
- **La fila del cambio.** Se guarda siempre, sin contenido, con
  ``no_reply_reason`` ``edit`` o ``delete`` y ``details.has_target``: así la
  entrega repetida se reconoce por su id y la Bandeja sabe que el cliente editó
  o borró algo aunque el original no aparezca (WhatsApp no lo dice, 2.1a).
- **Nunca abre turno** ni cuenta como mensaje nuevo: no manda los ticks azules,
  no mueve la ventana de 24 h ni el orden de la Bandeja, y no reabre una
  conversación cerrada. Un cambio de alguien sin conversación no crea nada.

Un original que espera su turno lo lee ya cambiado (la cola lo toma de la
base), y uno borrado sale de la cola (``deleted_at``). Uno de un turno en curso
lo ve la comprobación al guardar la respuesta (requisito 5).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Final

import sqlalchemy as sa
import structlog
from nexus_api.db.models import Conversation, Message, MessageDirection, MessageStatus
from nexus_api.services.contacts.identity import find_person
from sqlalchemy.ext.asyncio import AsyncSession

log = structlog.get_logger(__name__)

#: Los tipos del cable que cambian otro mensaje en vez de ser uno.
CHANGE_KINDS: Final = frozenset({"edit", "delete"})

#: Lo que nunca es un original: otro cambio o una reacción.
_NOT_ORIGINALS: Final = ("edit", "delete", "reaction")


async def find_target(
    session: AsyncSession, *, conversation_id: uuid.UUID, target_provider_id: str
) -> Message | None:
    """El original de un cambio: un entrante del cliente en **esta**
    conversación con ese id de la plataforma, o ``None``. Se lee para escribir
    (``FOR UPDATE``): dos cambios del mismo mensaje no se pisan."""
    return (
        await session.execute(
            sa.select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.direction == MessageDirection.INBOUND,
                Message.provider_message_id == target_provider_id,
                sa.or_(Message.kind.is_(None), Message.kind.notin_(_NOT_ORIGINALS)),
                Message.reaction_target_wamid.is_(None),
            )
            .order_by(Message.created_at.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()


async def conversation_of(
    session: AsyncSession,
    *,
    channel_id: uuid.UUID,
    user_id: str,
    bsuid: str | None = None,
    phone: str | None = None,
) -> Conversation | None:
    """La conversación de quien manda el cambio, sin crear ni reabrir nada: la
    misma regla que un mensaje (``find_person`` y la última conversación de esa
    persona en ese canal)."""
    person = None
    if bsuid:
        person = await find_person(session, bsuid=bsuid)
    if person is None:
        person = await find_person(session, phone=phone, identifier=user_id)
    if person is None:
        return None
    return (
        await session.execute(
            sa.select(Conversation)
            .where(Conversation.channel_id == channel_id, Conversation.customer_id == person.id)
            .order_by(Conversation.created_at.desc(), Conversation.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def apply_edit(original: Message, text: str, *, at: datetime) -> bool:
    """El texto nuevo sobre el original. ``False`` si no cambia nada (un texto
    vacío, el mismo texto de una entrega repetida o un original borrado)."""
    if original.deleted_at is not None or not text or text == original.content:
        return False
    original.previous_content = original.content
    original.content = text
    original.edited_at = at
    return True


async def apply_delete(session: AsyncSession, original: Message, *, at: datetime) -> str | None:
    """Vacía el original y lo marca eliminado. Devuelve la clave del archivo
    guardado, que se borra tras el commit, o ``None`` si no hay archivo o si
    otra fila sigue usando esa clave (se mira con la RLS del negocio de
    ``session``). La fila borrada pierde la clave igual."""
    stored: str | None = original.media_s3_key
    original.content = ""
    original.details = None
    original.previous_content = None
    original.media_kind = None
    original.media_s3_key = None
    original.media_mime = None
    original.media_filename = None
    original.media_transcript = None
    original.media_size_bytes = None
    original.interactive_payload = {"unsent": True}
    original.deleted_at = original.deleted_at or at
    if stored and await _key_in_use(session, stored, besides=original.id):
        return None
    return stored


async def _key_in_use(session: AsyncSession, key: str, *, besides: uuid.UUID) -> bool:
    """``True`` si otra fila del negocio usa la clave del archivo."""
    in_use = await session.scalar(
        sa.select(sa.literal(1))
        .select_from(Message)
        .where(Message.media_s3_key == key, Message.id != besides)
        .limit(1)
    )
    return in_use is not None


def change_row(
    *,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    kind: str,
    provider_message_id: str | None,
    target_provider_id: str | None,
    has_target: bool,
) -> Message:
    """La fila del cambio: sin contenido, con su motivo y sin turno."""
    details: dict[str, Any] = {"target_provider_id": target_provider_id, "has_target": has_target}
    return Message(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        direction=MessageDirection.INBOUND,
        content="",
        tool_calls=[],
        provider_message_id=provider_message_id,
        status=MessageStatus.SENT,
        origin="customer",
        kind=kind,
        details=details,
        no_reply_reason=kind,
    )


def now() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "CHANGE_KINDS",
    "apply_delete",
    "apply_edit",
    "change_row",
    "conversation_of",
    "find_target",
    "now",
]

"""Spec 086 (R3) — a qué teléfono de WhatsApp se le escribe a una persona.

Una sola regla, la misma para los avisos de Reservas, el envío y el agente al
reservar (requisito 4.1):

1. el teléfono de la cita, si lo hay;
2. si no, el teléfono guardado del contacto (``customers.phone``);
3. si no, su identificador, **solo** si es un teléfono de WhatsApp: tiene forma de
   teléfono y el contacto tiene alguna conversación de WhatsApp y ninguna en un
   canal cuyo identificador es el id de la plataforma (Instagram, Messenger…).

Nunca el id de Meta de un contacto de Instagram o Messenger, ni un BSUID (4.3):
Meta da esos ids como cifras, y tomados por teléfono acababan en una conversación
de WhatsApp a un número que no es de nadie. La tercera regla venía de
``quedate/accounts.py``; con la segunda condición, una conversación de WhatsApp que
dejó ahí el outbox de antes no convierte el id de Meta en un teléfono.

Una cita del agente de antes de la spec 086 lleva como teléfono las cifras del
identificador del contacto (el id de Meta, o las cifras del BSUID). Ese teléfono de
la cita no vale: se sigue con el del contacto, y si no lo hay, no se avisa (la
«cita vieja» de la spec, 4.2).

Devuelve las cifras, sin ``+``: quien necesite ``+cifras`` lo pone.

``verified_whatsapp_phone`` es la misma regla con el teléfono que dio Meta: un
``customers.phone`` escrito (``preferences.phone_by``) vincula para citas y avisos,
pero no prueba quién es la persona (el alta de Quédate). ``sendable_by_bsuid``: un
contacto de WhatsApp sin teléfono al que el envío escribe por su BSUID; no es un
teléfono, pero una cita para él no pide uno (/cso final).
"""

from __future__ import annotations

from collections.abc import Collection

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import require_current_tenant
from nexus_api.db.models import Channel, ChannelType, Conversation, Customer
from nexus_api.services.contacts.identity import has_bsuid, is_bsuid, phone_key, verified_phone

#: Canales en los que el identificador del contacto es el id de la plataforma,
#: aunque sean cifras: nunca un teléfono.
PLATFORM_ID_CHANNELS: frozenset[ChannelType] = frozenset(
    {ChannelType.INSTAGRAM, ChannelType.MESSENGER, ChannelType.TIKTOK, ChannelType.TELEGRAM}
)


def _phone_shaped(identifier: str) -> bool:
    bare = identifier[1:] if identifier.startswith("+") else identifier
    return bare.isdigit()


async def _channel_kinds(session: AsyncSession, customer: Customer) -> set[ChannelType]:
    """Los tipos de canal en los que el contacto tiene conversaciones."""
    rows = await session.scalars(
        sa.select(Channel.type)
        .join(Conversation, Conversation.channel_id == Channel.id)
        .where(
            Conversation.tenant_id == require_current_tenant(),
            Conversation.customer_id == customer.id,
        )
        .distinct()
    )
    return set(rows.all())


async def _is_its_platform_id(session: AsyncSession, customer: Customer | None, key: str) -> bool:
    """Las cifras son las del identificador del contacto, y ese identificador no es
    un teléfono: un BSUID o el id de la plataforma (Instagram, Messenger…)."""
    if customer is None or phone_key(customer.identifier) != key:
        return False
    if is_bsuid(customer.identifier):
        return True
    return bool(await _channel_kinds(session, customer) & PLATFORM_ID_CHANNELS)


def contact_phone(
    phone: str | None, identifier: str | None, kinds: Collection[ChannelType]
) -> str | None:
    """Las reglas 2 y 3, sin la cita: el teléfono guardado o, si no, el
    identificador de un contacto de WhatsApp. ``kinds`` son los tipos de canal en
    los que el contacto tiene conversaciones. Sin consultas: la búsqueda de
    contactos (``search.py``) lo aplica a cada fila con los canales que ya trae."""
    key = phone_key(phone)
    if key is not None:
        return key
    ident = identifier or ""
    if is_bsuid(ident) or not _phone_shaped(ident):
        return None
    if ChannelType.WHATSAPP not in kinds or PLATFORM_ID_CHANNELS.intersection(kinds):
        return None
    return phone_key(ident)


async def whatsapp_phone(
    session: AsyncSession, customer: Customer | None, booking_phone: str | None = None
) -> str | None:
    """Las cifras del teléfono de WhatsApp al que escribir a esa persona, o
    ``None`` si no hay por dónde (el aviso no sale y el historial lo dice)."""
    key = phone_key(booking_phone)
    if key is not None and not await _is_its_platform_id(session, customer, key):
        return key
    if customer is None:
        return None
    # Con el teléfono guardado no hace falta mirar sus canales.
    kinds = set() if phone_key(customer.phone) else await _channel_kinds(session, customer)
    return contact_phone(customer.phone, customer.identifier, kinds)


async def verified_whatsapp_phone(session: AsyncSession, customer: Customer) -> str | None:
    """Las reglas 2 y 3 con el teléfono que dio Meta: el ``phone`` guardado se
    ignora si lo escribió alguien (``preferences.phone_by``) y queda el
    identificador de un contacto de WhatsApp. Para quien toma el teléfono por
    prueba de quién es la persona (el alta de Quédate): un teléfono escrito vincula
    el contacto con su WhatsApp para citas y avisos, nada más (/cso final)."""
    phone = verified_phone(customer)
    kinds = set() if phone_key(phone) else await _channel_kinds(session, customer)
    return contact_phone(phone, customer.identifier, kinds)


async def sendable_by_bsuid(session: AsyncSession, customer: Customer) -> bool:
    """Un contacto de WhatsApp sin teléfono al que el envío escribe por su BSUID
    (spec 050): lo tiene y tiene una conversación de WhatsApp. No es un teléfono
    (4.3) —los avisos de Reservas no salen por él—, pero ya hay por dónde hablarle:
    una cita para él no pide teléfono (/cso final)."""
    if not has_bsuid(customer):
        return False
    return ChannelType.WHATSAPP in await _channel_kinds(session, customer)


__all__ = [
    "PLATFORM_ID_CHANNELS",
    "contact_phone",
    "is_bsuid",
    "sendable_by_bsuid",
    "verified_whatsapp_phone",
    "whatsapp_phone",
]

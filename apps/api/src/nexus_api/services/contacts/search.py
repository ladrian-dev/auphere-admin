"""Spec 086 (R6, requisito 5) — buscar contactos del cliente.

La búsqueda y el resumen de un contacto son del cliente, no de Reservas: hoy los
usan «Nueva cita» de la agenda y «Crear cita» de la Bandeja; mañana, la pestaña
Contactos, sin rehacerlos (5.3).

- Compara el nombre, el @usuario, el teléfono guardado y el identificador; este
  último solo si es un teléfono. El id de Meta de Instagram o Messenger son
  cifras, pero nunca un teléfono (4.3): el identificador de un contacto con
  conversaciones en esos canales no se compara.
- Un texto con forma de teléfono (al menos ``MIN_PHONE_DIGITS`` cifras) se
  compara por sus cifras y en sus formas (``phone_forms``: ``52`` y ``521``).
- Primero los de actividad más reciente (el último mensaje de cualquiera de sus
  conversaciones); los que no tienen ninguna, al final.
- Los contactos del Playground no son contactos: no salen, ni sus canales cuentan.
- No une ni oculta duplicados (5.4, 5.5): cada contacto sale con sus canales.

Corre en la sesión del cliente (RLS) y además filtra por el cliente del contexto.
El cliente nunca llega como argumento.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import require_current_tenant
from nexus_api.db.models import Channel, ChannelType, Conversation, Customer
from nexus_api.services.channel_quota import INTERNAL_PROVIDERS
from nexus_api.services.contacts.identity import phone_forms
from nexus_api.services.contacts.reach import PLATFORM_ID_CHANNELS, contact_phone

#: El texto que se busca: de 2 a 80 caracteres (contrato §1).
MIN_Q = 2
MAX_Q = 80
DEFAULT_LIMIT = 8
MAX_LIMIT = 20
#: Con al menos tantas cifras, y solo cifras y signos de teléfono, se busca como
#: teléfono. Con menos, «12» sería cualquier número.
MIN_PHONE_DIGITS = 3
_PHONE_TEXT = re.compile(r"^\+?[\d\s().\-]+$")
#: Un identificador que es un teléfono: cifras, con o sin «+». Un BSUID lleva punto.
_PHONE_IDENTIFIER = r"^\+?[0-9]+$"


@dataclass(frozen=True)
class ContactSummary:
    """Lo que la consola enseña de un contacto (contrato §1). ``phone`` es el
    teléfono de WhatsApp al que se le escribe (R3, sin la cita): el guardado o el
    identificador de un contacto de WhatsApp; ``None`` si no tiene, y entonces una
    cita para él lo pide (2.4). ``name`` nunca va vacío: sin nombre, el teléfono,
    el @usuario o el identificador, como en la Bandeja (13.3)."""

    id: uuid.UUID
    name: str
    phone: str | None
    username: str | None
    channels: tuple[str, ...]
    last_activity_at: datetime | None
    has_avatar: bool


def _like(text: str) -> str:
    """``%texto%`` con los comodines del texto como texto."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _conversation_of_customer() -> sa.ColumnElement[bool]:
    return sa.and_(
        Conversation.customer_id == Customer.id, Conversation.tenant_id == Customer.tenant_id
    )


def _has_conversation_on(where: sa.ColumnElement[bool]) -> sa.Exists:
    return (
        sa.select(sa.literal(1))
        .select_from(Conversation)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(_conversation_of_customer(), where)
        .correlate(Customer)
        .exists()
    )


def _facing() -> sa.ColumnElement[bool]:
    return Channel.provider.not_in(INTERNAL_PROVIDERS)


def _matches(q: str) -> sa.ColumnElement[bool]:
    text = q.strip()
    found: list[sa.ColumnElement[bool]] = [Customer.name.ilike(_like(text), escape="\\")]
    handle = text.lstrip("@")
    if handle:
        found.append(Customer.username.ilike(_like(handle), escape="\\"))
    digits = re.sub(r"\D", "", text)
    if len(digits) >= MIN_PHONE_DIGITS and _PHONE_TEXT.match(text):
        platform_id = _has_conversation_on(Channel.type.in_(PLATFORM_ID_CHANNELS))
        for form in sorted(phone_forms(digits)):
            # Solo cifras: no hay comodines que escapar.
            found.append(Customer.phone.like(f"%{form}%"))
            found.append(
                sa.and_(
                    Customer.identifier.regexp_match(_PHONE_IDENTIFIER),
                    ~platform_id,
                    Customer.identifier.like(f"%{form}%"),
                )
            )
    return sa.or_(*found)


def _label(c: Customer, phone: str | None) -> str:
    if c.name and c.name.strip():
        return c.name
    if phone:
        return f"+{phone}"
    if c.username:
        return f"@{c.username}"
    return c.identifier


async def _summaries(
    session: AsyncSession, *, where: sa.ColumnElement[bool], limit: int
) -> list[ContactSummary]:
    tenant_id = require_current_tenant()
    activity = (
        sa.select(sa.func.max(Conversation.last_message_at))
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(_conversation_of_customer(), _facing())
        .correlate(Customer)
        .scalar_subquery()
        .label("last_activity_at")
    )
    rows = (
        await session.execute(
            sa.select(Customer, activity)
            .where(
                Customer.tenant_id == tenant_id,
                ~_has_conversation_on(Channel.provider.in_(INTERNAL_PROVIDERS)),
                where,
            )
            .order_by(activity.desc().nulls_last(), Customer.created_at.desc(), Customer.id)
            .limit(limit)
        )
    ).all()
    if not rows:
        return []
    kinds: dict[uuid.UUID, set[ChannelType]] = {}
    for customer_id, kind in await session.execute(
        sa.select(Conversation.customer_id, Channel.type)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(
            Conversation.tenant_id == tenant_id,
            Conversation.customer_id.in_([c.id for c, _ in rows]),
            _facing(),
        )
        .distinct()
    ):
        kinds.setdefault(customer_id, set()).add(ChannelType(kind))
    out: list[ContactSummary] = []
    for c, last in rows:
        its = kinds.get(c.id, set())
        phone = contact_phone(c.phone, c.identifier, its)
        out.append(
            ContactSummary(
                id=c.id,
                name=_label(c, phone),
                phone=phone,
                username=c.username,
                channels=tuple(sorted(k.value for k in its)),
                last_activity_at=last,
                has_avatar=bool(c.avatar_s3_key),
            )
        )
    return out


async def search_contacts(
    session: AsyncSession, q: str | None, *, limit: int = DEFAULT_LIMIT
) -> list[ContactSummary]:
    """Los contactos del cliente del contexto que coinciden con ``q``; sin ``q``,
    los de actividad más reciente. Como mucho ``limit`` (de 1 a ``MAX_LIMIT``)."""
    text = (q or "").strip()
    if q is not None and not MIN_Q <= len(text) <= MAX_Q:
        raise ValueError("q must be 2 to 80 characters")
    where = _matches(text) if text else sa.true()
    return await _summaries(session, where=where, limit=max(1, min(limit, MAX_LIMIT)))


async def contact_summary(session: AsyncSession, contact_id: uuid.UUID) -> ContactSummary | None:
    """El resumen de un contacto del cliente del contexto, o ``None`` si no existe,
    es de otro cliente o es del Playground: las tres cosas se responden igual."""
    found = await _summaries(session, where=Customer.id == contact_id, limit=1)
    return found[0] if found else None


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "MAX_Q",
    "MIN_Q",
    "ContactSummary",
    "contact_summary",
    "search_contacts",
]

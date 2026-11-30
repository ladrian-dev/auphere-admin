"""Spec 086 (R1, R2) — quién es cada persona: una sola regla.

La usan Reservas, la lista de espera, el outbox de avisos, el envío y el worker al
recibir (``upsert_customer``, fase 6). Es la misma que el worker ya probó en
producción (spec 050, D2), con el teléfono comparado en sus formas:

1. por ``bsuid``;
2. por teléfono: sus formas (``phone_forms``) contra ``phone``, ``identifier`` y
   ``+identifier``;
3. por ``identifier``.

Con varias coincidencias gana la más antigua (``created_at`` y luego ``id``). Nunca
reescribe el identificador ni une dos contactos (spec 050, D2): dos personas en un
mismo contacto son una fuga dentro del negocio (garantía 8).

Todo corre en una sesión acotada al cliente; además de la RLS, cada consulta
filtra por el cliente del contexto. El cliente nunca llega como argumento.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.errors import IsolationViolation
from nexus_api.core.tenant_context import require_current_tenant
from nexus_api.db.models import Customer

#: Menos cifras que esto no es un teléfono.
MIN_DIGITS = 7
#: México: WhatsApp escribe ``521`` + 10 cifras donde la persona escribe ``52`` + 10.
_MX = "52"
_MX_MOBILE = "521"
_MX_NATIONAL = 10

#: En ``customers.preferences``: quién puso el teléfono (``person`` o ``agent``) y
#: cuándo. Es un teléfono no verificado que vincula (riesgo aceptado, spec 086).
PHONE_BY = "phone_by"
PHONE_AT = "phone_at"

PhoneBy = Literal["person", "agent"]


def is_bsuid(identifier: str | None) -> bool:
    """Spec 050: un BSUID (``CC.…``) lleva un punto; un teléfono, nunca."""
    return "." in (identifier or "")


def has_bsuid(customer: Customer) -> bool:
    """El contacto es de WhatsApp con BSUID: en la columna o como identificador (los
    de antes de la columna). El envío le escribe por él (``streams/outbound.py``)."""
    return bool(customer.bsuid) or is_bsuid(customer.identifier)


def typed_phone(customer: Customer) -> bool:
    """El ``phone`` del contacto lo escribió una persona o se lo dictaron al agente
    (``preferences.phone_by``): no lo dio Meta y no está verificado."""
    return bool((customer.preferences or {}).get(PHONE_BY))


def verified_phone(customer: Customer) -> str | None:
    """El ``phone`` del contacto solo si lo dio Meta; ``None`` si lo escribió alguien
    (``typed_phone``). Vincula el contacto con su WhatsApp para citas y avisos
    (riesgo aceptado, spec 086), pero nada más lo puede tomar por verificado: ni el
    alta de Quédate ni las conversiones de Meta (/cso final de la spec 086)."""
    return None if typed_phone(customer) else customer.phone


def phone_key(raw: str | None) -> str | None:
    """Las cifras del teléfono, sin ``+``, espacios, guiones ni paréntesis; ``None``
    si no hay al menos ``MIN_DIGITS``. Es lo que se guarda: la equivalencia de
    formas actúa solo al comparar."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    return digits if len(digits) >= MIN_DIGITS else None


def phone_forms(digits: str) -> frozenset[str]:
    """El número y sus formas equivalentes. Solo México, el caso visto: ``52`` más
    10 cifras equivale a ``521`` más las mismas 10. Ningún otro país: una
    equivalencia equivocada juntaría a dos personas (garantía 8)."""
    forms = {digits}
    if digits.isdigit():
        national = len(_MX) + _MX_NATIONAL
        if len(digits) == national and digits.startswith(_MX):
            forms.add(_MX_MOBILE + digits[len(_MX) :])
        elif len(digits) == national + 1 and digits.startswith(_MX_MOBILE):
            forms.add(_MX + digits[len(_MX_MOBILE) :])
    return frozenset(forms)


def phone_match(key: str) -> sa.ColumnElement[bool]:
    """Un contacto con ese teléfono, en cualquiera de sus formas: en ``phone``
    (cifras sin ``+``) o en el identificador, con o sin ``+``. ``key`` es el de
    ``phone_key``. Es el único predicado: quien pregunte si un número ya es de
    alguien lo usa, no una consulta propia."""
    forms = phone_forms(key)
    return sa.or_(
        Customer.phone.in_(sorted(forms)),
        Customer.identifier.in_(sorted(forms | {f"+{f}" for f in forms})),
    )


async def _oldest(
    session: AsyncSession, tenant_id: uuid.UUID, *where: sa.ColumnElement[bool]
) -> Customer | None:
    found: Customer | None = await session.scalar(
        sa.select(Customer)
        .where(Customer.tenant_id == tenant_id, *where)
        .order_by(Customer.created_at, Customer.id)
        .limit(1)
    )
    return found


async def find_person(
    session: AsyncSession,
    *,
    bsuid: str | None = None,
    phone: str | None = None,
    identifier: str | None = None,
) -> Customer | None:
    """El contacto de esa persona en el cliente del contexto, o ``None``. Cada paso
    que no encuentra pasa al siguiente. Nunca escribe."""
    tenant_id = require_current_tenant()
    if bsuid:
        found = await _oldest(session, tenant_id, Customer.bsuid == bsuid)
        if found is not None:
            return found
    key = phone_key(phone)
    if key is not None:
        found = await _oldest(session, tenant_id, phone_match(key))
        if found is not None:
            return found
    if identifier:
        return await _oldest(session, tenant_id, Customer.identifier == identifier)
    return None


async def attach_phone(
    session: AsyncSession, customer: Customer, phone: str | None, *, by: PhoneBy
) -> bool:
    """Guarda el teléfono en el contacto (spec 086, R4). Solo si el contacto no
    tiene teléfono ni BSUID y ningún **otro** contacto del cliente lo tiene, en
    ninguna de sus formas: un número no se le quita a quien ya lo tiene. Devuelve
    ``True`` si lo guardó y ``False`` si no (ya tenía uno, tiene BSUID, no es un
    teléfono o es de otro).

    Quién lo puso y cuándo quedan en ``preferences``. A partir de aquí, la regla
    única lleva a este contacto los mensajes de WhatsApp de ese número."""
    key = phone_key(phone)
    if key is None or customer.phone:
        return False
    # Un contacto de WhatsApp con BSUID ya tiene por dónde escribirle: con un
    # ``phone`` escrito, el envío dejaría de usar su BSUID y mandaría todas sus
    # respuestas a ese número (/cso final). El escrito queda solo en la cita.
    if has_bsuid(customer):
        return False
    tenant_id = require_current_tenant()
    if customer.tenant_id != tenant_id:
        raise IsolationViolation("attach_phone: the contact is not of the tenant in context")
    # Dos altas del mismo número a la vez no lo dejan en dos contactos.
    await session.execute(
        sa.text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
        {"k": f"contact-phone:{tenant_id}:{min(phone_forms(key))}"},
    )
    taken = await session.scalar(
        sa.select(Customer.id)
        .where(Customer.tenant_id == tenant_id, Customer.id != customer.id, phone_match(key))
        .limit(1)
    )
    if taken is not None:
        return False
    customer.phone = key
    # Un dict nuevo: JSONB no se sigue en el sitio.
    customer.preferences = {
        **(customer.preferences or {}),
        PHONE_BY: by,
        PHONE_AT: datetime.now(UTC).isoformat(),
    }
    await session.flush()
    return True


__all__ = [
    "MIN_DIGITS",
    "PHONE_AT",
    "PHONE_BY",
    "PhoneBy",
    "attach_phone",
    "find_person",
    "has_bsuid",
    "is_bsuid",
    "phone_forms",
    "phone_key",
    "phone_match",
    "typed_phone",
    "verified_phone",
]

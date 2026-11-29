"""Spec 086 — el contacto, pieza del cliente.

- ``identity``: quién es cada persona (una sola regla) y guardar su teléfono.
- ``reach``: a qué teléfono de WhatsApp se le escribe, y cuál es el que dio Meta
  (``verified_*``): uno escrito (``preferences.phone_by``) no prueba quién es nadie.

Es la base de la futura pestaña Contactos: la agenda, la Bandeja y los avisos
usan estas piezas, no una consulta propia.
"""

from nexus_api.services.contacts.identity import (
    PHONE_AT,
    PHONE_BY,
    PhoneBy,
    attach_phone,
    find_person,
    has_bsuid,
    phone_forms,
    phone_key,
    verified_phone,
)
from nexus_api.services.contacts.reach import (
    contact_phone,
    is_bsuid,
    sendable_by_bsuid,
    verified_whatsapp_phone,
    whatsapp_phone,
)

__all__ = [
    "PHONE_AT",
    "PHONE_BY",
    "PhoneBy",
    "attach_phone",
    "contact_phone",
    "find_person",
    "has_bsuid",
    "is_bsuid",
    "phone_forms",
    "phone_key",
    "sendable_by_bsuid",
    "verified_phone",
    "verified_whatsapp_phone",
    "whatsapp_phone",
]

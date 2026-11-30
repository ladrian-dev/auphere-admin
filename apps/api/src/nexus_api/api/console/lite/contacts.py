"""``/console/lite/contacts`` — los contactos del cliente (spec 086, R6, requisito 5).

La búsqueda y la ficha de un contacto, pieza del cliente y no de Reservas: las
usan «Nueva cita» de la agenda y «Crear cita» de la Bandeja, y las reutilizará la
futura pestaña Contactos (``services/contacts/search.py``).

Solo las alcanza la persona de un cliente con el módulo ``inbox`` (quien ya ve
sus conversaciones); un partner, nunca (``require_client_principal``). Todo corre
en la transacción de su cliente (``lite_scope``): un contacto de otro cliente no
existe para la RLS y responde el mismo 404 que uno inventado. Nada de aquí lleva
cuerpos de mensaje.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel

from nexus_api.services.contacts.search import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MAX_Q,
    MIN_Q,
    ContactSummary,
    contact_summary,
    search_contacts,
)

from .deps import LiteScope, lite_scope

router = APIRouter(prefix="/contacts")


class ContactSummaryOut(BaseModel):
    """Un contacto del cliente (contrato §1). ``phone`` es el de WhatsApp al que se
    le escribe, o ``null``: entonces una cita para él pide uno (spec 086, 2.4)."""

    id: uuid.UUID
    name: str
    phone: str | None
    username: str | None
    #: Los canales en los que tiene conversaciones (``whatsapp``, ``instagram``…).
    channels: list[str]
    last_activity_at: datetime | None
    has_avatar: bool


class ContactListOut(BaseModel):
    items: list[ContactSummaryOut]


def _out(c: ContactSummary) -> ContactSummaryOut:
    return ContactSummaryOut(
        id=c.id,
        name=c.name,
        phone=c.phone,
        username=c.username,
        channels=list(c.channels),
        last_activity_at=c.last_activity_at,
        has_avatar=c.has_avatar,
    )


@router.get("", response_model=ContactListOut)
async def list_contacts(
    q: str | None = Query(
        default=None,
        min_length=MIN_Q,
        max_length=MAX_Q,
        description="Name, @username or phone; without it, the most recent contacts",
    ),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    scope: LiteScope = Depends(lite_scope("inbox")),
) -> ContactListOut:
    try:
        found = await search_contacts(scope.session, q, limit=limit)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "bad_query"}
        ) from None
    return ContactListOut(items=[_out(c) for c in found])


@router.get("/{contact_id}", response_model=ContactSummaryOut)
async def read_contact(
    contact_id: uuid.UUID = Path(..., description="Contact id (of the session's client)"),
    scope: LiteScope = Depends(lite_scope("inbox")),
) -> ContactSummaryOut:
    found = await contact_summary(scope.session, contact_id)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"code": "contact_not_found"}
        )
    return _out(found)

"""Garantía 8 (spec 086, /cso final) — un teléfono escrito no abre la cuenta de
Quédate de otra persona.

``quedate.register_me`` vincula un anfitrión que ya existe con ese correo **solo**
si su teléfono es el del chat (spec 061, /cso del 2026-11-16): el correo lo puede
decir cualquiera; el teléfono salía del canal. Desde la spec 086, ``customers.phone``
también puede ser un teléfono que la persona dictó al agente o que alguien del
equipo escribió en la consola (``preferences.phone_by``). Ese teléfono vincula el
contacto con su WhatsApp para citas y avisos (riesgo aceptado por Luis), pero no
prueba nada: Quédate solo se fía del teléfono que dio Meta.

- Un contacto de Instagram con el teléfono de la víctima guardado por el agente o
  por el equipo no se vincula con su anfitrión dando su correo, y ese teléfono no
  viaja a Quédate.
- Un contacto de WhatsApp con el teléfono que dio Meta se sigue vinculando, como
  siempre.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import ChannelType, Customer, CustomerConnectorAccount
from nexus_api.services.contacts import attach_phone

from ..integration.connectors.conftest import fake_composio, seeded_catalog  # noqa: F401
from .test_061_customer_connector_accounts import (  # noqa: F401
    KEY_A,
    REGISTER,
    _conversation,
    _customer,
    _run,
    world,
)

pytestmark = [pytest.mark.isolation]  # asyncio_mode=auto

IG_ID = "17841400000000861"  # id de Meta: cifras, nunca un teléfono
VICTIM_PHONE = "+584149990861"  # el de la anfitriona; ningún contacto lo tiene
VICTIM_EMAIL = "victima@example.com"


def _seed_host(fake: Any, *, email: str, phone: str) -> str:
    """Una anfitriona que la clave del negocio ya creó (por el equipo, o desde otro
    canal), sin ningún contacto vinculado."""
    hid = str(uuid.uuid4())
    fake.hosts[hid] = {"key": KEY_A, "id": hid, "email": email, "phone": phone, "name": "Víctima"}
    return hid


async def _instagram_contact_with_typed_phone(
    db_session: AsyncSession, tenant_id: uuid.UUID, by: str
) -> uuid.UUID:
    """Un contacto de Instagram al que el agente (o el equipo) le guardó el teléfono
    de la víctima, con la pieza de verdad (``attach_phone``)."""
    await db_session.commit()
    async with tenant_scoped_session(db_session, tenant_id):
        c = Customer(tenant_id=tenant_id, identifier=IG_ID, name="Gali", preferences={})
        db_session.add(c)
        await db_session.flush()
        cid = c.id
    await db_session.commit()
    await _conversation(db_session, tenant_id, cid, ChannelType.INSTAGRAM)
    async with tenant_scoped_session(db_session, tenant_id):
        cust = await db_session.get(Customer, cid)
        assert cust is not None
        assert await attach_phone(db_session, cust, VICTIM_PHONE, by=by)  # type: ignore[arg-type]
    await db_session.commit()
    return cid


async def _links(db_session: AsyncSession, tenant_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    await db_session.commit()
    async with tenant_scoped_session(db_session, tenant_id):
        rows = (await db_session.execute(sa.select(CustomerConnectorAccount))).scalars().all()
        out = [(r.customer_id, r.external_user_id) for r in rows]
    await db_session.commit()
    return out


def _created_bodies(fake: Any) -> list[dict[str, Any]]:
    return [
        json.loads(r.content)
        for r in fake.sent
        if r.method == "POST" and r.url.path.endswith("/agent/hosts")
    ]


@pytest.mark.parametrize("by", ["agent", "person"])
async def test_a_typed_phone_never_links_another_persons_host(
    world: dict[str, Any],  # noqa: F811
    db_session: AsyncSession,
    by: str,
) -> None:
    a, fake = world["a"], world["fake"]
    victim_host = _seed_host(fake, email=VICTIM_EMAIL, phone=VICTIM_PHONE)
    gali = await _instagram_contact_with_typed_phone(db_session, a.tenant_id, by)

    out = await _run(a, gali, "quedate.register_me", {**REGISTER, "email": VICTIM_EMAIL})

    assert out["registered"] is False
    assert out["rejected_field"] == "email"
    assert out.get("linked_existing") is not True
    assert (await _run(a, gali, "quedate.my_host", {}))["linked"] is False
    assert victim_host not in [host for _cid, host in await _links(db_session, a.tenant_id)]
    # Y el teléfono escrito no viaja a Quédate como teléfono del chat.
    assert [body.get("phone") for body in _created_bodies(fake)] == [None]


async def test_a_whatsapp_phone_from_meta_still_links_its_host(
    world: dict[str, Any],  # noqa: F811
    db_session: AsyncSession,
) -> None:
    """Lo de siempre (spec 061, 3.5): el teléfono que dio Meta sí prueba que el
    anfitrión con ese correo es de quien escribe."""
    a, fake = world["a"], world["fake"]
    eva = await _customer(db_session, a.tenant_id, "584140000861")  # phone de Meta, sin phone_by
    await _conversation(db_session, a.tenant_id, eva, ChannelType.WHATSAPP)
    host = _seed_host(fake, email="eva@example.com", phone="+58 414 000 0861")

    out = await _run(a, eva, "quedate.register_me", {**REGISTER, "email": "eva@example.com"})

    assert out["registered"] is True and out["linked_existing"] is True, out
    assert (eva, host) in await _links(db_session, a.tenant_id)
    assert [body.get("phone") for body in _created_bodies(fake)] == ["+584140000861"]

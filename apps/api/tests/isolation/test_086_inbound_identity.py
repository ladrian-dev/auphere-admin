"""Spec 086 (R10; requisitos 1.1, 1.2, 1.3 y 1.5) — garantía 8: quien escribe por
WhatsApp cae en su contacto, y solo en el suyo.

Entra por la puerta real, el despachador del worker (``accept_inbound``), con el
evento como lo arma el webhook de Meta: ``user_id`` y ``customer_phone`` son las
cifras de ``from`` (``api/webhooks/meta.py``), a veces con el BSUID. No llama a
``upsert_customer``.

1. Un contacto creado desde la agenda con ``52`` + 10 cifras recibe en el mismo
   contacto el mensaje de WhatsApp de ``521`` + las mismas 10, con las tres formas
   que tiene en la base: solo el identificador (antes de la 086), identificador y
   teléfono (desde la 086) e identificador con ``+``.
2. Dos números que no son formas del mismo nunca caen en el mismo contacto: una
   cifra de diferencia, las mismas 10 cifras con otro prefijo de país, y
   ``54``/``549`` de Argentina, que la equivalencia deja fuera a sabiendas.
3. Un contacto de Instagram (su identificador es un número de Meta) con el teléfono
   guardado recibe el WhatsApp de ese número: la vinculación aceptada por Luis. Su
   identificador y su teléfono no cambian, y su conversación de Instagram sigue
   aparte.
4. El conflicto entre el BSUID y el teléfono compara formas: si el teléfono, en
   otra forma, es de otro contacto, no se le pone al del BSUID (spec 050, D2).

Los casos 2 y 4 con un número exacto ya se cumplían; lo nuevo es que las formas
``52``/``521`` cuentan como el mismo número en las dos direcciones, para encontrar
y para no juntar.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from nexus_worker.runtime.dispatcher import accept_inbound
from structlog.testing import capture_logs

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Channel,
    ChannelStatus,
    ChannelType,
    Conversation,
    ConversationStatus,
    Customer,
)
from nexus_api.services.contacts.identity import attach_phone

from ..integration._turn_world import World, make_world

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

#: Como lo escribe la persona en la agenda, y como lo manda WhatsApp.
AGENDA_MX = "525512345678"
WHATSAPP_MX = "5215512345678"
IGSID = "530000000000086"


async def _contact(world: World, **values: object) -> uuid.UUID:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        row = Customer(tenant_id=world.tenant_id, preferences={}, **values)
        s.add(row)
        await s.commit()
        return row.id


async def _whatsapp(world: World, phone: str, *, bsuid: str | None = None) -> Conversation:
    """Un mensaje de WhatsApp de ``phone``, por el despachador; su conversación."""
    accepted = await accept_inbound(
        world.event("hola", user=phone, customer_phone=phone, customer_bsuid=bsuid)
    )
    assert accepted.conversation_id is not None
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        conv = await s.get(Conversation, accepted.conversation_id)
        assert conv is not None
        s.expunge(conv)
        return conv


async def _customer(world: World, customer_id: uuid.UUID) -> Customer:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        row = await s.get(Customer, customer_id)
        assert row is not None
        s.expunge(row)
        return row


async def _count(world: World) -> int:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        return int(await s.scalar(sa.select(sa.func.count()).select_from(Customer)) or 0)


# ── 1. 52 en la agenda, 521 por WhatsApp: el mismo contacto ─────────────────


@pytest.mark.parametrize(
    "agenda",
    [
        pytest.param({"identifier": AGENDA_MX}, id="before-086-identifier-only"),
        pytest.param({"identifier": AGENDA_MX, "phone": AGENDA_MX}, id="since-086-with-phone"),
        pytest.param({"identifier": f"+{AGENDA_MX}"}, id="identifier-with-plus"),
    ],
)
async def test_a_contact_from_the_agenda_receives_its_whatsapp(
    db_session, agenda: dict[str, str]
) -> None:
    world = await make_world(db_session)
    contact = await _contact(world, name="Ana", **agenda)

    conv = await _whatsapp(world, WHATSAPP_MX)

    assert conv.customer_id == contact
    assert await _count(world) == 1
    row = await _customer(world, contact)
    assert row.identifier == agenda["identifier"]  # nunca se reescribe
    # Una segunda vez, a la misma conversación.
    again = await _whatsapp(world, WHATSAPP_MX)
    assert again.id == conv.id


async def test_a_contact_known_by_whatsapp_is_found_from_the_agenda_form(db_session) -> None:
    """La otra dirección: el contacto nació por WhatsApp con ``521`` y un mensaje
    llega luego con ``52`` (Meta no siempre da la misma forma de un móvil de
    México)."""
    world = await make_world(db_session)
    first = await _whatsapp(world, WHATSAPP_MX)

    second = await _whatsapp(world, AGENDA_MX)

    assert second.customer_id == first.customer_id
    assert await _count(world) == 1


async def test_with_two_contacts_for_one_number_the_oldest_wins_and_none_is_merged(
    db_session,
) -> None:
    """Requisito 1.3, con los duplicados que ya hay (se dejan y se cuentan): el de la
    agenda con ``52`` es más antiguo que el de WhatsApp con ``521``. El mensaje va
    al más antiguo; ninguno se toca ni se une."""
    world = await make_world(db_session)
    older = await _contact(
        world,
        identifier=AGENDA_MX,
        phone=AGENDA_MX,
        name="Ana",
        created_at=datetime.now(UTC) - timedelta(days=1),
    )
    newer = await _contact(world, identifier=WHATSAPP_MX, phone=WHATSAPP_MX, name="Ana R.")

    conv = await _whatsapp(world, WHATSAPP_MX)

    assert conv.customer_id == older
    assert await _count(world) == 2
    for contact, number in ((older, AGENDA_MX), (newer, WHATSAPP_MX)):
        row = await _customer(world, contact)
        assert (row.identifier, row.phone, row.bsuid) == (number, number, None)


# ── 2. Dos números distintos nunca se juntan ────────────────────────────────


@pytest.mark.parametrize(
    ("existing", "inbound"),
    [
        pytest.param(AGENDA_MX, "5215512345679", id="one-digit-apart"),
        pytest.param(AGENDA_MX, "15512345678", id="same-ten-digits-other-country"),
        pytest.param(WHATSAPP_MX, "525512345679", id="one-digit-apart-reverse"),
        pytest.param("541112345678", "5491112345678", id="argentina-is-not-equivalent"),
        pytest.param("34600111222", "34600111223", id="spain-one-digit-apart"),
    ],
)
async def test_two_different_numbers_never_share_a_contact(
    db_session, existing: str, inbound: str
) -> None:
    world = await make_world(db_session)
    contact = await _contact(world, identifier=existing, phone=existing, name="Ana")

    other = await _whatsapp(world, inbound)

    assert other.customer_id != contact
    assert await _count(world) == 2
    untouched = await _customer(world, contact)
    assert (untouched.identifier, untouched.phone, untouched.bsuid) == (existing, existing, None)
    # El de control: el número exacto sí cae en su contacto.
    mine = await _whatsapp(world, existing)
    assert mine.customer_id == contact


# ── 3. Instagram con teléfono guardado: la vinculación aceptada ─────────────


async def test_an_instagram_contact_with_its_phone_receives_its_whatsapp(db_session) -> None:
    world = await make_world(db_session)
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        instagram = Channel(
            id=uuid.uuid4(),
            tenant_id=world.tenant_id,
            type=ChannelType.INSTAGRAM,
            provider="meta_instagram",
            provider_identifier="17841400000000086",
            config={"account_id": "17841400000000086"},
            status=ChannelStatus.ACTIVE,
        )
        gali = Customer(
            tenant_id=world.tenant_id,
            identifier=IGSID,
            username="@gali",
            name="Gali",
            preferences={},
        )
        s.add_all([instagram, gali])
        await s.flush()
        ig_conv = Conversation(
            tenant_id=world.tenant_id,
            channel_id=instagram.id,
            customer_id=gali.id,
            status=ConversationStatus.OPEN,
        )
        s.add(ig_conv)
        # El teléfono que se le pidió, como lo escribió el equipo.
        assert await attach_phone(s, gali, "+52 55 1234 5678", by="person")
        await s.commit()
        gali_id, ig_conv_id = gali.id, ig_conv.id

    conv = await _whatsapp(world, WHATSAPP_MX)

    assert conv.customer_id == gali_id
    assert conv.channel_id == world.channel_id
    assert conv.id != ig_conv_id  # la memoria va por canal: Instagram sigue aparte
    assert await _count(world) == 1
    row = await _customer(world, gali_id)
    assert (row.identifier, row.phone, row.username) == (IGSID, AGENDA_MX, "@gali")


async def test_an_instagram_contact_without_phone_is_not_reached_by_its_meta_id(
    db_session,
) -> None:
    """Sin teléfono guardado, un WhatsApp de otro número no cae en el contacto de
    Instagram, aunque su número de Meta también sean cifras."""
    world = await make_world(db_session)
    gali = await _contact(world, identifier=IGSID, name="Gali")

    conv = await _whatsapp(world, WHATSAPP_MX)

    assert conv.customer_id != gali
    assert await _count(world) == 2


# ── 4. El conflicto entre el BSUID y el teléfono compara formas ─────────────


async def test_a_phone_of_another_contact_in_another_form_is_not_taken(db_session) -> None:
    world = await make_world(db_session)
    agenda = await _contact(world, identifier=AGENDA_MX, phone=AGENDA_MX, name="Ana")
    bsuid = "MX.100000000000000086"
    by_bsuid = await _contact(world, identifier=bsuid, bsuid=bsuid)

    with capture_logs() as logs:
        conv = await _whatsapp(world, WHATSAPP_MX, bsuid=bsuid)

    # Gana el del BSUID; el teléfono se queda con quien ya lo tiene.
    assert conv.customer_id == by_bsuid
    assert (await _customer(world, by_bsuid)).phone is None
    untouched = await _customer(world, agenda)
    assert (untouched.phone, untouched.bsuid) == (AGENDA_MX, None)
    assert await _count(world) == 2
    assert any(e["event"] == "customer.identity_conflict" for e in logs)

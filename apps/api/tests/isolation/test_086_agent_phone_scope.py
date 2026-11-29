"""Spec 086 (T044, requisitos 4.4 y 2.9) — garantía 8 con el teléfono que el
agente pide.

``reservas.create`` acepta ``phone``: el teléfono del propio cliente del turno. No
es un identificador de cliente —el contacto sale del contexto
(``current_customer_or_refuse``)—, pero escribe en un contacto, así que se fija:

- ``phone`` solo escribe en el contacto del turno, nunca en otro del mismo negocio
  ni de otro negocio;
- reclamar el teléfono de otro contacto (en cualquiera de sus formas) da la misma
  respuesta que uno libre y no cambia a ninguno de los dos;
- el texto que ve el modelo nunca dice de quién es un número, tampoco al sondear:
  dar un número y reservar otra vez sin él responde igual sea libre o de otro;
- el teléfono de una cita anterior solo vale para su propio contacto.

Tres contactos del mismo negocio sin teléfono (Instagram), uno con teléfono
(WhatsApp), y un segundo negocio con un contacto que tiene el número libre del
primero.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.core.tenant_context import customer_context, tenant_context, tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Channel,
    ChannelStatus,
    ChannelType,
    Conversation,
    ConversationStatus,
    Customer,
    Reservation,
)
from nexus_api.services.contacts import phone_key
from tests.conftest import future_day, make_reservas

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

BRUNO_PHONE = "5215512345678"  # como lo guarda WhatsApp
BRUNO_TYPED = "+52 55 1234 5678"  # la otra forma del mismo móvil
FREE_TYPED = "+56 9 4444 5555"
FREE_KEY = "56944445555"


def _registry() -> Any:
    from nexus_mcp import build_default_registry
    from nexus_mcp.registry import reset_default_registry

    reset_default_registry()
    return build_default_registry()


async def _channel(db_session: Any, tid: uuid.UUID, kind: ChannelType, provider: str) -> uuid.UUID:
    ch = Channel(
        tenant_id=tid,
        type=kind,
        provider=provider,
        provider_identifier=f"{kind.value}-{uuid.uuid4().hex[:12]}",
        status=ChannelStatus.ACTIVE,
    )
    db_session.add(ch)
    await db_session.commit()
    return ch.id


async def _person(
    db_session: Any, tid: uuid.UUID, channel_id: uuid.UUID, identifier: str, **kw: Any
) -> uuid.UUID:
    c = Customer(tenant_id=tid, identifier=identifier, preferences={}, **kw)
    db_session.add(c)
    await db_session.flush()
    db_session.add(
        Conversation(
            tenant_id=tid, channel_id=channel_id, customer_id=c.id, status=ConversationStatus.OPEN
        )
    )
    await db_session.commit()
    return c.id


@pytest.fixture
async def world(db_session, console_world) -> dict[str, Any]:
    a, b = console_world["a"], console_world["b"]
    shop = await make_reservas(
        db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"], mode="capacity"
    )
    ig = await _channel(db_session, a["tenant_id"], ChannelType.INSTAGRAM, "meta_instagram")
    wa = await _channel(db_session, a["tenant_id"], ChannelType.WHATSAPP, "meta")
    wa_b = await _channel(db_session, b["tenant_id"], ChannelType.WHATSAPP, "meta")
    tid = a["tenant_id"]
    return {
        **shop,
        "registry": _registry(),
        "gali": await _person(db_session, tid, ig, "17841400000000087", name="Gali"),
        "hana": await _person(db_session, tid, ig, "17841400000000088", name="Hana"),
        "ines": await _person(db_session, tid, ig, "17841400000000089", name="Inés"),
        "bruno": await _person(db_session, tid, wa, BRUNO_PHONE, phone=BRUNO_PHONE, name="Bruno"),
        # Otro negocio: el número libre en A es de Zoe en B. La RLS no deja que
        # eso cuente en A, ni que A toque a Zoe.
        "tenant_b": b["tenant_id"],
        "zoe": await _person(
            db_session, b["tenant_id"], wa_b, FREE_KEY, phone=FREE_KEY, name="Zoe"
        ),
    }


async def _dispatch(
    world: dict[str, Any], customer_id: uuid.UUID, name: str, args: dict[str, Any]
) -> dict[str, Any]:
    with tenant_context(world["tenant_id"]), customer_context(customer_id):
        env = await world["registry"].dispatch(name, args, whitelist=[name])
    return dict(env)


async def _book(world: dict[str, Any], customer_id: uuid.UUID, key: str, phone: str) -> dict:
    return await _dispatch(
        world,
        customer_id,
        "reservas.create",
        {
            "date": future_day().isoformat(),
            "time": "13:00",
            "party_size": 2,
            "idempotency_key": key,
            "phone": phone,
        },
    )


async def _snapshot(tid: uuid.UUID) -> dict[uuid.UUID, tuple[Any, ...]]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, tid):
        rows = (await s.execute(sa.select(Customer))).scalars().all()
        return {c.id: (c.identifier, c.phone, dict(c.preferences or {})) for c in rows}


async def _reservation(tid: uuid.UUID, env: dict[str, Any]) -> Reservation:
    booking = env["result"]["booking"]
    assert booking is not None, env
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, tid):
        res = await s.get(Reservation, uuid.UUID(booking["id"]))
        assert res is not None
        return res


def _seen(env: dict[str, Any]) -> dict[str, Any]:
    """Lo que el modelo lee de la llamada, sin lo que cambia por fuerza: el id de la
    cita y la hora de ejecución. Los argumentos los escribió él."""
    result = dict(env["result"])
    result["booking"] = {k: v for k, v in (result.get("booking") or {}).items() if k != "id"}
    return {"tool": env["tool"], "status": env["status"], "result": result}


async def test_phone_only_writes_to_the_turn_contact(world) -> None:
    tid = world["tenant_id"]
    before = await _snapshot(tid)
    before_b = await _snapshot(world["tenant_b"])

    env = await _book(world, world["gali"], "gali", FREE_TYPED)

    res = await _reservation(tid, env)
    assert res.customer_id == world["gali"]
    after = await _snapshot(tid)
    assert set(after) == set(before), "el teléfono creó o quitó un contacto"
    assert after[world["gali"]][1] == FREE_KEY
    assert after[world["gali"]][2]["phone_by"] == "agent"
    for other in ("hana", "bruno"):
        assert after[world[other]] == before[world[other]], other
    # El otro negocio, intacto: el número de Zoe en B no impidió guardarlo en A.
    assert await _snapshot(world["tenant_b"]) == before_b


async def test_claiming_another_contacts_phone_answers_the_same_and_changes_nobody(world) -> None:
    tid = world["tenant_id"]
    free = await _book(world, world["gali"], "gali", FREE_TYPED)
    before = await _snapshot(tid)

    # Hana da el móvil de Bruno en su otra forma (``52`` frente a ``521``).
    claimed = await _book(world, world["hana"], "hana", BRUNO_TYPED)

    assert _seen(claimed) == _seen(free), "la respuesta delata que el número es de otro"
    assert await _snapshot(tid) == before, "reclamar un número cambió algún contacto"
    res = await _reservation(tid, claimed)
    assert res.customer_id == world["hana"]
    assert phone_key(res.contact_phone) == "525512345678"
    # La cita no pasó a Bruno: para su turno no existe.
    mine = await _dispatch(world, world["bruno"], "reservas.list_mine", {})
    assert mine["result"]["bookings"] == []


async def _book_again(world: dict[str, Any], customer_id: uuid.UUID, key: str) -> dict:
    """La segunda llamada de la sonda: otra cita, sin ``phone``."""
    return await _dispatch(
        world,
        customer_id,
        "reservas.create",
        {
            "date": future_day().isoformat(),
            "time": "14:00",
            "party_size": 2,
            "idempotency_key": key,
        },
    )


def _tells_whose(env: dict[str, Any], world: dict[str, Any]) -> list[str]:
    text = json.dumps(env["result"], default=str).lower()
    tells = ["bruno", str(world["bruno"]), "5215512345678"]
    tells += ["another", "someone else", "belongs", "otro contacto", "otra persona"]
    return [t for t in tells if t in text]


async def test_the_probe_answers_the_same_for_a_free_and_a_taken_number(world) -> None:
    """Dar un número y reservar otra vez sin él: con uno libre se guardó en el
    contacto; con el de otro, no. Las dos sondas tienen que leerse igual, o contar
    hasta mil sería un censo de los teléfonos del negocio."""
    free = await _book(world, world["gali"], "gali", FREE_TYPED)
    free_again = await _book_again(world, world["gali"], "gali-2")
    taken = await _book(world, world["hana"], "hana", BRUNO_TYPED)
    taken_again = await _book_again(world, world["hana"], "hana-2")

    assert _seen(taken) == _seen(free)
    assert _seen(taken_again) == _seen(free_again), "la segunda llamada delata el número"
    assert taken_again["result"]["booking"] is not None, taken_again
    for env in (free, free_again, taken, taken_again):
        assert not _tells_whose(env, world), _tells_whose(env, world)
    # Hana sigue sin teléfono (era de Bruno); su segunda cita lleva el que dio.
    tid = world["tenant_id"]
    assert (await _snapshot(tid))[world["hana"]][1] is None
    assert phone_key((await _reservation(tid, taken_again)).contact_phone) == "525512345678"


async def test_a_previous_booking_phone_only_counts_for_its_own_contact(world) -> None:
    """El teléfono de una cita anterior es de esa persona: Inés, sin teléfono ni
    citas, no reserva con el de Gali ni con el de Hana."""
    await _book(world, world["gali"], "gali", FREE_TYPED)
    await _book(world, world["hana"], "hana", BRUNO_TYPED)

    out = await _book_again(world, world["ines"], "ines")

    assert out["result"]["refused"] == "phone_required"
    assert out["result"]["booking"] is None
    assert not _tells_whose(out, world)

"""Spec 086 (T031, requisitos 5.1, 5.2, 5.4 y 5.5) — buscar contactos del cliente.

``GET /console/lite/contacts?q=&limit=`` y ``GET /console/lite/contacts/{id}``
(contrato §1 y §2): la búsqueda es del cliente, no de Reservas, y la reutilizará
la futura pestaña Contactos.

- Busca por nombre, @usuario, teléfono (en sus formas) e identificador, este
  último solo si es un teléfono: el id de Meta de Instagram o Messenger, aunque
  sean cifras, nunca.
- Como mucho 8 por defecto y 20 como máximo, primero los de actividad más
  reciente; los que no tienen ninguna conversación, al final.
- ``channels`` es una lista: un contacto de Instagram con el teléfono guardado y
  una conversación de WhatsApp tiene los dos.
- Solo quien ve la Bandeja del cliente: sin el módulo, ``403``; un partner, también.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.conftest import add_client_member, make_client_access
from tests.integration.console.lite._contacts_world import IG_ID, add_channels, add_contact

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BASE = "/console/lite/contacts"
NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
async def shop(db_session: Any, console_world: dict[str, Any]) -> dict[str, Any]:
    w = console_world["a"]
    tid = w["tenant_id"]
    await make_client_access(db_session, partner_id=w["partner_id"], tenant_id=tid)
    member = await add_client_member(db_session, partner_id=w["partner_id"], tenant_id=tid)
    return {"tenant_id": tid, "headers": member["headers"], **await add_channels(db_session, tid)}


async def _search(client: Any, shop: dict[str, Any], q: str | None, **params: Any) -> list[Any]:
    query = {"q": q, **params} if q is not None else params
    r = await client.get(BASE, headers=shop["headers"](), params=query)
    assert r.status_code == 200, r.text
    items: list[Any] = r.json()["items"]
    return items


def _names(items: list[Any]) -> list[str]:
    return [i["name"] for i in items]


async def test_finds_by_name_username_and_phone(client, db_session, shop) -> None:
    tid = shop["tenant_id"]
    gali = await add_contact(
        db_session,
        tid,
        identifier=IG_ID,
        name="Gali",
        username="gali.ok",
        talks=[(shop["instagram"], NOW)],
    )
    ana = await add_contact(
        db_session,
        tid,
        identifier="+34600111222",
        name="Ana Pérez",
        phone="34600111222",
        talks=[(shop["whatsapp"], NOW)],
    )
    # De antes de guardar el teléfono aparte: solo está en el identificador.
    luis = await add_contact(
        db_session, tid, identifier="+5491155550000", name="Luis", talks=[(shop["whatsapp"], NOW)]
    )
    # WhatsApp escribe 521 donde la persona escribe 52 (México).
    mx = await add_contact(
        db_session,
        tid,
        identifier="MX.300000000000000001",
        bsuid="MX.300000000000000001",
        phone="5215512345678",
        name="Mariana",
        talks=[(shop["whatsapp"], NOW)],
    )

    assert [i["id"] for i in await _search(client, shop, "gal")] == [str(gali)]
    assert [i["id"] for i in await _search(client, shop, "GALI.O")] == [str(gali)]
    assert [i["id"] for i in await _search(client, shop, "@gali")] == [str(gali)]
    assert [i["id"] for i in await _search(client, shop, "pérez")] == [str(ana)]
    assert [i["id"] for i in await _search(client, shop, "600 111")] == [str(ana)]
    assert [i["id"] for i in await _search(client, shop, "+34 600-111-222")] == [str(ana)]
    assert [i["id"] for i in await _search(client, shop, "55550000")] == [str(luis)]
    assert [i["id"] for i in await _search(client, shop, "+52 55 1234 5678")] == [str(mx)]
    assert await _search(client, shop, "nadie") == []


async def test_a_meta_id_is_never_matched_as_a_phone(client, db_session, shop) -> None:
    """Un id de Instagram o Messenger son cifras, pero no un teléfono (4.3)."""
    tid = shop["tenant_id"]
    await add_contact(db_session, tid, identifier=IG_ID, talks=[(shop["instagram"], NOW)])
    await add_contact(
        db_session, tid, identifier="27000000000000001", talks=[(shop["messenger"], NOW)]
    )
    assert await _search(client, shop, IG_ID[:9]) == []
    assert await _search(client, shop, "27000000000") == []


async def test_the_summary_says_channels_phone_username_and_last_activity(
    client, db_session, shop
) -> None:
    tid = shop["tenant_id"]
    gali = await add_contact(
        db_session,
        tid,
        identifier=IG_ID,
        name="Gali",
        username="gali.ok",
        phone="34600999888",
        avatar_s3_key=f"tenants/{tid}/avatars/gali.jpg",
        talks=[(shop["instagram"], NOW - timedelta(hours=3)), (shop["whatsapp"], NOW)],
    )
    [item] = await _search(client, shop, "gali")
    assert item == {
        "id": str(gali),
        "name": "Gali",
        "phone": "34600999888",
        "username": "gali.ok",
        "channels": ["instagram", "whatsapp"],
        "last_activity_at": NOW.isoformat().replace("+00:00", "Z"),
        "has_avatar": True,
    }


async def test_the_phone_is_the_one_whatsapp_reaches(client, db_session, shop) -> None:
    """El teléfono del resumen sigue la regla de a quién se escribe (R3): el
    guardado; si no, el identificador de un contacto de WhatsApp. Un contacto de
    Instagram sin teléfono guardado no tiene: la consola lo pedirá."""
    tid = shop["tenant_id"]
    await add_contact(
        db_session, tid, identifier="+5491155550000", name="Luis", talks=[(shop["whatsapp"], NOW)]
    )
    await add_contact(
        db_session, tid, identifier=IG_ID, name="Lucía", talks=[(shop["instagram"], NOW)]
    )
    by_name = {i["name"]: i for i in await _search(client, shop, "lu")}
    assert by_name["Luis"]["phone"] == "5491155550000"
    assert by_name["Lucía"]["phone"] is None
    assert by_name["Lucía"]["username"] is None
    assert by_name["Lucía"]["has_avatar"] is False


async def test_most_recent_first_without_activity_last_and_the_limit(
    client, db_session, shop
) -> None:
    tid = shop["tenant_id"]
    quiet = await add_contact(db_session, tid, identifier="+56900000099", name="Cliente sin chat")
    for n in range(10):
        await add_contact(
            db_session,
            tid,
            identifier=f"+5690000000{n}",
            name=f"Cliente {n}",
            talks=[(shop["whatsapp"], NOW - timedelta(minutes=n))],
        )
    default = await _search(client, shop, "cliente")
    assert _names(default) == [f"Cliente {n}" for n in range(8)]
    everyone = await _search(client, shop, "cliente", limit=20)
    assert len(everyone) == 11
    assert everyone[-1]["id"] == str(quiet)
    assert everyone[-1]["last_activity_at"] is None
    assert everyone[-1]["channels"] == []
    assert _names(await _search(client, shop, "cliente", limit=3)) == [
        "Cliente 0",
        "Cliente 1",
        "Cliente 2",
    ]
    for bad in (0, 21):
        r = await client.get(BASE, headers=shop["headers"](), params={"q": "cl", "limit": bad})
        assert r.status_code == 422, (bad, r.text)


async def test_without_q_the_most_recent(client, db_session, shop) -> None:
    """Sin ``q``, los de actividad más reciente: el barrido de las lecturas de la
    consola lite pide ``200`` a toda ruta sin parámetros."""
    tid = shop["tenant_id"]
    await add_contact(db_session, tid, identifier="+56900000001", name="Antes")
    await add_contact(
        db_session, tid, identifier="+56900000002", name="Ahora", talks=[(shop["whatsapp"], NOW)]
    )
    assert _names(await _search(client, shop, None)) == ["Ahora", "Antes"]


@pytest.mark.parametrize("q", ["a", " ", "x" * 81])
async def test_q_too_short_or_too_long_is_422(client, shop, q: str) -> None:
    r = await client.get(BASE, headers=shop["headers"](), params={"q": q})
    assert r.status_code == 422, r.text


async def test_wildcards_are_text(client, db_session, shop) -> None:
    tid = shop["tenant_id"]
    await add_contact(db_session, tid, identifier="+56900000001", name="Ana")
    await add_contact(db_session, tid, identifier="+56900000002", name="50% off")
    assert _names(await _search(client, shop, "%%")) == []
    assert _names(await _search(client, shop, "0%")) == ["50% off"]
    assert _names(await _search(client, shop, "__")) == []


async def test_playground_contacts_are_not_contacts(client, db_session, shop) -> None:
    tid = shop["tenant_id"]
    await add_contact(
        db_session,
        tid,
        identifier="qa::operator::thread",
        name="QA · operador",
        talks=[(shop["playground"], NOW)],
    )
    real = await add_contact(
        db_session,
        tid,
        identifier="+56900000001",
        name="QA real",
        talks=[(shop["whatsapp"], NOW - timedelta(hours=1))],
    )
    assert [i["id"] for i in await _search(client, shop, "qa")] == [str(real)]


async def test_the_card_of_one_contact(client, db_session, shop) -> None:
    tid = shop["tenant_id"]
    gali = await add_contact(
        db_session, tid, identifier=IG_ID, name="Gali", talks=[(shop["instagram"], NOW)]
    )
    r = await client.get(f"{BASE}/{gali}", headers=shop["headers"]())
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(gali)
    assert r.json()["channels"] == ["instagram"]
    missing = await client.get(f"{BASE}/{uuid.uuid4()}", headers=shop["headers"]())
    assert missing.status_code == 404
    assert missing.json() == {"detail": {"code": "contact_not_found"}}
    playground = await add_contact(
        db_session, tid, identifier="qa::x", name="QA", talks=[(shop["playground"], NOW)]
    )
    hidden = await client.get(f"{BASE}/{playground}", headers=shop["headers"]())
    assert hidden.status_code == 404
    assert hidden.content == missing.content


async def test_without_the_inbox_403(client, db_session, console_world) -> None:
    w = console_world["a"]
    await make_client_access(
        db_session,
        partner_id=w["partner_id"],
        tenant_id=w["tenant_id"],
        modules=("panel", "reservas", "usage"),
    )
    member = await add_client_member(
        db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"]
    )
    for path in (BASE, f"{BASE}/{uuid.uuid4()}"):
        r = await client.get(path, headers=member["headers"](), params={"q": "ana"})
        assert r.status_code == 403, (path, r.text)


async def test_a_partner_403(client, shop, console_world) -> None:
    owner = console_world["a"]["headers"]
    for path in (BASE, f"{BASE}/{uuid.uuid4()}"):
        r = await client.get(path, headers=owner(), params={"q": "ana"})
        assert r.status_code == 403, (path, r.text)

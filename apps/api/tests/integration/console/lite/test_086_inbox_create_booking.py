"""Spec 086 (T036, requisitos 3.1 y 3.3) — «Crear cita» desde la conversación.

El ``contact`` del detalle de una conversación de la Bandeja (contrato §4) trae el
``customer_id`` del contacto, para abrir «Nueva cita» con él ya elegido, y
``can_book``, verdadero solo si quien mira tiene Reservas.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.conftest import make_inbox

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BASE = "/console/lite/inbox/conversations"


async def _contact(client: Any, inbox: dict[str, Any]) -> dict[str, Any]:
    r = await client.get(f"{BASE}/{inbox['conversations'][0]}", headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    contact: dict[str, Any] = r.json()["contact"]
    return contact


async def test_the_contact_carries_its_id_and_can_book_with_reservas(
    client, db_session, console_world
) -> None:
    w = console_world["a"]
    inbox = await make_inbox(
        db_session,
        partner_id=w["partner_id"],
        tenant_id=w["tenant_id"],
        modules=("panel", "inbox", "reservas", "usage"),
    )
    contact = await _contact(client, inbox)
    assert contact["customer_id"] == str(inbox["customers"][0])
    assert contact["can_book"] is True


async def test_without_reservas_it_cannot_book(client, db_session, console_world) -> None:
    w = console_world["b"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    contact = await _contact(client, inbox)
    assert contact["customer_id"] == str(inbox["customers"][0])
    assert contact["can_book"] is False

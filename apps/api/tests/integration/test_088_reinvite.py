"""Spec 088 T099 — volver a invitar a una persona retirada (I23).

Tras el traslado, ninguna persona del cliente entra, y el destino las vuelve a
invitar por la ruta de siempre (``POST /console/clients/{ref}/client-members``).
Una retirada deja la fila de la persona en ``revoked`` (``user_id`` es único), y
hasta ahora esa fila respondía ``already_member``: nadie podía volver a invitarla.
La regla nueva, y lo que no cambia:

- una persona **retirada de este mismo cliente** se puede invitar otra vez; al
  aceptar se reactiva su misma fila, y sus teléfonos siguen cerrados;
- una persona activa del cliente: ``already_member``, como siempre;
- una persona de otro cliente, aunque esté retirada: ``account_is_other_client``;
- un miembro de un partner: ``account_is_partner_member``.

Fuera del traslado, con la retirada de siempre: la regla es de la invitación, no
del traslado. Datos sintéticos.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import ClientMembership, ClientPhone, PartnerMembership
from tests._move_088 import PASSWORD, RealPerson, Side, add_real_person, make_client, make_side
from tests.conftest import console_headers, make_client_access, phone_headers

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _svc() -> dict[str, str]:
    return console_headers(user_id="console-bff", partner_id=None, service=True)


async def _client_with_person(db_session: AsyncSession, label: str) -> tuple[Side, str, RealPerson]:
    side = await make_side(db_session, label, bags=True)
    tenant_id, ref, _name = await make_client(db_session, side)
    await make_client_access(db_session, partner_id=side.partner_id, tenant_id=tenant_id)
    person = await add_real_person(
        db_session, partner_id=side.partner_id, tenant_id=tenant_id, label=label
    )
    return side, ref, person


async def _invite(client: Any, side: Side, ref: str, email: str) -> Any:
    return await client.post(
        f"/console/clients/{ref}/client-members",
        json={"email": email, "name": "Persona 088"},
        headers=side.headers(),
    )


async def test_a_revoked_person_of_the_same_client_can_be_invited_again(
    client: Any, db_session: AsyncSession
) -> None:
    side, ref, person = await _client_with_person(db_session, "re")
    revoked = await client.post(
        f"/console/clients/{ref}/client-members/{person.membership_id}/revoke",
        headers=side.headers(),
    )
    assert revoked.status_code == 200, revoked.text
    out = await client.get("/console/lite/me", headers=person.web_headers(side.partner_id))
    assert out.status_code == 403, out.text

    invited = await _invite(client, side, ref, person.email)
    assert invited.status_code == 201, invited.text
    token = invited.json()["accept_path"].rsplit("/", 1)[-1]
    accepted = await client.post(
        f"/console/invitations/{token}/accept", headers=_svc(), json={"password": PASSWORD}
    )
    assert accepted.status_code == 200, accepted.text
    # La misma fila, activa otra vez: no hay una segunda membresía.
    assert accepted.json()["membership_id"] == str(person.membership_id)
    rows = (
        await db_session.execute(
            sa.select(ClientMembership.id, ClientMembership.status).where(
                ClientMembership.user_id == person.user_id
            )
        )
    ).all()
    phone = await db_session.get(ClientPhone, person.phone["phone_id"])
    await db_session.commit()
    assert [(r.id, r.status) for r in rows] == [(person.membership_id, "active")]

    back = await client.get("/console/lite/me", headers=person.web_headers(side.partner_id))
    assert back.status_code == 200, back.text
    # El teléfono que se cerró al retirarla sigue cerrado: vuelve a entrar en la app.
    assert phone is not None and phone.revoked_at is not None
    old_phone = await client.get(
        "/console/lite/me", headers=phone_headers(person.phone["access_token"])
    )
    assert old_phone.status_code == 403, old_phone.text


async def test_an_active_person_is_still_already_a_member(
    client: Any, db_session: AsyncSession
) -> None:
    side, ref, person = await _client_with_person(db_session, "act")
    again = await _invite(client, side, ref, person.email)
    assert again.status_code == 409, again.text
    assert again.json()["detail"]["code"] == "already_member"


async def test_a_revoked_person_of_another_client_is_still_of_another_client(
    client: Any, db_session: AsyncSession
) -> None:
    side, ref, _person = await _client_with_person(db_session, "otro")
    other_side, other_ref, other = await _client_with_person(db_session, "otro2")
    revoked = await client.post(
        f"/console/clients/{other_ref}/client-members/{other.membership_id}/revoke",
        headers=other_side.headers(),
    )
    assert revoked.status_code == 200, revoked.text

    refused = await _invite(client, side, ref, other.email)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "account_is_other_client"


async def test_a_partner_member_is_still_refused(client: Any, db_session: AsyncSession) -> None:
    side, ref, person = await _client_with_person(db_session, "socio")
    await client.post(
        f"/console/clients/{ref}/client-members/{person.membership_id}/revoke",
        headers=side.headers(),
    )
    db_session.add(
        PartnerMembership(
            id=uuid.uuid4(),
            partner_id=side.partner_id,
            user_id=person.user_id,
            email=person.email,
            role="admin",
            status="active",
        )
    )
    await db_session.commit()
    refused = await _invite(client, side, ref, person.email)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "account_is_partner_member"

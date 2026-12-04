"""Spec 091, T052 — el correo de invitación dice el día de la zona del negocio (6.6).

``EXPIRES_ON`` es el día de la caducidad en la zona del negocio invitado
(research D10): una invitación que caduca a las 01:00 UTC del 7 caduca el 6 en
Caracas y el 7 en Madrid. Sin negocio conocido, el día UTC de siempre, y el
correo sale igual.

_Requisitos: 6.6_
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.models import Tenant, TenantPlan, TenantStatus
from nexus_api.services.client_invitation_email import send_client_invitation

pytestmark = pytest.mark.asyncio

#: 01:00 UTC del sábado 7 de noviembre: viernes 6, 21:00, en Caracas.
EXPIRES = datetime(2026, 11, 7, 1, 0, tzinfo=UTC)


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def _fake(kind: Any, **kwargs: Any) -> bool:
        sent.append({"kind": kind, **kwargs})
        return True

    monkeypatch.setattr("nexus_api.services.email.send_template", _fake)
    return sent


async def _tenant(db: AsyncSession, zone: str) -> uuid.UUID:
    tid = uuid.uuid4()
    db.add(
        Tenant(
            id=tid,
            name="Jemma",
            slug=f"j-{tid.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            timezone=zone,
        )
    )
    await db.commit()
    return tid


async def _expires_on(tenant_id: uuid.UUID, monkeypatch: pytest.MonkeyPatch) -> str:
    sent = _capture(monkeypatch)
    ok = await send_client_invitation(
        email=f"dueña-{uuid.uuid4().hex[:6]}@cliente.test",
        client_name="Jemma",
        accept_path="/invite/tok",
        expires_at=EXPIRES,
        tenant_id=tenant_id,
    )
    assert ok is True
    [mail] = sent
    return str(mail["variables"]["EXPIRES_ON"])


async def test_caracas_gets_its_own_day(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tid = await _tenant(db_session, "America/Caracas")
    assert await _expires_on(tid, monkeypatch) == "6 de noviembre de 2026"


async def test_madrid_gets_its_own_day(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tid = await _tenant(db_session, "Europe/Madrid")
    assert await _expires_on(tid, monkeypatch) == "7 de noviembre de 2026"


async def test_an_unknown_business_keeps_the_utc_day_and_still_sends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await _expires_on(uuid.uuid4(), monkeypatch) == "7 de noviembre de 2026"

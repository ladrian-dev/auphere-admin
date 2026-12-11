"""Spec 095 — garantía 1, rozada desde fuera: la plantilla de aviso aprobada en
la cuenta de WhatsApp de otro cliente no hace avisar a este.

``whatsapp_template_status`` no lleva RLS, a propósito (migración 0019): la
decisión de por dónde sale el aviso de escalado filtra por la cuenta guardada en
el canal (``channel.config.waba_id``). B es el cebo: tiene
``alert_escalation_v1`` aprobada. Si A leyera el espejo sin filtrar, su página
diría que el aviso sale y el worker mandaría la plantilla desde el número de A,
que no la tiene.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from nexus_worker.streams import operator_alerts
from nexus_worker.streams.operator_alerts import _process_pending

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog, Channel
from nexus_api.services import channel_config
from tests.integration.channels.conftest import (  # noqa: F401 (fixtures)
    fake_adapter,
    give_alert_templates,
    two_tenants_with_channels,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]


async def _page_says(info: dict[str, Any]) -> str:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, info["tenant_id"]):
        channel = await s.get(Channel, info["channel_id"])
        assert channel is not None
        return str((await channel_config.read_config(s, channel))["notify_from"])


async def _escalate(info: dict[str, Any]) -> uuid.UUID:
    async with get_sessionmaker()() as s, tenant_scoped_session(s, info["tenant_id"]):
        row = AuditLog(
            tenant_id=info["tenant_id"],
            actor="system:agent",
            action="conversation.escalated",
            target=f"tenant:{info['tenant_id']}",
            after_json={"customer_id": str(info["customer_id"]), "reason": "queja"},
        )
        s.add(row)
        await s.commit()
        return row.id


async def test_the_template_approved_on_b_does_not_make_a_notify(
    db_session: Any,
    two_tenants_with_channels: dict[str, Any],  # noqa: F811
    fake_adapter: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = two_tenants_with_channels["a"], two_tenants_with_channels["b"]
    operator_alerts._unavailable_logged.clear()
    from_auphere: list[str] = []

    async def _auphere(phone: str, template: str, params: list[str], language: str) -> None:
        from_auphere.append(template)

    monkeypatch.setattr(operator_alerts, "send_from_auphere", _auphere)
    # A tiene su cuenta, con otra plantilla; B, la de aviso aprobada.
    await give_alert_templates(
        db_session, a["channel_id"], waba_id="WABA_ISO_095_A", templates=("reminder_24h",)
    )
    await give_alert_templates(
        db_session,
        b["channel_id"],
        waba_id="WABA_ISO_095_B",
        templates=(channel_config.ESCALATION_TEMPLATE,),
    )

    assert await _page_says(a) == "none", "A no ve la plantilla de B"
    assert await _page_says(b) == "channel"

    await _escalate(a)
    await _escalate(b)
    await _process_pending(get_sessionmaker(), {"meta": fake_adapter})

    # Solo sale el de B, desde el número de B; el de A no sale por ningún lado.
    assert [c["from_phone"] for c in fake_adapter.template_calls] == [b["business_phone"]]
    assert from_auphere == []

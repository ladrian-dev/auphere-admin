"""Spec 097 (T006) — Reservas is configured through one service, whoever calls.

The lite routes (the client's person) and the partner's routes call the same
functions of ``services/reservations/configure``. What no longer belongs to the
lite: the Redis keys of retries and of the «refresh» brake (research D2).
"""

from __future__ import annotations

import uuid

from nexus_api.services.reservations import configure


def test_the_retry_and_refresh_keys_are_no_longer_the_lites() -> None:
    tenant, staff = uuid.uuid4(), uuid.uuid4()
    idem = configure.idem_key(tenant, "staff", "k" * 200)
    refresh = configure.refresh_key(tenant, staff)
    assert not idem.startswith("lite:") and not refresh.startswith("lite:")
    assert idem == f"reservas:idem:{tenant}:staff:{'k' * 120}"
    assert refresh == f"reservas:calendar:refresh:{tenant}:{staff}"


def test_who_carries_the_audit_actor_of_each_console() -> None:
    partner = configure.Who.partner(email="ana@partner.example", user_id="user_ana", name="Ana")
    client = configure.Who.client(
        email="lucia@negocio.example", user_id="user_lucia", name="Lucía", from_app=True
    )
    assert partner.audit == "console:ana@partner.example"
    assert (partner.ficha.kind, partner.ficha.origin) == ("partner_member", "console")
    assert client.audit == "client:lucia@negocio.example"
    assert (client.ficha.kind, client.ficha.origin) == ("client_user", "app")
    assert partner.actor.name == "Ana" and client.actor.name == "Lucía"

"""Spec 088 T040 — el consumidor de medición no recuerda de quién es un cliente.

Hasta la 088, ``_partner_for`` guardaba el partner de cada cliente en una caché
del proceso que no caducaba nunca: un worker arrancado antes de un traslado
seguía cobrando al origen hasta reiniciarse (5.1, CE-002). Ahora lee una vez
por cliente y pasada de ``persist_rows``, pasa ese partner como
``expected_partner`` a las cinco escrituras y, si la escritura dice que el
cliente cambió de dueño (``OwnerChanged``), vuelve a resolverlo y reintenta una
vez (D4). La carrera contra la base de verdad está en
``apps/api/tests/integration/test_088_metering_owner.py``.
"""

from __future__ import annotations

import inspect
import uuid
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest
from nexus_api.services.client_ownership import OwnerChanged

from nexus_worker.metering import consumer

pytestmark = pytest.mark.asyncio

A = uuid.UUID("00000000-0000-0000-0000-0000000088a1")
B = uuid.UUID("00000000-0000-0000-0000-0000000088b2")


class _Links:
    """Lo que dice ``partner_tenants`` de un cliente, y cuántas veces se leyó."""

    def __init__(self, partner: uuid.UUID | None) -> None:
        self.partner = partner
        self.reads = 0


def _sessionmaker(links: _Links) -> Any:
    class _Session:
        execute = AsyncMock()

        async def scalar(self, *_: object, **__: object) -> str | None:
            links.reads += 1
            return None if links.partner is None else str(links.partner)

        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_: object) -> bool:
            return False

        def begin(self) -> _Session:
            return self

    return lambda: _Session


@asynccontextmanager
async def _no_scope(*_: object):
    yield


@pytest.fixture
def links(monkeypatch: pytest.MonkeyPatch) -> _Links:
    found = _Links(A)
    monkeypatch.setattr(consumer, "get_sessionmaker", lambda: _sessionmaker(found)())
    return found


# ── Una lectura por cliente y pasada ─────────────────────────────────────────


def test_partner_for_keeps_its_signature() -> None:
    """Hay pruebas que lo sustituyen por un doble de un argumento."""
    assert list(inspect.signature(consumer._partner_for).parameters) == ["tenant_id"]


def test_there_is_no_process_wide_partner_cache() -> None:
    assert not hasattr(consumer, "_partner_of")


async def test_the_partner_is_read_once_per_client_and_pass_and_never_kept(
    links: _Links, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = uuid.uuid4()
    seen: list[uuid.UUID | None] = []

    async def charge(tenant_id: uuid.UUID, _rows: list[dict[str, Any]]) -> None:
        seen.append(await consumer._partner_for(tenant_id))
        seen.append(await consumer._partner_for(tenant_id))

    monkeypatch.setattr(consumer, "get_catalog", AsyncMock(return_value={}))
    monkeypatch.setattr(consumer, "get_unit_prices", AsyncMock(return_value={}))
    monkeypatch.setattr(consumer, "tenant_scoped_session", _no_scope)
    monkeypatch.setattr(consumer, "_bump_budget", AsyncMock())
    monkeypatch.setattr(consumer, "_record_build_line", AsyncMock())
    monkeypatch.setattr(consumer, "_debit_channel_wallet", charge)

    await consumer.persist_rows({tenant: [{"source": "channel"}]})
    assert seen == [A, A]
    assert links.reads == 1, "una lectura por cliente y pasada"

    links.partner = B  # el traslado, entre dos pasadas
    await consumer.persist_rows({tenant: [{"source": "channel"}]})
    assert seen == [A, A, B, B]
    assert links.reads == 2

    # Fuera de una pasada no se recuerda nada.
    links.partner = A
    assert await consumer._partner_for(tenant) == A
    assert await consumer._partner_for(tenant) == A
    assert links.reads == 4


async def test_a_failed_lookup_is_not_remembered_in_the_pass(
    links: _Links, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = uuid.uuid4()
    calls = {"n": 0}

    def broken() -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("db down")
        return _sessionmaker(links)()

    monkeypatch.setattr(consumer, "get_sessionmaker", broken)
    with consumer._one_pass():
        assert await consumer._partner_for(tenant) is None
        assert await consumer._partner_for(tenant) == A


# ── Las cinco escrituras: ``expected_partner`` y un reintento ────────────────

#: (origen de las filas, ilimitado, con bolsas) → la escritura que paga.
PATHS: dict[str, tuple[str, bool, bool, str]] = {
    "debit_wallet": ("channel", False, False, "nexus_api.metering.wallet.debit_wallet"),
    "record_absorbed": ("channel", True, False, "nexus_api.metering.wallet.record_absorbed"),
    "charge_turn": ("channel", False, True, "nexus_api.services.wallet.turns.charge_turn"),
    "charge_tests": ("tests_client", False, True, "nexus_api.services.wallet.turns.charge_tests"),
    "charge_schedule": (
        "schedule",
        False,
        True,
        "nexus_api.services.wallet.schedules.charge_schedule",
    ),
}


def _paths(monkeypatch: pytest.MonkeyPatch, name: str) -> tuple[str, list[dict[str, Any]]]:
    source, unlimited, with_bags, target = PATHS[name]
    monkeypatch.setattr(consumer, "get_catalog", AsyncMock(return_value={"m": object()}))
    monkeypatch.setattr(consumer, "lane_weights_from", lambda _catalog: {"m": {}})
    monkeypatch.setattr(consumer, "_turn_quota", lambda _rows, _weights: {"t1": 100})
    monkeypatch.setattr("nexus_api.metering.wallet.is_unlimited", AsyncMock(return_value=unlimited))
    monkeypatch.setattr(
        "nexus_api.services.wallet.turns.bags_on", AsyncMock(return_value=with_bags)
    )
    rows = [{"meter": "llm.input_tokens", "source": source, "agent_id": None}]
    return target, rows


@pytest.mark.parametrize("name", list(PATHS))
async def test_each_write_gets_the_partner_it_was_resolved_for(
    name: str, links: _Links, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, rows = _paths(monkeypatch, name)
    write = AsyncMock()
    monkeypatch.setattr(target, write)

    await consumer._debit_channel_wallet(uuid.uuid4(), rows)

    assert write.await_count == 1
    kw = write.await_args.kwargs
    assert kw["partner_id"] == A
    assert kw["expected_partner"] == A


@pytest.mark.parametrize("name", list(PATHS))
async def test_an_owner_change_resolves_again_and_retries_once(
    name: str, links: _Links, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dentro de una pasada que ya había resuelto el partner: el reintento no
    puede volver a leer lo recordado."""
    target, rows = _paths(monkeypatch, name)
    tenant = uuid.uuid4()

    async def moved(**kw: Any) -> None:
        if kw["expected_partner"] == A:
            links.partner = B  # el traslado se confirmó mientras cobraba
            raise OwnerChanged(tenant_id=tenant, expected=A, actual=B)

    write = AsyncMock(side_effect=moved)
    monkeypatch.setattr(target, write)

    with consumer._one_pass():
        assert await consumer._partner_for(tenant) == A
        await consumer._debit_channel_wallet(tenant, rows)

    assert write.await_count == 2
    first, second = (c.kwargs for c in write.await_args_list)
    assert (first["partner_id"], first["expected_partner"]) == (A, A)
    assert (second["partner_id"], second["expected_partner"]) == (B, B)


@pytest.mark.parametrize("name", list(PATHS))
async def test_a_second_owner_change_is_not_retried_again(
    name: str, links: _Links, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un solo reintento: si vuelve a cambiar, la entrada no se acusa y el stream
    la entrega otra vez (el cobro es idempotente por su clave)."""
    target, rows = _paths(monkeypatch, name)
    tenant = uuid.uuid4()
    write = AsyncMock(side_effect=OwnerChanged(tenant_id=tenant, expected=A, actual=B))
    monkeypatch.setattr(target, write)

    with pytest.raises(OwnerChanged):
        await consumer._debit_channel_wallet(tenant, rows)
    assert write.await_count == 2

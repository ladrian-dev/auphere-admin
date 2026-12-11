"""Spec 089, enmienda del 2026-12-03 — una traza por llamada a Amigable (requisito 7).

Cada ``billing.*`` deja una sola línea ``amigable_cobro.call`` con la herramienta,
el cliente, el resultado, la duración, el host y las peticiones; los hechos que
sirven para juzgar el resultado; el fallo de red con su nombre; y nada personal.

Se llama a ``invoke``, que es lo que hace el registro. Sin red ni base:
``FakeAmigableClient`` para los hechos y un cliente real con
``httpx.MockTransport`` para las peticiones y los fallos. Datos inventados.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import httpx
import pytest
from _amigable_support import FakeAmigableClient, account, resumen_from
from nexus_api.core.tenant_context import tenant_context
from structlog.testing import capture_logs

from nexus_mcp.base import ToolError
from nexus_mcp.http import HTTPConnectorError
from nexus_mcp.servers.amigable_cobro.client import AmigableCobroClient
from nexus_mcp.servers.amigable_cobro.tools import (
    ClientBalance,
    GetDebtorByPhone,
    ListOverdue,
    PortfolioSummary,
    set_test_client,
)

pytestmark = [pytest.mark.unit]

_TENANT = uuid.UUID("00000000-0000-0000-0000-000000000890")
_EVENT = "amigable_cobro.call"

# Datos que no pueden salir en una traza: nombres, teléfonos, documentos, importes.
_ROSA_1 = account(
    id=1,
    client_name="Rosalinda Quintero",
    client_phone="+584147771234",
    client_document="V-98765432",
    total_amount=123.45,
    paid_amount=0.0,
)
_ROSA_2 = account(
    id=2,
    client_name="Rosalinda Quintero",
    client_phone="+584147771234",
    client_document="V-98765432",
    total_amount=67.89,
    paid_amount=0.0,
)
_TOMAS = account(
    id=3,
    client_name="Tomás Quintero",
    client_phone="+584148881234",
    client_document="E-55511122",
    total_amount=432.1,
    paid_amount=11.11,
)
_SECRETS = (
    "Rosalinda",
    "Tomás",
    "Quintero",
    "4147771234",
    "4148881234",
    "98765432",
    "55511122",
    "123.45",
    "67.89",
    "432.1",
    "191.34",
)


@pytest.fixture
def tenant_ctx() -> Any:
    with tenant_context(_TENANT):
        yield _TENANT


@pytest.fixture(autouse=True)
def _reset() -> Any:
    yield
    set_test_client(None)


def _use(pages: list[list[dict[str, Any]]], **kw: Any) -> FakeAmigableClient:
    c = FakeAmigableClient(pages, **kw)
    set_test_client(c)
    return c


def _real(handler: Any) -> AmigableCobroClient:
    client = AmigableCobroClient(
        entity_id="ent",
        token="tok",
        business_uuid="biz",
        base_url="https://amigable.test/api/v1",
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    set_test_client(client)
    return client


def _line(logs: list[dict[str, Any]]) -> dict[str, Any]:
    lines = [e for e in logs if e["event"] == _EVENT]
    assert len(lines) == 1, f"una sola línea por llamada, hay {len(lines)}"
    return lines[0]


# ── 7.1 y 7.2: una línea, con lo que sirve para juzgar el resultado ──────


async def test_one_line_per_call_with_the_listing_facts(tenant_ctx: Any) -> None:
    _use([[_ROSA_1, _ROSA_2], [_ROSA_2, _TOMAS]])
    with capture_logs() as logs:
        await ListOverdue().invoke({})
    line = _line(logs)
    assert line["tool"] == "billing.list_overdue"
    assert line["tenant_id"] == str(_TENANT)
    assert line["outcome"] == "ok"
    assert line["log_level"] == "info"
    assert isinstance(line["duration_ms"], int)
    assert line["walk_pages"] == 2
    assert line["walk_repeats"] == 1
    assert line["walk_reached_end"] is True
    assert line["accounts_found"] == 3
    assert line["accounts_expected"] == 3


async def test_an_incomplete_listing_is_a_warning(tenant_ctx: Any) -> None:
    # La cartera tiene a Tomás; el listado se lo salta.
    _use([[_ROSA_1], [_ROSA_1, _ROSA_2]], truth=[_ROSA_1, _ROSA_2, _TOMAS])
    with capture_logs() as logs:
        await ListOverdue().invoke({})
    line = _line(logs)
    assert line["outcome"] == "incomplete"
    assert line["log_level"] == "warning"
    assert (line["accounts_found"], line["accounts_expected"]) == (2, 3)


async def test_the_client_lookup_says_how_it_resolved(tenant_ctx: Any) -> None:
    _use([[_ROSA_1, _ROSA_2, _TOMAS]])
    with capture_logs() as logs:
        await ClientBalance().invoke({"phone": "0414-777-1234"})
    line = _line(logs)
    assert line["outcome"] == "ok"
    assert line["resolved_by"] == "ranking"
    assert (line["ranking_rows"], line["debtors_count"]) == (2, 2)
    assert line["match_count"] == 1


@pytest.mark.parametrize(
    ("args", "outcome"),
    [({"name": "Quintero"}, "ambiguous"), ({"document": "V-1"}, "no_match")],
)
async def test_many_or_no_clients_are_a_warning(
    tenant_ctx: Any, args: dict[str, str], outcome: str
) -> None:
    _use([[_ROSA_1, _ROSA_2, _TOMAS]])
    with capture_logs() as logs:
        await ClientBalance().invoke(args)
    line = _line(logs)
    assert line["outcome"] == outcome
    assert line["log_level"] == "warning"


async def test_a_balance_the_summary_misses_is_named(tenant_ctx: Any) -> None:
    _use([[_ROSA_1, _TOMAS]], truth=[_ROSA_1])
    with capture_logs() as logs, pytest.raises(ToolError):
        await GetDebtorByPhone().invoke({"phone": "+584148881234"})
    line = _line(logs)
    assert line["outcome"] == "balance_unknown"
    assert line["log_level"] == "warning"


# ── 7.1 y 7.3: el host, las peticiones y el fallo con su nombre ──────────


async def test_the_requests_are_counted_by_resource(tenant_ctx: Any) -> None:
    summary, ranking = resumen_from([_ROSA_1])

    def handler(request: httpx.Request) -> httpx.Response:
        body = {"success": True, "data": {"summary": summary, "debtors_ranking": ranking}}
        return httpx.Response(200, json=body)

    _real(handler)
    with capture_logs() as logs:
        await PortfolioSummary().invoke({})
    line = _line(logs)
    assert line["host"] == "amigable.test"
    assert line["requests"] == {"resumen": 1}
    assert "network_error" not in line
    assert "http_status" not in line


async def test_a_connect_timeout_is_named(tenant_ctx: Any) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    _real(handler)
    with capture_logs() as logs, pytest.raises(HTTPConnectorError):
        await PortfolioSummary().invoke({})
    line = _line(logs)
    assert line["outcome"] == "error"
    assert line["network_error"] == "ConnectTimeout"
    assert line["requests"] == {"resumen": 1}
    assert line["host"] == "amigable.test"
    assert line["log_level"] == "warning"


async def test_an_http_error_keeps_its_status(tenant_ctx: Any) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"success": False, "message": "Credenciales inválidas"})

    _real(handler)
    with capture_logs() as logs, pytest.raises(HTTPConnectorError):
        await PortfolioSummary().invoke({})
    line = _line(logs)
    assert line["outcome"] == "error"
    assert line["error_kind"] == "AmigableCobroAuthError"
    assert line["http_status"] == 401
    assert "Credenciales" not in json.dumps(line, ensure_ascii=False)


async def test_a_cancelled_call_is_not_logged_as_ok(tenant_ctx: Any) -> None:
    # El turno se corta (plazo del turno, parada del worker) con Amigable colgado:
    # la línea tiene que decirlo, no salir como una llamada buena.
    waiting = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        waiting.set()
        await asyncio.sleep(60)
        return httpx.Response(200, json={"success": True, "data": {}})

    _real(handler)
    with capture_logs() as logs:
        task = asyncio.create_task(PortfolioSummary().invoke({}))
        await waiting.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    line = _line(logs)
    assert line["outcome"] == "cancelled"
    assert line["log_level"] == "warning"
    assert line["error_kind"] == "CancelledError"
    assert line["requests"] == {"resumen": 1}
    assert line["host"] == "amigable.test"


# ── 7.4: nada personal ni texto de Amigable ──────────────────────────────


async def test_no_line_carries_personal_data(tenant_ctx: Any) -> None:
    _use([[_ROSA_1, _ROSA_2], [_TOMAS]], truth=[_ROSA_1, _ROSA_2, _TOMAS])
    with capture_logs() as logs:
        await ListOverdue().invoke({})
        await ClientBalance().invoke({"name": "Rosalinda"})
        await ClientBalance().invoke({"phone": "+584147771234"})
        await ClientBalance().invoke({"document": "V-98765432"})
        await GetDebtorByPhone().invoke({"phone": "+584147771234"})
        await PortfolioSummary().invoke({})
    lines = [e for e in logs if e["event"] == _EVENT]
    assert len(lines) == 6
    text = json.dumps(lines, ensure_ascii=False)
    leaked = [s for s in _SECRETS if s in text]
    assert not leaked, leaked

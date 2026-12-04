"""Spec 089 — conector Amigable Cobro v2.

Totales del resumen oficial (requisito 1), el saldo de un cliente (2), un listado
que dice cuándo no está completo (3), el dominio actual (4) y el abono global (6).
Sin red ni base: ``FakeAmigableClient`` para las herramientas y
``httpx.MockTransport`` para el contrato del cliente. Datos inventados.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from _amigable_support import (
    KPIS,
    FakeAmigableClient,
    InMemoryOnce,
    abono_response,
    account,
    portfolio_of,
    resumen_from,
)
from nexus_api.core.tenant_context import tenant_context
from pydantic import ValidationError

from nexus_mcp.base import ToolError
from nexus_mcp.http import HTTPConnectorUnavailable
from nexus_mcp.servers.amigable_cobro.client import DEFAULT_BASE_URL, AmigableCobroClient
from nexus_mcp.servers.amigable_cobro.errors import (
    AmigableCobroUnavailable,
    AmigableCobroValidationError,
)
from nexus_mcp.servers.amigable_cobro.schemas import (
    ClientBalanceInput,
    CollectionKpisInput,
    CreateAccountInput,
    FindClientInput,
    GetDebtorByPhoneInput,
    ListOverdueInput,
    PortfolioSummaryInput,
    RegisterGlobalPaymentInput,
)
from nexus_mcp.servers.amigable_cobro.tools import (
    MAX_WALK_PAGES,
    OUTPUT_BUDGET,
    ClientBalance,
    CollectionKpis,
    CreateAccount,
    FindClient,
    GetDebtorByPhone,
    ListOverdue,
    PortfolioSummary,
    RegisterGlobalPayment,
    completeness,
    is_pending,
    set_test_client,
    set_test_once,
    walk_accounts,
)

pytestmark = [pytest.mark.unit]

_TENANT = uuid.UUID("00000000-0000-0000-0000-000000000089")


@pytest.fixture
def tenant_ctx() -> Any:
    with tenant_context(_TENANT):
        yield _TENANT


@pytest.fixture(autouse=True)
def _reset() -> Any:
    yield
    set_test_client(None)
    set_test_once(None)


@pytest.fixture
def once() -> InMemoryOnce:
    store = InMemoryOnce()
    set_test_once(store)
    return store


def _use(pages: list[list[dict[str, Any]]], **kw: Any) -> FakeAmigableClient:
    c = FakeAmigableClient(pages, **kw)
    set_test_client(c)
    return c


def _size(model: Any) -> int:
    """Lo que mide el runtime antes de su tope de 8.000 (pipeline._tool_message)."""
    return len(json.dumps(model.model_dump(mode="json"), ensure_ascii=False))


# La cartera real tiene 1, 2, 3, 4, 5 y 6. El listado repite la 2 y se salta la 3,
# como el orden por medianoche de Amigable el 26 de noviembre.
_A1 = account(id=1, total_amount=100.0, paid_amount=40.0)
_A2 = account(id=2, client_name="Rosa Díaz", client_phone="+584147770000", paid_amount=0.0)
_A3 = account(id=3, client_name="Rosa Díaz", client_phone="+584147770000", paid_amount=0.0)
_A4 = account(id=4, client_name="Rosa Díaz", status="OVERDUE", paid_amount=10.0)
_A5 = account(id=5, status="PAID", paid_amount=100.0)
_A6 = account(id=6, status="CANCELLED", paid_amount=0.0)
_TRUTH = [_A1, _A2, _A3, _A4, _A5, _A6]
_HOLED = [[_A1, _A2], [_A2, _A4, _A5, _A6]]


# ── el recorrido (3.1, 3.2, 3.3) ─────────────────────────────────────────


async def test_the_walk_returns_each_account_once() -> None:
    c = FakeAmigableClient(_HOLED, truth=_TRUTH)
    walk = await walk_accounts(c, max_pages=10)
    ids = [r.id for r in walk.records]
    assert ids == [1, 2, 4, 5, 6]
    assert walk.repeats == 1
    assert walk.reached_end is True


async def test_the_walk_stops_at_its_cap_and_says_so() -> None:
    c = FakeAmigableClient([[account(id=i)] for i in range(1, 46)])
    walk = await walk_accounts(c, max_pages=50)
    assert MAX_WALK_PAGES == 40
    assert len(c.calls) == 40
    assert walk.reached_end is False


@pytest.mark.parametrize(
    ("status", "paid", "expected"),
    [
        ("PENDING", 40.0, True),
        ("OVERDUE", 40.0, True),
        ("overdue", 40.0, True),
        (None, 40.0, True),
        ("PAID", 40.0, False),
        ("CANCELLED", 40.0, False),
        ("PENDING", 100.0, False),
        ("PENDING", 120.0, False),
    ],
)
def test_pending_is_defined_in_one_place(status: str | None, paid: float, expected: bool) -> None:
    from nexus_mcp.servers.amigable_cobro.tools import _to_record

    rec = _to_record(account(status=status, total_amount=100.0, paid_amount=paid))
    assert is_pending(rec) is expected


@pytest.mark.parametrize(
    ("found", "expected", "reached_end", "result"),
    [
        (4, 4, True, True),
        (3, 4, True, False),
        (4, 4, False, False),
        (4, None, True, None),
    ],
)
def test_completeness_compares_with_the_summary(
    found: int, expected: int | None, reached_end: bool, result: bool | None
) -> None:
    assert completeness(found, expected, reached_end=reached_end) is result


# ── el cliente HTTP (1.1, 1.4, 1.5, 4.1, 6.2) ───────────────────────────


def _real(handler: Any) -> AmigableCobroClient:
    return AmigableCobroClient(
        entity_id="ent", token="tok", business_uuid="biz", transport=httpx.MockTransport(handler)
    )


def test_the_default_host_is_the_current_one() -> None:
    assert DEFAULT_BASE_URL == "https://api-amigablecobro.amacruxlab.com/api/v1"
    client = AmigableCobroClient(entity_id="ent", token="tok", business_uuid="biz")
    assert client.base_url == DEFAULT_BASE_URL


async def test_the_summary_request_carries_the_business_and_one_filter() -> None:
    seen: list[httpx.Request] = []
    summary, ranking = resumen_from([_A1])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {"success": True, "data": {"summary": summary, "debtors_ranking": ranking}}
        return httpx.Response(200, json=body)

    got_summary, got_ranking = await _real(handler).get_resumen(client_name="Ana")
    assert got_summary == summary
    assert got_ranking == ranking
    request = seen[0]
    assert request.method == "GET"
    assert request.url.path == "/api/v1/cuentas-y-cobros/resumen"
    assert request.url.params["business_uuid"] == "biz"
    assert request.url.params["client_name"] == "Ana"
    assert "client_phone" not in request.url.params
    assert "search" not in request.url.params


async def test_the_kpis_request_carries_the_period() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": KPIS["this_year"]})

    kpis = await _real(handler).get_kpis("this_year")
    assert kpis["total_emitted"] == KPIS["this_year"]["total_emitted"]
    assert seen[0].url.path == "/api/v1/analytics/kpis"
    assert seen[0].url.params["period"] == "this_year"
    assert seen[0].url.params["business_uuid"] == "biz"


async def test_the_global_payment_posts_once_when_the_transport_fails() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timeout", request=request)

    with pytest.raises(HTTPConnectorUnavailable):
        await _real(handler).abono_global(client_document="V-1", amount=10.0, payment_method="CASH")
    assert attempts == 1


async def test_the_global_payment_posts_once_on_a_503() -> None:
    attempts = 0
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        bodies.append(json.loads(request.content))
        return httpx.Response(503, json={"success": False, "message": "down"})

    with pytest.raises(AmigableCobroUnavailable):
        await _real(handler).abono_global(
            client_document="V-1", amount=10.0, payment_method="CASH", notes="caja"
        )
    assert attempts == 1
    assert bodies[0] == {
        "business_uuid": "biz",
        "client_document": "V-1",
        "amount": 10.0,
        "payment_method": "CASH",
        "notes": "caja",
    }


# ── US1: totales que coinciden con el dashboard (1.1-1.4) ───────────────

_TOTALS = (
    "total_pending_debt",
    "pending_accounts_count",
    "debtors_count",
    "total_emitted",
    "total_collected",
    "collection_rate",
)


async def test_the_portfolio_totals_are_amigables_untouched(tenant_ctx: Any) -> None:
    c = _use([], truth=portfolio_of(41))
    summary, _ranking = resumen_from(portfolio_of(41))
    out = await PortfolioSummary().run(PortfolioSummaryInput())
    for key in _TOTALS:
        assert getattr(out, key) == summary[key], key
    assert c.calls == [], "nunca recorre el listado para un total"
    assert c.resumen_calls == [{"client_name": None, "client_phone": None, "search": None}]


async def test_the_totals_come_before_the_ranking(tenant_ctx: Any) -> None:
    _use([], truth=portfolio_of(41))
    out = await PortfolioSummary().run(PortfolioSummaryInput())
    keys = list(out.model_dump())
    assert keys[-1] == "ranking"
    assert all(keys.index(k) < keys.index("ranking") for k in _TOTALS)


async def test_a_cut_ranking_says_how_many_of_how_many(tenant_ctx: Any) -> None:
    _use([], truth=portfolio_of(41))
    _summary, ranking = resumen_from(portfolio_of(41))
    out = await PortfolioSummary().run(PortfolioSummaryInput(ranking_limit=10))
    assert [e.client_name for e in out.ranking] == [r["client_name"] for r in ranking[:10]]
    assert out.ranking_returned == 10
    assert out.ranking_total == 41
    assert out.note is not None and "10 de 41" in out.note


async def test_a_whole_ranking_says_nothing(tenant_ctx: Any) -> None:
    _use([], truth=portfolio_of(5))
    out = await PortfolioSummary().run(PortfolioSummaryInput(ranking_limit=10))
    assert out.ranking_returned == out.ranking_total == 5
    assert out.note is None


async def test_the_ranking_fits_the_budget_with_long_names(tenant_ctx: Any) -> None:
    _use([], truth=portfolio_of(41, name_len=150))
    out = await PortfolioSummary().run(PortfolioSummaryInput(ranking_limit=50))
    assert OUTPUT_BUDGET == 6000
    assert _size(out) <= OUTPUT_BUDGET
    assert 0 < out.ranking_returned < 41
    assert out.note is not None and f"{out.ranking_returned} de 41" in out.note


async def test_the_ranking_carries_no_phone_or_document(tenant_ctx: Any) -> None:
    _use([], truth=portfolio_of(41))
    out = await PortfolioSummary().run(PortfolioSummaryInput(ranking_limit=50))
    dumped = out.model_dump(mode="json")
    for entry in dumped["ranking"]:
        assert "client_phone" not in entry
        assert "client_document" not in entry
    text = json.dumps(dumped)
    assert "+58412" not in text and "V-2000" not in text


async def test_no_summary_no_total(tenant_ctx: Any) -> None:
    _use(_HOLED, truth=_TRUTH, resumen_error=AmigableCobroUnavailable("down"))
    with pytest.raises(AmigableCobroUnavailable):
        await PortfolioSummary().run(PortfolioSummaryInput())


@pytest.mark.parametrize("period", ["today", "this_week", "this_month", "this_year", "all_time"])
async def test_the_kpis_are_amigables_for_the_period(tenant_ctx: Any, period: str) -> None:
    c = _use([])
    out = await CollectionKpis().run(CollectionKpisInput(period=period))  # type: ignore[arg-type]
    assert c.kpi_calls == [period]
    assert out.period == period
    for key, value in KPIS[period].items():
        assert getattr(out, key) == value, key


def test_the_kpis_take_only_amigables_periods() -> None:
    with pytest.raises(ValidationError):
        CollectionKpisInput(period="last_month")  # type: ignore[arg-type]


# ── US2: el saldo de un cliente (2.1-2.3) ───────────────────────────────

_ANA_1 = account(
    id=11,
    client_name="Ana Gómez",
    client_phone="+584141110000",
    client_document="V-111",
    total_amount=100.0,
    paid_amount=0.0,
)
_ANA_2 = account(
    id=12,
    client_name="Ana Gómez",
    client_phone="+584141110000",
    client_document="V-111",
    total_amount=50.0,
    paid_amount=0.0,
)
_ANA_P = account(
    id=21,
    client_name="Ana Pérez",
    client_phone="+584142220000",
    client_document="V-1110",
    total_amount=80.0,
    paid_amount=0.0,
)
_LUIS = account(
    id=31,
    client_name="Luis Mora",
    client_phone="+584143330000",
    client_document=None,
    total_amount=70.0,
    paid_amount=0.0,
)
_NAMELESS = account(
    id=41,
    client_name="Sin Datos",
    client_phone=None,
    client_document=None,
    total_amount=30.0,
    paid_amount=0.0,
)
_CLIENTS = [_ANA_1, _ANA_2, _ANA_P, _LUIS, _NAMELESS]


async def test_two_clients_with_one_name_stay_apart(tenant_ctx: Any) -> None:
    c = _use([_CLIENTS])
    out = await ClientBalance().run(ClientBalanceInput(name="Ana"))
    assert out.match_count == 2
    assert {m.client_name: m.total_pending_debt for m in out.matches} == {
        "Ana Gómez": 150.0,
        "Ana Pérez": 80.0,
    }
    assert out.note is not None and "Varios clientes" in out.note
    assert c.resumen_calls == [{"client_name": "Ana", "client_phone": None, "search": None}]
    assert c.calls == [], "el saldo de un cliente no recorre el listado"


_WHOLE = {"client_name": None, "client_phone": None, "search": None}


async def test_a_phone_finds_its_client_in_any_format(tenant_ctx: Any) -> None:
    # Enmienda 2.4: Amigable filtra el teléfono tal como está escrito, así que en
    # otro formato no lo encuentra. El ranking completo sí, por los últimos dígitos.
    c = _use([_CLIENTS], phone_filter="exact")
    out = await ClientBalance().run(ClientBalanceInput(phone="0414-111-0000"))
    assert out.match_count == 1
    match = out.matches[0]
    assert match.client_name == "Ana Gómez"
    assert match.total_pending_debt == 150.0
    assert match.pending_accounts_count == 2
    assert c.resumen_calls == [_WHOLE], "una sola lectura del resumen, sin filtro"


async def test_a_document_is_found_exactly_in_the_whole_ranking(tenant_ctx: Any) -> None:
    c = _use([_CLIENTS])
    out = await ClientBalance().run(ClientBalanceInput(document="v 111"))
    assert [m.client_name for m in out.matches] == ["Ana Gómez"], "V-1110 no es V-111"
    assert out.match_count == 1
    assert c.resumen_calls == [_WHOLE]


async def test_a_cut_ranking_falls_back_to_amigables_filter(tenant_ctx: Any) -> None:
    # El ranking sin filtro trae 1 de 4 deudores: Luis no está, así que se le busca
    # con el filtro de Amigable, y lo que devuelve se compara igual.
    c = _use([_CLIENTS], ranking_cap=1)
    out = await ClientBalance().run(ClientBalanceInput(phone="0414-333-0000"))
    assert [m.client_name for m in out.matches] == ["Luis Mora"]
    assert c.resumen_calls == [
        _WHOLE,
        {"client_name": None, "client_phone": "0414-333-0000", "search": None},
    ]


async def test_a_cut_ranking_looks_a_document_up_with_search(tenant_ctx: Any) -> None:
    c = _use([_CLIENTS], ranking_cap=1)
    out = await ClientBalance().run(ClientBalanceInput(document="V-1110"))
    assert [m.client_name for m in out.matches] == ["Ana Pérez"]
    assert c.resumen_calls[1] == {"client_name": None, "client_phone": None, "search": "V-1110"}


async def test_a_name_still_uses_amigables_partial_match(tenant_ctx: Any) -> None:
    c = _use([_CLIENTS])
    await ClientBalance().run(ClientBalanceInput(name="Pérez"))
    assert c.resumen_calls == [{"client_name": "Pérez", "client_phone": None, "search": None}]


@pytest.mark.parametrize(
    "kwargs", [{}, {"name": "Ana", "phone": "+584141110000"}, {"phone": "", "name": None}]
)
def test_a_client_is_looked_up_by_exactly_one_criterion(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ClientBalanceInput(**kwargs)


async def test_many_matches_are_cut_at_20_and_counted(tenant_ctx: Any) -> None:
    _use([], truth=portfolio_of(30))
    out = await ClientBalance().run(ClientBalanceInput(name="Deudor"))
    assert out.match_count == 30
    assert len(out.matches) == 20
    assert _size(out) <= OUTPUT_BUDGET


async def test_the_debtor_by_phone_total_is_the_summarys(tenant_ctx: Any) -> None:
    # El listado se salta la cuenta 12; el resumen la cuenta.
    _use([[_ANA_1, _ANA_P], [_ANA_1, _LUIS]], truth=_CLIENTS)
    out = await GetDebtorByPhone().run(GetDebtorByPhoneInput(phone="04141110000"))
    assert out.found is True
    assert out.total_balance == 150.0
    assert out.pending_accounts_count == 2
    assert out.total_emitted == 150.0
    assert out.total_paid == 0.0
    assert [d.id for d in out.debts] == [11]
    assert out.accounts_complete is False


async def test_the_debtor_by_phone_is_complete_when_it_adds_up(tenant_ctx: Any) -> None:
    _use([[_ANA_1, _ANA_2, _ANA_P]])
    out = await GetDebtorByPhone().run(GetDebtorByPhoneInput(phone="+584141110000"))
    assert sorted(d.id for d in out.debts) == [11, 12]
    assert out.accounts_complete is True


async def test_a_debtor_the_summary_misses_gets_no_balance(tenant_ctx: Any) -> None:
    # Enmienda 2.5: el resumen no trae a Luis, pero el listado tiene una cuenta suya
    # pendiente. Un 0 aquí sería mentira: la herramienta dice que no sabe el saldo.
    _use([_CLIENTS], truth=[_ANA_1, _ANA_2, _ANA_P])
    with pytest.raises(ToolError) as caught:
        await GetDebtorByPhone().run(GetDebtorByPhoneInput(phone="+584143330000"))
    assert "no sé su saldo" in str(caught.value)


async def test_a_phone_with_nothing_pending_is_not_found(tenant_ctx: Any) -> None:
    _use([[_ANA_1]], truth=[_ANA_1])
    out = await GetDebtorByPhone().run(GetDebtorByPhoneInput(phone="+584149990000"))
    assert out.found is False
    assert out.total_balance == 0.0
    assert out.debts == []


async def test_no_summary_no_debtor_balance(tenant_ctx: Any) -> None:
    _use([_CLIENTS], resumen_error=AmigableCobroUnavailable("down"))
    with pytest.raises(AmigableCobroUnavailable):
        await GetDebtorByPhone().run(GetDebtorByPhoneInput(phone="+584141110000"))


# ── US3: el listado dice cuándo no está completo (3.1-3.4) ──────────────


async def test_list_overdue_never_repeats_an_account_across_pages(tenant_ctx: Any) -> None:
    accounts = [account(id=i, paid_amount=0.0) for i in range(1, 46)]
    # Amigable devuelve 25-30 dos veces: la página 2 empieza antes de donde acabó la 1.
    _use([accounts[0:30], accounts[24:45]], truth=accounts)
    seen: list[int] = []
    for page in (1, 2, 3):
        out = await ListOverdue().run(ListOverdueInput(page=page))
        seen += [d.id for d in out.items]
    assert sorted(seen) == list(range(1, 46))
    assert out.total == 45
    assert out.last_page == 3
    assert out.has_more is False
    assert out.complete is True


async def test_list_overdue_keeps_overdue_and_drops_paid_and_cancelled(tenant_ctx: Any) -> None:
    _use(_HOLED, truth=_TRUTH)
    out = await ListOverdue().run(ListOverdueInput(page=1))
    assert {d.id for d in out.items} == {1, 2, 4}


async def test_list_overdue_says_when_it_does_not_add_up(tenant_ctx: Any) -> None:
    _use(_HOLED, truth=_TRUTH)
    out = await ListOverdue().run(ListOverdueInput(page=1))
    assert out.expected_pending == 4
    assert out.complete is False
    assert out.note is not None and "incompleto" in out.note


async def test_list_overdue_without_the_summary_still_lists(tenant_ctx: Any) -> None:
    _use(_HOLED, truth=_TRUTH, resumen_error=AmigableCobroUnavailable("down"))
    out = await ListOverdue().run(ListOverdueInput(page=1))
    assert {d.id for d in out.items} == {1, 2, 4}
    assert out.expected_pending is None
    assert out.complete is None
    assert out.note is not None and "No pude comprobar" in out.note


async def test_list_overdue_pages_are_stable(tenant_ctx: Any) -> None:
    late = account(id=7, due_date="2026-12-20", paid_amount=0.0)
    early = account(id=9, due_date="2026-11-01", paid_amount=0.0)
    tie = account(id=8, due_date="2026-11-01", paid_amount=0.0)
    undated = account(id=5, due_date=None, paid_amount=0.0)
    _use([[late, undated], [early, tie]])
    out = await ListOverdue().run(ListOverdueInput(page=1))
    assert [d.id for d in out.items] == [8, 9, 7, 5]


async def test_list_overdue_totals_still_lead_the_json(tenant_ctx: Any) -> None:
    _use(_HOLED, truth=_TRUTH)
    out = await ListOverdue().run(ListOverdueInput(page=1))
    keys = list(out.model_dump())
    assert keys[0] == "total"
    assert keys[-1] == "items"
    for key in ("expected_pending", "complete", "note", "page_balance"):
        assert keys.index(key) < keys.index("items"), key


@pytest.mark.parametrize(("name_len", "limit"), [(40, OUTPUT_BUDGET), (80, 8000)])
async def test_a_page_fits_the_budget(tenant_ctx: Any, name_len: int, limit: int) -> None:
    # Nombres de 40 caracteres caben en el presupuesto; de 80, aún bajo el tope del runtime.
    accounts = [
        account(id=i, client_name="N" * name_len, client_document="D" * 20, paid_amount=0.0)
        for i in range(1, 61)
    ]
    _use([accounts[0:30], accounts[30:60]])
    out = await ListOverdue().run(ListOverdueInput(page=1))
    assert len(out.items) == 20
    assert _size(out) <= limit


async def test_find_client_says_whether_the_listing_was_complete(tenant_ctx: Any) -> None:
    _use(_HOLED, truth=_TRUTH)
    out = await FindClient().run(FindClientInput(name="Rosa Díaz"))
    assert out.found is True
    assert out.listing_complete is False


async def test_create_account_asks_when_the_listing_is_incomplete(tenant_ctx: Any) -> None:
    c = _use(_HOLED, truth=_TRUTH)
    out = await CreateAccount().run(
        CreateAccountInput(client_name="Cliente Nuevo", total_amount=20.0, due_date="2026-12-30")
    )
    assert out.ok is False
    assert "incompleto" in out.message
    assert "force" in out.message
    assert out.listing_complete is False
    assert not any(op == "create_cuenta" for op, _ in c.write_calls)


async def test_create_account_creates_when_the_listing_adds_up(tenant_ctx: Any) -> None:
    c = _use([[_A1]])
    out = await CreateAccount().run(
        CreateAccountInput(client_name="Cliente Nuevo", total_amount=20.0, due_date="2026-12-30")
    )
    assert out.ok is True
    assert out.listing_complete is True
    assert any(op == "create_cuenta" for op, _ in c.write_calls)


# ── US6: un abono que se reparte solo (6.1-6.5) ─────────────────────────


def _pay(**kw: Any) -> RegisterGlobalPaymentInput:
    return RegisterGlobalPaymentInput(**{"amount": 100.0, "payment_method": "CASH", **kw})


async def test_no_client_no_payment(tenant_ctx: Any, once: InMemoryOnce) -> None:
    c = _use([_CLIENTS])
    out = await RegisterGlobalPayment().run(_pay(name="Nadie Conocido"))
    assert out.ok is False
    assert "No encontré" in out.message
    assert c.abono_calls == []


async def test_an_ambiguous_name_pays_nothing(tenant_ctx: Any, once: InMemoryOnce) -> None:
    c = _use([_CLIENTS])
    out = await RegisterGlobalPayment().run(_pay(name="Ana"))
    assert out.ok is False
    assert "Varios clientes" in out.message
    assert sorted(x.client_name for x in out.candidates) == ["Ana Gómez", "Ana Pérez"]
    text = json.dumps(out.model_dump(mode="json"))
    assert "+58414" not in text and "V-111" not in text
    assert c.abono_calls == []
    assert once.results == {}


@pytest.mark.parametrize(
    ("lookup", "sent"),
    [
        ({"name": "Ana Gómez"}, {"client_document": "V-111"}),
        ({"name": "Luis Mora"}, {"client_phone": "+584143330000"}),
        ({"name": "Sin Datos"}, {"client_name": "Sin Datos"}),
        ({"phone": "0414-111-0000"}, {"client_document": "V-111"}),
    ],
)
async def test_the_payment_names_the_client_by_its_most_precise_id(
    tenant_ctx: Any, once: InMemoryOnce, lookup: dict[str, str], sent: dict[str, str]
) -> None:
    c = _use([_CLIENTS])
    out = await RegisterGlobalPayment().run(_pay(**lookup))
    assert out.ok is True
    call = c.abono_calls[0]
    identifiers = {k: v for k, v in call.items() if k.startswith("client_") and v}
    assert identifiers == sent
    assert call["amount"] == 100.0
    assert call["payment_method"] == "CASH"


async def test_the_payment_says_what_was_left_over(tenant_ctx: Any, once: InMemoryOnce) -> None:
    applied = [
        {
            "transaction_id": 11,
            "due_date": "2026-06-15",
            "previous_debt": 100.0,
            "amount_paid": 100.0,
            "remaining_debt": 0.0,
            "new_status": "PAID",
        },
        {
            "transaction_id": 12,
            "due_date": "2026-07-15",
            "previous_debt": 50.0,
            "amount_paid": 50.0,
            "remaining_debt": 0.0,
            "new_status": "PAID",
        },
    ]
    _use(
        [_CLIENTS],
        abono=abono_response(requested=500.0, applied=150.0, remaining=0.0, accounts=applied),
    )
    out = await RegisterGlobalPayment().run(_pay(name="Ana Gómez", amount=500.0))
    assert out.ok is True
    assert out.total_applied == 150.0
    assert out.leftover_unapplied == 350.0
    assert out.remaining_debt == 0.0
    assert [(a.id, a.amount_paid, a.new_status) for a in out.affected_accounts] == [
        (11, 100.0, "PAID"),
        (12, 50.0, "PAID"),
    ]
    assert set(out.affected_accounts[0].model_dump()) == {
        "id",
        "amount_paid",
        "remaining_debt",
        "new_status",
    }


async def test_the_same_payment_twice_in_a_turn_pays_once(
    tenant_ctx: Any, once: InMemoryOnce
) -> None:
    c = _use([_CLIENTS])
    first = await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    again = await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    assert len(c.abono_calls) == 1
    assert first.replayed is False
    assert again.replayed is True
    assert again.affected_accounts == first.affected_accounts
    other = await RegisterGlobalPayment().run(_pay(name="Ana Gómez", amount=60.0))
    assert other.replayed is False
    assert len(c.abono_calls) == 2


async def test_the_key_carries_no_client_data(tenant_ctx: Any, once: InMemoryOnce) -> None:
    _use([_CLIENTS])
    await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    (key,) = once.results
    assert key.startswith("billing.register_global_payment:")
    assert "V-111" not in key and "Ana" not in key and "1110000" not in key
    stored = json.dumps(once.results[key])
    assert "V-111" not in stored and "Ana" not in stored and "1110000" not in stored


async def test_a_lost_answer_is_never_paid_again(tenant_ctx: Any, once: InMemoryOnce) -> None:
    c = _use([_CLIENTS], abono=HTTPConnectorUnavailable("transport failed after 0 retries"))
    out = await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    assert out.ok is False
    assert "puede que se haya registrado" in out.message
    again = await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    assert again.ok is False
    assert again.replayed is True
    assert len(c.abono_calls) == 1


async def test_a_rejected_payment_says_why_and_can_be_retried(
    tenant_ctx: Any, once: InMemoryOnce
) -> None:
    c = _use([_CLIENTS], abono=AmigableCobroValidationError("amount must be positive"))
    out = await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    assert out.ok is False
    assert "amount must be positive" in out.message
    await RegisterGlobalPayment().run(_pay(name="Ana Gómez"))
    assert len(c.abono_calls) == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": "Ana", "amount": 0.0, "payment_method": "CASH"},
        {"name": "Ana", "amount": 10.0, "payment_method": "BITCOIN"},
        {"amount": 10.0, "payment_method": "CASH"},
        {"name": "Ana", "phone": "+584141110000", "amount": 10.0, "payment_method": "CASH"},
        {"name": "Ana", "amount": 10.0, "payment_method": "CASH", "notes": "x" * 501},
    ],
)
def test_the_payment_input_is_strict(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RegisterGlobalPaymentInput(**kwargs)


def test_the_payment_is_a_write_and_the_new_reads_are_reads() -> None:
    assert RegisterGlobalPayment.side_effects == ("mutates_db",)
    for cls in (PortfolioSummary, CollectionKpis, ClientBalance):
        assert cls.side_effects == (), cls.name


def test_no_new_tool_takes_the_business_or_the_host() -> None:
    for cls in (PortfolioSummary, CollectionKpis, ClientBalance, RegisterGlobalPayment):
        props = set(cls.input_model.model_json_schema().get("properties", {}))
        assert not props & {"business_uuid", "business_id", "base_url", "entity_id"}, cls.name

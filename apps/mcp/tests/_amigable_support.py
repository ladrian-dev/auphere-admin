"""Apoyo de las pruebas de ``billing.*`` (spec 089): un Amigable Cobro falso, sin
red ni base de datos, y respuestas sintéticas.

Los nombres y los importes son inventados. El ejemplo de las docs públicas de
Amigable lleva datos reales de deudores de Mouna y no se copia aquí.

- ``FakeAmigableClient`` sirve páginas del listado tal cual (``pages``: con
  repetidas y huecos, como el orden inestable de Amigable) y calcula el resumen
  sobre la cartera **real** (``truth``), que el listado puede no enseñar entera.
- ``InMemoryOnce`` hace de ``turn_effects`` dentro de un turno: una clave, un
  resultado.

Enmienda del 2026-12-03 (requisito 2.4): ``phone_filter`` imita un filtro
``client_phone`` de Amigable que no compara como nosotros (``"exact"``: solo el
número tal como está escrito), y ``ranking_cap`` un ranking sin filtro que no trae
a todos los deudores, aunque ``debtors_count`` los cuente.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from nexus_mcp.servers.amigable_cobro.client import AmigableCobroClient


def account(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": 1,
        "client_name": "Juan Pérez",
        "client_phone": "+584241234567",
        "client_document": "V-12345678",
        "total_amount": 100.0,
        "paid_amount": 40.0,
        "status": "PENDING",
        "due_date": None,
        "created_at": "2026-06-01T00:00:00Z",
    }
    base.update(over)
    return base


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def _pending(raw: dict[str, Any]) -> bool:
    balance = float(raw.get("total_amount") or 0) - float(raw.get("paid_amount") or 0)
    return str(raw.get("status") or "").upper() not in {"PAID", "CANCELLED"} and balance > 0


def resumen_from(records: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Lo que calcularía Amigable sobre esta cartera: por cliente, ordenado por
    lo que debe. Solo entran al ranking los clientes con deuda pendiente."""
    by_client: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
    for r in records:
        key = (r.get("client_name"), r.get("client_phone"), r.get("client_document"))
        row = by_client.setdefault(
            key,
            {
                "client_name": key[0],
                "client_phone": key[1],
                "client_document": key[2],
                "total_pending_debt": 0.0,
                "total_emitted": 0.0,
                "total_paid": 0.0,
                "pending_accounts_count": 0,
            },
        )
        total = float(r.get("total_amount") or 0)
        paid = float(r.get("paid_amount") or 0)
        row["total_emitted"] = round(row["total_emitted"] + total, 2)
        row["total_paid"] = round(row["total_paid"] + paid, 2)
        if _pending(r):
            row["total_pending_debt"] = round(row["total_pending_debt"] + total - paid, 2)
            row["pending_accounts_count"] += 1
    ranking = sorted(
        (row for row in by_client.values() if row["pending_accounts_count"] > 0),
        key=lambda row: -row["total_pending_debt"],
    )
    for i, row in enumerate(ranking, start=1):
        row["rank"] = i
    emitted = round(sum(float(r.get("total_amount") or 0) for r in records), 2)
    collected = round(sum(float(r.get("paid_amount") or 0) for r in records), 2)
    summary = {
        "total_pending_debt": round(sum(row["total_pending_debt"] for row in ranking), 2),
        "pending_accounts_count": sum(row["pending_accounts_count"] for row in ranking),
        "debtors_count": len(ranking),
        "total_emitted": emitted,
        "total_collected": collected,
        "collection_rate": round(collected / emitted * 100, 1) if emitted else 0.0,
    }
    return summary, ranking


def portfolio_of(debtors: int, *, name_len: int = 12) -> list[dict[str, Any]]:
    """Una cartera de ``debtors`` deudores con nombres inventados, una cuenta cada uno."""
    out = []
    for i in range(1, debtors + 1):
        name = f"Deudor {i:02d} " + "x" * max(0, name_len - 10)
        out.append(
            account(
                id=1000 + i,
                client_name=name.strip(),
                client_phone=f"+58412{i:07d}",
                client_document=f"V-{20000000 + i}",
                total_amount=float(100 + i),
                paid_amount=0.0,
            )
        )
    return out


KPIS: dict[str, dict[str, Any]] = {
    period: {
        "total_emitted": 1000.0 * n,
        "total_collected": 400.0 * n,
        "total_pending": 600.0 * n,
        "collection_rate": 40.0,
        "active_accounts": 10 * n,
        "paid_accounts": 4 * n,
    }
    for n, period in enumerate(("today", "this_week", "this_month", "this_year", "all_time"), 1)
}


def abono_response(
    *, requested: float, applied: float, remaining: float, accounts: list[dict[str, Any]]
) -> dict[str, Any]:
    """La forma de ``POST /cuentas-y-cobros/abono-global`` según las docs públicas."""
    return {
        "client_name": "Cliente de prueba",
        "total_requested": requested,
        "total_applied": applied,
        "leftover_unapplied": round(requested - applied, 2),
        "remaining_global_debt": remaining,
        "affected_accounts_count": len(accounts),
        "affected_accounts": accounts,
    }


class FakeAmigableClient(AmigableCobroClient):
    """Sin HTTP. ``pages`` es lo que devuelve el listado, página a página;
    ``truth`` es la cartera real sobre la que se calcula el resumen (por
    defecto, ``pages`` sin repetidas)."""

    def __init__(
        self,
        pages: list[list[dict[str, Any]]],
        *,
        truth: list[dict[str, Any]] | None = None,
        resumen_error: Exception | None = None,
        abono: dict[str, Any] | Exception | None = None,
        phone_filter: str = "tail",
        ranking_cap: int | None = None,
    ) -> None:
        # Sin el __init__ del padre: un falso no valida credenciales.
        self.pages = pages
        self.calls: list[int] = []
        self.resumen_calls: list[dict[str, Any]] = []
        self.kpi_calls: list[str] = []
        self.abono_calls: list[dict[str, Any]] = []
        self.write_calls: list[tuple[str, dict[str, Any]]] = []
        if truth is None:
            seen: dict[Any, dict[str, Any]] = {}
            for page in pages:
                for r in page:
                    seen.setdefault(r.get("id"), r)
            truth = list(seen.values())
        self.truth = truth
        self.resumen_error = resumen_error
        self.abono = abono
        self.phone_filter = phone_filter
        self.ranking_cap = ranking_cap

    async def list_cuentas(  # type: ignore[override]
        self,
        *,
        page: int = 1,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        self.calls.append(page)
        last = len(self.pages)
        records = self.pages[page - 1] if 1 <= page <= last else []
        return records, {
            "total": len(self.truth),
            "current_page": page,
            "last_page": last,
        }

    async def get_resumen(  # type: ignore[override]
        self,
        *,
        client_name: str | None = None,
        client_phone: str | None = None,
        search: str | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        self.resumen_calls.append(
            {"client_name": client_name, "client_phone": client_phone, "search": search}
        )
        if self.resumen_error is not None:
            raise self.resumen_error
        records = self.truth
        if client_name:
            want = client_name.lower()
            records = [r for r in records if want in str(r.get("client_name") or "").lower()]
        if client_phone:
            if self.phone_filter == "exact":
                records = [r for r in records if r.get("client_phone") == client_phone]
            else:
                # Supuesto que T060 comprueba: Amigable compara por los últimos dígitos.
                tail = _digits(client_phone)[-7:]
                records = [r for r in records if _digits(r.get("client_phone")).endswith(tail)]
        if search:
            want = search.lower()
            records = [
                r
                for r in records
                if any(
                    want in str(r.get(f) or "").lower()
                    for f in ("client_name", "client_phone", "client_document")
                )
            ]
        summary, ranking = resumen_from(records)
        if self.ranking_cap is not None:
            ranking = ranking[: self.ranking_cap]
        return summary, ranking

    async def get_kpis(self, period: str) -> dict[str, Any]:  # type: ignore[override]
        self.kpi_calls.append(period)
        return dict(KPIS[period])

    async def abono_global(self, **fields: Any) -> dict[str, Any]:  # type: ignore[override]
        self.abono_calls.append(fields)
        if isinstance(self.abono, Exception):
            raise self.abono
        if self.abono is not None:
            return self.abono
        amount = float(fields["amount"])
        return abono_response(
            requested=amount,
            applied=amount,
            remaining=0.0,
            accounts=[
                {
                    "transaction_id": 1,
                    "due_date": "2026-06-15",
                    "previous_debt": amount,
                    "amount_paid": amount,
                    "remaining_debt": 0.0,
                    "new_status": "PAID",
                }
            ],
        )

    # ── escrituras de antes: anotan la llamada y devuelven lo de siempre ──

    def _record(self, op: str, **kw: Any) -> None:
        self.write_calls.append((op, kw))

    async def get_cuenta(self, transaction_id: int) -> dict[str, Any]:  # type: ignore[override]
        self._record("get_cuenta", id=transaction_id)
        return {**account(id=transaction_id), "payments": [{"id": 1, "amount": 40.0}]}

    async def register_payment(self, transaction_id: int, **kw: Any) -> dict[str, Any]:  # type: ignore[override]
        self._record("register_payment", id=transaction_id, **kw)
        return {"success": True, "message": "Pago registrado"}

    async def update_status(self, transaction_id: int, *, status: str) -> dict[str, Any]:  # type: ignore[override]
        self._record("update_status", id=transaction_id, status=status)
        return {"success": True, "message": f"Estado: {status}"}

    async def apply_discount(  # type: ignore[override]
        self, transaction_ids: list[int], *, percentage: float
    ) -> dict[str, Any]:
        self._record("apply_discount", ids=transaction_ids, pct=percentage)
        return {"success": True, "message": "Descuento aplicado"}

    async def create_cuenta(self, fields: dict[str, Any]) -> dict[str, Any]:  # type: ignore[override]
        self._record("create_cuenta", **fields)
        return account(id=99, **{k: v for k, v in fields.items() if k != "business_uuid"})

    async def update_cuenta(self, transaction_id: int, fields: dict[str, Any]) -> dict[str, Any]:  # type: ignore[override]
        self._record("update_cuenta", id=transaction_id, **fields)
        return {"success": True, "message": "Cuenta actualizada"}


Run = Callable[[], Awaitable[dict[str, Any]]]


class InMemoryOnce:
    """``turn_effects`` de un turno, en memoria: una clave guarda su resultado
    salvo que la ejecución diga que no hizo nada."""

    def __init__(self) -> None:
        self.results: dict[str, dict[str, Any] | None] = {}

    async def __call__(self, key: str, run: Run) -> tuple[dict[str, Any] | None, bool]:
        if key in self.results:
            return self.results[key], True
        self.results[key] = None
        result = await run()
        if result.get("nothing_done"):
            del self.results[key]
        else:
            self.results[key] = result
        return result, False

"""Pydantic input/output models for the Amigable Cobro (billing.*) tools.

Input models validate the LLM's arguments; output models are the strict
shape the tool must return (the LLM sees ``model_json_schema()``).
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from nexus_mcp.base import InputModel, OutputModel

#: Spec 089 (D1): los periodos que admite ``/analytics/kpis``. Ninguno más.
KpiPeriod = Literal["today", "this_week", "this_month", "this_year", "all_time"]

#: Spec 089 (6.1): los métodos que acepta ``/abono-global``.
GlobalPaymentMethod = Literal["CASH", "TRANSFER", "CARD", "PAGO_MOVIL", "OTHER"]

#: Spec 089 (D2): el tope de páginas del listado que se recorren, también si el
#: modelo pide más. Lo comprueba ``tools.MAX_WALK_PAGES``.
_WALK_DEFAULT = 40


class DebtRecord(OutputModel):
    """One accounts-receivable record from Amigable Cobro."""

    id: int = Field(description="ID interno de la cuenta por cobrar en Amigable Cobro.")
    client_name: str | None = Field(default=None, description="Nombre del deudor.")
    client_phone: str | None = Field(default=None, description="Teléfono del deudor (E.164).")
    client_document: str | None = Field(default=None, description="Cédula o RIF del deudor.")
    total_amount: float = Field(description="Monto total de la deuda.")
    paid_amount: float = Field(description="Monto pagado hasta ahora.")
    balance: float = Field(
        description=(
            "Saldo (total_amount - paid_amount). POSITIVO = el cliente debe ese "
            "monto; NEGATIVO = saldo a FAVOR del cliente (el negocio le debe); "
            "0 = al día."
        )
    )
    status: str | None = Field(default=None, description="Estado de la cuenta (ej. PENDING).")
    due_date: str | None = Field(
        default=None, description="Fecha de vencimiento (ISO 8601) o null."
    )
    created_at: str | None = Field(default=None, description="Fecha de creación (ISO 8601).")


class ListOverdueInput(InputModel):
    page: int = Field(
        default=1,
        ge=1,
        description=(
            "Página a consultar (empieza en 1). Son páginas de 20 cuentas, sin "
            "repetidas y en orden estable (vencimiento, luego id)."
        ),
    )
    only_with_balance: bool = Field(
        default=True,
        description=(
            "Si true, devuelve solo las cuentas pendientes: con saldo > 0 y que no "
            "estén PAID ni CANCELLED. Las vencidas (OVERDUE) entran."
        ),
    )
    status: str | None = Field(
        default=None,
        description="Filtro opcional por estado exacto (ej. 'PENDING'). Case-insensitive.",
    )


class ListOverdueOutput(OutputModel):
    # Scalars FIRST. The worker truncates tool JSON at 8_000 chars
    # (``_TOOL_RESULT_CHAR_CAP``); if ``items`` lead, ``total`` never
    # reaches the model on a fat page.
    total: int = Field(
        description=(
            "Cuentas que cumplen el filtro, sin repetidas, en todas las páginas. No es dinero."
        )
    )
    page_count: int = Field(description="Cuentas en ESTA página.")
    page_balance: float = Field(
        description=(
            "Suma de saldos de ESTA página, solo de esta página: nunca es un total "
            "de la cartera. El total sale de billing.portfolio_summary."
        )
    )
    current_page: int = Field(description="Página actual.")
    last_page: int = Field(description="Última página disponible.")
    has_more: bool = Field(description="True si hay más páginas por consultar.")
    expected_pending: int | None = Field(
        default=None,
        description=(
            "Cuentas pendientes según el resumen oficial de Amigable, para comparar. "
            "null si no se pudo consultar o si el filtro no es el de pendientes."
        ),
    )
    complete: bool | None = Field(
        default=None,
        description=(
            "true si las pendientes encontradas cuadran con el resumen; false si el "
            "listado de Amigable puede estar incompleto; null si no se pudo comprobar."
        ),
    )
    note: str | None = Field(default=None, description="Aviso para el agente, si lo hay.")
    items: list[DebtRecord] = Field(description="Cuentas por cobrar de esta página.")


class GetDebtorByPhoneInput(InputModel):
    phone: str = Field(
        min_length=4,
        max_length=32,
        description="Teléfono del deudor a buscar. Se compara por los últimos dígitos, "
        "tolerando prefijos/formatos (+58, 0, espacios, guiones).",
    )
    max_pages: int = Field(
        default=_WALK_DEFAULT,
        ge=1,
        le=50,
        description=(
            "Tope de páginas del listado a recorrer para el detalle de cuentas "
            "(como mucho 40). El saldo sale del resumen oficial."
        ),
    )


class GetMyDebtInput(InputModel):
    # No phone field by design: the tool resolves the CURRENT customer's
    # identity from the turn context, so a debtor can never query someone
    # else's debt.
    max_pages: int = Field(
        default=_WALK_DEFAULT,
        ge=1,
        le=50,
        description=(
            "Tope de páginas del listado a recorrer para el detalle de cuentas "
            "(como mucho 40). El saldo sale del resumen oficial."
        ),
    )


class GetDebtorByPhoneOutput(OutputModel):
    found: bool = Field(description="True si se encontró al menos una cuenta para ese teléfono.")
    total_balance: float = Field(
        description="Pendiente del deudor tal como lo calcula Amigable en su resumen oficial."
    )
    pending_accounts_count: int = Field(
        default=0, description="Cuentas pendientes del deudor según el resumen oficial."
    )
    total_emitted: float = Field(default=0.0, description="Emitido al deudor, según el resumen.")
    total_paid: float = Field(default=0.0, description="Pagado por el deudor, según el resumen.")
    accounts_complete: bool | None = Field(
        default=None,
        description=(
            "true si el detalle de cuentas cuadra con el resumen; false si el listado "
            "de Amigable se saltó alguna (el saldo de arriba sigue siendo el bueno)."
        ),
    )
    debts: list[DebtRecord] = Field(description="Cuentas del deudor (puede haber varias).")


# ── detail read (with payments history) ─────────────────────────────────


class PaymentEntry(OutputModel):
    """One recorded payment (abono) on an account."""

    id: int | None = Field(default=None, description="ID del pago.")
    amount: float = Field(description="Monto del abono.")
    payment_date: str | None = Field(default=None, description="Fecha del pago (ISO 8601).")
    payment_method: str | None = Field(default=None, description="Método de pago usado.")
    reference: str | None = Field(default=None, description="Referencia del pago.")
    notes: str | None = Field(default=None, description="Notas del pago.")


class GetAccountInput(InputModel):
    transaction_id: int = Field(ge=1, description="ID de la cuenta por cobrar a consultar.")


class GetAccountOutput(OutputModel):
    found: bool = Field(description="True si la cuenta existe.")
    account: DebtRecord | None = Field(default=None, description="La cuenta consultada.")
    payments: list[PaymentEntry] = Field(
        default_factory=list, description="Historial de abonos registrados."
    )


# ── writes (admin-only agent; ejecutar SOLO tras confirmación del admin) ─


class WriteResultOutput(OutputModel):
    ok: bool = Field(description="True si la operación se aplicó en Amigable Cobro.")
    message: str = Field(description="Mensaje de resultado de la plataforma.")
    listing_complete: bool | None = Field(
        default=None,
        description=(
            "Solo al crear una cuenta: false si la búsqueda de duplicados recorrió un "
            "listado de Amigable que puede estar incompleto."
        ),
    )
    account: DebtRecord | None = Field(
        default=None, description="La cuenta después del cambio, si la API la devuelve."
    )


class RegisterPaymentInput(InputModel):
    transaction_id: int = Field(ge=1, description="ID de la cuenta a la que se abona.")
    amount: float = Field(
        gt=0, description="Monto del abono que indica el admin (parcial o total)."
    )
    payment_method: str | None = Field(
        default=None,
        max_length=40,
        description="Método de pago (ej. pago_movil, transferencia, binance, efectivo).",
    )
    reference: str | None = Field(
        default=None, max_length=120, description="Número de referencia del pago, si existe."
    )
    notes: str | None = Field(default=None, max_length=500, description="Nota opcional.")


class UpdateStatusInput(InputModel):
    transaction_id: int = Field(ge=1, description="ID de la cuenta.")
    status: str = Field(
        description="Nuevo estado: PENDING, PAID, OVERDUE o CANCELLED.",
        pattern="^(PENDING|PAID|OVERDUE|CANCELLED)$",
    )


class ApplyDiscountInput(InputModel):
    transaction_ids: list[int] = Field(
        min_length=1, max_length=50, description="IDs de las cuentas a descontar."
    )
    percentage: float = Field(
        gt=0, le=100, description="Porcentaje de descuento sobre el saldo pendiente."
    )


class AddChargeInput(InputModel):
    transaction_id: int = Field(ge=1, description="ID de la cuenta a la que se agrega el cargo.")
    amount: float = Field(gt=0, description="Monto a SUMAR al total de la deuda (anexo/cargo).")
    concept: str | None = Field(
        default=None, max_length=200, description="Concepto del cargo, opcional (ej. 'anexo')."
    )


class CreateAccountInput(InputModel):
    client_name: str = Field(min_length=1, max_length=160, description="Nombre del deudor.")
    total_amount: float = Field(gt=0, description="Monto total de la nueva deuda.")
    client_phone: str | None = Field(
        default=None, max_length=32, description="Teléfono del deudor (E.164, ej. +58424...)."
    )
    client_document: str | None = Field(
        default=None, max_length=40, description="Cédula o RIF del deudor."
    )
    # Required, and not because the model should be nagged into it: the
    # Amigable Cobro API rejects a create without it
    # (``{'due_date': ['The due date field is required.']}``). Declaring it
    # optional meant the tool fired, failed, and the agent then improvised a
    # date to retry with — which on 2026-08-19 produced a real account dated
    # a year in the past.
    due_date: str = Field(
        min_length=8,
        max_length=32,
        description=(
            "Fecha de vencimiento en ISO 8601 (AAAA-MM-DD). OBLIGATORIA: la "
            "plataforma rechaza la cuenta sin ella. Pídesela al admin y "
            "confírmala; nunca la deduzcas."
        ),
    )
    force: bool = Field(
        default=False,
        description=(
            "Si es false (default) y ya existe un cliente parecido (por teléfono, "
            "documento o nombre), NO crea y devuelve el posible duplicado para que "
            "el admin decida. Pon true SOLO si el admin confirmó que es otra persona."
        ),
    )


class FindClientInput(InputModel):
    name: str | None = Field(default=None, max_length=160, description="Nombre a buscar.")
    phone: str | None = Field(default=None, max_length=32, description="Teléfono a buscar.")
    document: str | None = Field(default=None, max_length=40, description="Documento a buscar.")
    max_pages: int = Field(
        default=_WALK_DEFAULT, ge=1, le=50, description="Páginas a recorrer (como mucho 40)."
    )


class FindClientOutput(OutputModel):
    found: bool
    listing_complete: bool | None = Field(
        default=None,
        description=(
            "false si el listado de Amigable puede estar incompleto: entonces no des "
            "por hecho que el cliente no existe."
        ),
    )
    matches: list[DebtRecord]


class UpdateAccountInput(InputModel):
    transaction_id: int = Field(ge=1, description="ID de la cuenta a actualizar.")
    client_name: str | None = Field(default=None, max_length=160)
    client_phone: str | None = Field(default=None, max_length=32)
    client_document: str | None = Field(default=None, max_length=40)
    total_amount: float | None = Field(default=None, gt=0)
    due_date: str | None = Field(default=None)
    status: str | None = Field(default=None, pattern="^(PENDING|PAID|OVERDUE|CANCELLED)$")


class SendRemindersInput(InputModel):
    confirm: bool = Field(
        default=False,
        description=(
            "DEBE ser true para enviar. Ponlo en true SOLO después de que el "
            "admin te pida explícitamente enviar los recordatorios y confirme. "
            "El agente nunca envía recordatorios por iniciativa propia."
        ),
    )


class ReminderRecipient(OutputModel):
    cliente: str = Field(description="Nombre del deudor al que se le encoló el recordatorio.")
    stage: str = Field(
        description="Etapa: T-3 (faltan 3 días), T0 (vence hoy) o T+7 (7 días vencido)."
    )
    monto: str = Field(description="Saldo pendiente formateado (ej. $1.668,50).")
    fecha: str = Field(description="Fecha de vencimiento (dd/mm/aaaa).")


class SendRemindersOutput(OutputModel):
    status: str = Field(
        description=(
            "ok | no_connector | no_channel | templates_not_approved | "
            "no_due_accounts | not_confirmed."
        )
    )
    queued: int = Field(description="Cantidad de recordatorios encolados en este envío.")
    deferred: int = Field(
        default=0,
        description=(
            "Recordatorios que correspondían hoy pero quedaron fuera por el tope "
            "por envío; saldrán en el barrido siguiente."
        ),
    )
    recipients: list[ReminderRecipient] = Field(
        default_factory=list, description="Detalle de los recordatorios encolados."
    )
    message: str = Field(description="Resumen legible para reportarle al admin.")


# ── spec 089: resumen oficial, indicadores y abono global ─────────────────


class PortfolioSummaryInput(InputModel):
    ranking_limit: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Cuántos deudores del ranking devolver, de mayor a menor deuda.",
    )


class RankingEntry(OutputModel):
    """Un deudor del ranking. Sin teléfono ni documento (requisito 1.3)."""

    rank: int = Field(description="Puesto en el ranking de Amigable.")
    client_name: str | None = Field(default=None, description="Nombre del deudor.")
    total_pending_debt: float = Field(description="Lo que debe hoy.")
    total_emitted: float = Field(description="Lo emitido a ese deudor.")
    total_paid: float = Field(description="Lo que ha pagado.")
    pending_accounts_count: int = Field(description="Sus cuentas pendientes.")


class PortfolioSummaryOutput(OutputModel):
    # Los totales PRIMERO (requisito 1.2): si algo recorta el JSON, recorta el ranking.
    total_pending_debt: float = Field(description="Total pendiente de la cartera.")
    pending_accounts_count: int = Field(description="Cuentas pendientes.")
    debtors_count: int = Field(description="Deudores con deuda pendiente.")
    total_emitted: float = Field(description="Total emitido (facturado), de siempre.")
    total_collected: float = Field(description="Total cobrado, de siempre.")
    collection_rate: float = Field(description="Tasa de cobro, en porcentaje (0-100).")
    ranking_returned: int = Field(description="Deudores devueltos en ``ranking``.")
    ranking_total: int = Field(description="Deudores que tiene el ranking de Amigable.")
    note: str | None = Field(default=None, description="Aviso si el ranking va recortado.")
    ranking: list[RankingEntry] = Field(description="Deudores de mayor a menor deuda.")


class CollectionKpisInput(InputModel):
    period: KpiPeriod = Field(
        description=(
            "Periodo: today, this_week, this_month, this_year o all_time. No hay "
            "otros (ni meses pasados concretos)."
        )
    )


class CollectionKpisOutput(OutputModel):
    period: KpiPeriod
    total_emitted: float = Field(description="Emitido (facturado) en el periodo.")
    total_collected: float = Field(description="Cobrado en el periodo.")
    total_pending: float = Field(
        description=(
            "Emitido menos cobrado en el periodo. NO es el pendiente de la cartera: "
            "ese sale de billing.portfolio_summary."
        )
    )
    collection_rate: float = Field(description="Tasa de cobro del periodo (0-100).")
    active_accounts: int = Field(description="Cuentas activas con estado pendiente.")
    paid_accounts: int = Field(description="Cuentas pagadas por completo.")


class _OneClient(InputModel):
    name: str | None = Field(default=None, max_length=160, description="Nombre o parte del nombre.")
    phone: str | None = Field(
        default=None, max_length=32, description="Teléfono, en cualquier formato."
    )
    document: str | None = Field(default=None, max_length=40, description="Cédula o RIF.")

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        given = [v for v in (self.name, self.phone, self.document) if v]
        if len(given) != 1:
            msg = "da exactamente uno: name, phone o document"
            raise ValueError(msg)
        return self


class ClientBalanceInput(_OneClient):
    pass


class ClientMatch(OutputModel):
    client_name: str | None = None
    client_phone: str | None = None
    client_document: str | None = None
    total_pending_debt: float = Field(description="Lo que debe hoy, según Amigable.")
    total_emitted: float = Field(description="Lo emitido a ese cliente.")
    total_paid: float = Field(description="Lo que ha pagado.")
    pending_accounts_count: int = Field(description="Sus cuentas pendientes.")


class ClientBalanceOutput(OutputModel):
    match_count: int = Field(description="Clientes que coinciden en total.")
    note: str | None = Field(default=None, description="Aviso si coinciden varios.")
    matches: list[ClientMatch] = Field(
        description="Cada cliente por separado (como mucho 20). Nunca los sumes."
    )


class RegisterGlobalPaymentInput(_OneClient):
    amount: float = Field(gt=0, description="Monto del abono.")
    payment_method: GlobalPaymentMethod = Field(
        description="CASH, TRANSFER, CARD, PAGO_MOVIL u OTHER."
    )
    payment_date: str | None = Field(
        default=None,
        min_length=8,
        max_length=32,
        description="Fecha del pago (ISO 8601). Si falta, Amigable usa la de hoy.",
    )
    notes: str | None = Field(default=None, max_length=500, description="Nota o referencia.")


class ClientCandidate(OutputModel):
    """Un cliente posible cuando el nombre coincide con varios. Sin teléfono ni documento."""

    client_name: str | None = None
    total_pending_debt: float
    pending_accounts_count: int


class AffectedAccount(OutputModel):
    id: int = Field(description="ID de la cuenta afectada.")
    amount_paid: float = Field(description="Lo que se aplicó a esa cuenta.")
    remaining_debt: float = Field(description="Lo que le queda.")
    new_status: str | None = Field(default=None, description="Su estado después del abono.")


class GlobalPaymentOutput(OutputModel):
    ok: bool = Field(description="True si Amigable aplicó el abono.")
    message: str = Field(description="Qué pasó, para contárselo al admin.")
    replayed: bool = Field(
        default=False,
        description="True si este mismo abono ya se había pedido en este turno: no se repitió.",
    )
    total_applied: float | None = Field(default=None, description="Lo que se aplicó.")
    leftover_unapplied: float | None = Field(
        default=None, description="Lo que sobró sin aplicar (el abono superaba la deuda)."
    )
    remaining_debt: float | None = Field(
        default=None, description="Lo que el cliente sigue debiendo después del abono."
    )
    candidates: list[ClientCandidate] = Field(
        default_factory=list, description="Si el nombre coincide con varios: pregunta cuál."
    )
    affected_accounts: list[AffectedAccount] = Field(
        default_factory=list, description="Cuentas pagadas o reducidas."
    )


__all__ = [
    "AddChargeInput",
    "AffectedAccount",
    "ApplyDiscountInput",
    "ClientBalanceInput",
    "ClientBalanceOutput",
    "ClientCandidate",
    "ClientMatch",
    "CollectionKpisInput",
    "CollectionKpisOutput",
    "CreateAccountInput",
    "DebtRecord",
    "FindClientInput",
    "FindClientOutput",
    "GetAccountInput",
    "GetAccountOutput",
    "GetDebtorByPhoneInput",
    "GetDebtorByPhoneOutput",
    "GetMyDebtInput",
    "GlobalPaymentMethod",
    "GlobalPaymentOutput",
    "KpiPeriod",
    "ListOverdueInput",
    "ListOverdueOutput",
    "PaymentEntry",
    "PortfolioSummaryInput",
    "PortfolioSummaryOutput",
    "RankingEntry",
    "RegisterGlobalPaymentInput",
    "RegisterPaymentInput",
    "ReminderRecipient",
    "SendRemindersInput",
    "SendRemindersOutput",
    "UpdateAccountInput",
    "UpdateStatusInput",
    "WriteResultOutput",
]

"""Consumidor de consumo — ingesta (WP-18, plataforma v2 Fase 2).

Lee ``nexus:usage`` en grupo y convierte cada lote de turno en filas de
``usage_records``. Es la otra mitad de B3: el colector (WP-17) cuenta, esto
persiste.

Decisiones:

- **Idempotencia real, no "casi"**: `ON CONFLICT (idempotency_key,
  occurred_at) DO NOTHING`. Reprocesar el stream entero — tras un
  incidente, un despliegue con la BD caída, o un operador reproduciendo
  del DLQ — no crea ni una fila más. El ``occurred_at`` viaja en el
  payload precisamente para que el reintento conserve la misma clave.
- **Inserción agrupada POR TENANT**: `usage_records` tiene RLS forzada, así
  que cada lote entra dentro de su ``tenant_scoped_session``. Un insert
  masivo mezclando tenants ni siquiera sería posible, y eso es
  deliberado — es una tabla de facturación.
- **El precio se pone aquí** (WP-19): ``cost_usd`` sale de valorar la
  cantidad contra ``model_profiles``. Lo que no se puede valorar —modelo
  fuera de catálogo, medidor sin tarifa— entra con NULL y no con 0: un
  cero se suma en cualquier panel de margen como si el evento fuese
  gratis. Ver ``metering/pricing.py`` y la migración 0071.
- **DLQ como WP-04**: una entrada envenenada (JSON roto, tenant ilegible)
  se mueve a ``nexus:usage:dlq`` con el payload íntegro y se acusa, en vez
  de bloquear el PEL para siempre. Un fallo TRANSITORIO (base caída) no
  acusa: la entrada se reintenta.

Lo que este servicio NO hace: reintentar precios, agregar por día ni
facturar. Solo mete hechos.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
import structlog
from nexus_api.core.logging_context import tenant_log_scope
from nexus_api.core.streams import xadd_capped
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models.usage_record import USAGE_LINE_BY_SOURCE
from nexus_api.metering.pricing_policy import UnweightedModel, weights_for
from nexus_api.metering.quota import (
    billable_qty_for_meter,
    priced_input_tokens,
    quota_tokens,
)
from nexus_api.services.client_ownership import OwnerChanged
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from nexus_worker.metering.budget import add_spend
from nexus_worker.metering.collector import (
    SOURCE_CHANNEL,
    SOURCE_SCHEDULE,
    SOURCE_TESTS_CLIENT,
    USAGE_SOURCES,
    USAGE_STREAM,
)
from nexus_worker.metering.pricing import (
    ModelPrice,
    get_catalog,
    get_unit_prices,
    lane_weights_from,
    price_row,
)

log = structlog.get_logger(__name__)

GROUP = "nexus-metering"
DLQ_STREAM = "nexus:usage:dlq"

# Entradas de stream leídas por vuelta. Cada entrada es un turno, así que
# esto es "turnos por lectura", no filas.
READ_BATCH = 200
# Filas por INSERT. El criterio de aceptación del plan mueve 10.000 de
# golpe y a este tamaño son 20 sentencias, no 10.000.
INSERT_CHUNK = 500
# Entregas antes de dar una entrada por envenenada (mismo criterio WP-04).
MAX_DELIVERY_ATTEMPTS = 5


async def ensure_group(redis: Redis) -> None:
    try:
        await redis.xgroup_create(USAGE_STREAM, GROUP, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def _decode(raw: dict[Any, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in raw.items():
        ks = k.decode() if isinstance(k, bytes) else str(k)
        vs = v.decode() if isinstance(v, bytes) else str(v)
        out[ks] = vs
    return out


def rows_from_entry(fields: dict[str, str]) -> tuple[uuid.UUID, list[dict[str, Any]]]:
    """Una entrada de stream → (tenant, filas listas para insertar).

    Lanza si la entrada es inservible; el llamante la manda al DLQ.
    """
    tenant_id = uuid.UUID(fields["tenant_id"])
    conversation_id = fields.get("conversation_id")
    agent_config_id = fields.get("agent_config_id")
    # Spec 030: absent on turns published before agents existed.
    agent_id = fields.get("agent_id")
    # Las entradas publicadas antes de la 0079 no llevan ``source``; son,
    # todas, tráfico de canal. Un valor DESCONOCIDO sí es un error: lo
    # rechazaría el CHECK de la tabla y tumbaría el INSERT del lote entero,
    # así que la entrada se va al DLQ ella sola y el resto del lote entra.
    source = fields.get("source") or SOURCE_CHANNEL
    if source not in USAGE_SOURCES:
        raise ValueError(f"'source' desconocido: {source!r}")
    # Spec 047 (0177): la partida de Consumo se deriva del origen al escribir.
    line = USAGE_LINE_BY_SOURCE[source]
    events = json.loads(fields["events"])
    if not isinstance(events, list):
        raise ValueError("'events' no es una lista")

    rows: list[dict[str, Any]] = []
    for event in events:
        decision = event.get("route_decision_id")
        rows.append(
            {
                "tenant_id": tenant_id,
                # El stream solo transporta texto; ``occurred_at`` tiene que
                # volver a ser datetime o asyncpg rechaza el bind. Además
                # es la clave de partición y la mitad de la clave de
                # idempotencia, así que se conserva EXACTO, sin redondeos.
                "occurred_at": datetime.fromisoformat(event["occurred_at"]),
                "meter": event["meter"],
                "quantity": event["quantity"],
                # Placeholder: C3 aplica la cuota por llamada mas abajo,
                # cuando ya estan juntos los nativos del mismo call_seq.
                "billable_qty": event["quantity"],
                "cost_usd": None,
                "provider": event.get("provider"),
                "model": event.get("model"),
                "conversation_id": uuid.UUID(conversation_id) if conversation_id else None,
                "agent_config_id": uuid.UUID(agent_config_id) if agent_config_id else None,
                "agent_id": uuid.UUID(agent_id) if agent_id else None,
                "idempotency_key": event["idempotency_key"],
                "source": source,
                # Spec 047 (requisitos 40.1 y 40.9): la tarea de la llamada y
                # la decisión del router. Las entradas de antes no las llevan.
                "task": event.get("task"),
                "route_decision_id": uuid.UUID(decision) if decision else None,
                "line": line,
            }
        )
    _apply_native_breakdown(rows)
    return tenant_id, rows


def _llm_call_key(row: dict[str, Any]) -> str:
    """Agrupa las filas nativas de UNA llamada: ``{turn}:{seq}:{meter}``."""
    key = str(row.get("idempotency_key") or "")
    meter = str(row.get("meter") or "")
    suffix = f":{meter}"
    if meter and key.endswith(suffix):
        return key[: -len(suffix)]
    return key


def _apply_native_breakdown(rows: list[dict[str, Any]]) -> None:
    """Desglose NATIVO por fila. Sin pesos: aquí todavía no se puede.

    El colector emite una fila por campo (input bruto, output, cache_read,
    cache_write). Si ``billable_qty`` copiara ``quantity`` en input, un libro que
    sume input + cache_read doble-cuenta: la aportación de input es el
    **uncached**, y la caché ya va en su propia fila.

    **Por qué esto no pondera (spec 007).** Esta función corre en
    ``rows_from_entry``, que es síncrona y no puede pedir el catálogo. Con un
    peso único global se podía hacer todo aquí; con un peso por carril y por
    modelo hace falta el catálogo, y pedirlo desde una función síncrona
    significaría abrir una sesión de base por entrada de stream. Así que se
    parte en dos: **medir aquí, ponderar en ``persist_rows``**, que ya lee el
    catálogo una vez por pasada para valorar en dólares.

    Es la misma separación que la spec 007 hace en el camino del Companion, y
    por el mismo motivo: un nativo no caduca cuando cambia un precio.

    **Spec 065: cuatro carriles.** La entrada es «prompt - lectura - escritura» y la
    escritura lleva su cantidad, también la de GPT-5.6 (el colector la lee de
    ``prompt_tokens_details.cache_write_tokens``). Un modelo sin tarifa de escritura la
    vuelve a meter en la entrada al ponderar (``_apply_lane_weights``).
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        meter = str(row.get("meter") or "")
        if meter.startswith("llm."):
            groups.setdefault(_llm_call_key(row), []).append(row)
    for group in groups.values():
        prompt, cache_read, cache_write = _call_natives(group)
        for row in group:
            meter = str(row["meter"])
            if meter == "llm.input_tokens":
                row["billable_qty"] = float(priced_input_tokens(prompt, cache_read, cache_write))
            else:
                row["billable_qty"] = float(int(row["quantity"] or 0))


def _call_natives(group: list[dict[str, Any]]) -> tuple[int, int, int]:
    """``(prompt, lectura, escritura)`` nativos de las filas de UNA llamada."""
    prompt = cache_read = cache_write = 0
    for row in group:
        if row["meter"] == "llm.input_tokens":
            prompt = int(row["quantity"] or 0)
        elif row["meter"] == "llm.cache_read":
            cache_read = int(row["quantity"] or 0)
        elif row["meter"] == "llm.cache_write":
            cache_write = int(row["quantity"] or 0)
    return prompt, cache_read, cache_write


def _apply_lane_weights(rows: list[dict[str, Any]], weights: dict[str, dict[str, Any]]) -> None:
    """Multiplica cada carril por el peso de SU modelo (spec 007, R1.3).

    Segunda mitad de ``_apply_native_breakdown``. Un modelo sin sus pesos
    deja su fila con el desglose nativo y **se registra con su motivo**: el mismo
    criterio que ``cost_usd`` NULL — una ausencia declarada es preferible a un
    número inventado que nadie vuelve a mirar. El débito, que es lo que mueve
    dinero, se omite aparte en ``_debit_channel_wallet``.

    Spec 065: con la escritura en su carril y, si el prompt de la llamada pasa el
    umbral del modelo, con los pesos del tramo.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if str(row.get("meter") or "").startswith("llm."):
            groups.setdefault(_llm_call_key(row), []).append(row)
    for group in groups.values():
        model = ""
        for row in group:
            model = str(row.get("model") or model)
        prompt, cache_read, cache_write = _call_natives(group)
        try:
            lanes = weights_for(model, weights).for_prompt(prompt)
        except UnweightedModel as exc:
            log.error("metering.unweighted_model_breakdown", model=model, error=exc)
            continue
        for row in group:
            row["billable_qty"] = billable_qty_for_meter(
                str(row["meter"]),
                row["quantity"],
                weights=lanes,
                prompt_tokens=prompt,
                cache_read=cache_read,
                cache_write=cache_write,
            )


def _apply_costs(
    rows: list[dict[str, Any]],
    catalog: dict[str, ModelPrice],
    unit_prices: dict[str, Decimal],
) -> None:
    """Pone ``cost_usd`` a cada fila, con cada token valorado una sola vez (INC-70).

    ``quantity`` de ``llm.input_tokens`` es el prompt bruto y lleva dentro lo que
    ya se paga en las filas de caché. Una fila suelta no lo sabe, así que se agrupa
    por llamada como en los dos pasos de arriba. No sirve ``billable_qty``: desde
    la spec 007 lleva el peso de la cuota, y esto son dólares. ``quantity`` no se
    toca: es lo medido, y de ahí sale el cobro (``_turn_quota``).

    Spec 065 (5.9): cada fila se valora con el prompt bruto de SU llamada, para que una
    llamada por encima del tramo del modelo cueste lo que factura el proveedor.
    """
    tokens: dict[str, dict[str, int]] = {}
    for row in rows:
        meter = str(row.get("meter") or "")
        if meter.startswith("llm."):
            tokens.setdefault(_llm_call_key(row), {})[meter] = int(row["quantity"] or 0)
    for row in rows:
        valued = row
        prompt: int | None = None
        if str(row.get("meter") or "").startswith("llm."):
            call = tokens[_llm_call_key(row)]
            prompt = call.get("llm.input_tokens", 0)
            if row["meter"] == "llm.input_tokens":
                valued = {
                    **row,
                    "quantity": priced_input_tokens(
                        call["llm.input_tokens"],
                        call.get("llm.cache_read", 0),
                        call.get("llm.cache_write", 0),
                    ),
                }
        row["cost_usd"] = price_row(valued, catalog, unit_prices, prompt_tokens=prompt)


_INSERT_SQL = sa.text(
    """
    INSERT INTO usage_records (
        tenant_id, occurred_at, meter, quantity, billable_qty, cost_usd,
        provider, model, conversation_id, agent_config_id, agent_id, idempotency_key,
        source, task, route_decision_id, line
    ) VALUES (
        :tenant_id, :occurred_at, :meter, :quantity, :billable_qty, :cost_usd,
        :provider, :model, :conversation_id, :agent_config_id, :agent_id, :idempotency_key,
        :source, :task, :route_decision_id, :line
    )
    ON CONFLICT (idempotency_key, occurred_at) DO NOTHING
    """
)


def _turn_quota(rows: list[dict[str, Any]], weights: dict[str, Any]) -> dict[str, int]:
    """turn_id -> quota_tokens() C3, agrupando por llamada.

    ``weights`` es el mapa ``model_id -> {carril: peso}`` del catálogo cacheado
    (spec 007, R1.2). Se agrupa por llamada porque los pesos son del MODELO, y
    una misma tarea puede encadenar llamadas a cerebros distintos: ponderar el
    turno entero con un solo juego de pesos cobraría mal la mitad.

    Spec 065: la escritura en caché tiene su carril, y el tramo de precio (Haiku 5.5
    por encima de 100.000 tokens) se decide con el prompt de cada llamada.
    """
    calls: dict[str, dict[str, Any]] = {}
    for row in rows:
        meter = str(row.get("meter") or "")
        if not meter.startswith("llm."):
            continue
        call = _llm_call_key(row)
        g = calls.setdefault(call, {"prompt": 0, "cache": 0, "write": 0, "output": 0, "model": ""})
        g["model"] = row.get("model") or g["model"]
        qty = int(row.get("quantity") or 0)
        if meter == "llm.input_tokens":
            g["prompt"] = qty
        elif meter == "llm.cache_read":
            g["cache"] = qty
        elif meter == "llm.cache_write":
            g["write"] = qty
        elif meter == "llm.output_tokens":
            g["output"] = qty
    turns: dict[str, int] = {}
    for call, g in calls.items():
        turn = call.rsplit(":", 1)[0] if ":" in call else call
        try:
            lanes = weights_for(str(g["model"]), weights).for_prompt(int(g["prompt"]))
        except UnweightedModel as exc:
            # Medido y sin debitar, con su motivo. El mismo criterio que
            # ``cost_usd`` NULL: una ausencia declarada es preferible a un
            # número inventado que nadie vuelve a mirar.
            log.error("metering.unweighted_model", model=g["model"], error=exc)
            continue
        turns[turn] = turns.get(turn, 0) + quota_tokens(
            prompt_tokens=g["prompt"],
            cache_read=g["cache"],
            output_tokens=g["output"],
            cache_write=g["write"],
            weights=lanes,
        )
    return turns


def _by_source_and_agent(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, Any], list[dict[str, Any]]]:
    """Un lote junta las filas de un cliente, sean de lo que sean: cada una se cobra según
    su origen y a su agente, nunca según la primera (bug ``un-lote-cobra-por-su-primera-fila``)."""
    groups: dict[tuple[str, Any], list[dict[str, Any]]] = {}
    for row in rows:
        source = str(row.get("source") or SOURCE_CHANNEL)
        groups.setdefault((source, row.get("agent_id")), []).append(row)
    return groups


_Charge = Callable[[uuid.UUID, list[dict[str, Any]], Any], Awaitable[None]]


async def _debit_channel_wallet(tenant_id: uuid.UUID, rows: list[dict[str, Any]]) -> None:
    for (source, agent_id), group in _by_source_and_agent(rows).items():
        charge: _Charge
        if source == SOURCE_CHANNEL:
            charge = _debit_channel_rows
        elif source == SOURCE_TESTS_CLIENT:
            charge = _debit_tests_rows
        elif source == SOURCE_SCHEDULE:
            charge = _debit_schedule_rows
        else:
            continue
        await _charge_the_owner(charge, tenant_id, group, agent_id)


async def _charge_the_owner(
    charge: _Charge, tenant_id: uuid.UUID, rows: list[dict[str, Any]], agent_id: Any
) -> None:
    """Spec 088 (D4, 5.1): cada escritura recibe el partner resuelto como
    ``expected_partner`` y lo comprueba con el dueño de ahora, bajo bloqueo. Si
    un traslado se confirmó entre medias, lanza ``OwnerChanged`` sin escribir:
    se olvida el partner de esta pasada, se vuelve a resolver y se reintenta el
    grupo **una vez**, con lo que de él dependa (con bolsas o no, el partner al
    que se cobra).

    Repetir el grupo no cobra dos veces lo que ya se cobró antes del traslado:
    cada cobro es idempotente por su clave, y las claves son únicas en toda la
    tabla, no por partner (``uq_usage_ledger_idempotency`` en el libro;
    ``uq_client_wallet_entries_usage`` en la bolsa). Un segundo cambio sube: la
    entrada no se acusa y el stream la vuelve a entregar.
    """
    try:
        await charge(tenant_id, rows, agent_id)
    except OwnerChanged as exc:
        log.info(
            "metering.owner_changed",
            tenant_id=str(tenant_id),
            expected=str(exc.expected),
            actual=str(exc.actual) if exc.actual is not None else None,
        )
        _forget_partner(tenant_id)
        await charge(tenant_id, rows, agent_id)


async def _debit_schedule_rows(
    tenant_id: uuid.UUID, rows: list[dict[str, Any]], agent_id: Any
) -> None:
    """Spec 082 (requisito 9.1): una ejecución de rutina, a cargo de la bolsa del
    cliente y en su propia partida. Como las pruebas a su cargo, si falta el
    partner o el catálogo la entrada no se acusa y se reintenta: el cobro es
    idempotente por su referencia, así que una ejecución no se queda sin cobrar
    en silencio."""
    partner_id = await _partner_for(tenant_id)
    if partner_id is None:
        raise RuntimeError(f"schedule run without a partner: tenant {tenant_id}")
    from nexus_api.services.wallet.schedules import charge_schedule

    weights = lane_weights_from(await get_catalog())
    if not weights:
        raise RuntimeError("schedule run without a catalog to price it")
    for turn, qty in _turn_quota(rows, weights).items():
        if qty <= 0:
            continue
        await charge_schedule(
            partner_id=partner_id,
            tenant_id=tenant_id,
            agent_id=uuid.UUID(str(agent_id)) if agent_id else None,
            amount_usd=qty,
            usage_ref=f"{SOURCE_SCHEDULE}:{turn}",
            expected_partner=partner_id,
        )


async def _debit_tests_rows(
    tenant_id: uuid.UUID, rows: list[dict[str, Any]], agent_id: Any
) -> None:
    """Requisito 68: una pasada a cargo de la bolsa, una entrada por pasada. Si falla, la
    entrada se reintenta (el cobro es idempotente por su referencia)."""
    # Sin partner o sin catálogo no se acusa la entrada: se reintenta, y el cobro es
    # idempotente. Una pasada que pidió la bolsa no se queda sin cobrar en silencio.
    partner_id = await _partner_for(tenant_id)
    if partner_id is None:
        raise RuntimeError(f"bag pass without a partner: tenant {tenant_id}")
    from nexus_api.services.wallet.turns import charge_tests

    weights = lane_weights_from(await get_catalog())
    if not weights:
        raise RuntimeError("bag pass without a catalog to price it")
    for turn, qty in _turn_quota(rows, weights).items():
        if qty <= 0:
            continue
        await charge_tests(
            partner_id=partner_id,
            tenant_id=tenant_id,
            agent_id=uuid.UUID(str(agent_id)) if agent_id else None,
            amount_usd=qty,
            usage_ref=f"{SOURCE_TESTS_CLIENT}:{turn}",
            expected_partner=partner_id,
        )


async def _debit_channel_rows(
    tenant_id: uuid.UUID, rows: list[dict[str, Any]], agent_id: Any
) -> None:
    partner_id = await _partner_for(tenant_id)
    if partner_id is None:
        return
    from nexus_api.metering.wallet import debit_wallet, is_unlimited, record_absorbed

    # R3.4 se aplica al camino de **servir** un turno, no al de asentarlo: aquí
    # el turno ya ocurrió y el modelo ya se pagó, así que negarse no impide
    # nada — solo dejaría de cobrarlo en silencio. Un modelo sin peso se
    # registra como error y su turno se omite del débito; queda medido en
    # ``usage_records``, que es la verdad contable, y la diferencia es visible.
    #
    # El catálogo se pide solo si hay algo que debitar: pedirlo siempre abría
    # una sesión de base en caminos que no la necesitan.
    weights: dict[str, Any] = {}
    if any(str(r.get("meter") or "").startswith("llm.") for r in rows):
        try:
            weights = lane_weights_from(await get_catalog())
        except Exception as exc:  # pragma: no cover - defensivo
            log.warning("metering.catalog_unavailable_for_weights", error=exc)
            return
    # Owner, 2026-10-20: a client with unlimited consumption is measured the
    # same and written as ``absorbed`` — Auphere covers it; the partner's
    # balance and the client's cap do not move. Unreadable → raise and retry,
    # never a guess about who pays.
    unlimited = await is_unlimited(tenant_id)
    # Spec 047 (D25): con bolsas, el turno lo paga la bolsa del cliente (con el
    # cambio del día); la cuenta del partner ya apartó ese dinero al asignar.
    from nexus_api.services.wallet.turns import bags_on, charge_turn

    with_bags = not unlimited and await bags_on(partner_id)
    for turn, qty in _turn_quota(rows, weights).items():
        if qty <= 0:
            continue
        key = f"channel:{turn}"
        if with_bags:
            await charge_turn(
                partner_id=partner_id,
                tenant_id=tenant_id,
                agent_id=uuid.UUID(str(agent_id)) if agent_id else None,
                amount_usd=qty,
                usage_ref=key,
                expected_partner=partner_id,
            )
            continue
        if unlimited:
            await record_absorbed(
                partner_id=partner_id,
                tenant_id=tenant_id,
                qty=qty,
                idempotency_key=key,
                agent_id=agent_id,
                expected_partner=partner_id,
            )
            continue
        try:
            await debit_wallet(
                partner_id=partner_id,
                tenant_id=tenant_id,
                qty=qty,
                idempotency_key=key,
                # Spec 004, R5.2: el consumo de un cliente final sale de los
                # créditos COMPRADOS del partner, nunca del pool incluido. El
                # pool es de la aplicación —teammates y Companion—; sin este
                # argumento, un cliente con un día movido deja al partner sin
                # poder usar la aplicación que paga.
                allow_included=False,
                agent_id=agent_id,
                expected_partner=partner_id,
            )
        except OwnerChanged:
            # Spec 088 (D4): not a failure; ``_charge_the_owner`` retries.
            raise
        except Exception as exc:
            # Spec 033 (R4.1): a failed debit is NOT swallowed. Raising keeps
            # the stream entry pending: it is retried (the debit is idempotent
            # by ``channel:{turn}``, the usage rows by their own key) and after
            # MAX_DELIVERY_ATTEMPTS it goes to the DLQ with the error. Until
            # 2026-10 it was logged and acknowledged — a turn served and
            # never charged.
            log.error(
                "metering.wallet_debit_failed",
                tenant_id=str(tenant_id),
                turn=turn,
                error=exc,
            )
            raise
        # El tope POR CLIENTE (``partner_allocations.remaining``) lo baja el
        # propio ``debit_wallet`` al recibir ``tenant_id``: por lo que de
        # verdad cobró y en la misma transacción que el saldo del partner.
        #
        # Hasta el 2026-10-10 aquí había una segunda llamada,
        # ``debit_allocation``, añadida el 2026-09-02 creyendo que el tope no
        # bajaba nunca. Lo bajaba dos veces: el cliente se quedaba mudo a mitad
        # de su tope, sin cobro también bajaba (gasto fantasma) y su asiento
        # ``…:allocation`` inflaba el gasto de los informes. Bug
        # ``doble-cobro-del-tope``; lo fija
        # ``apps/api/tests/integration/test_channel_debit_once.py``.


async def persist_rows(rows_by_tenant: dict[uuid.UUID, list[dict[str, Any]]]) -> int:
    """Inserta agrupando por tenant. Devuelve filas ENVIADAS (no insertadas:
    las que chocan con la clave de idempotencia se descartan en la base).

    Valora justo antes de insertar (WP-19). El catálogo se lee una vez por
    pasada, no por fila: son decenas de filas que cambian casi nunca.
    Que la valoración falle no puede impedir la ingesta — la cantidad
    medida es el dato irrecuperable, el precio siempre se puede volver a
    calcular sobre las filas con ``cost_usd IS NULL``.

    El partner de cada cliente se lee una vez por pasada y se olvida al
    terminarla (spec 088, D4): un traslado lo ve la pasada siguiente, y el
    cobro que se cruce con él lo detecta ``expected_partner``.
    """
    with _one_pass():
        return await _persist(rows_by_tenant)


async def _persist(rows_by_tenant: dict[uuid.UUID, list[dict[str, Any]]]) -> int:
    sm = get_sessionmaker()
    sent = 0
    try:
        catalog = await get_catalog()
        unit_prices = await get_unit_prices()
    except Exception as exc:  # pragma: no cover - get_catalog ya traga lo suyo
        log.warning("metering.pricing_unavailable", error=exc)
        catalog, unit_prices = {}, {}

    for tenant_id, rows in rows_by_tenant.items():
        if not rows:
            continue
        # Spec 096 (2.1): el negocio de sus filas, en toda línea que dejen; la
        # del lote, al final, no es de ninguno.
        with tenant_log_scope(tenant_id):
            sent += await _persist_tenant(sm, tenant_id, rows, catalog, unit_prices)
    return sent


async def _persist_tenant(
    sm: Any,
    tenant_id: uuid.UUID,
    rows: list[dict[str, Any]],
    catalog: Any,
    unit_prices: Any,
) -> int:
    """Las filas de un negocio: valorarlas, insertarlas y cobrarlas. Devuelve
    cuántas envió."""
    sent = 0
    for row in rows:
        # Spec 047 (0177): toda fila sale con su partida, también la que
        # no viene de ``rows_from_entry``; tarea y decisión, si las hubo.
        row.setdefault("task", None)
        row.setdefault("route_decision_id", None)
        row.setdefault("line", USAGE_LINE_BY_SOURCE.get(str(row.get("source") or "")))
    if catalog:
        # Spec 007: la segunda mitad del desglose. El catálogo ya está
        # leído para valorar en dólares, así que ponderar aquí no cuesta
        # ninguna consulta nueva.
        _apply_lane_weights(rows, lane_weights_from(catalog))
    if catalog or unit_prices:
        _apply_costs(rows, catalog, unit_prices)
        # WP-20 — el contador de presupuesto se alimenta AQUÍ, con el
        # precio ya calculado. Va unos segundos por detrás del gasto
        # real (el metering es asíncrono) y es un compromiso asumido:
        # consultarlo en el camino crítico tiene que costar una
        # lectura de Redis, no un agregado sobre ``usage_records``.
        await _bump_budget(tenant_id, rows)
    async with sm() as session, tenant_scoped_session(session, tenant_id):
        for start in range(0, len(rows), INSERT_CHUNK):
            chunk = rows[start : start + INSERT_CHUNK]
            await session.execute(_INSERT_SQL, chunk)
            sent += len(chunk)
    await _debit_channel_wallet(tenant_id, rows)
    await _record_build_line(tenant_id, rows)
    return sent


async def _record_build_line(tenant_id: uuid.UUID, rows: list[dict[str, Any]]) -> None:
    """Spec 047 (46.5, D29): lo de la partida «Construcción y pruebas», a precio
    (coste por 2,2, en cien milésimas), suma a la del partner del mes. La paga
    Auphere; la partida solo frena al llegar al tope. Nunca rompe la ingesta."""
    cost = sum(Decimal(str(r.get("cost_usd") or 0)) for r in rows if r.get("line") == "build")
    if cost <= 0:
        return
    partner_id = await _partner_for(tenant_id)
    if partner_id is None:
        return
    from nexus_api.core.partner_context import apply_partner_to_session
    from nexus_api.services import console_notifications
    from nexus_api.services.wallet import build_budget

    amount = int(cost * Decimal("2.2") * 100_000)
    try:
        async with get_sessionmaker()() as session, session.begin():
            await apply_partner_to_session(session, partner_id)
            notices = await build_budget.record(session, partner_id, amount)
    except Exception as exc:
        log.warning("metering.build_budget_failed", tenant_id=str(tenant_id), error=exc)
        return
    # Spec 071 (2.4): la partida es del partner, no del cliente cuyo uso cruzó el
    # umbral: el aviso va sin ``external_client_ref``.
    for kind in notices:
        try:
            await console_notifications.emit_detached(
                partner_id=partner_id,
                kind=kind,
                severity="warning" if kind.endswith("warning") else "critical",
                data={"line": "build"},
                dedupe_key=f"{kind}:{partner_id}:{datetime.now(UTC).strftime('%Y-%m')}",
            )
        except Exception as exc:
            log.warning("metering.build_notice_failed", kind=kind, error_kind=type(exc).__name__)


# El vínculo más antiguo, en el mismo orden que ``client_ownership.owner_of``:
# con un cliente de dos vínculos de antes de la 0248, los dos dicen lo mismo y
# ``expected_partner`` no rechaza cada cobro.
_PARTNER_SQL = sa.text(
    "SELECT partner_id FROM partner_tenants WHERE tenant_id = :t "
    "ORDER BY created_at, partner_id LIMIT 1"
)
#: Spec 088 (D4): el partner de cada cliente, recordado solo mientras dura una
#: pasada de ``persist_rows``. Hasta la 088 era una caché del proceso sin
#: caducidad: un worker arrancado antes de un traslado seguía cobrando al
#: origen hasta reiniciarse.
_pass_partners: ContextVar[dict[uuid.UUID, uuid.UUID | None] | None] = ContextVar(
    "metering_pass_partners", default=None
)


@contextlib.contextmanager
def _one_pass() -> Iterator[None]:
    """Una pasada: lo que ``_partner_for`` resuelva dentro se recuerda hasta salir."""
    token = _pass_partners.set({})
    try:
        yield
    finally:
        _pass_partners.reset(token)


def _forget_partner(tenant_id: uuid.UUID) -> None:
    memo = _pass_partners.get()
    if memo is not None:
        memo.pop(tenant_id, None)


async def _partner_for(tenant_id: uuid.UUID) -> uuid.UUID | None:
    """El partner del cliente, o ``None``. Una lectura por cliente y pasada; fuera
    de una pasada, una por llamada."""
    memo = _pass_partners.get()
    if memo is not None and tenant_id in memo:
        return memo[tenant_id]
    try:
        sm = get_sessionmaker()
        async with sm() as session:
            found = await session.scalar(_PARTNER_SQL, {"t": str(tenant_id)})
    except Exception as exc:
        # Sin resolver el partner solo se pierde el contador agregado del
        # partner; el del tenant sigue subiendo. No se recuerda el fallo.
        log.warning("metering.partner_lookup_failed", tenant_id=str(tenant_id), error=exc)
        return None
    resolved = uuid.UUID(str(found)) if found else None
    if memo is not None:
        memo[tenant_id] = resolved
    return resolved


async def _bump_budget(tenant_id: uuid.UUID, rows: list[dict[str, Any]]) -> None:
    """Suma el coste de este lote a los contadores de tenant y partner.

    **Solo cuenta el tráfico de canal.** El contador de WP-20 existe para
    degradar o cortar el servicio cuando un tenant se pasa de gasto; si las
    pruebas del operador lo alimentasen, revisar un agente a fondo apagaría
    el grader del cliente en producción — un daño causado por quien estaba
    intentando mejorarle el servicio. Lo mismo, y con más motivo, para el
    Companion (CO-01): ese gasto es de una persona del partner operando la
    consola, no del cliente final, y hacerlo pesar sobre el presupuesto del
    cliente sería cobrarle por una conversación en la que no estuvo.

    Ambos quedan medidos en ``usage_records`` con su ``source``, que es
    donde se ven; lo que no hacen es disparar una política pensada para
    otra cosa. El filtro es por lista blanca — un ``source`` nuevo no entra
    en el presupuesto de nadie por omisión.
    """
    total = sum(
        (
            r["cost_usd"]
            for r in rows
            if r.get("cost_usd") is not None and r.get("source") == SOURCE_CHANNEL
        ),
        Decimal(0),
    )
    if total <= 0:
        return
    try:
        from nexus_api.core.redis_client import get_redis

        redis = get_redis()
        await add_spend(redis, scope="tenant", scope_id=tenant_id, amount=total)
        partner_id = await _partner_for(tenant_id)
        if partner_id is not None:
            await add_spend(redis, scope="partner", scope_id=partner_id, amount=total)
    except Exception as exc:
        log.warning("metering.budget_bump_failed", tenant_id=str(tenant_id), error=exc)


async def _dead_letter(
    redis: Redis, *, entry_id: str, fields: dict[str, str], error: str, attempts: int
) -> None:
    await xadd_capped(
        redis,
        DLQ_STREAM,
        {
            **fields,
            "dlq_source_stream": USAGE_STREAM,
            "dlq_source_entry_id": entry_id,
            "dlq_error": error[:500],
            "dlq_attempts": str(attempts),
        },
    )
    await redis.xack(USAGE_STREAM, GROUP, entry_id)
    log.error("metering.dead_lettered", entry_id=entry_id, attempts=attempts, error=error[:200])


async def _delivery_count(redis: Redis, entry_id: str) -> int:
    try:
        pending = await redis.xpending_range(
            USAGE_STREAM, GROUP, min=entry_id, max=entry_id, count=1
        )
    except Exception:
        return 1
    if not pending:
        return 1
    info = pending[0]
    count = info.get("times_delivered") if isinstance(info, dict) else None
    return int(count) if count else 1


def _entries_from_response(response: Any) -> list[tuple[str, dict[str, str]]]:
    out: list[tuple[str, dict[str, str]]] = []
    for _stream, raw_entries in response or []:
        for raw_id, raw_fields in raw_entries:
            entry_id = raw_id.decode() if isinstance(raw_id, bytes) else str(raw_id)
            out.append((entry_id, _decode(raw_fields)))
    return out


async def _read_own_pending(
    redis: Redis, consumer_name: str, count: int
) -> list[tuple[str, dict[str, str]]]:
    """Lo que esta réplica leyó y no llegó a acusar."""
    response: Any = await redis.xreadgroup(
        GROUP, consumer_name, {USAGE_STREAM: "0"}, count=count, block=None
    )
    entries = _entries_from_response(response)
    if entries:
        log.info("metering.recovered_pending", entries=len(entries))
    return entries


async def _claim_orphans(
    redis: Redis, consumer_name: str, count: int
) -> list[tuple[str, dict[str, str]]]:
    """Trabajo de una réplica que murió con entradas en la mano.

    Sin esto, matar una réplica de metering pierde su consumo en curso: en
    una tabla de facturación eso es dinero. ``min_idle_time`` alto para no
    robarle trabajo a una réplica viva que simplemente va lenta.
    """
    try:
        result: Any = await redis.xautoclaim(
            USAGE_STREAM, GROUP, consumer_name, min_idle_time=120_000, count=count
        )
    except Exception as exc:  # pragma: no cover - depende del servidor
        log.warning("metering.xautoclaim_failed", error=exc)
        return []
    # (next_cursor, entries[, deleted]) según versión del servidor.
    raw_entries = result[1] if isinstance(result, (list, tuple)) and len(result) > 1 else []
    entries: list[tuple[str, dict[str, str]]] = []
    for raw_id, raw_fields in raw_entries or []:
        entry_id = raw_id.decode() if isinstance(raw_id, bytes) else str(raw_id)
        entries.append((entry_id, _decode(raw_fields)))
    if entries:
        log.info("metering.claimed_orphans", entries=len(entries))
    return entries


async def _read_new(
    redis: Redis, consumer_name: str, count: int
) -> list[tuple[str, dict[str, str]]]:
    # El stub de redis-py tipa la respuesta como Any|int|str porque XREADGROUP
    # varía de forma según opciones; aquí siempre es [(stream, [(id, fields)])].
    response: Any = await redis.xreadgroup(
        GROUP, consumer_name, {USAGE_STREAM: ">"}, count=count, block=None
    )
    return _entries_from_response(response)


async def drain_once(redis: Redis, *, consumer_name: str, count: int = READ_BATCH) -> int:
    """Una pasada completa: recupera, reclama, lee lo nuevo, persiste y acusa.

    Tres fuentes, en este orden y no en otro:

    1. **Lo propio pendiente** (``id="0"``): entradas que esta réplica ya
       leyó pero cuya persistencia falló. Leer solo ``">"`` las dejaría en
       el PEL para siempre — "no acusar para que se reintente" solo es
       cierto si algo vuelve a leerlas. Visto en staging el 2026-08-11: la
       migración 0071 no estaba aplicada, el INSERT rebotaba y el consumo
       se quedaba atascado sin recuperación.
    2. **Lo huérfano** (``XAUTOCLAIM``): entradas de una réplica que murió
       con trabajo en la mano. En una tabla de facturación, perderlas es
       perder dinero.
    3. **Lo nuevo** (``">"``).

    Separada del bucle para que los tests (y el criterio de aceptación del
    plan) puedan ejercer exactamente una vuelta.
    """
    await ensure_group(redis)

    entries: list[tuple[str, dict[str, str]]] = []
    entries += await _read_own_pending(redis, consumer_name, count)
    entries += await _claim_orphans(redis, consumer_name, count)
    entries += await _read_new(redis, consumer_name, count)
    if not entries:
        return 0

    parsed: dict[uuid.UUID, list[dict[str, Any]]] = {}
    ok_ids: list[str] = []
    for entry_id, fields in entries:
        try:
            tenant_id, rows = rows_from_entry(fields)
        except Exception as exc:
            # Payload inservible: reprocesarlo nunca va a funcionar.
            attempts = await _delivery_count(redis, entry_id)
            await _dead_letter(
                redis, entry_id=entry_id, fields=fields, error=str(exc), attempts=attempts
            )
            continue
        parsed.setdefault(tenant_id, []).extend(rows)
        ok_ids.append(entry_id)

    if not ok_ids:
        return 0

    # Persistir ANTES de acusar: si la base falla, las entradas siguen en
    # el PEL y se reintentan. Acusar primero perdería facturación.
    try:
        sent = await persist_rows(parsed)
    except Exception as exc:
        log.error("metering.persist_failed", entries=len(ok_ids), error=exc)
        for entry_id in ok_ids:
            attempts = await _delivery_count(redis, entry_id)
            if attempts >= MAX_DELIVERY_ATTEMPTS:
                await _dead_letter(
                    redis,
                    entry_id=entry_id,
                    fields={"tenant_id": "?"},
                    error=f"persist failed {attempts}x: {exc}",
                    attempts=attempts,
                )
        return 0

    await redis.xack(USAGE_STREAM, GROUP, *ok_ids)
    log.info("metering.ingested", entries=len(ok_ids), rows=sent, tenants=len(parsed))
    return len(ok_ids)


async def run_metering_consumer(
    redis: Redis,
    *,
    stop: asyncio.Event,
    consumer_name: str,
    block_ms: int = 5_000,
) -> None:
    """Bucle del servicio. Sale cuando ``stop`` se activa."""
    await ensure_group(redis)
    log.info("metering.consumer.start", stream=USAGE_STREAM, group=GROUP)
    while not stop.is_set():
        try:
            processed = await drain_once(redis, consumer_name=consumer_name)
            if processed == 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=block_ms / 1000)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("metering.consumer.tick_failed", error=exc)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=1.0)
    log.info("metering.consumer.stopped")

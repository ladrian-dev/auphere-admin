"""WP-07: the three-service split covers every task exactly once.

The dangerous failure modes of splitting a 20-task process are silent: a
task assigned to two families runs twice (duplicate sends, duplicate crons)
and a task assigned to none dies without a trace. These tests pin the
name-contract and that the factories actually produce it.
"""

from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace

import pytest

from nexus_worker import bootstrap
from nexus_worker.config import get_worker_settings

pytestmark = pytest.mark.asyncio

# The full task inventory of the pre-split worker (main.py at WP-06) plus
# the per-service heartbeat. If a new task is added to a family, add it
# here too — consciously.
ALL_EXPECTED = {
    "heartbeat",
    "promote-subscriber",
    "inbound-consumer",
    "stream-claimer",
    "owner-fanout-consumer",
    "outbound-dispatcher",
    "owner-outbox-dispatcher",
    # Spec 031: los avisos al teléfono. En los tres sitios: ``_spawn``,
    # ``EGRESS_TASK_NAMES`` y aquí.
    "push-dispatcher",
    # Spec 076: los eventos de conversión a Meta. En ``_spawn``,
    # ``EGRESS_TASK_NAMES`` y aquí.
    "conversion-events-dispatcher",
    "operator-alerter",
    "grade-consumer",
    "platform-watcher",
    "reminder-cron",
    "cobranza-reminder-cron",
    "agent-sales-poll-cron",
    "partner-receipt-cron",
    # Spec 041: recarga automática y cobro del pospago el día 1.
    "partner-charges-cron",
    # Spec 077: la membresía de los clientes.
    "service-memberships-cron",
    "wallet-renewal-cron",
    # Spec 005: la caducidad del crédito comprado tras una baja.
    "expire-credit-cron",
    # Spec 006: barre las solicitudes de alta que nadie llegó a usar. Va aquí
    # ADEMÁS de en ``bootstrap``, y ese "además" es lo que se olvidó las dos
    # veces que se abortó un despliegue.
    "expire-signups-cron",
    # Spec 005 · T116: aplica el aviso del proveedor —nivel, crédito, escalera—.
    # Faltaba aquí, y era el único sitio donde se habría notado: el webhook
    # encolaba en ``nexus:billing:events`` y no había familia que lo leyera. Es
    # literalmente «a task assigned to none dies without a trace» de la cabecera
    # de este fichero, con el camino del dinero dentro.
    "billing-event-consumer",
    # Spec 047 (D43): los trabajos largos. En ``RUNNER_TASK_NAMES``, su
    # ``_spawn`` en ``runner_tasks`` y aquí.
    "jobs-consumer",
    # Spec 047 (T110): los tres consumidores de coexistencia, en la familia runner.
    "meta-echoes-consumer",
    "meta-history-consumer",
    "meta-state-sync-consumer",
    "isolation-event-drainer",
    "cost-rollup-cron",
    "isolation-watcher",
    "whatsapp-health-cron",
    "tiktok-token-refresh-cron",
    "meta-social-cron",
    "continuous-eval-cron",
    "memory-versions-retention-cron",
    "owner-consultation-timeout-sweep",
    "owner-fanout-sweep",
    "connector-reconcile-cron",
    # WP-13
    "partition-maintenance-cron",
    "checkpoint-retention-cron",
    # WP-29
    "data-retention-cron",
    "usage-alerts-cron",
    "workflow-pack-cron",
    # Spec 003
    "teammate-task-expiry-cron",
    # Spec 087: los tickets. En ``SCHEDULER_TASK_NAMES``, su ``_spawn`` y aquí.
    "support-ticket-lifecycle",
    # Spec 043 (Reservas): confirmaciones, liberar, terminar, caducar; el
    # avance de las ofertas de la lista; los avisos al cliente final. En los
    # tres sitios: ``SCHEDULER_TASK_NAMES``, ``_spawn`` y aquí.
    "reservations-cron",
    "reservation-offers-cron",
    "reservation-outbox-cron",
    "reservation-calendar-cron",
    # Spec 043, requisito 15: las seis plantillas de WhatsApp de Reservas, que
    # se piden solas a Meta cada 15 min. En ``SCHEDULER_TASK_NAMES``, ``_spawn``
    # y aquí.
    "reservation-templates-cron",
    # Spec 076 (requisito 1.7): el clic del anuncio pierde su identificador a los
    # 90 días. En ``SCHEDULER_TASK_NAMES``, ``_spawn`` y aquí.
    "ad-referral-retention-cron",
    # Spec 064 (requisito 5): el cierre por inactividad de la Bandeja, cada 5 min.
    # En ``SCHEDULER_TASK_NAMES``, ``_spawn`` y aquí.
    "inbox-autoclose-cron",
    # Spec 047 (T037): la conciliación diaria con Meta.
    "meta-reconciliation-cron",
    # Spec 047 (T149): retiradas, cambios de precio y «No disponible» del catálogo.
    "model-lifecycle-cron",
    # Spec 047 (T156, T157): el cambio del BCE, el relleno, los avisos y el cuadre.
    "fx-rates-cron",
    "bag-refill-cron",
    "bag-alerts-cron",
    "ledger-reconciliation-cron",
    # Spec 082 (requisitos 3.2 y 3.8): el barrido que dispara las rutinas
    # vencidas, cada 30 s. En ``SCHEDULER_TASK_NAMES``, ``_spawn`` y aquí.
    "schedule-dispatch-cron",
    # Spec 071 (2.3): cada hora, los avisos de condición que ya no pasan se resuelven.
    "attention-resolve-cron",
    # Spec 047, 51.7 (enmienda del 2026-11-10): las sugerencias semanales ya no
    # arrancan. Ver ``test_the_weekly_suggestions_do_not_start``.
}

#: La pasada semanal de sugerencias (spec 047, T174), retirada por el owner el 2026-11-10.
RETIRED = "weekly-suggestions-cron"


def test_families_are_disjoint_and_complete() -> None:
    overlap_rs = bootstrap.RUNNER_TASK_NAMES & bootstrap.SCHEDULER_TASK_NAMES
    overlap_re = bootstrap.RUNNER_TASK_NAMES & bootstrap.EGRESS_TASK_NAMES
    overlap_se = bootstrap.SCHEDULER_TASK_NAMES & bootstrap.EGRESS_TASK_NAMES
    # Heartbeat is per-process by design; nothing else may repeat.
    assert overlap_rs == {"heartbeat"}
    assert overlap_re == {"heartbeat"}
    assert overlap_se == {"heartbeat"}
    union = (
        bootstrap.RUNNER_TASK_NAMES | bootstrap.SCHEDULER_TASK_NAMES | bootstrap.EGRESS_TASK_NAMES
    )
    assert union == ALL_EXPECTED


def _dummy_ctx() -> SimpleNamespace:
    return SimpleNamespace(
        service_name="nexus-test",
        worker_settings=get_worker_settings(),
        redis=object(),
        stop=asyncio.Event(),
        loader=object(),
        channel_adapters={},
        meta_client=object(),
        outcome_grader=None,
    )


async def _names_of(tasks: list[asyncio.Task]) -> set[str]:
    names = {t.get_name() for t in tasks}
    for t in tasks:
        t.cancel()
    with contextlib.suppress(Exception):
        await asyncio.gather(*tasks, return_exceptions=True)
    return names


async def test_factories_produce_the_contract() -> None:
    ctx = _dummy_ctx()
    assert await _names_of(bootstrap.runner_tasks(ctx, pipeline=None)) == set(
        bootstrap.RUNNER_TASK_NAMES
    )
    assert await _names_of(bootstrap.scheduler_tasks(ctx)) == set(bootstrap.SCHEDULER_TASK_NAMES)
    assert await _names_of(bootstrap.egress_tasks(ctx)) == set(bootstrap.EGRESS_TASK_NAMES)


async def test_the_weekly_suggestions_do_not_start() -> None:
    """Spec 047, 51.7: ningún servicio arranca la pasada semanal ni la declara.

    El owner las retiró el 2026-11-10: el agente debe mejorarse solo, no avisar
    al partner. El módulo se queda para la spec que lo rehaga; arrancarlo, no.
    """
    declared = (
        bootstrap.RUNNER_TASK_NAMES | bootstrap.SCHEDULER_TASK_NAMES | bootstrap.EGRESS_TASK_NAMES
    )
    assert RETIRED not in declared
    ctx = _dummy_ctx()
    started = await _names_of(
        bootstrap.runner_tasks(ctx, pipeline=None)
        + bootstrap.scheduler_tasks(ctx, heartbeat=False)
        + bootstrap.egress_tasks(ctx, heartbeat=False)
    )
    assert RETIRED not in started


async def test_combined_families_have_one_heartbeat() -> None:
    ctx = _dummy_ctx()
    tasks = (
        bootstrap.runner_tasks(ctx, pipeline=None)
        + bootstrap.scheduler_tasks(ctx, heartbeat=False)
        + bootstrap.egress_tasks(ctx, heartbeat=False)
    )
    names = [t.get_name() for t in tasks]
    assert names.count("heartbeat") == 1
    for t in tasks:
        t.cancel()
    with contextlib.suppress(Exception):
        await asyncio.gather(*tasks, return_exceptions=True)


def test_agendapro_left_the_worker() -> None:
    """Spec 048 (requisito 1.3): no AgendaPro process group, no async booking
    and no no-show scraping — neither in the name contract nor in the
    context the three services share."""
    import dataclasses

    gone = {"no-show-scrape-cron", "async-booking-cron"}
    every = (
        bootstrap.RUNNER_TASK_NAMES | bootstrap.SCHEDULER_TASK_NAMES | bootstrap.EGRESS_TASK_NAMES
    )
    assert not every & gone
    fields = {f.name for f in dataclasses.fields(bootstrap.WorkerContext)}
    assert "agendapro_public_pool" not in fields


def test_there_is_no_weekly_reread() -> None:
    """Spec 047, enmienda del 2026-10-29 (requisito 59.6, D48): sources are read
    again when they change, never on a weekly cron — neither in the name contract
    nor as a module someone could wire back."""
    import importlib.util

    every = (
        bootstrap.RUNNER_TASK_NAMES | bootstrap.SCHEDULER_TASK_NAMES | bootstrap.EGRESS_TASK_NAMES
    )
    assert "source-reread-cron" not in every
    assert importlib.util.find_spec("nexus_worker.streams.source_reread_cron") is None

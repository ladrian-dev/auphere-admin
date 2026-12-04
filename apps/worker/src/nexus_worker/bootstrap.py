"""Shared worker construction (WP-07, plataforma v2 Fase 1).

One process used to run all 21+ tasks; scaling any of them meant scaling all
of them (and duplicating crons — V5). This module extracts the construction
that every worker service shares, and groups the tasks into the three
families of the v2 service map (§2 of the plan):

- **runner**   — horizontally scalable, no locks: inbound consumer, stream
  claimer, owner-fanout consumer, promote subscriber (pub/sub — every
  replica must receive it: it is cache invalidation).
- **egress**   — scalable via ``SKIP LOCKED``: outbound dispatcher, owner
  outbox dispatcher.
- **scheduler**— the crons and sweeps. Runs as a singleton (WP-08 adds
  advisory locks so a second replica during rollout is harmless).

``entrypoints/{runner,scheduler,egress}.py`` each start one family;
``main.py`` keeps the all-in-one shape for local dev and as the instant
rollback path (returning to a single service is a startCommand change).
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import structlog
from nexus_api.config import Settings as NexusSettings
from nexus_api.config import get_settings
from nexus_api.core.metrics import isolation_event_drainer
from nexus_api.core.otel_metrics import ensure_queue_gauges, install_metrics
from nexus_api.core.redis_client import get_redis
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Channel
from nexus_channels.base import ChannelCapabilityError
from nexus_channels.meta_social import (
    PROVIDER_INSTAGRAM,
    PROVIDER_MESSENGER,
    URL_MEDIA_PREFIX,
    MetaSocialChannelAdapter,
    MetaSocialClient,
    SendContext,
)
from nexus_channels.meta_social.credentials import SocialCredentialsRepository
from nexus_channels.tiktok_bm import TikTokChannelAdapter, TikTokClient
from nexus_channels.tiktok_bm.credentials import TikTokCredentialsRepository
from nexus_channels.whatsapp_meta import MetaChannelAdapter, MetaClient
from nexus_channels.whatsapp_meta.credentials import resolve_send_credentials

from nexus_worker.billing.expire_credit_cron import run_expire_credit_cron
from nexus_worker.billing.process_event import run_billing_event_consumer
from nexus_worker.config import WorkerSettings, get_api_settings, get_worker_settings
from nexus_worker.conversions.dispatcher import run_conversion_dispatcher
from nexus_worker.guardrails import OutcomeGrader
from nexus_worker.health import models_payload, run_heartbeat
from nexus_worker.jobs import run_jobs_consumer
from nexus_worker.observability import init_langfuse
from nexus_worker.observability import shutdown as langfuse_shutdown
from nexus_worker.observability.otel import install_worker_tracing
from nexus_worker.push.dispatcher import run_push_dispatcher
from nexus_worker.runtime.agent_loader import AgentLoader
from nexus_worker.runtime.checkpointer import postgres_checkpointer
from nexus_worker.runtime.llm import LiteLLMProvider, build_default_router
from nexus_worker.runtime.pipeline import build_pipeline
from nexus_worker.runtime.promote_subscriber import run_promote_subscriber
from nexus_worker.signup.expire_signups_cron import run_expire_signups_cron
from nexus_worker.streams.ad_referral_retention_cron import run_ad_referral_retention_cron
from nexus_worker.streams.agent_sales_poll_cron import run_agent_sales_poll_cron
from nexus_worker.streams.checkpoint_retention_cron import run_checkpoint_retention_cron
from nexus_worker.streams.claimer import run_stream_claimer
from nexus_worker.streams.cobranza_reminder_cron import run_cobranza_reminder_cron
from nexus_worker.streams.connector_reconcile_cron import run_connector_reconcile_cron
from nexus_worker.streams.consumer import run_inbound_consumer
from nexus_worker.streams.continuous_eval_cron import run_continuous_eval_cron
from nexus_worker.streams.cost_rollup_cron import run_cost_rollup_cron
from nexus_worker.streams.data_retention_cron import run_data_retention_cron
from nexus_worker.streams.grade_consumer import run_grade_consumer
from nexus_worker.streams.inbox_autoclose_cron import run_inbox_autoclose_cron
from nexus_worker.streams.isolation_watcher import run_isolation_watcher
from nexus_worker.streams.memory_versions_retention import (
    run_memory_versions_retention_cron,
)
from nexus_worker.streams.meta_echoes_consumer import run_meta_echoes_consumer
from nexus_worker.streams.meta_history_consumer import run_meta_history_consumer
from nexus_worker.streams.meta_reconciliation_cron import run_meta_reconciliation_cron
from nexus_worker.streams.meta_social_cron import run_meta_social_cron
from nexus_worker.streams.meta_state_sync_consumer import run_meta_state_sync_consumer
from nexus_worker.streams.model_lifecycle_cron import run_model_lifecycle_cron
from nexus_worker.streams.operator_alerts import run_operator_alerter
from nexus_worker.streams.outbound import run_outbound_dispatcher
from nexus_worker.streams.owner_consultation_timeout_cron import (
    run_owner_consultation_timeout_sweep,
)
from nexus_worker.streams.owner_fanout import run_owner_fanout_consumer
from nexus_worker.streams.owner_fanout_sweep import run_owner_fanout_sweep
from nexus_worker.streams.owner_outbox import run_owner_outbox_dispatcher
from nexus_worker.streams.partition_maintenance_cron import run_partition_maintenance_cron
from nexus_worker.streams.partner_charges_cron import run_partner_charges_cron
from nexus_worker.streams.partner_receipt_cron import run_partner_receipt_cron
from nexus_worker.streams.platform_watcher import run_platform_watcher
from nexus_worker.streams.reminder_cron import run_reminder_cron
from nexus_worker.streams.reservation_calendar_cron import run_reservation_calendar_cron
from nexus_worker.streams.reservation_offers_cron import run_reservation_offers_cron
from nexus_worker.streams.reservation_outbox_cron import run_reservation_outbox_cron
from nexus_worker.streams.reservation_templates_cron import run_reservation_templates_cron
from nexus_worker.streams.reservations_cron import run_reservations_cron
from nexus_worker.streams.service_memberships_cron import run_service_memberships_cron
from nexus_worker.streams.support_ticket_cron import run_support_ticket_cron
from nexus_worker.streams.teammate_task_expiry_cron import run_teammate_task_expiry_cron
from nexus_worker.streams.tiktok_token_refresh_cron import run_tiktok_token_refresh_cron
from nexus_worker.streams.usage_alerts_cron import run_usage_alerts_cron
from nexus_worker.streams.wallet_crons import (
    run_attention_resolve_cron,
    run_bag_alerts_cron,
    run_bag_refill_cron,
    run_fx_rates_cron,
    run_ledger_reconciliation_cron,
)
from nexus_worker.streams.wallet_renewal_cron import run_wallet_renewal_cron
from nexus_worker.streams.whatsapp_health_cron import run_whatsapp_health_cron
from nexus_worker.streams.workflow_pack_cron import run_workflow_pack_cron

log = structlog.get_logger(__name__)

# WP-08: advisory-lock name guarding the cron family. One lock for the whole
# family (the scheduler deploys as a singleton; per-cron sharding is a
# parameter change in run_exclusive if it is ever needed).
SCHEDULER_LEADER_LOCK = "nexus:scheduler"

# Task-name contract per family. The unit test in
# ``tests/unit/test_bootstrap_split.py`` asserts the families are disjoint
# and complete, so a new task can't silently run in two services (duplicated
# sends) or in none (silently dead).
RUNNER_TASK_NAMES = frozenset(
    {
        "heartbeat",
        "promote-subscriber",
        "inbound-consumer",
        "stream-claimer",
        "owner-fanout-consumer",
        # Spec 005 · T119: aplica el aviso del proveedor —nivel, crédito,
        # escalera—. Va aquí y no en el scheduler porque no es un cron: escala
        # en horizontal como el resto de consumidores y el grupo de Redis
        # reparte, con la restricción única de ``provider_event_id``
        # sosteniendo la idempotencia.
        "billing-event-consumer",
        # Spec 047 (research D43): los trabajos largos (leer la web, construir,
        # probar, publicar…). Consumidor de ``nexus:jobs`` que escala en
        # horizontal como los demás; reclama solo sus huérfanos.
        "jobs-consumer",
        # Spec 047 (T110): la coexistencia. El webhook deja los ecos, el
        # historial y los contactos de la app en tres streams; estos los leen.
        "meta-echoes-consumer",
        "meta-history-consumer",
        "meta-state-sync-consumer",
    }
)
EGRESS_TASK_NAMES = frozenset(
    {
        "heartbeat",
        "outbound-dispatcher",
        "owner-outbox-dispatcher",
        # Spec 031: los avisos al teléfono (APNs y FCM). Egress como los otros
        # dos: envía hacia fuera, drena un outbox y no es un cron.
        "push-dispatcher",
        # Spec 076: los eventos de conversión a Meta. Egress, como push: drena
        # una cola hacia fuera. También en ``_spawn`` y en ``ALL_EXPECTED``.
        "conversion-events-dispatcher",
    }
)
SCHEDULER_TASK_NAMES = frozenset(
    {
        "heartbeat",
        "operator-alerter",
        "grade-consumer",
        "platform-watcher",
        "reminder-cron",
        # Spec 082 (2026-12-04): el barrido que dispara las rutinas vencidas
        # (``schedule-dispatch-cron``) ya no arranca, a la vez que se apagó la
        # pantalla en main. Una rutina creada antes seguiría ejecutándose y
        # gastando de la bolsa de su cliente, y nadie podría verla ni pararla.
        # El módulo se queda; arrancarlo, no.
        "cobranza-reminder-cron",
        "agent-sales-poll-cron",
        "partner-receipt-cron",
        "partner-charges-cron",
        # Spec 077: la membresía de los clientes (cargo al saldo y relectura de
        # Stripe). También en ``_spawn`` y en ``ALL_EXPECTED``.
        "service-memberships-cron",
        "wallet-renewal-cron",
        # Spec 005: caduca el crédito comprado doce meses después de una baja.
        "expire-credit-cron",
        # Spec 006: barre las solicitudes de alta que nadie llegó a usar.
        "expire-signups-cron",
        "isolation-event-drainer",
        "cost-rollup-cron",
        "isolation-watcher",
        "whatsapp-health-cron",
        "tiktok-token-refresh-cron",
        # Spec 049: Instagram / Messenger health (resubscribe) and 30-day erasure.
        "meta-social-cron",
        "continuous-eval-cron",
        "memory-versions-retention-cron",
        "owner-consultation-timeout-sweep",
        "owner-fanout-sweep",
        "connector-reconcile-cron",
        "partition-maintenance-cron",
        "checkpoint-retention-cron",
        "data-retention-cron",
        "usage-alerts-cron",
        "workflow-pack-cron",
        # Spec 003 — cierra las tareas de teammate vencidas. Corre sin persona,
        # así que es del planificador y no del runner.
        "teammate-task-expiry-cron",
        # Spec 087 — los tickets: recordatorio, cierres automáticos y la
        # retención de las capturas. También en ``_spawn`` y en ``ALL_EXPECTED``.
        "support-ticket-lifecycle",
        # Spec 043 — Reservas: confirmaciones, liberar, terminar y caducar (60 s);
        # el avance de las ofertas de la lista (15 s); los avisos al cliente
        # final (10 s); y P3, el Google Calendar del equipo (120 s). También en
        # ``_spawn`` y en ``ALL_EXPECTED``.
        "reservations-cron",
        "reservation-offers-cron",
        "reservation-outbox-cron",
        "reservation-calendar-cron",
        # Spec 043, requisito 15 — las seis plantillas de WhatsApp de Reservas,
        # pedidas solas a la WABA de cada cliente (15 min). También en
        # ``_spawn`` y en ``ALL_EXPECTED``.
        "reservation-templates-cron",
        # Spec 064 (requisito 5) — el cierre por inactividad de la Bandeja (5 min).
        # También en ``_spawn`` y en ``ALL_EXPECTED``.
        "inbox-autoclose-cron",
        # Spec 076 (requisito 1.7) — el identificador del clic de un anuncio se
        # borra a los 90 días (una vez al día). También en ``_spawn`` y en
        # ``ALL_EXPECTED``.
        "ad-referral-retention-cron",
        # Spec 047 (T037): lo entregado por Meta frente a lo guardado, por canal
        # y día. Sin persona y una vez al día: del planificador.
        "meta-reconciliation-cron",
        # Spec 047 (T149): retiradas, cambios de precio y «No disponible» del catálogo.
        "model-lifecycle-cron",
        # Spec 047 (T156, T157): el dinero de la consola nueva.
        "fx-rates-cron",
        "bag-refill-cron",
        "bag-alerts-cron",
        "ledger-reconciliation-cron",
        # Spec 071 (2.3): cada hora, los avisos de condición que ya no pasan. También
        # en ``_spawn`` y en ``ALL_EXPECTED``.
        "attention-resolve-cron",
        # Spec 047, 51.7 (enmienda del 2026-11-10): las sugerencias semanales
        # (``weekly-suggestions-cron``) ya no arrancan. El módulo se queda.
    }
)


@dataclass
class WorkerContext:
    """Everything the task families share. Cheap to build — no I/O beyond
    lazy client construction; the Postgres checkpointer opens separately in
    ``pipeline_scope`` because only the runner needs it."""

    service_name: str
    api_settings: Any
    worker_settings: WorkerSettings
    nexus_settings: NexusSettings
    loader: AgentLoader
    router: Any
    redis: Any
    stop: asyncio.Event
    meta_client: MetaClient
    channel_adapters: dict[str, Any]
    outcome_grader: OutcomeGrader | None
    _cleanup: list[Any] = field(default_factory=list)


def build_context(service_name: str) -> WorkerContext:
    """Construct the shared context and install observability + signal
    handlers for this process. Call once per process, inside the running
    event loop."""
    api_settings = get_api_settings()
    worker_settings = get_worker_settings()
    nexus_settings = get_settings()

    # Block H: Langfuse must initialise BEFORE LiteLLM picks up the
    # ``litellm.success_callback`` hook. Noop client when keys are absent.
    init_langfuse(worker_settings)
    # WP-01/WP-05: tracing + SLI metrics, exported only when
    # NEXUS_OTEL_ENABLED + OTLP endpoint are set.
    install_worker_tracing(service_name)
    install_metrics(service_name)
    ensure_queue_gauges()

    loader = AgentLoader(max_size=worker_settings.agent_cache_size)
    # Fallback stays inside the closed Sol|Terra|Luna catalog. A miss
    # would raise before acompletion (F0). Deduped when it equals respond.
    router = build_default_router(
        classify_model=worker_settings.llm_classify_model,
        respond_model=worker_settings.llm_respond_model,
        fallback_model=worker_settings.llm_respond_model,
        use_inmemory=worker_settings.llm_use_inmemory,
    )
    redis = get_redis()
    stop = asyncio.Event()

    # Meta Cloud API adapter — stateless past construction; credentials are
    # resolved per CHANNEL inside a fresh tenant-scoped session on each send
    # so RLS is the only authority on which rows are read.
    sm = get_sessionmaker()

    async def _load_meta_credentials(
        *, tenant_id: uuid.UUID, channel_id: uuid.UUID | None = None
    ) -> tuple[str, str]:
        async with sm() as cred_session, tenant_scoped_session(cred_session, tenant_id):
            pnid, token = await resolve_send_credentials(cred_session, channel_id=channel_id)
            return (pnid, token)

    meta_client = MetaClient(
        app_secret=nexus_settings.meta_app_secret,
        require_appsecret_proof=nexus_settings.meta_require_appsecret_proof,
        version=nexus_settings.meta_graph_api_version,
    )
    meta_adapter = MetaChannelAdapter(meta_client, credentials_loader=_load_meta_credentials)

    # TikTok adapter — same shape; the ~24h token is kept alive by the
    # refresh cron (scheduler family), not by this loader.
    tiktok_client = TikTokClient(
        nexus_settings.tiktok_app_id,
        nexus_settings.tiktok_app_secret,
        base_url=nexus_settings.tiktok_api_base_url,
        api_version=nexus_settings.tiktok_api_version,
    )

    async def _load_tiktok_credentials(*, tenant_id: uuid.UUID) -> tuple[str, str]:
        async with sm() as cred_session, tenant_scoped_session(cred_session, tenant_id):
            creds = await TikTokCredentialsRepository(cred_session).get_or_raise()
            return (creds.business_id, creds.access_token)

    tiktok_adapter = TikTokChannelAdapter(
        tiktok_client, credentials_loader=_load_tiktok_credentials
    )
    # Spec 049 — Instagram and Messenger. One Graph client, two adapters; the
    # token is resolved per CHANNEL (each account / Page has its own).
    social_client = MetaSocialClient(
        nexus_settings.meta_app_secret,
        version=nexus_settings.meta_social_graph_api_version,
        require_appsecret_proof=nexus_settings.meta_require_appsecret_proof,
    )

    async def _load_social_context(*, tenant_id: uuid.UUID, channel_id: uuid.UUID) -> SendContext:
        async with sm() as cred_session, tenant_scoped_session(cred_session, tenant_id):
            channel = await cred_session.get(Channel, channel_id)
            creds = await SocialCredentialsRepository(cred_session).get(channel_id)
            if channel is None or creds is None:
                raise ChannelCapabilityError("the Instagram / Messenger channel has no credential")
            public_reply = (channel.config or {}).get("comment_public_reply")
            return SendContext(
                account_id=channel.provider_identifier,
                token=creds.send_token,
                public_comment_reply=public_reply
                if isinstance(public_reply, str) and public_reply.strip()
                else None,
            )

    instagram_adapter = MetaSocialChannelAdapter(
        social_client, provider=PROVIDER_INSTAGRAM, context_loader=_load_social_context
    )
    messenger_adapter = MetaSocialChannelAdapter(
        social_client, provider=PROVIDER_MESSENGER, context_loader=_load_social_context
    )
    channel_adapters = {
        "meta": meta_adapter,
        "tiktok": tiktok_adapter,
        PROVIDER_INSTAGRAM: instagram_adapter,
        PROVIDER_MESSENGER: messenger_adapter,
    }

    # WP-11 (D10): the runner resolves inbound media (webhook publishes only
    # the provider media id). The Meta adapter's fetch_media_bytes carries
    # the per-channel credential scoping already. Instagram / Messenger
    # attachments arrive as ``url:`` CDN links and go to their adapter.
    from nexus_worker.multimodal.media_fetch import set_media_fetcher

    async def _fetch_media(
        *, media_id: str, tenant_id: uuid.UUID, channel_id: uuid.UUID | None = None
    ) -> tuple[bytes, str | None, str | None]:
        fetched: tuple[bytes, str | None, str | None]
        if media_id.startswith(URL_MEDIA_PREFIX):
            fetched = await instagram_adapter.fetch_media_bytes(
                media_id=media_id, tenant_id=tenant_id, channel_id=channel_id
            )
        else:
            fetched = await meta_adapter.fetch_media_bytes(
                media_id=media_id, tenant_id=tenant_id, channel_id=channel_id
            )
        return fetched

    set_media_fetcher(_fetch_media)

    from nexus_worker.runtime.dispatcher import set_profile_fetcher

    set_profile_fetcher(PROVIDER_INSTAGRAM, instagram_adapter.fetch_profile)
    set_profile_fetcher(PROVIDER_MESSENGER, messenger_adapter.fetch_profile)

    # Los dos ticks azules también salen de aquí, no del webhook: el
    # handler decidía Y enviaba, y esa llamada a Meta dentro del ack hacía
    # inalcanzable el SLI de 50 ms. Este adaptador es de larga vida, así
    # que además desaparece el handshake TLS por mensaje.
    from nexus_worker.runtime.read_receipts import set_read_receipt_sender

    set_read_receipt_sender("meta", meta_adapter.mark_as_read)

    # Fase C — outcome grader, independent provider so the guardrail call
    # doesn't ride the agent's retry chain.
    outcome_grader: OutcomeGrader | None = None
    if not worker_settings.llm_use_inmemory:
        outcome_grader = OutcomeGrader(provider=LiteLLMProvider())

    def _request_stop() -> None:
        log.info("worker.signal_received_stopping", service=service_name)
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, _request_stop)

    return WorkerContext(
        service_name=service_name,
        api_settings=api_settings,
        worker_settings=worker_settings,
        nexus_settings=nexus_settings,
        loader=loader,
        router=router,
        redis=redis,
        stop=stop,
        meta_client=meta_client,
        channel_adapters=channel_adapters,
        outcome_grader=outcome_grader,
    )


@contextlib.asynccontextmanager
async def pipeline_scope(ctx: WorkerContext) -> AsyncIterator[Any]:
    """Open the Postgres checkpointer and compile the graph. Runner-only —
    egress and scheduler never touch conversational state."""
    # WP-15: el saver mantiene una conexión de sesión larga — va SIEMPRE
    # directo a Postgres, nunca a través del pooler en modo transaction.
    checkpointer_url = ctx.api_settings.database_url_direct or ctx.api_settings.database_url
    async with postgres_checkpointer(checkpointer_url) as saver:
        yield build_pipeline(
            agent_loader=ctx.loader,
            llm_router=ctx.router,
            checkpointer=saver,
            outcome_grader=ctx.outcome_grader,
        )


async def shutdown_context(ctx: WorkerContext) -> None:
    with contextlib.suppress(Exception):
        await ctx.meta_client.close()
    langfuse_shutdown()


def _spawn(name: str, coro: Any) -> asyncio.Task[None]:
    return asyncio.create_task(coro, name=name)


def _heartbeat_task(ctx: WorkerContext) -> asyncio.Task[None]:
    # Spec 059 (1.5): el latido lleva los modelos que usa este worker de verdad.
    return _spawn(
        "heartbeat",
        run_heartbeat(ctx.redis, service=ctx.service_name, stop=ctx.stop, payload=models_payload()),
    )


def runner_tasks(
    ctx: WorkerContext, pipeline: Any, *, heartbeat: bool = True
) -> list[asyncio.Task[None]]:
    ws = ctx.worker_settings
    return ([_heartbeat_task(ctx)] if heartbeat else []) + [
        # promote is pub/sub — EVERY runner replica must receive it (cache
        # invalidation), which is why it lives here and not in the scheduler.
        _spawn("promote-subscriber", run_promote_subscriber(ctx.redis, ctx.loader, stop=ctx.stop)),
        _spawn(
            "inbound-consumer",
            run_inbound_consumer(
                ctx.redis,
                pipeline,
                streams=ws.inbound_streams_list,
                group=ws.inbound_consumer_group,
                consumer_name=ws.inbound_consumer_name,
                stop=ctx.stop,
            ),
        ),
        _spawn(
            "stream-claimer",
            run_stream_claimer(
                ctx.redis,
                pipeline,
                streams=ws.inbound_streams_list,
                group=ws.inbound_consumer_group,
                consumer_name=f"{ws.inbound_consumer_name}-claimer",
                stop=ctx.stop,
            ),
        ),
        _spawn(
            "owner-fanout-consumer",
            run_owner_fanout_consumer(
                ctx.redis,
                pipeline,
                consumer_name=ws.inbound_consumer_name + ":ownerfanout",
                stop=ctx.stop,
            ),
        ),
        _spawn(
            "billing-event-consumer",
            run_billing_event_consumer(
                ctx.redis,
                consumer_name=ws.inbound_consumer_name + ":billing",
                stop=ctx.stop,
            ),
        ),
        _spawn(
            "jobs-consumer",
            run_jobs_consumer(
                ctx.redis,
                consumer_name=ws.inbound_consumer_name + ":jobs",
                stop=ctx.stop,
            ),
        ),
        _spawn(
            "meta-echoes-consumer",
            run_meta_echoes_consumer(
                ctx.redis, consumer_name=ws.inbound_consumer_name + ":echoes", stop=ctx.stop
            ),
        ),
        _spawn(
            "meta-history-consumer",
            run_meta_history_consumer(
                ctx.redis, consumer_name=ws.inbound_consumer_name + ":history", stop=ctx.stop
            ),
        ),
        _spawn(
            "meta-state-sync-consumer",
            run_meta_state_sync_consumer(
                ctx.redis, consumer_name=ws.inbound_consumer_name + ":state_sync", stop=ctx.stop
            ),
        ),
    ]


def egress_tasks(ctx: WorkerContext, *, heartbeat: bool = True) -> list[asyncio.Task[None]]:
    return ([_heartbeat_task(ctx)] if heartbeat else []) + [
        _spawn(
            "outbound-dispatcher",
            run_outbound_dispatcher(adapters=ctx.channel_adapters, stop=ctx.stop),
        ),
        _spawn(
            "owner-outbox-dispatcher",
            run_owner_outbox_dispatcher(stop=ctx.stop, meta_client=ctx.meta_client),
        ),
        _spawn("push-dispatcher", run_push_dispatcher(stop=ctx.stop)),
        # Spec 076: los resultados del agente a la API de conversiones de Meta.
        _spawn("conversion-events-dispatcher", run_conversion_dispatcher(stop=ctx.stop)),
    ]


def metering_tasks(ctx: WorkerContext, *, heartbeat: bool = True) -> list[asyncio.Task[None]]:
    """WP-18: ingesta de ``nexus:usage`` → ``usage_records``. Sin líder —
    el grupo de consumidores reparte y varias réplicas suman."""
    from nexus_worker.metering.consumer import run_metering_consumer

    return ([_heartbeat_task(ctx)] if heartbeat else []) + [
        _spawn(
            "metering-consumer",
            run_metering_consumer(
                ctx.redis,
                stop=ctx.stop,
                consumer_name=f"{ctx.worker_settings.inbound_consumer_name}:metering",
            ),
        ),
    ]


def scheduler_tasks(ctx: WorkerContext, *, heartbeat: bool = True) -> list[asyncio.Task[None]]:
    ws = ctx.worker_settings
    return ([_heartbeat_task(ctx)] if heartbeat else []) + [
        _spawn(
            "operator-alerter",
            run_operator_alerter(adapters=ctx.channel_adapters, stop=ctx.stop),
        ),
        # WP-21 — grader diferido. Va en el scheduler y NO en el runner
        # aunque el plan lo situara allí: mete llamadas de LLM y el runner
        # es el servicio cuya latencia mira el cliente. Aquí, como mucho,
        # retrasa una métrica de calidad.
        _spawn(
            "grade-consumer",
            run_grade_consumer(
                ctx.redis,
                grader=ctx.outcome_grader,
                stop=ctx.stop,
                consumer_name=f"{ws.inbound_consumer_name}:grade",
            ),
        ),
        _spawn("platform-watcher", run_platform_watcher(ctx.redis, stop=ctx.stop)),
        _spawn("reminder-cron", run_reminder_cron(stop=ctx.stop)),
        _spawn("workflow-pack-cron", run_workflow_pack_cron(stop=ctx.stop)),
        # Spec 003: las tareas de teammate que vencieron esperando (R6.1).
        _spawn("teammate-task-expiry-cron", run_teammate_task_expiry_cron(stop=ctx.stop)),
        # Spec 087: los tickets que no se quedan colgados.
        _spawn("support-ticket-lifecycle", run_support_ticket_cron(stop=ctx.stop)),
        _spawn(
            "cobranza-reminder-cron",
            run_cobranza_reminder_cron(stop=ctx.stop, redis=ctx.redis),
        ),
        # Spec 043 — Reservas (contracts/worker-y-avisos.md).
        _spawn("reservations-cron", run_reservations_cron(stop=ctx.stop)),
        _spawn("reservation-offers-cron", run_reservation_offers_cron(stop=ctx.stop)),
        _spawn("reservation-outbox-cron", run_reservation_outbox_cron(stop=ctx.stop)),
        _spawn("reservation-calendar-cron", run_reservation_calendar_cron(stop=ctx.stop)),
        _spawn("reservation-templates-cron", run_reservation_templates_cron(stop=ctx.stop)),
        # Spec 064 (requisito 5): las conversaciones sin mensajes se resuelven solas.
        _spawn("inbox-autoclose-cron", run_inbox_autoclose_cron(stop=ctx.stop, redis=ctx.redis)),
        # Spec 076 (requisito 1.7): el clic del anuncio pierde su identificador.
        _spawn("ad-referral-retention-cron", run_ad_referral_retention_cron(stop=ctx.stop)),
        _spawn("meta-reconciliation-cron", run_meta_reconciliation_cron(stop=ctx.stop)),
        _spawn("model-lifecycle-cron", run_model_lifecycle_cron(stop=ctx.stop, redis=ctx.redis)),
        _spawn("fx-rates-cron", run_fx_rates_cron(stop=ctx.stop)),
        _spawn("bag-refill-cron", run_bag_refill_cron(stop=ctx.stop)),
        _spawn("bag-alerts-cron", run_bag_alerts_cron(stop=ctx.stop)),
        _spawn("ledger-reconciliation-cron", run_ledger_reconciliation_cron(stop=ctx.stop)),
        # Spec 071 (2.3): los avisos de condición que ya no pasan se resuelven solos.
        _spawn("attention-resolve-cron", run_attention_resolve_cron(stop=ctx.stop)),
        _spawn("agent-sales-poll-cron", run_agent_sales_poll_cron(stop=ctx.stop)),
        _spawn("partner-receipt-cron", run_partner_receipt_cron(stop=ctx.stop)),
        # Spec 041: automatic recharge and the postpaid settlement on the 1st.
        _spawn("partner-charges-cron", run_partner_charges_cron(stop=ctx.stop)),
        _spawn("service-memberships-cron", run_service_memberships_cron(stop=ctx.stop)),
        _spawn("wallet-renewal-cron", run_wallet_renewal_cron(stop=ctx.stop)),
        _spawn("expire-credit-cron", run_expire_credit_cron(stop=ctx.stop)),
        _spawn("expire-signups-cron", run_expire_signups_cron(stop=ctx.stop)),
        _spawn("isolation-event-drainer", isolation_event_drainer(ctx.stop)),
        _spawn(
            "cost-rollup-cron",
            run_cost_rollup_cron(stop=ctx.stop, tick_seconds=ws.cost_rollup_tick_seconds),
        ),
        _spawn(
            "isolation-watcher",
            run_isolation_watcher(stop=ctx.stop, tick_seconds=ws.isolation_watcher_tick_seconds),
        ),
        _spawn("whatsapp-health-cron", run_whatsapp_health_cron(stop=ctx.stop)),
        _spawn("tiktok-token-refresh-cron", run_tiktok_token_refresh_cron(stop=ctx.stop)),
        _spawn("meta-social-cron", run_meta_social_cron(stop=ctx.stop, redis=ctx.redis)),
        _spawn(
            "continuous-eval-cron",
            run_continuous_eval_cron(
                stop=ctx.stop,
                enabled=ws.continuous_eval_enabled,
                tick_seconds=ws.continuous_eval_tick_seconds,
            ),
        ),
        _spawn(
            "memory-versions-retention-cron",
            run_memory_versions_retention_cron(
                stop=ctx.stop, tick_seconds=ws.memory_retention_tick_seconds
            ),
        ),
        _spawn(
            "owner-consultation-timeout-sweep",
            run_owner_consultation_timeout_sweep(stop=ctx.stop),
        ),
        _spawn("owner-fanout-sweep", run_owner_fanout_sweep(ctx.redis, stop=ctx.stop)),
        _spawn("connector-reconcile-cron", run_connector_reconcile_cron(stop=ctx.stop)),
        # WP-13: partitions ahead of the calendar + checkpoint pruning.
        _spawn("partition-maintenance-cron", run_partition_maintenance_cron(stop=ctx.stop)),
        _spawn("checkpoint-retention-cron", run_checkpoint_retention_cron(stop=ctx.stop)),
        # CP-24: partner usage caps — warns at 80 %/100 %, never cuts.
        _spawn("usage-alerts-cron", run_usage_alerts_cron(stop=ctx.stop)),
        # WP-29: retención por tipo de dato. Va en el scheduler (líder
        # único) porque suelta particiones: dos instancias compitiendo por
        # el mismo DROP no romperían nada, pero el log diría dos veces que
        # se borró algo que se borró una.
        _spawn(
            "data-retention-cron",
            run_data_retention_cron(
                stop=ctx.stop,
                media_days=ws.retention_media_days,
                message_months=ws.retention_message_months,
                usage_months=ws.retention_usage_months,
                tick_seconds=ws.retention_tick_seconds,
            ),
        ),
    ]


async def run_service(
    service_name: str,
    *,
    runner: bool = False,
    scheduler: bool = False,
    egress: bool = False,
    metering: bool = False,
) -> None:
    """Boot one worker service with the selected task families."""
    ctx = build_context(service_name)
    log.info(
        "worker.service_boot",
        service=service_name,
        runner=runner,
        scheduler=scheduler,
        egress=egress,
        metering=metering,
    )
    from nexus_api.services.email import log_delivery_mode

    log_delivery_mode(service_name)
    # One heartbeat per PROCESS, outside the leader gate: a hot-standby
    # scheduler must keep beating or the dead-worker alert pages for a
    # replica that is doing exactly its job.
    tasks: list[asyncio.Task[None]] = [_heartbeat_task(ctx)]
    try:
        if runner:
            async with pipeline_scope(ctx) as pipeline:
                tasks.extend(runner_tasks(ctx, pipeline, heartbeat=False))
                if scheduler:
                    tasks.append(_scheduler_leader_task(ctx))
                if egress:
                    tasks.extend(egress_tasks(ctx, heartbeat=False))
                if metering:
                    tasks.extend(metering_tasks(ctx, heartbeat=False))
                await asyncio.gather(*tasks)
        else:
            if scheduler:
                tasks.append(_scheduler_leader_task(ctx))
            if egress:
                tasks.extend(egress_tasks(ctx, heartbeat=False))
            if metering:
                tasks.extend(metering_tasks(ctx, heartbeat=False))
            await asyncio.gather(*tasks)
    finally:
        await shutdown_context(ctx)


def _scheduler_leader_task(ctx: WorkerContext) -> asyncio.Task[None]:
    """WP-08: the cron family only runs while holding the advisory lock —
    two scheduler replicas produce zero duplicated effects; the standby
    takes over automatically when the leader's connection dies."""
    from nexus_api.core.leader import run_exclusive

    return _spawn(
        "scheduler-leader",
        run_exclusive(
            SCHEDULER_LEADER_LOCK,
            stop=ctx.stop,
            start_tasks=lambda: scheduler_tasks(ctx, heartbeat=False),
        ),
    )

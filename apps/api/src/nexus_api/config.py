import uuid
from datetime import date
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The dev/test default Fernet key (see ``fernet_key`` below). Hoisted to a
# module constant so the production secret guard can compare against it
# without duplicating the literal.
_DEV_FERNET_KEY = "RQ8j4zYQ3W3ofSt7pUJoKxTYwhZ8JkRdJ-T_Wc1G3xs="
#: Spec 096 (criterio 1.6): la clave del seudónimo de los logs fuera de staging
#: y producción. Está en este repositorio, así que con ella el seudónimo se
#: invierte calculando el de cada teléfono posible: staging y prod no arrancan
#: con ella.
DEV_LOG_PSEUDONYM_KEY = "dev-log-pseudonym-key-change-me"
#: Los entornos que no arrancan sin una clave propia. Lista explícita, no
#: ``is_prod`` ni ``is_dev``: staging es ``is_dev``, y la tubería arranca con
#: ``ci`` y la clave de desarrollo (research R3).
_PSEUDONYM_KEY_ENVIRONMENTS = frozenset({"staging", "production", "prod"})


#: Spec 050 (3.6): when Meta stops serving each Graph version
#: (``docs/graph-api/changelog/versions``). A version not listed has more
#: than two years left; add it here when Meta publishes its date.
META_GRAPH_VERSION_EXPIRES: dict[str, date] = {
    "v21.0": date(2027, 1, 21),
    "v22.0": date(2027, 5, 20),
    "v25.0": date(2028, 7, 29),
}
#: Days before expiry the operator starts hearing about it.
META_GRAPH_VERSION_NOTICE_DAYS = 60


def graph_version_notice(version: str, today: date) -> tuple[date, int] | None:
    """``(expires_on, days_left)`` when ``version`` dies within the notice
    window (or already died), else ``None``. Pure."""
    expires = META_GRAPH_VERSION_EXPIRES.get(version)
    if expires is None:
        return None
    days_left = (expires - today).days
    return (expires, days_left) if days_left <= META_GRAPH_VERSION_NOTICE_DAYS else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "dev"
    log_level: str = "INFO"
    # Spec 096: la clave del HMAC que sustituye el identificador del cliente
    # final en los logs (``NEXUS_LOG_PSEUDONYM_KEY``, secreto
    # ``nexus/<ws>/log-pseudonym``). Ver ``_require_log_pseudonym_key``.
    log_pseudonym_key: str = DEV_LOG_PSEUDONYM_KEY

    # ── WP-01 (plataforma v2, Fase 0): OTLP export ──────────────────────────
    # Master switch for shipping traces/metrics out of the process. Endpoint,
    # headers and sampler come from the standard OTEL_* env vars
    # (OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_EXPORTER_OTLP_HEADERS,
    # OTEL_TRACES_SAMPLER=parentbased_traceidratio, OTEL_TRACES_SAMPLER_ARG).
    # Default OFF per execution rule 5 — flipped per environment.
    otel_enabled: bool = False

    # ── Spec 099 (criterios 5.4 y 10.1): métricas de la app a Datadog ───────
    # Con ``datadog_metrics`` el exportador OTLP apunta a la entrada de Datadog
    # EU1 en vez de al sidecar. La clave llega por un secreto de ECS
    # (``nexus/<ws>/datadog``, campo ``DD_API_KEY``) y es un ``SecretStr``: ni
    # ``repr`` ni un log la escriben. Apagado por defecto: staging solo lo
    # enciende durante la verificación de 7 días.
    datadog_metrics: bool = False
    datadog_api_key: SecretStr | None = None

    # Spec 099 (historia 4): las métricas del autoescalado, directas a
    # CloudWatch (``Nexus/Scaling``). Solo lo encienden las tareas de ``runner``
    # y ``egress`` en AWS; en desarrollo y en las pruebas no sale nada.
    scaling_metrics: bool = False

    database_url: str = "postgresql+asyncpg://nexus:nexus@localhost:5433/nexus"

    # WP-15 — tres URLs de base de datos:
    #   ``database_url``        → tráfico de la app; con PgBouncer delante va
    #                             en modo transaction (ver db_transaction_pooling).
    #   ``database_url_direct`` → Alembic y el checkpointer de LangGraph:
    #                             conexiones de sesión larga que NO deben pasar
    #                             por el pooler. Vacía = usa database_url.
    #   ``database_url_ro``     → réplica de lectura para los routers de solo
    #                             lectura pesada. Vacía = usa database_url.
    database_url_direct: str = ""
    database_url_ro: str = ""

    # WP-15 — activar cuando database_url apunta a un pooler en modo
    # transaction (PgBouncer): desactiva el cache de prepared statements de
    # asyncpg y hace únicos los nombres de statement, que es lo que rompe
    # con multiplexado de conexiones.
    db_transaction_pooling: bool = False

    @field_validator("database_url", "database_url_direct", "database_url_ro", mode="before")
    @classmethod
    def _coerce_async_driver(cls, v: object) -> object:
        # Railway's Postgres add-on exposes ``postgresql://...`` while the
        # SQLAlchemy + asyncpg stack expects ``postgresql+asyncpg://...``.
        # Normalise on read so operators can paste the platform URL
        # verbatim without learning the dialect tag.
        if isinstance(v, str) and v.startswith("postgresql://"):
            return v.replace("postgresql://", "postgresql+asyncpg://", 1)
        if isinstance(v, str) and v.startswith("postgres://"):
            return v.replace("postgres://", "postgresql+asyncpg://", 1)
        return v

    redis_url: str = "redis://localhost:6379/0"

    # WP-09 (plataforma v2, Fase 1): engine pool sizing. Sizing rule to keep:
    # replicas x (pool_size + max_overflow) < Postgres max_connections x 0.7.
    # With PgBouncer (WP-15) the ceiling becomes the pooler's, not Postgres'.
    # Defaults preserve the historical 10/20 shape until tuned per service.
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # Auth for admin endpoints. Better Auth replaces this in block G.
    #: Spec 008 R4 — la versión mínima de la app de escritorio.
    #:
    #: **Vacío significa que no se rechaza a nadie, y es el defecto**: es el
    #: estado del primer despliegue. La capacidad se construye ahora porque
    #: después ya habría versiones viejas instaladas sin forma legible de
    #: avisarlas.
    #:
    #: ``desktop_min_version_from`` es la fecha de entrada en vigor en ISO-8601.
    #: Mientras no llegue, la puerta **no cierra** aunque el mínimo esté puesto:
    #: es lo que hace comprobable el preaviso (Slack avisa seis meses antes,
    #: Zoom noventa días) en vez de dejarlo en una intención.
    #:
    #: ``desktop_min_version_reason`` sólo admite ``contract`` o ``security``.
    #: Bloquear no es una palanca para empujar mejoras: una máquina bloqueada es
    #: un partner que no puede trabajar.
    desktop_min_version: str = ""
    desktop_min_version_reason: str = "contract"
    desktop_min_version_from: str = ""

    #: Spec 031 (research D18): la versión mínima de la app Auphere Customers,
    #: por plataforma, con las mismas tres reglas que la del escritorio —ausente
    #: no bloquea, hay fecha de entrada en vigor y solo se bloquea por contrato o
    #: seguridad—. Subirla no exige publicar una versión de la app (R13.2).
    customers_app_min_version_ios: str = ""
    customers_app_min_version_android: str = ""
    customers_app_min_version_reason: str = "contract"
    customers_app_min_version_from: str = ""

    #: Firma las credenciales del teléfono (spec 031, research D4). Propio y
    #: distinto de ``device_token_secret``: comprometer uno no abre el otro. El
    #: valor de abajo solo vale en desarrollo.
    customers_app_token_secret: str = "dev-customers-app-secret-change-me-32+"

    #: Avisos al teléfono (spec 031, research D8). Vacíos = el reparto marca las
    #: entregas como fallidas con ``provider_not_configured``; la API arranca.
    #: ``apns_key_pem`` admite ``\\n`` escapados, como la clave de la consola.
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_key_pem: str = ""
    apns_topic: str = "com.auphere.customers"
    #: ``production`` o ``sandbox``: el entorno lo decide el build, y la app lo
    #: dice al registrar su destino. Esto es solo el valor por defecto.
    apns_default_environment: str = "production"
    fcm_project_id: str = ""
    #: El JSON de la cuenta de servicio de Firebase, entero.
    fcm_service_account_json: str = ""

    admin_token: str = "dev-admin-token-change-me"

    # Meta WhatsApp Cloud API — direct Tech Provider integration. The only
    # WhatsApp provider (YCloud removed 2026-06-12).
    #
    # App ID and Configuration IDs are PUBLIC values from the Meta App
    # dashboard (https://developers.facebook.com/apps/957213733862330/).
    # The App Secret and Webhook Verify Token live in Doppler — change
    # them via env vars only, never inline.
    meta_app_id: str = "957213733862330"
    meta_app_secret: str = "dev-meta-app-secret-change-me"
    # The webhook verify token used for the *app-level* callback (Meta's
    # GET ``hub.verify_token`` handshake when the URL is registered in the
    # app dashboard). Per-tenant verify tokens used by ``subscribed_apps``
    # overrides live in ``tenant_credentials.encrypted_payload``.
    meta_webhook_verify_token: str = "dev-meta-verify-token-change-me"
    # Configuration IDs for Embedded Signup v4 — frontend passes one of
    # these to ``FB.login({config_id})``.
    meta_config_id_wa_cloud_api: str = "1976547999669619"
    meta_config_id_wa_coexistence: str = "27787800820807899"
    # Spec 047 (D12): la configuración de ES de la beta «WhatsApp login», cuando
    # Meta la dé a la app de Auphere. Sin ella, ese modo usa la de Cloud API.
    meta_config_id_wa_login: str | None = None
    # Business Manager hosting the Meta App (Facelad SpA — Tech Provider).
    meta_business_manager_id: str = "342042661294231"
    # Graph API version pinned at the client level. Bump as Meta rolls
    # new majors — keep the pin so the deprecation surface is explicit.
    # Spec 050: every MetaClient and both browsers read this one.
    meta_graph_api_version: str = "v26.0"
    # Spec 050 (D3): the Embedded Signup the browsers open. v4 is Meta's
    # current one; v5 (coexistence on by default, ``FINISH`` without
    # ``waba_id``) is switched on in staging once the five paths pass.
    meta_embedded_signup_version: Literal["v4", "v5"] = "v4"
    # Webhook callback URL passed to ``subscribed_apps`` per tenant.
    # Defaults to the production webhooks subdomain; override in dev via
    # ``NEXUS_META_WEBHOOK_CALLBACK_URL`` (an ngrok tunnel pointing to
    # ``/webhook/meta`` on the local API).
    meta_webhook_callback_url: str = "https://webhooks.auphere.com/webhook/meta"
    # Toggle ``appsecret_proof`` on outbound Graph API calls. Auphere has
    # ``Require App Secret Proof`` ON in the Meta App since 2026-05-21, so
    # this stays True in every environment that talks to the real API.
    meta_require_appsecret_proof: bool = True

    # Spec 049 — Instagram (Unified Login) and Messenger. Same Meta App, two
    # more Facebook Login for Business configurations; both issue a business
    # integration system-user token that does not expire. Public values.
    # Spec 049, requirement 8: «Auphere Instagram», the configuration Meta
    # marks as Instagram Login compatible (only the Instagram account and
    # instagram_basic / _manage_messages / _manage_comments), so the business
    # can sign in with Instagram as well as Facebook. The old one,
    # 1157578836735566, asks for Pages since INC-53 and only offers Facebook;
    # accounts connected with it keep working.
    meta_config_id_instagram: str = "29353122964304011"
    # Spec 081: «Auphere Instagram + Página», for an Instagram account linked
    # to a Facebook Page. It asks for that Page and `pages_show_list` on top
    # of the three Instagram permissions; without the Page, Meta may never
    # send `messages` (Unified Login, «Set up Instagram Webhooks»). Asking for
    # a Page makes it Facebook-only, so it sits next to the one above instead
    # of replacing it. Empty: the console offers only the one above.
    meta_config_id_instagram_page: str = "1468805387916611"
    meta_config_id_messenger: str = "2188508105420190"
    # The version the Instagram and Page webhooks are subscribed at.
    meta_social_graph_api_version: str = "v26.0"
    # Meta allows ONE callback URL per object per app for ``instagram`` and
    # ``page`` (no ``override_callback_uri`` like WhatsApp's). Staging and
    # production share the app, so whichever receives an event for an
    # account it does not own forwards it, body and signature untouched, to
    # the other. Empty disables forwarding (dev).
    meta_webhook_peer_url: str = ""
    # After Meta approves the permissions: every partner sees Instagram and
    # Messenger, not only the ones in ``partners.beta_channels``.
    meta_social_general_availability: bool = False
    # After Meta approves Human Agent: a person can answer on Instagram and
    # Messenger up to 7 days after the last message. Until then, 24 hours:
    # Meta refuses every message with the tag (INC-59).
    meta_human_agent_approved: bool = False

    # Spec 076 — medir conversiones de anuncios (research D10). Quién la ve:
    # los tenants de esta lista (uuids separados por comas; en staging, el de
    # Auphere) o todos cuando la apertura general está puesta, que espera al
    # acceso avanzado de ``whatsapp_business_manage_events`` y al nivel completo
    # de la API de marketing.
    ad_measurement_tenants: str = ""
    ad_measurement_general_availability: bool = False
    # Solo staging: el código de «Eventos de prueba» de Events Manager. Con él,
    # Meta enseña los eventos ahí y no los usa para anuncios.
    meta_capi_test_event_code: str | None = None
    # Solo staging, hasta el acceso avanzado (research D6): configuraciones de
    # registro insertado de pruebas, copia de las normales con el permiso de
    # eventos. «Volver a conectar» de la medición usa la del modo del número.
    meta_config_id_wa_events_test_cloud_api: str | None = None
    meta_config_id_wa_events_test_coexistence: str | None = None

    # TikTok Business Messaging API — single Auphere developer app, same
    # Tech-Provider shape as Meta: every tenant authorises *this* app over
    # their own Business Account.
    #
    # ``tiktok_enabled`` is the master switch and defaults OFF. TikTok gates
    # Business Messaging behind a Data Security & Privacy Review that is
    # still in flight, so production runs with the channel dark until the
    # App ID / App Secret are real. Keeping the flag means the prod secret
    # guard below can be strict *without* blocking every deploy in the
    # meantime.
    tiktok_enabled: bool = False
    tiktok_app_id: str = ""
    tiktok_app_secret: str = "dev-tiktok-app-secret-change-me"
    # Where TikTok redirects after the business owner authorises the app.
    # Must match the redirect URL registered in the developer app exactly —
    # TikTok rejects the code exchange on any mismatch.
    # Must match the **TikTok account holder redirect URL** registered on the
    # app (My Apps > App Detail > Basic Information) character for character —
    # TikTok re-validates it at token-exchange time, and a trailing slash is
    # enough to fail it. Note this is a different field in the TikTok console
    # from the "Advertiser redirect URL", which belongs to the ad-account flow
    # we do not use.
    tiktok_redirect_uri: str = "https://api.auphere.com/admin/integrations/tiktok/callback"
    # The base authorisation URL is **issued by TikTok**, not constructed by
    # us: it lives at My Apps > App Detail > Basic Information > "TikTok
    # account holder authorization URL" and only appears once the app has the
    # TikTok Accounts permission. Paste it here verbatim; the service appends
    # a signed ``state`` for CSRF protection, which TikTok echoes back.
    #
    # Empty by default because guessing the format would produce a URL that
    # looks plausible and fails at authorisation time — better to fail fast
    # with "not configured".
    tiktok_authorize_url: str = ""
    # Signs the OAuth ``state`` that carries the connecting tenant through
    # TikTok's redirect. Deliberately NOT the app secret: this key protects a
    # cross-tenant write on our side, and reusing TikTok's credential for it
    # would mean a TikTok-side leak also lets an attacker graft accounts onto
    # arbitrary tenants.
    tiktok_oauth_state_secret: str = "dev-tiktok-state-secret-change-me-min-32"
    # Callback registered per tenant on the Business Messaging webhook
    # configuration. Override in dev with a tunnel pointing at
    # ``/webhook/tiktok`` on the local API.
    tiktok_webhook_callback_url: str = "https://webhooks.auphere.com/webhook/tiktok"
    # API host + version pinned at the client level, same rationale as the
    # Graph API pin above.
    tiktok_api_base_url: str = "https://business-api.tiktok.com"
    tiktok_api_version: str = "v1.3"

    # Operator phone (E.164) used as recipient for ``alert_*`` templates when
    # the tenant has not configured ``tenants.owner_phone``. In Phase 1 this
    # is Lee. Templates for the tenant owner override this when present.
    operator_fallback_phone: str | None = None

    # The language the ``alert_*`` templates are approved in on Auphere's WABA.
    # Alerts sent from Auphere's notification number (the default row of
    # ``auphere_owner_channels``) go out in it; alerts sent from a client's
    # number go out in the language that client's WABA approved
    # (``whatsapp_template_status``). Bug el-aviso-de-escalada-no-llega:
    # a language the WABA does not have is Meta's error 132001.
    auphere_alert_template_language: str = "es_CL"

    # WP-07: worker services expected to report a heartbeat, comma-separated.
    # Single-service deploys keep the default; after cutting over to the
    # split deployment set
    # ``NEXUS_EXPECTED_WORKER_SERVICES=nexus-runner,nexus-scheduler,nexus-egress``.
    # Consumed by GET /health/workers and by the platform watcher's
    # dead-worker alert.
    expected_worker_services: str = "nexus-worker"

    @property
    def expected_worker_services_list(self) -> tuple[str, ...]:
        return tuple(
            name.strip() for name in self.expected_worker_services.split(",") if name.strip()
        )

    # Spec 047 (D14): el conocimiento. Lo que cabe entero en el prompt de un agente
    # (el del negocio más el suyo) y el modelo de embeddings (Titan v2 por el
    # proxy). Sin modelo, la recuperación es solo por palabras.
    knowledge_char_budget: int = 20_000
    knowledge_embedding_model: str | None = None

    # Owner backchannel (ADR-018 / architecture/owner-backchannel.md).
    # Auphere backchannel numbers live in the ``auphere_owner_channels``
    # registry (provider=meta, with phone_number_id + encrypted access
    # token per row). No settings-based fallback — registering a channel
    # in the panel is the only way to enable the backchannel.

    # Fernet key for tenant_credentials.encrypted_payload. Must be a urlsafe-base64
    # 32-byte key. Generate one with `python -c 'from cryptography.fernet import Fernet;
    # print(Fernet.generate_key().decode())'`. The default below is for tests/dev only.
    fernet_key: str = "RQ8j4zYQ3W3ofSt7pUJoKxTYwhZ8JkRdJ-T_Wc1G3xs="

    # Tenant resolver cache TTL (seconds). 1h matches channel-adapters spec.
    tenant_cache_ttl: int = 3600

    # WP-30: entre cuántas réplicas se reparte el límite de partner cuando
    # el limitador pierde Redis y cae al cubo en memoria. Debe seguir al
    # ``max_capacity`` de la política de autoescalado de la API (WP-24,
    # 6 en producción): con ese valor, el techo global durante una caída
    # de Redis se parece al límite configurado en el peor caso y es más
    # estricto en el normal. Subirlo afloja el freno; bajarlo lo aprieta.
    rate_limit_fallback_replicas: int = 6

    # ── WP-28: obsolescencia de la API pública ────────────────────────────
    # Fecha en que ``/v1`` quedó congelada, en formato HTTP-date (RFC 9745).
    # Es un hecho, no una promesa.
    api_v1_deprecation_date: str = "Mon, 11 Aug 2026 00:00:00 GMT"
    # Fecha de apagado (RFC 8594). VACÍA a propósito: anunciar una fecha
    # que nadie ha acordado con el partner es peor que no anunciar ninguna.
    # Se rellena cuando Facelad confirme su plan de migración.
    api_v1_sunset_date: str = ""

    # Isolation enforcer behavior in dev: raise vs. warn. In prod we always raise.
    isolation_enforcer_raise_in_dev: bool = False

    # Composio (Block L / ADR-011) — OAuth proxy for non-channel connectors.
    # API key from composio.dev dashboard. Empty in dev means the live client
    # is not built; the API falls back to FakeComposioClient automatically.
    # auth_config_ids are NOT stored here — Composio dashboard is the single
    # source of truth, resolved via ``composio.auth_configs.list(toolkit=...)``
    # at consent-initiation time.
    composio_api_key: str = ""
    composio_webhook_secret: str = "dev-composio-webhook-secret-change-me"
    # Spec 005 — Stripe Billing. Deliberately NO defaults and no "change-me"
    # placeholder: a factory value on a signing secret is worse than none,
    # because the webhook would then accept anything signed by whoever reads
    # this repository. Missing keys close the billing package instead of
    # failing the boot — see ``billing_enabled``.
    #: Where the provider sends the customer back after paying. Local dev
    #: points at the console dev server; production at the real host.
    console_base_url: str = "http://localhost:3000"
    billing_api_key: str = ""
    billing_public_key: str = ""
    billing_webhook_secret: str = ""
    # Public base URL of the API — used to build the OAuth callback the user
    # is redirected to after consenting on the provider. Local dev keeps it
    # blank and uses http://localhost:8000 via the frontend BFF.
    public_api_base_url: str = "http://localhost:8000"
    # Public base URL of the operator panel. Used to bounce a browser back
    # into the UI after a provider redirect (TikTok's OAuth callback lands on
    # the API, not on the panel, and a person should not end up staring at a
    # JSON body).
    admin_panel_base_url: str = "http://localhost:3000"

    # ── Spec 006: el registro autónomo de partners ────────────────────────
    #: Apagada por defecto **a propósito**. Encenderla abre una escritura sin
    #: sesión que crea un ``partner``, que es la raíz de la que cuelga todo lo
    #: demás. Con la bandera apagada la consola no enseña un botón gris ni una
    #: pantalla que explique lo que no hay: enseña el login (constitución §V).
    signup_enabled: bool = False

    # ── Spec 034: las membresías son del Teammate, no de la consola ───────
    #: Apagada por defecto. Los niveles Free/Pro/Team/Business (spec 005) se
    #: venden con el Teammate; mientras se termina, la consola es gratis: sin
    #: topes de teammates ni de personas, el pool semanal se repone siempre y
    #: los endpoints de planes, portal y cancelación responden 404. La compra
    #: de crédito y los recibos siguen. Encenderla devuelve la spec 005 entera
    #: sin migración.
    membership_enabled: bool = False
    #: 24 h, no los 21 días de una invitación. Una invitación la manda alguien
    #: que te conoce; una solicitud de alta la pide un desconocido y su correo
    #: está en la bandeja ahora mismo.
    signup_token_ttl_hours: int = 24
    #: Google OIDC. **Sin defecto utilizable y sin ``change-me``**: un valor de
    #: fábrica en un cliente OAuth no es un secreto a medias, es un proveedor
    #: de identidad que no es el nuestro. Vacío = el alta con Google no se
    #: ofrece; el alta con contraseña sigue funcionando (CE-006).
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""

    # HMAC secret for consent_token signing (see services/connectors/consent_token.py).
    # Used to mint the magic-link tokens we ship to tenant owners via WhatsApp.
    connector_consent_secret: str = "dev-consent-secret-change-me-min-32-chars"

    # Block N: "Mejorar prompt" utility. Same provider abstraction the
    # worker uses for the agent runtime — Claude Sonnet 4.6 via LiteLLM —
    # but called inline from the API because the operation is
    # operator-interactive.
    llm_improve_model: str = "anthropic/claude-sonnet-4-6"

    # LiteLLM OSS proxy (Fase 1). Env names match the SDK docs
    # (``LITELLM_PROXY_API_BASE``) and also accept the ``NEXUS_`` prefix.
    # Virtual keys are a JSON map partner_id → sk-… — never the master key,
    # never ANTHROPIC/OPENAI vendor keys.
    litellm_proxy_api_base: str = ""
    litellm_proxy_virtual_keys: str = ""
    # ¿El proxy es un requisito para responder? (ADR-036)
    #
    # ``False`` = si no hay proxy configurado, el hop va al vendor directo.
    # ``True``  = su ausencia es un error ruidoso y el turno se descarta.
    #
    # El defecto es ``False`` a propósito: producción no lleva proxy
    # (``litellm.tf`` lo fija a staging) y antes de esta bandera la
    # ausencia enmudecía a todo tenant con partner sin error ni alarma —
    # el corte de 2 h 37 del 31-ago-2026. Desde la enmienda del 2026-11-03
    # tampoco la lleva staging, salvo con ``llm_via_proxy``.
    llm_proxy_required: bool = False
    llm_improve_timeout_s: float = 30.0
    # Token budget guardrails so a runaway prompt doesn't bill us 100k
    # input tokens. ``max_input_chars`` is a cheap pre-LLM check; the
    # actual token count is enforced by the provider.
    improve_prompt_max_input_chars: int = 20_000
    improve_prompt_max_output_tokens: int = 4_000

    # CO-01: el Companion de la consola. Modelo propio (rol ``companion``,
    # migración 0090) y no compartido con los agentes de cliente: el
    # Companion es la cara de Auphere ante el partner y aquí no se ahorra.
    # El techo de duración corta un run desbocado; el tope mensual por
    # partner es lo que impide que el gasto dependa de la buena fe.
    llm_companion_model: str = "openai/gpt-5.6-sol"
    # Techo de duración de un run. Además de cortar un turno desbocado es el
    # corte del reaper Y del lector: un run más viejo que esto está muerto lo
    # ejecute quien lo ejecute, que es lo único que un proceso puede afirmar
    # sin saber qué réplica lo lanzó. Alineado con el ``maxDuration`` del
    # proxy SSE de la consola.
    companion_run_max_seconds: float = 300.0
    # Turnos por miembro y minuto. El tope mensual se mide sobre runs
    # TERMINADOS, así que sin esto una ráfaga de POST paralelos lo pasa de
    # largo antes de que ninguno cierre su fila.
    companion_runs_per_minute: int = 15
    # Turnos SIMULTÁNEOS por miembro. El límite por minuto no acota el
    # trabajo en vuelo cuando cada run dura minutos: con 15/min y un techo
    # de 300 s, un solo miembro puede tener ~75 runs vivos a la vez, cada
    # uno con su tarea, su conexión y su gasto. Esto sí lo acota, y se
    # cuenta sobre ``companion.runs`` en ``running`` que aún no han
    # cumplido su techo de duración — los huérfanos de un proceso muerto no
    # bloquean a nadie.
    companion_max_concurrent_runs: int = 3
    # Turnos que corren A LA VEZ en este proceso, sumando todos los miembros
    # de todos los partners. El tope de arriba es por persona y no acota nada
    # global: con N personas trabajando son 3·N tareas en el mismo event loop,
    # cada una con hasta 25 llamadas de herramienta que abren su propia
    # transacción contra un pool de 10+20 conexiones **compartido con el
    # webhook de WhatsApp**. Once personas a la vez bastan para que el camino
    # que gana el dinero espere por una conexión.
    #
    # Doce deja holgura para ~4 personas trabajando en paralelo sin que el
    # pool se acerque al límite, y es un número que se sube cuando el runtime
    # se mueva al worker y deje de compartir proceso.
    companion_max_process_runs: int = 12
    # Cuánto espera un turno por su hueco antes de rendirse. Sin plazo, el
    # cajón se queda quieto sin explicación y el reaper acaba matando el run
    # igual al cumplir su techo de duración — o sea, la persona habría
    # esperado para nada. Con plazo, el turno cierra diciendo qué pasó.
    companion_queue_timeout_s: float = 30.0
    # CO-02. Tope DURO de consultas por turno; el modelo además ve una
    # cuenta atrás (``budget_note``) para poder cerrar con elegancia en vez
    # de que lo corten a mitad. Y techo por consulta: una herramienta que
    # tarda más ya rompió la conversación, porque el usuario está mirando.
    companion_max_tool_calls_per_turn: int = 25
    companion_tool_timeout_s: float = 10.0
    # CO-04. Cuánto vive una propuesta sin decidir. Quince minutos es lo que
    # fija la investigación (§10) y es **la única fuente de la cuenta atrás**:
    # el backend manda ``expires_at`` en ``hitl.requested`` y la interfaz no
    # recalcula el plazo por su cuenta, así que subirlo o bajarlo aquí mueve
    # también lo que la persona ve. La caducidad se aplica al LEER la acción,
    # sin cron: un proceso más que puede fallar en silencio es peor que una
    # comparación de fechas en el sitio donde importa.
    companion_action_ttl_seconds: float = 900.0
    # Spec 003 — los teammates. Un run de teammate puede esperar a que la
    # máquina del partner ejecute un comando (hasta 10 min), así que el techo
    # de 300 s del Companion no le vale; y una aprobación de teammate no
    # caduca por reloj propio sino con la TAREA (``teammate_tasks.expires_at``).
    teammate_run_max_seconds: float = 1800.0
    # Cuánto espera ``shell_local`` el resultado que la máquina devuelve por
    # ``/device/result``. Acotado por el techo del ejecutor de la app (1 h).
    local_exec_wait_seconds: float = 900.0
    # Vida de una tarea sin eventos: pasado esto, ``esperandote`` → ``caducada``
    # y su acción se cierra con motivo. Se desplaza con cada run y decisión.
    teammate_task_ttl_days: int = 7
    # La palanca de coste que el D6 del ADR-033 nombra y que no existía:
    # "para bajar coste se baja ``effort``, no se apaga el pensamiento".
    # Viaja como ``output_config: {"effort": …}`` y NO como
    # ``reasoning_effort``: ese segundo lo traduce LiteLLM inyectando su
    # propio ``thinking``, y por el camino se pierde
    # ``display: "summarized"`` — que es justo lo que el cajón pinta.
    #
    # Medido contra Anthropic (2026-08-21, sonnet-4-6, misma pregunta):
    #   sin effort → 484 tokens de salida · 1.208 chars de pensamiento
    #   effort low →  58 tokens de salida ·    12 chars de pensamiento
    # Ocho veces menos salida. Y ocho veces menos pensamiento, que es
    # exactamente el riesgo: con menos razonamiento el modelo también elige
    # peor la herramienta.
    #
    # Por eso el defecto es ``None`` = sin cambio. La palanca existe, está
    # medida y está documentada; encenderla es una decisión que se toma
    # **después** de tener evals contra el modelo real (P6), porque hoy no
    # hay forma de ver la degradación que provoca.
    companion_effort: str | None = None
    # Spec 087 (D6): los tickets no mandan ningún correo. ``support_alert_email``
    # se retiró: el equipo se entera por la bandeja «Tickets» del panel.
    # Tickets de soporte por persona y minuto. Bajo a propósito: abrir un
    # ticket es un acto deliberado y con confirmación humana delante, así
    # que una ráfaga solo puede ser un bucle.
    console_support_tickets_per_minute: int = 6
    # Spec 087 (R2): imágenes de un ticket por persona y minuto. Viajan de una
    # en una (Vercel corta a 4,5 MB), así que cinco capturas son cinco subidas.
    console_support_uploads_per_minute: int = 30
    # Spec 087 (auditoría): respuestas y transiciones de un ticket por persona y
    # minuto, y cuántas imágenes en espera puede tener una persona a la vez.
    console_support_replies_per_minute: int = 20
    support_pending_uploads_max: int = 25
    # Spec 056 (research R3): invitaciones de personas de cliente por partner y
    # minuto, desde la pestaña Acceso. Cada una manda un correo por Resend, que
    # comparten staging y prod (100 al día): una ráfaga solo puede ser un bucle.
    console_client_invites_per_minute: int = 5

    # ── Block N: WhatsApp media + multimodal ────────────────────────────────
    # S3 (or S3-compatible — Cloudflare R2, MinIO) for media storage. All
    # inbound media (audio/image/document/video/sticker) goes into the bucket
    # keyed by tenant + wamid + extension; outbound media is uploaded the
    # same way before generating a presigned URL for Meta to fetch.
    media_s3_bucket: str = ""
    media_s3_region: str = "us-east-1"
    # When ``endpoint_url`` is set we hit a non-AWS endpoint (R2, MinIO).
    media_s3_endpoint_url: str | None = None
    media_s3_access_key_id: str = ""
    media_s3_secret_access_key: str = ""
    # En ECS/Fargate no hay claves: las credenciales las da el TASK ROLE y
    # boto3 las resuelve solo por su cadena por defecto (el cliente ya pasa
    # ``aws_access_key_id=None`` cuando no hay clave). Sin este flag, el
    # gate de abajo exigía claves explícitas y el almacenamiento de media
    # se quedaba en memoria en AWS, silenciosamente. Es opt-in y no
    # implícito para que en dev y en los tests siga sin activarse por
    # accidente al haber un bucket configurado.
    media_s3_use_default_credentials: bool = False
    media_s3_presign_ttl_seconds: int = 300  # 5 min — enough for Meta to fetch
    # If true, attempt server-side encryption (SSE-S3). Cloudflare R2 ignores
    # this header; AWS S3 and MinIO honour it.
    media_s3_sse_enabled: bool = True
    # Inbound media size cap (MB). Anything larger we skip the download and
    # park the message as ``failed:media_too_large`` so we never blow memory.
    media_max_size_mb: int = 64

    # Multimodal LLM providers — separate from the conversational LLM
    # because Whisper (audio) and a vision-capable model (image / document)
    # may bill differently. All run through the LiteLLM gateway so the
    # interface is the same.
    llm_transcribe_model: str = "openai/whisper-1"
    llm_vision_model: str = "anthropic/claude-sonnet-4-6"
    # Per-turn timeouts. The pipeline awaits these in parallel for a single
    # multimodal turn so the worst case is the slowest leg.
    llm_transcribe_timeout_s: float = 25.0
    llm_vision_timeout_s: float = 25.0

    # ── Phase 2 (ADR-020): UCM formatter ────────────────────────────────────
    # When True the ``ucm_formatter`` node between ``respond`` and
    # ``checkpoint`` wraps the agent's text response into a UCM v1.0.0
    # payload and writes shadow-diff telemetry. The node is wired into
    # the graph topology unconditionally — this flag only toggles the
    # node's behaviour (passthrough vs emit).
    #
    # Default ``True`` because Nexus has no real customers in production
    # yet; we want the formatter exercising the path on every turn so the
    # shadow-diff data is available the moment Phase 3 ships the Playground.
    # If a production tenant lands before Phase 3, flip to ``False`` per
    # environment via ``NEXUS_USE_UCM_FORMATTER=false`` for instant rollback.
    use_ucm_formatter: bool = True

    @property
    def media_s3_enabled(self) -> bool:
        """True when enough creds are present to upload to S3. In dev with
        no S3 configured the platform stores media inline as base64 in
        ``messages.media_transcript`` for unit-test convenience."""
        return bool(
            self.media_s3_bucket
            and (
                self.media_s3_endpoint_url
                or (self.media_s3_access_key_id and self.media_s3_secret_access_key)
                or self.media_s3_use_default_credentials
            )
        )

    # Transactional email (Resend HTTP API, spec 051). Every email is a kind of
    # ``services/email_catalog.py`` sent through a template published in
    # Resend; the body lives there, the subject and variables here.
    resend_api_key: str = "dev-resend-key-change-me"
    #: Spec 051, R1. ``resend`` lo envía todo; ``access`` solo los correos de
    #: acceso (alta, invitaciones, contraseña) y el resto queda en el registro
    #: (``email.suppressed``); ``log`` no envía nada. ``auto`` es ``resend`` en
    #: producción, ``access`` en staging y ``log`` en local y CI. Staging
    #: llevaba la clave de Resend en su secreto y escribía a personas reales
    #: alertas, recibos y avisos: **la clave ya no decide qué sale, decide
    #: esto**. ``resend`` en staging es para probar una plantilla a propósito, y
    #: el arranque lo deja dicho. Producción con ``log`` o ``access`` no
    #: arranca (guardia de abajo): es lo que permite que un enlace de un solo
    #: uso acabe en un registro sin que nunca sea el de producción.
    email_delivery: Literal["auto", "resend", "access", "log"] = "auto"
    #: Recibos y cobros. Las direcciones de Auphere van en inglés (spec 051,
    #: revisión del owner del 2026-10-30).
    receipt_from_email: str = "Auphere <billing@auphere.com>"
    #: El remitente de todo lo que no es un cobro. **No hereda el de los
    #: recibos**: el alta salía de facturación por herencia (spec 006), y el
    #: primer correo que recibe alguien que no te conoce no puede venir de ahí.
    #: Tampoco es un «no-reply» desde la spec 051: con ``email_reply_to`` en
    #: soporte, un remitente que dice «no respondas» se contradice.
    #: **El dominio tiene que estar verificado en el proveedor** o el envío se
    #: rechaza con un 403 (pasó en staging el 2026-09-14).
    notifications_from_email: str = "Auphere <notifications@auphere.com>"
    #: A dónde llega una respuesta a cualquier correo (spec 051, D3). Un buzón
    #: que alguien lee: el correo lo firma «el equipo de Auphere».
    email_reply_to: str = "support@auphere.com"
    #: A quién escribe alguien a quien le han cambiado la contraseña sin
    #: pedirlo (spec 011, R4.2). **Sin defecto a propósito**: no se inventa una
    #: dirección que quizá nadie lee, y la del operador es la de una persona,
    #: no la de un buzón de producto.
    #:
    #: Vacía, el aviso sale igual —R4.1 no admite condiciones— pero sin destino
    #: al que reaccionar, que es exactamente el fallo que la evaluación nombró
    #: en `login.forgot`: una salida sin destino. Por eso **producción se niega
    #: a arrancar sin ella**: es el único sitio donde ese agujero le llega a un
    #: partner de verdad.
    security_contact_email: str = ""

    @property
    def email_mode(self) -> Literal["resend", "access", "log"]:
        """El modo resuelto (spec 051, R1.1) según el entorno."""
        if self.email_delivery == "auto":
            if self.is_prod:
                return "resend"
            return "access" if self.environment.lower() == "staging" else "log"
        return self.email_delivery

    @property
    def email_delivers(self) -> bool:
        """Hay un proveedor que de verdad envía: un modo que envía y clave real.

        Es la pregunta que separa «este entorno no manda correo» (no es una
        avería) de «el proveedor dijo que no» (sí lo es), spec 006 §5 ter.
        """
        key = self.resend_api_key
        return self.email_mode != "log" and bool(key) and not key.startswith("dev-")

    # ── Partner console (PLAN-CONSOLE-V1, CP-03) ────────────────────────
    #
    # The console BFF (``apps/console``) never holds a backend credential.
    # Per request it mints a 60-second EdDSA (Ed25519) JWT with the user's
    # id, the partner id and a unique ``jti``; the backend verifies the
    # signature with the PUBLIC key below, checks the membership in
    # ``partner_memberships`` again, and rejects any replayed ``jti``.
    #
    # ``console_enabled`` is the master switch (rule 4 of the plan). It is
    # OFF by default everywhere; the per-partner switch is
    # ``partners.console_enabled`` (migration 0080). Both must be on.
    console_enabled: bool = False
    # D1 — cuota que recibe un cliente al crearse, en tokens de cuota C3.
    #
    # Existe porque el único escritor de ``partner_allocations`` era
    # ``PUT /console/clients/{ref}/allocation``, a mano: todo cliente nuevo
    # nacía MUDO, sin error y sin aviso, porque ``allow_channel_turn`` exige
    # esa fila. **Lo que cura ese corte es que la fila se escriba**, no lo que
    # lleve dentro: una fila con tope 0 se ve en Consumo y se explica; la
    # ausencia de fila es el silencio del 31-ago.
    #
    # **Cero desde la spec 019 (owner, 2026-09-28), y en todas partes.** Esto
    # revierte la spec 004 R6 (2026-09-12), que sembraba la cuota entera para
    # que el cliente contestara el día que nacía: regalaba 50 000 créditos
    # comprados por cada alta, y quién los reparte es decisión del partner.
    # Alcanza también a ``POST /v1/partners/clients``, así que un cliente dado
    # de alta por integración **tampoco contesta hasta que le asignen crédito**
    # — decisión consciente del owner, no un efecto colateral.
    partner_default_client_allocation_tokens: int = 0
    # PEM-encoded Ed25519 public key ("-----BEGIN PUBLIC KEY-----"). Empty
    # means the console cannot authenticate anything — fail closed. Only a
    # public key lives here; the private half stays in the console.
    #: Secreto de las credenciales de dispositivo (Requisito 6.3). La API es
    #: emisora **y** verificadora aquí —a diferencia de los tokens de consola, que
    #: acuña la consola— así que es simétrico. El valor de abajo solo vale en
    #: desarrollo: ``device_credential`` se niega a emitir con él fuera de ``dev``.
    device_token_secret: str = "dev-device-secret-change-me-min-32-chars"
    console_jwt_public_key: str = ""
    console_jwt_issuer: str = "nexus-console"
    console_jwt_audience: str = "nexus-api"
    # The longest life a console token may claim (``exp - iat``). The BFF
    # mints exactly this; anything longer is a forged or misconfigured
    # token and is rejected regardless of signature.
    console_jwt_max_ttl_seconds: int = 60
    # Clock skew tolerated between the BFF and the API, in seconds.
    console_jwt_leeway_seconds: int = 5
    #: Spec 030 (plan D10): partners cuyos clientes son **clientes directos de
    #: Auphere** (hoy, Auphere Internal Partner). La consola lite de esos
    #: clientes dice «pide más saldo a Auphere» en vez de nombrar al partner.
    #: Por slug y en configuración, no por nombre: el nombre es un dato que se
    #: edita en el admin y no puede cambiar a quién manda la pantalla.
    #: Separados por comas, como ``expected_worker_services``.
    auphere_partner_slugs: str = ""

    @field_validator("console_jwt_public_key", "apns_key_pem", mode="before")
    @classmethod
    def _pem_newlines(cls, v: object) -> object:
        # Secret managers and .env files usually cannot carry real newlines;
        # accept the escaped form so the PEM parses.
        if isinstance(v, str):
            return v.replace("\\n", "\n").strip().strip('"')
        return v

    @property
    def auphere_partner_slug_set(self) -> frozenset[str]:
        return frozenset(s.strip() for s in self.auphere_partner_slugs.split(",") if s.strip())

    @field_validator("ad_measurement_tenants", mode="after")
    @classmethod
    def _ad_measurement_tenants_are_uuids(cls, v: str) -> str:
        # Una errata aquí no puede abrir la medición a quien no toca ni
        # cerrarla en silencio: se rechaza al arrancar.
        for token in (t.strip() for t in v.split(",")):
            if token:
                uuid.UUID(token)
        return v

    @property
    def ad_measurement_tenant_ids(self) -> frozenset[uuid.UUID]:
        """Spec 076: los tenants que ven la medición antes de la apertura general."""
        return frozenset(
            uuid.UUID(t.strip()) for t in self.ad_measurement_tenants.split(",") if t.strip()
        )

    @property
    def is_prod(self) -> bool:
        return self.environment.lower() in {"prod", "production"}

    @property
    def meta_webhook_peer(self) -> str | None:
        """Where an Instagram or Page event for an account this environment
        does not own is forwarded (spec 049). Explicit setting first; then
        production ↔ staging by environment; nothing in dev."""
        if self.meta_webhook_peer_url:
            return self.meta_webhook_peer_url
        env = self.environment.lower()
        if env in {"prod", "production"}:
            return "https://api.staging.auphere.com/webhook/meta"
        if env == "staging":
            return "https://webhooks.auphere.com/webhook/meta"
        return None

    @property
    def is_dev(self) -> bool:
        return not self.is_prod

    @property
    def billing_enabled(self) -> bool:
        """True only when all three provider keys are present.

        Fail-closed on purpose (spec 005, contracts/webhook.md): with any of
        them missing the console billing routes answer ``503
        billing_unavailable`` and the webhook answers ``400``. The app still
        boots — running without billing is an honest state (principle V) and
        it is what a fresh dev checkout looks like; running with a fake
        signing secret is not.
        """
        return all(
            value.strip()
            for value in (
                self.billing_api_key,
                self.billing_public_key,
                self.billing_webhook_secret,
            )
        )

    @model_validator(mode="after")
    def _forbid_dev_secrets_in_prod(self) -> "Settings":
        """Hard-fail boot in production if the WhatsApp/Meta credential
        secrets still carry their dev placeholders. Without this guard a
        prod deploy missing ``NEXUS_META_APP_SECRET`` /
        ``NEXUS_META_WEBHOOK_VERIFY_TOKEN`` boots silently with the
        ``change-me`` defaults and fails every Meta call + the webhook
        handshake — a footgun the security audit flagged. The Fernet key is
        included because the dev default would make stored BISUATs readable
        by anyone who knows the public placeholder.
        """
        if not self.is_prod:
            return self
        offenders: list[str] = []
        if "change-me" in self.meta_app_secret:
            offenders.append("NEXUS_META_APP_SECRET")
        if "change-me" in self.meta_webhook_verify_token:
            offenders.append("NEXUS_META_WEBHOOK_VERIFY_TOKEN")
        if self.fernet_key == _DEV_FERNET_KEY:
            offenders.append("NEXUS_FERNET_KEY")
        # Signs the Composio consent links partners now open from the console.
        if "change-me" in self.connector_consent_secret:
            offenders.append("NEXUS_CONNECTOR_CONSENT_SECRET")
        # Only enforced once the operator flips ``NEXUS_TIKTOK_ENABLED`` on —
        # until TikTok approves the Business Messaging review the channel
        # ships dark and there is nothing real to put here.
        if self.tiktok_enabled:
            if "change-me" in self.tiktok_app_secret:
                offenders.append("NEXUS_TIKTOK_APP_SECRET")
            if not self.tiktok_app_id:
                offenders.append("NEXUS_TIKTOK_APP_ID")
            if "change-me" in self.tiktok_oauth_state_secret:
                offenders.append("NEXUS_TIKTOK_OAUTH_STATE_SECRET")
        # The console is fail-closed without a verification key; booting
        # prod with the switch on and no key would make every console
        # request a 401 with a misleading cause.
        if self.console_enabled and not self.console_jwt_public_key.strip():
            offenders.append("NEXUS_CONSOLE_JWT_PUBLIC_KEY")
        if not self.composio_api_key.strip():
            offenders.append("NEXUS_COMPOSIO_API_KEY")
        if "change-me" in self.composio_webhook_secret:
            offenders.append("NEXUS_COMPOSIO_WEBHOOK_SECRET")
        # Google a medias es peor que Google apagado: la consola ofrecería el
        # botón y el intercambio del código fallaría con un error del
        # proveedor, que no se parece a la causa. O están los tres, o ninguno.
        google = (self.google_client_id, self.google_client_secret, self.google_redirect_uri)
        if any(v.strip() for v in google) and not all(v.strip() for v in google):
            offenders.append("NEXUS_GOOGLE_CLIENT_ID/SECRET/REDIRECT_URI")
        # Firma las credenciales de dispositivo (Requisito 6.3): con el valor de
        # fábrica, cualquiera que lea el repo podría acuñar una llave de la
        # máquina de un partner.
        if "change-me" in self.device_token_secret:
            offenders.append("NEXUS_DEVICE_TOKEN_SECRET")
        # Spec 031: con el valor de fábrica, cualquiera que lea el repo podría
        # acuñar la sesión del teléfono de una persona de cliente.
        if "change-me" in self.customers_app_token_secret:
            offenders.append("NEXUS_CUSTOMERS_APP_TOKEN_SECRET")
        # Cierra las 20+ rutas de ``/admin`` (``impersonate`` incluida). Con el
        # valor de fábrica, cualquiera que lea este repositorio tiene el Bearer
        # del panel de operador.
        if "change-me" in self.admin_token:
            offenders.append("NEXUS_ADMIN_TOKEN")
        # A donde el proveedor devuelve al partner después de pagar, y el
        # ``return_url`` del portal. Sin esto el cobro se completa —el webhook
        # es servidor a servidor— y el acuse aterriza en un ``localhost`` de la
        # máquina del partner. Es el fallo del 2026-08-19 en la ruta del dinero.
        if "localhost" in self.console_base_url:
            offenders.append("NEXUS_CONSOLE_BASE_URL")
        if "localhost" in self.public_api_base_url:
            offenders.append("NEXUS_PUBLIC_API_BASE_URL")
        if "localhost" in self.admin_panel_base_url:
            offenders.append("NEXUS_ADMIN_PANEL_BASE_URL")
        # Spec 011 (R4.2). Sin esto, el aviso de «tu contraseña ha cambiado»
        # sale sin decir a quién escribir, y a quien le acaban de robar la
        # cuenta se le entrega el susto sin la salida. No es un secreto: es un
        # destino, y su ausencia sólo se paga en producción.
        if not self.security_contact_email.strip():
            offenders.append("NEXUS_SECURITY_CONTACT_EMAIL")
        # Spec 051 (R1.3). Un correo retenido escribe sus enlaces de un solo
        # uso en los registros. Es aceptable fuera de producción porque
        # producción no puede retener nada; y retener aquí dejaría a partners
        # sin recibos ni avisos sin que nada lo dijera.
        if self.email_delivery in {"log", "access"}:
            offenders.append("NEXUS_EMAIL_DELIVERY")
        # Spec 096 (criterio 1.6). También lo mira ``_require_log_pseudonym_key``,
        # que cubre staging; aquí entra en la lista para que el error la nombre
        # junto a las demás.
        if self._log_pseudonym_key_missing:
            offenders.append("NEXUS_LOG_PSEUDONYM_KEY")
        if offenders:
            raise ValueError(
                "Refusing to boot in production with dev placeholder secrets: "
                + ", ".join(offenders)
                + ". Set them via Doppler/env before deploying."
            )
        return self

    @property
    def _log_pseudonym_key_missing(self) -> bool:
        key = self.log_pseudonym_key.strip()
        return not key or key == DEV_LOG_PSEUDONYM_KEY

    @model_validator(mode="after")
    def _require_log_pseudonym_key(self) -> "Settings":
        """Spec 096, criterio 1.6: staging y producción no arrancan sin su clave
        del seudónimo, ni con la de desarrollo. Con la de este repositorio, el
        seudónimo de un teléfono se deshace probando todos los números."""
        if self.environment.strip().lower() not in _PSEUDONYM_KEY_ENVIRONMENTS:
            return self
        if self._log_pseudonym_key_missing:
            raise ValueError(
                f"Refusing to boot in {self.environment} without its own log pseudonym key: "
                "set NEXUS_LOG_PSEUDONYM_KEY (secret nexus/<ws>/log-pseudonym)."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

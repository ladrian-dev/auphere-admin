import "server-only";

import type { ClockFormat } from "@nexus/ui/lib/clock";

import { clientIpHeader } from "./client-ip";
import { env } from "./env";
import { mintPrincipalToken, mintServiceToken } from "./jwt";
import type { Principal } from "./principal";

/**
 * Typed client for the API's ``/console/*`` family (CP-03/CP-04).
 *
 * Written clean — NOT copied from apps/admin. The differences are the
 * point:
 *
 *  - there is no static credential: every call mints a fresh 60-second
 *    EdDSA token for the CURRENT principal (``mintPrincipalToken``);
 *  - the client never sends ``tenant_id``/``partner_id`` — the API does
 *    not accept them, clients are addressed by ``external_client_ref``;
 *  - ``BackendError`` keeps the same three fields as the admin's
 *    (``status``, ``url``, ``body``) so error handling stays interchangeable.
 */
export class BackendError extends Error {
  constructor(
    public readonly status: number,
    public readonly url: string,
    public readonly body: unknown,
    /** Spec 087 (R15): the API's `x-request-id`, so a ticket can name the request. */
    public readonly requestId: string | null = null,
  ) {
    super(
      `backend ${status} ${url}: ${
        typeof body === "string" ? body.slice(0, 200) : JSON.stringify(body).slice(0, 200)
      }`,
    );
    this.name = "BackendError";
  }
  /** FastAPI ``detail`` when present — the message a partner should read. */
  get detail(): string {
    const b = this.body as { detail?: unknown } | null;
    if (b && typeof b === "object" && typeof b.detail === "string") return b.detail;
    return this.message;
  }

  /**
   * The closed-vocabulary code when the endpoint answers with a structured
   * ``detail`` — ``{"code": "tier_below_usage", ...}``.
   *
   * Without this, a structured detail falls through to ``message``, which
   * carries the raw JSON of the backend response. Putting that in front of a
   * person is exactly what principle III forbids: the screen writes the
   * sentence, the API only names the case.
   */
  get code(): string | null {
    const b = this.body as { detail?: unknown } | null;
    const detail = b && typeof b === "object" ? b.detail : null;
    if (detail && typeof detail === "object" && typeof (detail as { code?: unknown }).code === "string") {
      return (detail as { code: string }).code;
    }
    return null;
  }

  /** Extra fields the structured detail carried, minus the code. */
  get info(): Record<string, unknown> {
    const b = this.body as { detail?: unknown } | null;
    const detail = b && typeof b === "object" ? b.detail : null;
    if (detail && typeof detail === "object") {
      const rest = { ...(detail as Record<string, unknown>) };
      delete rest.code;
      return rest;
    }
    return {};
  }
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
type Opts = {
  method?: Method;
  body?: unknown;
  optional?: boolean;
  signal?: AbortSignal;
  /** Extra request headers — e.g. `If-Match` on the Inbox's take over / give back (spec 030). */
  headers?: Record<string, string>;
  /**
   * Spec 062: time limit per attempt. Reads get `READ_TIMEOUT_MS` by default;
   * writes get none, because the builder can legitimately take minutes.
   */
  timeoutMs?: number;
  /**
   * Spec 062: the call can be repeated without effect, so a timeout, a cut
   * connection or a 5xx is retried once. Defaults to `true` for GET only; a
   * POST that only reads (the session lookup) says so explicitly.
   */
  idempotent?: boolean;
};

/**
 * La IP del visitante, reenviada a la API.
 *
 * Sin esto la API ve la IP de salida de este BFF para todo el mundo, y su cubo
 * de ritmo «por IP» deja de ser por IP. Se lee de las cabeceras entrantes, que
 * aquí sí pone la plataforma. Si `next/headers` no está disponible —fuera de
 * una petición— no se manda nada y la API cae a su cubo único.
 */
async function forwardedClientIp(): Promise<Record<string, string>> {
  try {
    const { headers } = await import("next/headers");
    return clientIpHeader(await headers());
  } catch {
    return {};
  }
}

/** Spec 056 (10.2): the session lookup's time limit. */
const SESSION_TIMEOUT_MS = 5_000;
/**
 * Spec 062: a read's time limit per attempt. The prod API answered every
 * request of 2026-11-03..16 within 10.3 s (p99 under 0.33 s); a read that has
 * not answered in 15 s is lost on the way, not being worked on.
 */
const READ_TIMEOUT_MS = 15_000;
/** Spec 062: one try and, when it is safe, one retry. Never more. */
const ATTEMPTS = 2;

/** A failure that may pass on its own: no answer (network, timeout) or the API's 5xx. */
function passing(err: unknown): boolean {
  if (err instanceof BackendError) return err.status >= 500;
  // `AbortSignal.timeout` rejects with a DOMException, which is not an `Error` everywhere.
  const name = typeof err === "object" && err !== null ? (err as { name?: unknown }).name : undefined;
  return err instanceof TypeError || name === "TimeoutError" || name === "AbortError";
}

/**
 * Codes that undici puts in `cause` when the connection never opened: the
 * request was not sent, so not even a write reached the API.
 */
const NEVER_SENT = new Set(["UND_ERR_CONNECT_TIMEOUT", "ECONNREFUSED", "ENOTFOUND", "EAI_AGAIN", "EHOSTUNREACH", "ENETUNREACH"]);

/** The system code behind `fetch failed`; with several addresses it comes grouped in an `AggregateError`. */
function causeCode(err: unknown): string | undefined {
  const cause = (err as { cause?: unknown } | null)?.cause as { code?: unknown; errors?: unknown } | undefined;
  if (!cause || typeof cause !== "object") return undefined;
  if (typeof cause.code === "string") return cause.code;
  if (Array.isArray(cause.errors)) {
    const inner = cause.errors.find((e) => typeof (e as { code?: unknown } | null)?.code === "string") as { code: string } | undefined;
    return inner?.code;
  }
  return undefined;
}

function neverSent(err: unknown): boolean {
  return err instanceof TypeError && NEVER_SENT.has(causeCode(err) ?? "");
}

/**
 * Spec 062: every attempt mints its own token (`mint`). The API consumes each
 * `jti` on first sight, so a retry with the same token is a 401 by design —
 * that is what sent people back to /login on 2026-11-17.
 */
async function request<T>(mint: () => Promise<string>, path: string, opts: Opts = {}): Promise<T | null> {
  const method = opts.method ?? "GET";
  const idempotent = opts.idempotent ?? method === "GET";
  const timeoutMs = opts.timeoutMs ?? (method === "GET" ? READ_TIMEOUT_MS : undefined);
  for (let attempt = 1; ; attempt++) {
    try {
      return await attemptOnce<T>(await mint(), path, method, opts, timeoutMs);
    } catch (err) {
      const again = attempt < ATTEMPTS && !opts.signal?.aborted && (neverSent(err) || (idempotent && passing(err)));
      if (!again) throw err;
      console.warn(
        JSON.stringify({
          event: "console.backend_retry",
          method,
          path: path.split("?")[0],
          attempt,
          reason: err instanceof BackendError ? `http_${err.status}` : (causeCode(err) ?? (err as { name?: string }).name ?? "unknown"),
        }),
      );
    }
  }
}

async function attemptOnce<T>(token: string, path: string, method: Method, opts: Opts, timeoutMs: number | undefined): Promise<T | null> {
  const url = `${env().NEXUS_BACKEND_URL}${path}`;
  const limit = timeoutMs !== undefined ? AbortSignal.timeout(timeoutMs) : undefined;
  const signal = limit && opts.signal ? AbortSignal.any([limit, opts.signal]) : (limit ?? opts.signal);
  const res = await fetch(url, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/json",
      ...(await forwardedClientIp()),
      ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(opts.headers ?? {}),
    },
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    cache: "no-store",
    signal,
  });
  if (res.status === 404 && opts.optional) return null;
  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  if (!res.ok) throw new BackendError(res.status, url, parsed, res.headers.get("x-request-id"));
  return parsed as T;
}

// ── response types (mirror api/console/schemas.py — metadata only) ─────

export type GoogleCallback = {
  outcome: "session" | "signup_pending";
  session_token?: string | null;
  expires_at?: string | null;
  signup_token?: string | null;
  /** A dónde volver. Sale del `state` FIRMADO, no de la URL (spec 009). */
  return_to?: string | null;
};

export type SignupLookup = {
  email: string;
  provider: "google" | null;
  expires_at: string;
};

export type SignupCompleted = {
  session_token: string;
  expires_at: string;
  partner_slug: string;
  role: "owner";
};

export type Quota = {
  max_clients: number;
  used_clients: number;
  remaining_clients: number;
  max_channels_per_client: number;
};
export type Me = {
  user_id: string;
  email: string;
  display_name: string | null;
  role: string;
  permissions: string[];
  membership_id: string;
  partner: { slug: string; name: string; status: string };
  quota: Quota;
  // CO-08 §10 — la bandera del Companion por partner. La puerta real está en
  // el backend (`companion:use` Y la bandera); esto es solo lo que decide si
  // se monta la burbuja. Apagada es AUSENCIA, no un botón gris con tooltip.
  companion_enabled: boolean;
  /** Spec 032: the modules Auphere gave this partner. */
  modules?: string[];
  /** Spec 047 (R55.2): the frame this partner sees. `v2` only once Auphere
   *  activated the new console; absent on older API responses = `v1`. */
  console_version?: ConsoleVersion;
};
export type ConsoleVersion = "v1" | "v2";

/** Spec 047 — `GET /console/jobs/{job_id}` (`contracts/console-api.md`). The
 *  console polls it with a growing wait (1, 2, 4… 10 s). No cost (C9); a
 *  failure travels as `error_code` only and the console owns the words. */
export type JobKind =
  | "client_read"
  | "client_builder"
  | "agent_draft"
  | "tests"
  | "publish"
  | "fix"
  | "copilot"
  | "quality_check"
  | "suggestions";
export type JobStatus = "queued" | "running" | "done" | "failed";
export type Job = {
  job_id: string;
  kind: JobKind;
  status: JobStatus;
  agent_id: string | null;
  progress: { step?: string | null; blocks?: unknown[] } & Record<string, unknown>;
  questions: Record<string, unknown>[] | null;
  result: Record<string, unknown> | null;
  error_code: string | null;
  created_at: string;
  finished_at: string | null;
};
export type JobAccepted = { job_id: string };

/** Spec 047 (R47.2) — `GET /console/search?q=`, the ⌘K palette. Only
 *  actions the person may do come back (§V). Labels are the console's:
 *  screens and actions travel as stable keys. */
export type SearchResult = {
  clients: { ref: string; name: string; niche: string | null }[];
  agents: { agent_id: string; name: string; client_ref: string; client_name: string }[];
  screens: { key: string; href: string }[];
  actions: { key: string; href: string }[];
};
export type ClientSummary = {
  external_client_ref: string;
  name: string;
  status: "provisioning" | "active" | "paused" | "archived";
  timezone: string;
  /** Spec 091 (contracts/api-fields.md): the business's effective format — the one chosen in its ficha, else its country's. Only the API decides it. */
  clock?: ClockFormat;
  created_at: string;
  updated_at: string;
  /** Spec 016 (R2.1): the channel gate is closed for this client — same
   *  reading as ``health.missing`` containing ``quota``. */
  out_of_quota?: boolean;
  /** Owner, 2026-10-20: Auphere covers this client's consumption (Admin only). */
  unlimited_consumption?: boolean;
  /** Spec 017 (R9.1): read once per page; absent on older API responses. */
  setup?: ClientSetup;
  quota?: ClientQuota | null;
  conversations_7d?: number;
  /** Spec 024: who the ACTIVE agent answers; `null` without an active version. */
  audience?: ClientAudience | null;
};
/** Spec 024 (Requisito 3.1): «Responde solo a N números» comes from here. */
export type ClientAudience = { mode: "everyone" | "list"; count: number };
export type ClientHealth = {
  whatsapp_connected: boolean;
  display_phone_number: string | null;
  agent_version: number | null;
  agent_configured: boolean;
  ready: boolean;
  /** ``agent`` · ``whatsapp`` · ``quota`` · ``activation`` — in that order (spec 016, R2.7). */
  missing: Array<"agent" | "whatsapp" | "quota" | "activation" | (string & {})>;
};
/** Spec 017 (R1.1, R9.1): the four steps between a client and «atendiendo». */
export type ClientSetup = { agent: boolean; channel: boolean; quota: boolean; active: boolean };
export type SetupStep = "agent" | "channel" | "quota" | "activation";
/** The record adds the first pending step in the fixed order; `null` when serving. */
export type ClientSetupDetail = ClientSetup & { next: SetupStep | null };
/** Spec 027: the client cap and what is left, in cents of USD. */
export type ClientQuota = { cap_cents: number; remaining_cents: number; currency?: string };
export type Client = ClientSummary & {
  health: ClientHealth;
  /** Spec 017 R1: desde cuándo atiende, derivado de la última pieza que se lo
   *  permitió (versión publicada o canal conectado). `null` si le falta algo. */
  serving_since?: string | null;
  /** The sector of the template the agent was seeded from; `null` for a hand-written agent. */
  sector: string | null;
  setup: ClientSetupDetail;
  quota: ClientQuota | null;
};
export type ClientPage = { items: ClientSummary[]; total: number; limit: number; offset: number };
export type ClientCreated = {
  external_client_ref: string;
  status: string;
  agent_status: string;
  whatsapp_connected: boolean;
  quota: Quota;
};
export type AgentVersion = {
  version: number;
  status: "staged" | "active" | "archived";
  system_prompt: string;
  tools: string[];
  seed_template_ref: string | null;
  created_by: string | null;
  created_at: string;
  promoted_at: string | null;
  promoted_by: string | null;
};
/** Spec 017 R3.1: qué pantallas de la ficha difieren entre el borrador y la
 *  versión activa, para que la pestaña lleve su punto. Vacío sin borrador. */
export type DraftScreen = "settings" | "capabilities" | "knowledge" | "prompt";

export type AgentBundle = { active_version: number | null; versions: AgentVersion[]; draft_screens: DraftScreen[] };

/** Spec 030 (R14): one of a client's agents. The principal — the oldest
 *  active one — answers on every number without an agent of its own. */
export type ClientAgent = {
  id: string;
  name: string;
  status: "active" | "archived";
  is_principal: boolean;
  channels: { id: string; display: string }[];
  active_version: number | null;
  draft_version: number | null;
  /** Spec 047 (25, 26.1): la vida guardada, el estado visible que toda la
   *  consola enseña igual, si es el agente por defecto y la pestaña que abre.
   *  Ausentes en respuestas de antes de la ola 4. */
  lifecycle?: string | null;
  pause_reason?: string | null;
  is_default?: boolean;
  visible_state?: { code: string; tone: string; reason: string | null } | null;
  opens?: "builder" | "channels" | "overview" | null;
  /** Spec 047 (35): Recepción según la versión publicada. */
  is_reception?: boolean;
  /**
   * Spec 057 (5.3): `prepared` si el borrador lleva la agenda y la versión activa
   * no; `on` si la activa la lleva. Ausente en respuestas de antes.
   */
  agenda?: "none" | "prepared" | "on";
};

/** Spec 017 R3.2: qué cambia el borrador respecto a la versión que atiende
 *  ahora. Claves, no frases: la consola las traduce. */
export type DraftDiff = {
  version: { draft: number; active: number | null };
  settings: { field: string; before: unknown; after: unknown }[];
  capabilities: { name: string; kind: "tool" | "skill"; change: "enabled" | "disabled"; before: unknown; after: unknown }[];
  knowledge: { id: string; title: string; change: "added" | "removed" }[];
  prompt: { before: string; after: string };
};
export type Channel = {
  id: string;
  type: string;
  provider: string;
  provider_identifier: string;
  status: string;
  role: string | null;
  last_health_check_at: string | null;
  created_at: string;
};
export type ConversationMeta = {
  id: string;
  channel_id: string;
  channel_type: string | null;
  status: string;
  agent_active: boolean;
  started_at: string;
  last_activity_at: string;
  turns: number;
  inbound_messages: number;
  outbound_messages: number;
  failed_messages: number;
  escalated: boolean;
  avg_latency_ms: number | null;
  duration_seconds: number | null;
  /** Spec 024: inbounds left unanswered because the sender is not on the allowed list. */
  unanswered?: { count: number; reason: "not_admin" } | null;
};
export type ConversationPage = { items: ConversationMeta[]; total: number; limit: number; offset: number };
export type ConversationStats = {
  since: string;
  until: string;
  conversations: number;
  open: number;
  escalated: number;
  closed: number;
  turns: number;
  failed_messages: number;
  avg_latency_ms: number | null;
  /** Spec 024 */
  unanswered_messages?: number;
};
export type UsageBucket = {
  external_client_ref: string | null;
  client_name: string | null;
  meter: string;
  source: "channel" | "qa";
  quantity: number;
  billable_qty: number;
  records: number;
};
export type UsageReport = {
  since: string;
  until: string;
  buckets: UsageBucket[];
  totals_by_meter: Record<string, number>;
  total_records: number;
};
/** Spec 086 (UI-5): one client of the partner in Métricas's selector (`GET /console/usage/clients`). */
export type UsageClientOption = { ref: string; name: string };
export type AuditEntry = {
  id: string;
  at: string;
  actor: string;
  /** Spec 029: who wrote it, so the row draws a face or an icon. */
  actor_kind?: "person" | "companion" | "auphere" | "api_key" | "machine" | "system";
  /** Spec 073 (1.4): la persona por su nombre (o su correo, si no se sabe). `actor` es lo que usa el filtro. */
  actor_name?: string | null;
  /** Spec 073 (1.3): del equipo del partner o de un cliente. */
  actor_scope?: "partner" | "client" | null;
  action: string;
  category?: string | null;
  /** `critical` marks what cannot be undone: deleting a client, revoking a key. */
  severity?: string;
  target: string;
  external_client_ref: string | null;
  client_name: string | null;
  summary: string;
  /** Spec 047 (49.1): desde dónde (la consola, la consola lite, la app, Auphere, la API o solo). */
  origin?: "console" | "lite_web" | "app" | "admin" | "api" | "system";
  /** Spec 047 (49.1): lo sensible, marcado. */
  sensitive?: boolean;
  /** «{n} más como esta»: filas seguidas iguales que la API juntó en esta. */
  more_like_this?: number;
};
export type AuditPage = { items: AuditEntry[]; next_cursor: string | null };
export type Member = {
  id: string;
  email: string;
  display_name: string | null;
  role: string;
  status: string;
  accepted_at: string | null;
  created_at: string;
  is_you: boolean;
};
export type Invitation = {
  id: string;
  email: string;
  role: string;
  status: string;
  expires_at: string;
  created_at: string;
};
export type InvitationCreated = Invitation & { accept_path: string; email_sent: boolean };
export type Team = { members: Member[]; invitations: Invitation[] };
export type InvitationLookup = { partner_name: string; email: string; role: string; expires_at: string };
/** Accepting also opens the session (auto-login) — see `api/console/invitations.py`. */
export type InvitationAccepted = {
  membership_id: string;
  partner: { slug: string; name: string; status: string };
  role: string;
  token: string;
  expires_at: string;
};
/**
 * The principal as the API resolves it (`api/console/schemas_auth.py`).
 * `access` is the whole authorization answer: `ok` renders the console,
 * anything else renders `/no-access`. It is the API's job, not ours — this
 * app has no database to check it against.
 */
export type ApiPrincipal = {
  user_id: string;
  email: string;
  display_name: string | null;
  locale: string;
  access: "ok" | "no_membership" | "suspended" | "disabled";
  membership_id: string | null;
  partner_id: string | null;
  partner_slug: string | null;
  partner_name: string | null;
  partner_status: string | null;
  role: string | null;
  permissions: string[];
  console_enabled: boolean;
  /** Spec 030: `partner` ve su cartera; `client` es la persona de un cliente. */
  kind: "partner" | "client";
  client_name: string | null;
  modules: string[];
};
export type LoginResult = { token: string; expires_at: string; principal: ApiPrincipal };
export type ApiKey = {
  id: string;
  type: "live" | "test";
  prefix_snippet: string;
  scopes: string[];
  allowed_origins: string[];
  last_used_at: string | null;
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
  grace_expires_at: string | null;
};
export type ApiKeyCreated = ApiKey & { plaintext: string };
export type ReceiptSummary = {
  invoice_id: string;
  period_year: number;
  period_month: number;
  total_usd: number;
  currency: string;
  status: string;
  issued_at: string | null;
  due_date: string;
};
import type { CancelOut, CheckoutOut, MembershipOut } from "./backend/membership";

export type { CancelOut, CheckoutOut, MembershipOut, TierOut } from "./backend/membership";

export type Billing = {
  billing_email: string | null;
  contact_email: string | null;
  receipts: ReceiptSummary[];
  /** Spec 034: the plans exist only when this is on (they belong to the Teammate). */
  memberships_enabled?: boolean;
};

// ── client factory ─────────────────────────────────────────────────────

/** Query-string builder shared by every lane module. */
export const q = (params: Record<string, string | number | boolean | undefined | null>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  const out = s.toString();
  return out ? `?${out}` : "";
};

/** One authenticated call: mints a fresh 60 s token, then requests. */
export type Call = <T>(path: string, opts?: Opts) => Promise<T>;
export type { Opts };

/**
 * Lane modules (``lib/backend/<lane>.ts``) export ``<lane>Api(call)`` and
 * are spread into ``backendFor`` below. Keeps this file from being the
 * merge hotspot of every package.
 */
import { agendaApi } from "./backend/agenda";
import { schedulesApi } from "./backend/schedules";
import { supportApi } from "./backend/support";
import { agentConnectorsApi } from "./backend/agent-connectors";
import { agentDraftApi } from "./backend/agent-draft";
import { agentImproveApi } from "./backend/agent-improve";
import { agentKnowledgeApi } from "./backend/agent-knowledge";
import { agentLifeApi } from "./backend/agent-life";
import { agentQualityApi } from "./backend/agent-quality";
import { agentToolsApi } from "./backend/agent-tools";
import { builderApi } from "./backend/builder";
import { capabilitiesApi } from "./backend/capabilities";
import { adsApi } from "./backend/ads";
import { channelConfigApi } from "./backend/channel-config";
import { channelsApi } from "./backend/channels";
import { clientAccessApi } from "./backend/client-access";
import { clientReportApi } from "./backend/client-report";
import { companionApi } from "./backend/companion";
import { contactsApi } from "./backend/contacts";
import { homeUsageApi } from "./backend/home-usage";
import { inboxApi } from "./backend/inbox";
import { inboxCorrectionsApi } from "./backend/inbox-corrections";
import { liteApi } from "./backend/lite";
import { modelQualityApi } from "./backend/model-quality";
import { modelsApi } from "./backend/models";
import { onboardingApi } from "./backend/onboarding";
import { playgroundApi } from "./backend/playground";
import { reservasApi } from "./backend/reservas";
import { reservasTemplatesApi } from "./backend/reservas-templates";
import { teammatesApi } from "./backend/teammates";
export type { ExecMode, LocalExecCeiling, LocalExecPolicy, LocalExecPref } from "./backend/teammates";
import { workstationApi, workstationPartnerApi } from "./backend/workstation";

/** Mint-per-call function for a principal (also used by route handlers that stream). */
export function callFor(principal: Principal): Call {
  const claims = { userId: principal.userId, partnerId: principal.partnerId, role: principal.role };
  return async <T>(path: string, opts?: Opts): Promise<T> => {
    return (await request<T>(() => mintPrincipalToken(claims), path, opts)) as T;
  };
}

/** Raw token for a principal — ONLY for streaming route handlers that must forward SSE. */
export async function tokenFor(principal: Principal): Promise<string> {
  return mintPrincipalToken({ userId: principal.userId, partnerId: principal.partnerId, role: principal.role });
}

/** A backend client bound to a principal. Every method mints its own token. */
export function backendFor(principal: Principal) {
  const call = callFor(principal);
  const enc = encodeURIComponent;
  return {
    /**
     * El código que lleva ESTA sesión a la app de escritorio (spec 009, R3.1).
     *
     * Va con la credencial de la persona y no con la de servicio: la API lo
     * emite para quien lo pide y para nadie más, así que quién pide tiene que
     * viajar en el token.
     */
    issueSessionCode: (body: { code_challenge: string }): Promise<{ code: string }> =>
      call<{ code: string }>("/console/auth/session-code", { method: "POST", body }),
    // lane modules — each lane owns its file under lib/backend/
    ...agentToolsApi(call),
    // Spec 047 (historia 2): the agent's one draft, with If-Match.
    ...agentDraftApi(call),
    // Spec 047 (historia 7): el constructor de agentes y sus propuestas.
    ...builderApi(call),
    // Spec 047 (historias 8 y 9): playground, pruebas, revisión y «Guardar».
    ...agentQualityApi(call),
    // Spec 047 (historias 18 a 20): la vida del agente, el copiloto y el constructor del cliente.
    ...agentLifeApi(call),
    // Spec 047 (historia 22): el conocimiento propio de cada agente y «Enseñar».
    ...agentKnowledgeApi(call),
    // Spec 047 (historias 10 y 11): la página de cada canal, su menú y el enlace del dueño por agente.
    ...channelConfigApi(call),
    ...adsApi(call),
    // Spec 083: el informe de un cliente para unas fechas.
    ...clientReportApi(call),
    // Spec 047 (historias 31 y 32): el rendimiento y las mejoras de cada agente.
    ...agentImproveApi(call),
    // Spec 047 (historia 21): los conectores de cada agente y la página de cada conexión.
    ...agentConnectorsApi(call),
    // Spec 057: la agenda de cada agente («Agenda (Reservas)» en Conectores).
    ...agendaApi(call),
    ...schedulesApi(call),
    // Spec 087: Soporte.
    ...supportApi(call),
    // Spec 047 (historia 23): Agente › Avanzado › Calidad.
    ...modelQualityApi(call),
    // Spec 017 (R5): herramientas y habilidades, en una sola lectura.
    ...capabilitiesApi(call),
    ...playgroundApi(call),
    ...channelsApi(call),
    ...companionApi(call),
    ...homeUsageApi(call),
    // Spec 030: the client console (`/console/lite/*`).
    ...liteApi(call),
    ...inboxApi(call),
    // Spec 047 (historia 32): «Corregir esta respuesta». «Agentes» y «Negocio» del
    // cliente salieron con la spec 056 (requisito 2.1).
    ...inboxCorrectionsApi(call),
    // Spec 043: Reservas (`/console/lite/reservas/*`).
    ...reservasApi(call),
    // Spec 086 (R6): the client's contacts (`/console/lite/contacts`), for Reservas and, later, Contactos.
    ...contactsApi(call),
    // Spec 043, requisito 15: how its WhatsApp templates stand (Ajustes).
    ...reservasTemplatesApi(call),
    // Spec 056 (requisito 3): la pestaña «Acceso» de un cliente (owner y admin).
    ...clientAccessApi(call),
    ...modelsApi(call),
    ...onboardingApi(call),
    ...workstationApi(call),
    ...workstationPartnerApi(call),
    ...teammatesApi(call),

    me: () => call<Me>("/console/me"),

    listClients: (p: { q?: string; status?: string; sort?: string; order?: string; limit?: number; offset?: number } = {}) =>
      call<ClientPage>(`/console/clients${q(p)}`),
    getClient: (ref: string) => call<Client>(`/console/clients/${enc(ref)}`),
    createClient: (body: { external_client_ref: string; name: string; timezone?: string; placeholders?: Record<string, unknown> }) =>
      call<ClientCreated>("/console/clients", { method: "POST", body }),
    updateClient: (ref: string, body: { name?: string; timezone?: string }) =>
      call<Client>(`/console/clients/${enc(ref)}`, { method: "PATCH", body }),
    setClientStatus: (ref: string, status: "active" | "paused" | "archived") =>
      call<Client>(`/console/clients/${enc(ref)}/status`, { method: "POST", body: { status } }),
    deleteClient: (ref: string, confirmName: string) =>
      call<null>(`/console/clients/${enc(ref)}`, { method: "DELETE", body: { confirm_name: confirmName } }),

    // Spec 030: every «agent» call takes the agent as `?agent=`; without it,
    // the API acts on the principal agent — what a client with one gets.
    getAgent: (ref: string, agent?: string) => call<AgentBundle>(`/console/clients/${enc(ref)}/agent${q({ agent })}`),
    getDraftDiff: (ref: string, agent?: string) => call<DraftDiff>(`/console/clients/${enc(ref)}/agent/draft-diff${q({ agent })}`),
    stageAgentVersion: (ref: string, body: { system_prompt: string; tools?: string[] }, agent?: string) =>
      call<AgentVersion>(`/console/clients/${enc(ref)}/agent/versions${q({ agent })}`, { method: "POST", body }),
    /** `origin` (spec 017 R3.3) dice desde qué superficie se pulsó: la barra
     *  del borrador o la pestaña «Agente». Es contexto de auditoría, no un
     *  interruptor de comportamiento — publicar es el mismo acto. */
    publishAgentVersion: (ref: string, version: number, origin?: "draft_bar" | "agent_tab", agent?: string) =>
      call<AgentVersion>(`/console/clients/${enc(ref)}/agent/versions/${version}/publish${q({ agent })}`, {
        method: "POST",
        // `body` va como objeto: el ayudante es quien serializa. Pasarlo ya
        // serializado lo codifica dos veces y la API responde 422.
        ...(origin ? { body: { from: origin } } : {}),
      }),
    rollbackAgentVersion: (ref: string, version: number, agent?: string) =>
      call<AgentVersion>(`/console/clients/${enc(ref)}/agent/versions/${version}/rollback${q({ agent })}`, { method: "POST" }),

    listAgents: (ref: string) => call<ClientAgent[]>(`/console/clients/${enc(ref)}/agents`),
    /** A new agent with its draft sown from a template; it answers nowhere
     *  until it is published and a number is given to it. */
    createAgent: (ref: string, body: { name: string; seed_template: string; placeholders: Record<string, unknown> }) =>
      call<ClientAgent>(`/console/clients/${enc(ref)}/agents`, { method: "POST", body }),
    updateAgent: (ref: string, agentId: string, body: { name: string } | { status: "archived" }) =>
      call<ClientAgent>(`/console/clients/${enc(ref)}/agents/${enc(agentId)}`, { method: "PATCH", body }),
    assignChannelAgent: (ref: string, channelId: string, agentId: string) =>
      call<{ channel_id: string; agent_id: string }>(`/console/clients/${enc(ref)}/channels/${enc(channelId)}/agent`, {
        method: "PATCH",
        body: { agent_id: agentId },
      }),

    listChannels: (ref: string) => call<Channel[]>(`/console/clients/${enc(ref)}/channels`),
    listConversations: (ref: string, p: { status?: string; escalated?: boolean; with_errors?: boolean; limit?: number; offset?: number } = {}) =>
      call<ConversationPage>(`/console/clients/${enc(ref)}/conversations${q(p)}`),
    conversationStats: (ref: string, days = 30) =>
      call<ConversationStats>(`/console/clients/${enc(ref)}/conversations/stats${q({ days })}`),

    usage: (p: { days?: number; client?: string; source?: string } = {}) => call<UsageReport>(`/console/usage${q(p)}`),
    /** Spec 086 (UI-5): every client of the partner, by name, for whoever has `usage:read` (billing too). */
    usageClients: () => call<{ items: UsageClientOption[] }>("/console/usage/clients"),
    audit: (p: { limit?: number; cursor?: string; actor?: string; action?: string; client?: string } = {}) =>
      call<AuditPage>(`/console/audit${q(p)}`),

    team: () => call<Team>("/console/team"),
    invite: (body: { email: string; role: string }) => call<InvitationCreated>("/console/team/invitations", { method: "POST", body }),
    revokeInvitation: (id: string) => call<null>(`/console/team/invitations/${enc(id)}`, { method: "DELETE" }),
    changeMemberRole: (id: string, role: string) => call<Member>(`/console/team/members/${enc(id)}/role`, { method: "PATCH", body: { role } }),
    changeMemberStatus: (id: string, status: "active" | "suspended") =>
      call<Member>(`/console/team/members/${enc(id)}/status`, { method: "PATCH", body: { status } }),
    removeMember: (id: string) => call<null>(`/console/team/members/${enc(id)}`, { method: "DELETE" }),

    listKeys: () => call<ApiKey[]>("/console/keys"),
    createKey: (body: { type?: "live" | "test"; scopes?: string[]; allowed_origins?: string[] }) =>
      call<ApiKeyCreated>("/console/keys", { method: "POST", body }),
    rotateKey: (id: string, graceHours = 24) => call<ApiKeyCreated>(`/console/keys/${enc(id)}/rotate`, { method: "POST", body: { grace_hours: graceHours } }),
    revokeKey: (id: string) => call<ApiKey>(`/console/keys/${enc(id)}/revoke`, { method: "POST" }),

    billing: () => call<Billing>("/console/billing"),
    /** Stripe's invoice of one card charge (owner, 2026-10-20). */
    chargeInvoice: (chargeId: string) => call<{ url: string }>(`/console/billing/charges/${chargeId}/invoice`),
    /** The partner sets where billing notices go (owner, 2026-10-20). */
    setBillingEmail: (billing_email: string | null) =>
      call<{ billing_email: string | null }>("/console/billing/email", { method: "PUT", body: { billing_email } }),
    membership: () => call<MembershipOut>("/console/billing/membership"),
    startCheckout: (tier_code: string) =>
      call<CheckoutOut>("/console/billing/checkout", { method: "POST", body: { tier_code } }),
    /** Spec 041: the card on file and how it is charged. */
    billingCard: () => call<BillingCardView>("/console/billing/card"),
    startCard: () => call<CheckoutOut>("/console/billing/card", { method: "POST" }),
    deleteCard: () => call<null>("/console/billing/card", { method: "DELETE" }),
    setCharging: (body: { mode: string; recharge_threshold_cents?: number | null; recharge_amount_cents?: number | null }) =>
      call<BillingCardView>("/console/billing/charging", { method: "PUT", body }),
    buyCredit: (amount_cents: number) =>
      call<CheckoutOut>("/console/billing/credit", { method: "POST", body: { amount_cents } }),
    billingPortal: () => call<{ url: string }>("/console/billing/portal"),
    cancelSubscription: () =>
      call<CancelOut>("/console/billing/subscription", { method: "DELETE" }),
  };
}

export type Backend = ReturnType<typeof backendFor>;

/**
 * Pre-session calls: login, session lookup, logout and the two invitation
 * endpoints. All authenticated with the BFF's **service token** (`svc:
 * "console"`), because there is no principal yet — the API mints none of
 * this from the browser, only from this server.
 */
/** Spec 041: the partner's card on file, how it is charged, and its charges. */
export type BillingCardView = {
  card: { brand: string | null; last4: string | null; exp_month: number | null; exp_year: number | null } | null;
  mode: "manual" | "auto_recharge" | "postpaid";
  recharge_threshold_cents: number | null;
  recharge_amount_cents: number | null;
  credit_limit_cents: number;
  /** A postpaid charge did not go through: no more consumption on credit. */
  credit_frozen?: boolean;
  owed_cents: number;
  paused_reason: string | null;
  failed_attempts: number;
  charges: Array<{
    id: string;
    kind: "auto_recharge" | "postpaid";
    amount_cents: number;
    period: string | null;
    status: "pending" | "action_required" | "paid" | "failed";
    failure_code: string | null;
    /** Stripe's page to confirm a charge the bank wants authenticated. */
    action_url?: string | null;
    /** Stripe issued an invoice for it: `/api/billing/charges/{id}/invoice` opens it. */
    has_invoice?: boolean;
    created_at: string;
    settled_at: string | null;
  }>;
};

/** Spec 040: what the owner's page learns from a signup link. */
export type ChannelSignupLinkInfo = {
  state: "valid" | "used" | "expired" | "revoked" | "unknown";
  business_name: string | null;
  /** Spec 085: the channel the link connects (`null` on a dead link).
   *  Spec 097: `calendar`, a professional's own Google Calendar.
   *  Spec 100: `calendar_center`, the business's all-bookings calendar (no `staff_name`). */
  channel?: "whatsapp" | "instagram" | "messenger" | "calendar" | "calendar_center" | null;
  /** Spec 047 (31.5): `whatsapp_login` solo si Auphere activó la beta para el
   *  país del negocio. Spec 085: Instagram and Messenger are `meta_login`. */
  mode: "cloud_api" | "coexistence" | "whatsapp_login" | "meta_login" | null;
  expires_at: string | null;
  meta_app_id: string | null;
  meta_config_id: string | null;
  meta_graph_version: string | null;
  /** Spec 050: the Embedded Signup version (`meta_embedded_signup_version`). */
  meta_signup_version?: "v4" | "v5" | null;
  /** Spec 085 (081): Instagram with the linked Facebook Page, when configured. */
  meta_page_config_id?: string | null;
  /** Spec 097, a calendar link: who it is for (only while it is valid). */
  staff_name?: string | null;
  /** Spec 097, a calendar link: how that professional's calendar stands. A used
   *  link still says it, so the page can say «done» with the account. */
  calendar?: ChannelSignupCalendar | null;
};

/** Spec 097: the `CalendarStatus` of the lite; the account and the calendar only once connected. */
export type ChannelSignupCalendar = {
  status: "none" | "pending" | "connected" | "needs_calendar" | "needs_reauth" | "error";
  account: string | null;
  calendar_name: string | null;
};

/**
 * Spec 097: one calendar of the account. `used_by`: who on the team already uses it; on a
 * professional's link, `"center"` when it is the all-bookings calendar (spec 100, 6.1).
 */
export type ChannelSignupCalendarItem = { id: string; name: string; primary: boolean; used_by: string | null };

/** Spec 097: how the calendar stands after the professional's pass; the calendars only with `needs_calendar`. */
export type ChannelSignupCalendarNow = ChannelSignupCalendar & { calendars: ChannelSignupCalendarItem[] | null };

/** Spec 085: what the owner's Instagram / Messenger page gets back. */
export type ChannelSignupSocialResult = {
  status: "connected" | "choose";
  display_name: string | null;
  business_name: string | null;
  nonce: string | null;
  accounts: { id: string; name: string; username: string | null; picture_url: string | null }[];
};

export type ChannelSignupLinkDone = {
  status: "connected";
  channel_id: string;
  display_phone_number: string | null;
  business_name: string;
};

export const consoleService = {
  /** Spec 040: the owner has no account — the service credential carries the call. */
  async channelSignupInfo(token: string): Promise<ChannelSignupLinkInfo> {
    return (await request<ChannelSignupLinkInfo>(mintServiceToken, `/console/channel-signup/${encodeURIComponent(token)}`)) as ChannelSignupLinkInfo;
  },
  async channelSignupComplete(
    token: string,
    body: { code: string; waba_id: string; phone_number_id?: string; business_id?: string },
  ): Promise<ChannelSignupLinkDone> {
    return (await request<ChannelSignupLinkDone>(mintServiceToken, `/console/channel-signup/${encodeURIComponent(token)}`, {
      method: "POST",
      body,
    })) as ChannelSignupLinkDone;
  },
  /** Spec 085: the code from Facebook Login for Business, on the owner's device. */
  async channelSignupMetaSocial(token: string, code: string): Promise<ChannelSignupSocialResult> {
    return (await request<ChannelSignupSocialResult>(mintServiceToken, `/console/channel-signup/${encodeURIComponent(token)}/meta-social`, {
      method: "POST",
      body: { code },
    })) as ChannelSignupSocialResult;
  },
  /** Spec 085: the account the owner picked, only for the link that asked. */
  async channelSignupMetaSocialComplete(token: string, nonce: string, accountId: string): Promise<ChannelSignupSocialResult> {
    return (await request<ChannelSignupSocialResult>(
      mintServiceToken,
      `/console/channel-signup/${encodeURIComponent(token)}/meta-social/complete`,
      { method: "POST", body: { nonce, account_id: accountId } },
    )) as ChannelSignupSocialResult;
  },
  /** Spec 097: «Conectar con Google» — the provider's authorization for the link's professional. */
  async channelSignupCalendarStart(token: string): Promise<{ redirect_url: string }> {
    return (await request<{ redirect_url: string }>(mintServiceToken, `/console/channel-signup/${encodeURIComponent(token)}/calendar/start`, {
      method: "POST",
    })) as { redirect_url: string };
  },
  /** Spec 097: back from Google, the professional's pass now; connected, the link is used. */
  async channelSignupCalendarRefresh(token: string): Promise<ChannelSignupCalendarNow> {
    return (await request<ChannelSignupCalendarNow>(mintServiceToken, `/console/channel-signup/${encodeURIComponent(token)}/calendar/refresh`, {
      method: "POST",
    })) as ChannelSignupCalendarNow;
  },
  /** Spec 097: one of that account's calendars; the link is used. */
  async channelSignupCalendarChoose(token: string, calendarId: string): Promise<ChannelSignupCalendar> {
    return (await request<ChannelSignupCalendar>(mintServiceToken, `/console/channel-signup/${encodeURIComponent(token)}/calendar`, {
      method: "PUT",
      body: { calendar_id: calendarId },
    })) as ChannelSignupCalendar;
  },
  async lookupInvitation(token: string): Promise<InvitationLookup | null> {
    return request<InvitationLookup>(mintServiceToken, `/console/invitations/${encodeURIComponent(token)}`, { optional: true });
  },
  async acceptInvitation(token: string, body: { password: string; display_name?: string | null }): Promise<InvitationAccepted> {
    return (await request<InvitationAccepted>(mintServiceToken, `/console/invitations/${encodeURIComponent(token)}/accept`, {
      method: "POST",
      body,
    })) as InvitationAccepted;
  },
  /** 401 → wrong credentials (also: locked account). 429 → too many attempts. */
  async login(body: { email: string; password: string }): Promise<LoginResult> {
    return (await request<LoginResult>(mintServiceToken, "/console/auth/login", { method: "POST", body })) as LoginResult;
  },
  /**
   * Canjea el código de un solo uso de la app de escritorio (spec 009, R4).
   *
   * Va con la credencial de **servicio** y no con la de la persona, como el
   * login y la vuelta de Google: quien llega aquí todavía no es nadie. En la
   * API no hay ni una ruta `/console/*` sin credencial, y una suite de
   * aislamiento lo comprueba una por una.
   *
   * **Este método faltaba y la cáscara llamaba a la API por su cuenta.** El
   * docstring estaba escrito y la función no, así que el canje salía sin
   * credencial y staging contestaba `401 Missing bearer token`: se entraba en
   * el navegador y la aplicación se quedaba fuera, sin ruido.
   */
  async redeemSessionCode(body: {
    code: string;
    code_verifier: string;
  }): Promise<{ session_token: string; expires_at: string }> {
    return (await request<{ session_token: string; expires_at: string }>(
      mintServiceToken,
      "/console/auth/session-code/redeem",
      { method: "POST", body },
    )) as { session_token: string; expires_at: string };
  },
  /**
   * `null` when the token is unknown or expired — never an exception.
   *
   * Spec 056 (10.2): it runs on every console request, so it has a time limit
   * and ONE retry for what may be passing — a network failure, a timeout or a
   * 5xx. A 4xx is an answer and is not retried. Spec 056 (15.1): it also says
   * when the session ends (`session_expires_at`), which never moves.
   *
   * Spec 062: the retry is `request`'s, so each attempt carries its own token.
   * It used to reuse one: when the first attempt arrived late, the API had
   * already consumed its `jti`, answered the second with a 401, and a valid
   * session was read as «no session».
   */
  async session(token: string): Promise<(ApiPrincipal & { session_expires_at?: string | null }) | null> {
    try {
      const res = await request<{ principal: ApiPrincipal; expires_at?: string | null }>(mintServiceToken, "/console/auth/session", {
        method: "POST",
        body: { token },
        // A lookup: repeating it has no effect, although it is a POST.
        idempotent: true,
        timeoutMs: SESSION_TIMEOUT_MS,
      });
      return res?.principal ? { ...res.principal, session_expires_at: res.expires_at ?? null } : null;
    } catch (err) {
      if (err instanceof BackendError && err.status === 401) return null;
      throw err;
    }
  },
  /**
   * Pide el alta. **Siempre 202**, exista o no el correo: la API no
   * distingue, y esta capa tampoco puede hacerlo sin deshacer el trabajo.
   * `503` es la bandera apagada, y el llamante lo usa para NO pintar el
   * formulario — no para pintar un formulario con un error.
   */
  async startSignup(body: { email: string; locale: "es" | "en" }): Promise<void> {
    await request<{ status: "sent" }>(mintServiceToken, "/console/signup", { method: "POST", body });
  },
  /** `null` cuando el enlace está muerto — los cuatro casos son el mismo. */
  async lookupSignup(token: string): Promise<SignupLookup | null> {
    return request<SignupLookup>(mintServiceToken, `/console/signup/${encodeURIComponent(token)}`, { optional: true });
  },
  async completeSignup(
    token: string,
    body: { company_name: string; password: string; display_name?: string | null },
  ): Promise<SignupCompleted> {
    return (await request<SignupCompleted>(mintServiceToken, `/console/signup/${encodeURIComponent(token)}/complete`, {
      method: "POST",
      body,
    })) as SignupCompleted;
  },
  /**
   * ¿Se puede ofrecer Google? **Nunca lanza y nunca crea nada.**
   *
   * Un fallo del backend aquí significa «no lo sé», y no saberlo se trata como
   * «no hay»: no se anuncia lo que no se puede demostrar. Es un `GET` a un
   * endpoint sin efectos, no `\/start` — ése acuña un PKCE que viviría diez
   * minutos en Redis sin que nadie lo consuma.
   */
  async googleAvailable(): Promise<boolean> {
    try {
      const r = await request<{ available: boolean }>(mintServiceToken, "/console/auth/google/available");
      return r?.available === true;
    } catch {
      return false;
    }
  },
  async googleStart(
    intent: "login" | "signup",
    returnTo?: string,
  ): Promise<{ authorization_url: string }> {
    return (await request<{ authorization_url: string }>(mintServiceToken, "/console/auth/google/start", {
      method: "POST",
      // `return_to` viaja al servidor, que lo valida y lo mete FIRMADO en el
      // `state`. No se pone aquí en la URL: lo que no llega firmado por
      // nosotros, el callback no puede creérselo.
      body: returnTo ? { intent, return_to: returnTo } : { intent },
    })) as { authorization_url: string };
  },
  async googleCallback(body: { code: string; state: string }): Promise<GoogleCallback> {
    return (await request<GoogleCallback>(mintServiceToken, "/console/auth/google/callback", {
      method: "POST",
      body,
    })) as GoogleCallback;
  },
  /**
   * Pide el enlace para restablecer la contraseña (spec 011, R1).
   *
   * **Siempre 202**, tenga o no cuenta la dirección, falle o no el envío, y
   * esté o no pasada de tope. La API no distingue los cuatro casos y esta capa
   * tampoco puede hacerlo sin deshacer el trabajo: bastaría comparar dos
   * respuestas para saber qué direcciones están registradas.
   *
   * **No lleva `locale`**, a diferencia del alta: el correo va a la persona
   * dueña de la cuenta, que puede no ser quien rellenó el formulario, así que
   * el idioma lo decide la cuenta y no este navegador.
   */
  async startPasswordReset(body: { email: string }): Promise<void> {
    await request<{ status: "sent" }>(mintServiceToken, "/console/password-reset", { method: "POST", body });
  },
  /**
   * Canjea el enlace por una contraseña nueva.
   *
   * **No devuelve sesión y es la decisión D-5**: el canje acaba de cerrar todas
   * las sesiones de esa persona, así que abrir una aquí contradiría lo que se
   * acaba de hacer. Se vuelve a la entrada.
   */
  async finishPasswordReset(token: string, body: { password: string }): Promise<void> {
    await request<{ status: "reset" }>(mintServiceToken, `/console/password-reset/${encodeURIComponent(token)}`, {
      method: "POST",
      body,
    });
  },
  async logout(token: string): Promise<void> {
    await request<null>(mintServiceToken, "/console/auth/logout", { method: "POST", body: { token } });
  },
};

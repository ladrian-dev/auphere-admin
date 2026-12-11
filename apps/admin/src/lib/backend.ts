/**
 * Typed client for the FastAPI backend (``apps/api``).
 *
 * This is the ONLY surface through which the panel reads the application
 * data — Drizzle in this app is reserved for Better Auth bookkeeping.
 * Reasons:
 *
 *  - The backend is the source-of-truth for tenant_id-scoped data with
 *    Postgres RLS enforced. Querying directly with Drizzle would require
 *    re-implementing the ``SET LOCAL app.tenant_id`` ceremony in TS.
 *  - The backend already exposes versioned ``/admin/*`` endpoints with
 *    audit_log writes on mutation. The panel never reproduces business
 *    logic.
 *
 * Auth model Phase 1: Better Auth gates the panel UI. Once a session is
 * present, every backend call adds the static ``NEXUS_ADMIN_TOKEN``
 * Bearer header. Phase 2 swaps the static token for a per-session JWT
 * the backend co-signs — see decisions/ADR-009.
 *
 * Server-side only. Never import from a client component; the bearer
 * token must not reach the browser.
 */

import type { TemplateSubmission } from "@nexus/ui";
import "server-only";

import type { ChannelRole } from "@/lib/channels";
import { adminToken } from "@/lib/admin-token";

const BACKEND_URL = process.env.NEXUS_BACKEND_URL ?? "http://localhost:8000";
const CONSOLE_URL = (process.env.NEXUS_CONSOLE_URL ?? "http://localhost:3110").replace(
  /\/$/,
  "",
);

// ── Spec 030: acceso del cliente a su consola lite ────────────────────────
/** Spec 056 (requisito 2.1): Agentes y Negocio salieron; la API los rechaza con `unknown_module`. */
export type ClientModule = "panel" | "inbox" | "reservas" | "usage";
/** Spec 043: how the business books — with a person of the team, or by headcount. */
export type ReservasMode = "services" | "capacity";
/** Spec 043: the kind of an Aforo business. It brings the words and the starting values. */
export type CapacityKind = "restaurant" | "bar" | "classes" | "tours" | "rooms" | "spa";
/** Spec 043 (contracts/admin-api.md): the client's Reservas settings, as the access tab sees them. */
export type ClientReservasOut = {
  mode: ReservasMode;
  capacity_kind: CapacityKind | null;
  /** Future live reservations (pending, confirmed): a mode change cancels them. */
  live_future: number;
  /** Agents with a version prepared by the (de)activation that nobody promoted yet. */
  agents_pending_promotion: { agent_id: string; name: string; version: number }[];
  /** Agents whose live version still books outside Reservas, until their draft is published. */
  agents_with_other_calendar: { agent_id: string; name: string }[];
};
export type ReservasNotReadyReason =
  | "reservas_off"
  | "hours_missing"
  | "no_staff"
  | "no_services"
  | "no_bookable_service"
  | "no_capacity";
/** Spec 043: `on_live` only counts when the mode changes; the API defaults to `refuse`. */
export type ClientReservasIn = {
  mode: ReservasMode;
  capacity_kind?: CapacityKind;
  on_live?: "refuse" | "cancel_and_notify";
};
export type ClientAccessIn = {
  enabled: boolean;
  modules: ClientModule[];
  reservas?: ClientReservasIn;
};
export type ClientMemberOut = {
  id: string;
  kind: "member" | "invitation";
  email: string;
  name: string | null;
  status: "active" | "revoked" | "pending" | "expired" | "accepted";
  since: string | null;
  expires_at: string | null;
};
export type ClientAccessOut = {
  eligible: boolean;
  ineligible_reason: "no_partner" | "archived" | null;
  partner: { id: string; name: string } | null;
  whatsapp_connected: boolean;
  enabled: boolean;
  modules: ClientModule[];
  members: ClientMemberOut[];
  /** Spec 043: `null` while the client never had Reservas settings. */
  reservas: ClientReservasOut | null;
  /** Spec 043: who still books in Google and what is missing for it to pass. `null`: nobody. */
  reservas_pending_pass: {
    agents: { agent_id: string; name: string }[];
    reasons: ReservasNotReadyReason[];
  } | null;
};
/** Spec 031 (R7.4): one phone of a client person, active or recently closed. */
export type ClientPhoneOut = {
  id: string;
  display_name: string;
  platform: "ios" | "android";
  app_version: string;
  last_seen_at: string;
  enrolled_at: string;
  revoked_at: string | null;
  revoked_reason: string | null;
  revoked_by: string | null;
};
export type ClientInvitationOut = {
  id: string;
  email: string;
  status: string;
  expires_at: string;
  /** The whole link, the one the e-mail carries. The API's `accept_path` opens nothing from the panel. */
  accept_url: string;
  email_sent: boolean;
};

/** Deep-link into the partner console. Operator does not enter with a partner session. */
export function consoleHref(path: string): string {
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${CONSOLE_URL}${suffix}`;
}

/** Spec 061: el resumen de los anfitriones vinculados de un conector, sin datos de nadie. */
export type CustomerAccountsSummary = {
  slug: string;
  linked: number;
  needs_review: number;
  last_linked_at: string | null;
};

export class BackendError extends Error {
  constructor(
    public readonly status: number,
    public readonly url: string,
    public readonly body: unknown,
  ) {
    super(
      `backend ${status} ${url}: ${
        typeof body === "string" ? body.slice(0, 200) : JSON.stringify(body).slice(0, 200)
      }`,
    );
  }
}

type FetchOpts = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  /** When ``true``, a 404 returns ``null`` instead of throwing. */
  optional?: boolean;
  /** Extra headers (e.g. ``If-Match`` for the optimistic-lock CAS on
   *  PATCH .../conversations/:id/agent). */
  headers?: Record<string, string>;
};

export async function call<T>(path: string, opts: FetchOpts = {}): Promise<T | null> {
  const url = `${BACKEND_URL}${path}`;
  const init: RequestInit = {
    method: opts.method ?? "GET",
    headers: {
      Authorization: `Bearer ${adminToken()}`,
      Accept: "application/json",
      ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(opts.headers ?? {}),
    },
    cache: "no-store",
    signal: opts.signal,
  };
  if (opts.body !== undefined) init.body = JSON.stringify(opts.body);

  const res = await fetch(url, init);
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
  if (!res.ok) throw new BackendError(res.status, url, parsed);
  return parsed as T;
}

// ── domain types ────────────────────────────────────────────────────────────

/** `provisioning`: a partner's client whose WhatsApp signup has not finished. */
export type TenantStatus = "active" | "paused" | "archived" | "provisioning";
export type TenantPlan = "essential" | "pro" | "business" | "internal";

export type Tenant = {
  id: string;
  name: string;
  slug: string;
  plan: TenantPlan;
  status: TenantStatus;
  market: string | null;
  timezone: string;
  /**
   * Spec 091 (D7): the business's effective time format, on the detail
   * (`GET /admin/tenants/{id}`). Absent in the lists that mix businesses,
   * which paint in UTC; a missing one reads as 24 h.
   */
  clock?: "12h" | "24h" | null;
  business_hours: Record<string, unknown> | null;
  owner_phone: string | null;
  owner_email: string | null;
  cost_alert_threshold_usd_per_day: string;
  /** Set when the client pays a flat monthly plan (Facturación tab). */
  billing_plan_id?: string | null;
  /** The partner this client belongs to; ``null`` = a direct Auphere client. */
  partner_id?: string | null;
  /** Spec 077: a client with no agent that only sends through the API. Off for every client before it. */
  send_only?: boolean;
  created_at: string;
  updated_at: string;
};

export type TenantCreateInput = {
  slug: string;
  name: string;
  plan: TenantPlan;
  market?: string | null;
  timezone?: string;
  owner_email?: string | null;
  owner_phone?: string | null;
  business_hours?: Record<string, unknown> | null;
  cost_alert_threshold_usd_per_day?: number;
  /** Spec 077: born without an agent, sending only through the API. */
  send_only?: boolean;
};

// ── Spec 077: send-only clients, their keys and their membership ────────────

/** `GET /admin/tenants/{id}/send-readiness`: each step as the API reads it. */
export type SendReadinessOut = {
  channel: { ok: boolean; active_numbers: number };
  /** AUTHENTICATION templates only. `unknown`: Meta did not answer. */
  template: { ok: boolean; approved: number; pending: number; unknown: boolean };
  /** `null`: the client has no membership, so the step does not exist. */
  membership: { ok: boolean; status: MembershipStatus } | null;
  keys: { ok: boolean; active: number };
};

/** A key bound to one client, whichever partner it hangs from. */
export type TenantApiKeyOut = {
  id: string;
  partner_id: string;
  tenant_id: string | null;
  type: PartnerApiKeyType;
  prefix_snippet: string;
  scopes: string[];
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  grace_expires_at: string | null;
  expires_at: string | null;
  /** Who issued it, from the audit; null for keys issued outside the panel. */
  created_by: string | null;
};

/** Create and rotate: the only time the whole key leaves the API. */
export type TenantApiKeyCreatedOut = { key: TenantApiKeyOut; plaintext: string };

/** One template send of the client: the recipient masked, never a code. */
export type TemplateMessageRowOut = {
  id: string;
  created_at: string;
  to_masked: string;
  template: string | null;
  status: string;
  failure_code: string | null;
};

export type MembershipPayer = "stripe" | "partner_wallet";
export type MembershipStatus = "pending" | "active" | "past_due" | "canceled";

export type MembershipOut = {
  tenant_id: string;
  payer: MembershipPayer;
  amount_cents: number;
  /** Wallet: the new amount, charged from the next period. */
  pending_amount_cents: number | null;
  status: MembershipStatus;
  /** What the sending gate reads: `active` and, for the wallet, a period not over. */
  active: boolean;
  current_period_end: string | null;
  billing_email: string | null;
  checkout_url: string | null;
  checkout_expires_at: string | null;
  last_synced_at: string | null;
  last_failure: string | null;
  partner_id: string | null;
  partner_name: string | null;
  /** A live Stripe subscription: amount and payer cannot change. */
  has_subscription: boolean;
};

export type MembershipPutInput = {
  payer: MembershipPayer;
  amount_cents: number;
  billing_email?: string | null;
};

export type MembershipCheckoutOut = { url: string; expires_at: string | null };

export type MembershipChargeOut = {
  period_start: string | null;
  period_end: string | null;
  amount_cents: number;
  /** `paid`, `open`, `failed`, `void` (Stripe) or `paid` (wallet). */
  status: string;
  /** The Stripe invoice; `null` for the wallet. */
  url: string | null;
};

export type TenantUpdateInput = Partial<{
  name: string;
  plan: TenantPlan;
  status: TenantStatus;
  market: string | null;
  timezone: string;
  owner_email: string | null;
  owner_phone: string | null;
  business_hours: Record<string, unknown> | null;
  cost_alert_threshold_usd_per_day: number;
}>;

export type SlugAvailability = {
  slug: string;
  available: boolean;
};

/** Mirror of ``MetaSignupOut`` from ``apps/api`` admin endpoint. The
 *  frontend never sees the BISUAT — only post-signup metadata + the
 *  channel row id needed to install the connector row. */
export type MetaSignupResult = {
  status: string;
  channel_id: string;
  waba_id: string;
  phone_number_id: string;
  display_phone_number: string;
  mode: "cloud_api" | "coexistence";
  bisuat_expires_at: string | null;
  audit_log_id: string;
  catalog_id?: string | null;
};

/** TikTok authorisation is a redirect, not a popup SDK: the backend mints a
 *  URL and the browser leaves the panel. There is no "signup result" to
 *  render inline — the channel appears once TikTok bounces the owner back to
 *  the API callback, which redirects here with ``?tiktok=<status>``. */
export type TikTokAuthorizeUrlResult = {
  authorize_url: string;
};

export type TikTokDisconnectResult = {
  status: string;
  audit_log_id: string;
};

export type MetaConnectOwnedInput = {
  system_user_token: string;
  waba_id: string;
  phone_number_id?: string;
  business_id?: string;
  catalog_id?: string;
  attempt_register?: boolean;
};

export type MetaSignupInput = {
  code: string;
  waba_id: string;
  // phone_number_id and business_id are present in the Cloud API
  // postMessage payload but absent in Coexistence (Meta only sends
  // waba_id in FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING). The backend
  // derives them from GET /{waba_id}/phone_numbers when missing.
  phone_number_id?: string;
  business_id?: string;
  mode: "cloud_api" | "coexistence";
};

export type WhatsAppTemplate = {
  id: string | null;
  name: string;
  language: string;
  category: string | null;
  status: string | null;
  quality_score: string | null;
  components: Array<Record<string, unknown>>;
  /** Spec 075 (R3): why it cannot be edited from the panel, or `null`. The API decides. */
  edit_blocker?: string | null;
  /** Spec 075: the content already split by the API, what the editor starts from. */
  draft?: WhatsAppTemplateContent | null;
  /** Spec 075 (7.1): the fingerprint of the content, sent back on save. */
  version?: string | null;
  /** Spec 075 (4.1): a template Auphere sends by its name, and the variables it may carry. */
  system_variables?: { mode: "exact" | "subset_keep"; variables: string[] } | null;
  /** Meta's literal rejection text, when the list carries it. */
  rejection_reason?: string | null;
};

/** Spec 075: a template's content as the editor reads it (`TemplateContentOut`). */
export type WhatsAppTemplateContent = {
  category: string | null;
  header_text: string | null;
  body_text: string;
  footer_text: string | null;
  buttons: Array<{ type: string; label: string; url?: string | null; phone_number?: string | null }>;
  examples: Record<string, string>;
};

/** Spec 075: `TemplateEditIn` — the name and the language go in the path. */
export type WhatsAppTemplateEditInput = {
  version: string;
  confirm: boolean;
  category?: "MARKETING" | "UTILITY" | "AUTHENTICATION";
  header_text?: string;
  body_text: string;
  footer_text?: string;
  buttons?: Array<{ type: "QUICK_REPLY" | "URL" | "PHONE_NUMBER"; label: string; url?: string; phone_number?: string }>;
  examples?: Record<string, string>;
};

/** `changed: false` — nothing changed, so Meta was not called (3.4). */
export type WhatsAppTemplateEditResult = {
  name: string;
  language: string;
  changed: boolean;
  status: string | null;
  category: string | null;
};

export type WhatsAppTemplateList = {
  templates: WhatsAppTemplate[];
  waba_id: string;
};

/** Spec 075 (10.5): the panel creates with the console's shape, what the
 *  shared editor hands over; the API builds Meta's components from it. */
export type WhatsAppTemplateCreateInput = TemplateSubmission;

export type WhatsAppTemplateCreateResult = {
  id: string | null;
  name: string;
  status: string | null;
  category: string | null;
  audit_log_id: string;
};

export type MetaTestSendInput = {
  to: string;
  kind?: "template" | "text";
  template_name?: string;
  language?: string;
  text_body?: string;
};

export type MetaTestSendResult = {
  status: string;
  wamid: string;
  to: string;
  kind: "template" | "text";
};

export type SeedTemplate = {
  name: string;
  version: string;
  display_name: string;
  tools_required: string[];
  policies_default: Record<string, unknown>;
};

export type ChannelOut = {
  id: string;
  /** Spec 030/035: the agent that answers on this channel; null = principal. */
  agent_id?: string | null;
  last_health_check_at?: string | null;
  type: "whatsapp" | "instagram" | "telegram" | "email" | "web" | "tiktok";
  provider: string;
  provider_identifier: string;
  /**
   * Meta identifiers written at connect time, plus the two operator-editable
   * flags: `role` and `agent_enabled`. Read them through `channelRole()` /
   * `channelAgentEnabled()` so the defaults stay in one place — an absent
   * flag means "behave as before roles existed", not "false".
   */
  config: Record<string, unknown>;
  status: "active" | "paused" | "degraded" | "disconnected";
  created_at: string;
  updated_at: string;
};

export type SkillRef = {
  skill_id: string;
  version: string;
  /** Optional channel-gate. When non-empty, the skill is only injected
   *  on turns where ``state.channel_type`` matches one of these. Empty
   *  / undefined = load on every channel (back-compat with skills
   *  uploaded before the gate landed). */
  channels?: string[] | null;
};

export type McpServerRef = {
  name: string;
  url: string;
  allowed_tools: string[];
  credential_key: string;
};

export type AgentConfig = {
  id: string;
  tenant_id: string;
  version: number;
  status: "staged" | "active" | "archived";
  system_prompt_rendered: string;
  channels: Array<Record<string, unknown>>;
  tools: string[];
  policies: Record<string, unknown>;
  seed_template_ref: string | null;
  kg_schema_id: string | null;
  promoted_at: string | null;
  created_at: string;
  updated_at: string;
  // Runtime feature flags (migration 0035). Toggleable per agent_config
  // from the admin agent editor; activation travels with STAGED →
  // ACTIVE promote.
  runtime_memory_tool: boolean;
  runtime_outcome_grader: boolean;
  runtime_mcp_connector: boolean;
  runtime_skills: SkillRef[] | null;
  runtime_mcp_servers: McpServerRef[] | null;
};

export type RuntimeCapabilitiesInput = {
  runtime_memory_tool: boolean;
  runtime_outcome_grader: boolean;
  runtime_mcp_connector: boolean;
  runtime_skills: SkillRef[];
  runtime_mcp_servers: McpServerRef[];
};

export type AvailableSkill = {
  name: string;
  description: string;
  local_version: string;
  /** Null until the skill has been uploaded to the Anthropic workspace
   *  via apps/worker/scripts/upload_skill.py. */
  skill_id: string | null;
  uploaded_version: string | null;
};

/** Block N — modes for the prompt improver. Keep in sync with
 *  ``nexus_api.services.prompt_improver.SUPPORTED_MODES``. */
export type ImprovePromptMode =
  | "general"
  | "specific"
  | "structure"
  | "examples"
  | "shorter"
  | "edge_cases"
  | "english";

export type ImprovePromptOut = {
  improved_prompt: string;
  summary_of_changes: string[];
  mode: ImprovePromptMode;
  meta_prompt_version: string;
  model: string;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_input_tokens: number | null;
};

/** Block Q — Prompt library + seed metrics. */
export type PromptSnippetCategory =
  | "tone"
  | "edge_case"
  | "escalation"
  | "output_format"
  | "tool_calling"
  | "policy";

export type PromptSnippet = {
  id: string;
  title: string;
  category: PromptSnippetCategory;
  description: string;
  body: string;
  verticals: string[];
  tags: string[];
};

export type SeedTemplateMetrics = {
  name: string;
  tenant_count: number;
  active_count: number;
  eval_pass_rate_avg: string | null;
  eval_pass_rate_count: number;
  last_used_at: string | null;
};

/** Block P — Eval suite types. */
export type EvalDataset = {
  id: string;
  tenant_id: string;
  name: string;
  description: string | null;
  version: number;
  pass_threshold: string;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
};

export type EvalCaseAssertions = {
  must_contain?: string[];
  must_not_contain?: string[];
  expected_tools_called?: string[];
  tools_must_not_call?: string[];
  must_emit_text?: boolean;
  judge_questions?: string[];
};

export type EvalCase = {
  id: string;
  dataset_id: string;
  idx: number;
  name: string;
  user_message: string;
  history: Array<{ role: "user" | "assistant"; content: string }>;
  assertions: EvalCaseAssertions;
  created_at: string;
  updated_at: string;
};

export type EvalDatasetDetail = EvalDataset & {
  cases: EvalCase[];
};

export type EvalRunStatus =
  | "pending"
  | "running"
  | "passed"
  | "failed"
  | "error";

export type EvalRunResultItem = {
  id: string;
  run_id: string;
  case_id: string;
  case_idx: number;
  case_name: string;
  status: "pass" | "fail" | "error";
  transcript: Record<string, unknown>;
  assertion_results: Array<Record<string, unknown>>;
  latency_ms: number;
  created_at: string;
};

export type EvalRun = {
  id: string;
  tenant_id: string;
  dataset_id: string;
  dataset_version: number;
  agent_config_version: number;
  agent_config_status: string;
  status: EvalRunStatus;
  case_count: number;
  pass_count: number;
  fail_count: number;
  error_count: number;
  pass_rate: string;
  actor: string | null;
  started_at: string;
  finished_at: string | null;
  error_message: string | null;
};

export type EvalRunDetail = EvalRun & {
  results: EvalRunResultItem[];
};

/** Block O — Test Agent sandbox. */
export type TestAgentHistoryMessage = {
  role: "user" | "assistant";
  content: string;
};

export type PlannedToolCall = {
  name: string;
  arguments: Record<string, unknown>;
  tool_call_id: string;
  dry_run_result: string;
  iteration: number;
};

export type TestTurnOut = {
  version_tested: number;
  version_status: "staged" | "active" | "archived";
  assistant_message: string;
  planned_tool_calls: PlannedToolCall[];
  model: string;
  iterations: number;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_input_tokens: number | null;
};

/** Spec 030 (R14): one of a client's agents. The principal — the oldest
 *  active one — answers on every number without an agent of its own. */
export type TenantAgent = {
  id: string;
  name: string;
  status: "active" | "archived";
  is_principal: boolean;
  channels: Array<{ id: string; display: string }>;
  active_version: number | null;
  draft_version: number | null;
};

/** `?agent_id=` for the agent-config routes; nothing for the principal. */
const agentQuery = (agentId?: string) => (agentId ? `?agent_id=${encodeURIComponent(agentId)}` : "");

export type AgentConfigBundle = {
  active: AgentConfig | null;
  versions: AgentConfig[];
};

export type TakeoverContext = {
  reason: string | null;
  notes: string | null;
  started_at: string | null;
  operator_id: string | null;
};

export type ConversationOut = {
  id: string;
  channel_id: string;
  customer_id: string;
  status: "open" | "closed" | "escalated";
  agent_active: boolean;
  /** Bloque C — optimistic-locking counter on ``agent_active``.
   *  Sent back on PATCH via ``If-Match`` to detect two operators
   *  racing on the same conversation. */
  agent_active_version: number;
  /** Bloque C — operator-authored briefing captured when the agent
   *  is paused; consumed by the dispatcher on the first turn after
   *  resume and cleared. Populated only while the conversation is
   *  in a takeover window. */
  takeover_context: TakeoverContext | null;
  /** Transport provider of the conversation's channel ("meta").
   *  Lets the panel badge each thread. Null only
   *  when the underlying channel row is missing. */
  provider: string | null;
  /** Spec 036: who is on the other side — their name if known, and number. */
  customer_identifier?: string | null;
  customer_name?: string | null;
  /** Last activity either way; null before the first message. */
  last_message_at?: string | null;
  created_at: string;
  updated_at: string;
};

export type ConversationPage = {
  items: ConversationOut[];
  next_cursor: string | null;
};

export type MessageStatus =
  | "pending"
  | "sent"
  | "delivered"
  | "read"
  | "failed";

export type InteractiveButton = { id: string; title: string };
export type InteractiveListItem = {
  id: string;
  title: string;
  description?: string;
};
export type InteractiveList = {
  button: string;
  items: InteractiveListItem[];
};
export type InteractiveCtaUrl = { text: string; url: string };

/** Mirror of ``response.send_interactive`` payload — the structured
 *  shape the agent emits when calling the terminal interactive tool.
 *  At most one of ``buttons`` / ``list`` / ``cta_url`` is set on a
 *  given row (validated by the backend). */
export type InteractivePayload = {
  body: string;
  header?: string | null;
  footer?: string | null;
  buttons?: InteractiveButton[] | null;
  list?: InteractiveList | null;
  cta_url?: InteractiveCtaUrl | null;
  context_message_id?: string | null;
};

export type OutcomeVerdict = "pass" | "fail" | "skipped" | "error";

export type AuditLogOut = {
  id: string;
  tenant_id: string;
  actor: string;
  action: string;
  target: string;
  before_json: Record<string, unknown> | null;
  after_json: Record<string, unknown> | null;
  created_at: string;
};

export type AuditLogPage = {
  items: AuditLogOut[];
  next_cursor: string | null;
};

// ── auphere_owner_channels (Bloque D Fase 2) ──────────────────────────

export type AuphereChannelProvider = "meta";

export type AuphereOwnerChannelOut = {
  id: string;
  phone_e164: string;
  display_name: string;
  country_code: string | null;
  provider: AuphereChannelProvider;
  provider_phone_id: string | null;
  active: boolean;
  is_default: boolean;
  has_webhook_secret: boolean;
  has_access_token: boolean;
  created_at: string;
  updated_at: string;
};

/**
 * Spec 059 (D11, 5.1): the panel no longer sends `webhook_secret` — Meta signs
 * with the app's secret — though the API still accepts it.
 */
export type AuphereChannelCreateInput = {
  phone_e164: string;
  display_name: string;
  country_code?: string | null;
  provider?: AuphereChannelProvider;
  provider_phone_id?: string | null;
  is_default?: boolean;
  access_token?: string | null;
};

/** Spec 059 (6.2, 6.4): every change carries its reason, which goes to the audit. */
export type AuphereChannelUpdateInput = {
  display_name?: string;
  country_code?: string | null;
  provider_phone_id?: string | null;
  active?: boolean;
  is_default?: boolean;
  access_token?: string | null;
  reason: string;
};

// ── owner_phone_index (per tenant) ────────────────────────────────────

export type OwnerPhoneIndexOut = {
  phone_e164: string;
  tenant_id: string;
  user_label: string | null;
  active: boolean;
  added_at: string;
  auphere_channel_id: string | null;
  /** Phase 2 TOFU — NULL until the owner sends ``/yes`` on the
   *  registered phone. The panel surfaces "pendiente de confirmación"
   *  for rows where this is still NULL. */
  confirmed_at: string | null;
};

export type BackchannelOwnerCreateInput = {
  phone_e164: string;
  user_label?: string | null;
  auphere_channel_id?: string | null;
};

export type BackchannelOwnerUpdateInput = {
  user_label?: string | null;
  active?: boolean;
  auphere_channel_id?: string | null;
  clear_channel_id?: boolean;
};

export type MessageOut = {
  // Identity + ordering
  id: string;
  conversation_id: string;
  created_at: string;
  // Core content
  direction: "inbound" | "outbound";
  content: string;
  intent: string | null;
  // LLM telemetry
  cost_usd: number | null;
  latency_ms: number | null;
  model: string | null;
  trace_id: string | null;
  tool_calls: Array<Record<string, unknown>>;
  // Delivery lifecycle
  status: MessageStatus;
  delivered_at: string | null;
  read_at: string | null;
  failed_at: string | null;
  failure_code: string | null;
  last_error: string | null;
  attempts: number;
  provider_message_id: string | null;
  pricing_category: string | null;
  // Media
  media_kind: string | null;
  media_mime: string | null;
  media_filename: string | null;
  media_size_bytes: number | null;
  media_transcript: string | null;
  // Reactions + quoted reply
  reaction_emoji: string | null;
  reaction_target_wamid: string | null;
  context_message_id: string | null;
  // Interactive component
  interactive_payload: InteractivePayload | null;
  // Outcome grader
  outcome_overall: OutcomeVerdict | null;
  outcome_retries: number | null;
  outcome_feedback: string | null;
  // Actor identity (Bloque C). NULL on inbound rows and on outbound
  // rows written before migration 0041 (back-compat).
  actor_kind: "agent" | "operator" | "owner" | "system" | null;
  actor_id: string | null;
  // Spec 103 (D1, D2): what the message is and a text without markers
  // (`[image]`, `[unsupported:…]`), from the API's `MessageView`. `content`
  // stays the raw text. Both are absent from an API older than the 103, and
  // `readable` can be `""` (a file sent without a caption).
  format?: MessageFormat | string | null;
  readable?: string | null;
};

/** Spec 103 (`contracts/inbox-thread.md`): the formats the API knows today. Open: a new one may come first. */
export type MessageFormat =
  | "text"
  | "image"
  | "sticker"
  | "audio"
  | "video"
  | "document"
  | "location"
  | "contacts"
  | "interactive_reply"
  | "order"
  | "shared"
  | "story"
  | "edit"
  | "delete"
  | "unsupported"
  | "template"
  | "interactive"
  | "reaction";

/** Bloque C — body for the operator-side send endpoint. */
export type OperatorSendInput = { content: string };

export type ToolStatus = "active" | "deprecated" | "experimental" | "internal";

export type ToolCatalog = {
  id: string;
  name: string;
  description: string;
  mcp_server: string;
  side_effects: string[];
  capability_tags: string[];
  cost_estimate: Record<string, unknown> | null;
  status: ToolStatus;
  // Block L additions (migration 0013) — exposed on the API in M.2.
  connector_id: string | null;
  read_only: boolean;
  destructive: boolean;
  requires_consent: boolean;
};

/**
 * Block M.2 — per-tenant tool catalog. Joins the global tool list with
 * the tenant's connector installs so the editor can disable tools whose
 * connector is not connected and surface a CTA inline.
 */
export type ToolWithInstallStatus = ToolCatalog & {
  connector_slug: string | null;
  connector_display_name: string | null;
  connector_logo_url: string | null;
  tenant_connector_status: TenantConnectorStatus | null;
};

export type IsolationMetric = {
  metric: string;
  count_24h: number;
  last_breach_at: string | null;
  persisted: boolean;
};

export type IsolationMetricsOut = {
  tenant_id: string;
  window_hours: number;
  generated_at: string;
  metrics: IsolationMetric[];
};

// ── connectors (Block L) ────────────────────────────────────────────────────

export type ConnectorAuthKind =
  | "oauth_composio"
  | "browser_credentials"
  | "webhook_manual"
  | "api_key";

export type ConnectorCatalogStatus = "available" | "beta" | "deprecated";

export type Connector = {
  id: string;
  slug: string;
  display_name: string;
  vendor: string;
  category: string;
  capabilities: string[];
  auth_kind: ConnectorAuthKind;
  mcp_server_ref: string;
  provider_meta: Record<string, unknown>;
  auto_enable_on_connect: boolean;
  auto_enable_destructive: boolean;
  consent_link_template_name: string | null;
  status: ConnectorCatalogStatus;
  /** Spec 047 (36.4): the settings each activation asks for (JSON Schema); null = none. */
  settings_schema?: Record<string, unknown> | null;
  /** Spec 060 (3.4): its default for partners and how many partners have their own decision. */
  access?: { default_enabled: boolean; partner_decisions: number } | null;
};

export type TenantConnectorStatus =
  | "pending"
  | "connected"
  | "partial"
  | "needs_reauth"
  | "paused"
  | "disconnected"
  | "error";

export type TenantConnector = {
  id: string;
  tenant_id: string;
  connector_id: string;
  connector_slug: string;
  connector_display_name: string;
  connector_auth_kind: ConnectorAuthKind;
  connector_category: string;
  status: TenantConnectorStatus;
  credentials_ref: Record<string, unknown>;
  scopes_granted: string[];
  config: Record<string, unknown>;
  last_health_check_at: string | null;
  last_synced_at: string | null;
  connected_at: string | null;
  disconnected_at: string | null;
  consent_token_expires_at: string | null;
  /** Spec 060 (3.5): whether the client's partner may use this connector. */
  available_for_partner?: boolean;
};

export type InitiateConsentOut = {
  tenant_connector_id: string;
  redirect_url: string;
  consent_link_template_name: string;
  expires_at: string;
  signed_consent_url: string;
};

export type ConnectorToolMode = "always" | "blocked" | "needs_approval";

export type ConnectorToolOverride = {
  tenant_id: string;
  tool_name: string;
  mode: ConnectorToolMode;
  reason: string | null;
  set_by_actor: string;
  updated_at: string;
};

// ── partners (ADR-028 — embed widget platform) ──────────────────────────────

export type PartnerStatus = "active" | "suspended";

/**
 * Una solicitud de alta y su desenlace — spec 006, Requisito 8.
 *
 * `partner` en `null` **es** la señal de que el registro está a medias: correo
 * verificado, empresa sin nombrar. No es un dato que falte, es el estado.
 */
export type SignupRowOut = {
  id: string;
  email: string;
  status: "pending" | "consumed" | "expired" | "revoked";
  /** Nunca `null`: la API traduce el `null` de la base a `"password"`. */
  provider: "password" | "google";
  created_at: string;
  expires_at: string;
  consumed_at: string | null;
  partner: {
    id: string;
    name: string;
    slug: string;
    status: string;
    /** `free` cuando no hay suscripción: la ausencia de fila *es* Free. */
    tier: string;
  } | null;
};

export type PartnerOut = {
  id: string;
  name: string;
  slug: string;
  status: PartnerStatus;
  contact_email: string | null;
  billing_email: string | null;
  broadcast_recipient_cap: number;
  rate_limit_mint_per_min: number;
  rate_limit_embed_per_min: number;
  default_seed_template: string | null;
  default_connector_slug: string | null;
  auto_activate: boolean;
  created_at: string;
  updated_at: string;
  // Spec 031: what the panel reads at a glance.
  console_enabled: boolean;
  companion_enabled: boolean;
  console_modules?: string[];
  max_clients: number | null;
  max_channels_per_client: number | null;
  weekly_pool_tokens: number | null;
  activated_at: string | null;
  clients_count: number | null;
  members_count: number | null;
  /** US$ cents, rounded down. ``null`` = the ledger could not be read. */
  available_cents: number | null;
  /** Spec 041: how the partner is charged and its card (brand, last four). */
  billing_mode?: "manual" | "auto_recharge" | "postpaid" | null;
  card_brand?: string | null;
  card_last4?: string | null;
  card_saved_at?: string | null;
  charges_paused?: boolean | null;
};

export type PartnerMember = {
  id: string;
  email: string;
  display_name: string | null;
  role: string;
  status: string;
  accepted_at: string | null;
  last_login_at: string | null;
  created_at: string;
};

export type PartnerInvitation = {
  id: string;
  email: string;
  role: string;
  expires_at: string;
  created_at: string;
  /** Spec 052: the last send the provider accepted; null is «not on record». */
  last_sent_at: string | null;
  /** An owner invitation no person of the partner issued: only these have actions. */
  from_auphere: boolean;
};

/** Spec 052: what the Team tab and the header of the file paint. */
export type PartnerOwnerState = {
  has_active_owner: boolean;
  can_invite: boolean;
  can_resend: boolean;
  block: "suspended" | "console_off" | null;
  expired_email: string | null;
  expired_at: string | null;
  suggested_email: string | null;
};

export type PartnerMembersOut = {
  members: PartnerMember[];
  invitations: PartnerInvitation[];
  owner: PartnerOwnerState;
};

/** Spec 052: what happened to one send. The only place the link exists. */
export type OwnerInvitationResult = {
  id: string;
  email: string;
  role: string;
  status: string;
  expires_at: string;
  created_at: string;
  last_sent_at: string | null;
  email_sent: boolean;
  accept_url: string;
};

export type OwnerInvitationRevoked = {
  id: string;
  email: string;
  status: string;
  /** False if this call changed nothing: there may be another link alive. */
  changed: boolean;
};

/** Spec 052 (R6.4): one platform audit row of a partner, as a sentence. */
export type PartnerAuditLine = {
  id: string;
  action: string;
  actor: string;
  summary: string;
  created_at: string;
};

export type PartnerCardNews = {
  partner_id: string;
  name: string;
  card_brand: string | null;
  card_last4: string | null;
  card_saved_at: string | null;
  mode: "manual" | "auto_recharge" | "postpaid";
  paused_reason: string | null;
};

export type AdminOverview = {
  partners: { total: number; active: number };
  clients: { total: number; active: number; paused: number };
  balance_cents: number | null;
  tickets_open: number;
  /** Spec 087: new and unassigned. `partner_id` is null (and the name empty) for an internal one. */
  open_tickets: {
    id: string;
    ticket_ref: string;
    partner_id: string | null;
    partner_name: string;
    topic: string;
    title: string;
    opened_at: string;
  }[];
  signups_pending: number;
  pending_signups: { id: string; email: string; created_at: string }[];
  clients_without_cap: { tenant_id: string; name: string; partner_id: string; partner_name: string }[];
  /** Spec 041: cards saved lately, and partners whose charges stopped. */
  cards_added?: PartnerCardNews[];
  charges_paused?: PartnerCardNews[];
  unreadable: ("balance" | "caps" | "tickets" | "cards")[];
};

/** Spec 032: what a partner's console has. Mirror of the API's PartnerModule. */
export const PARTNER_MODULES = [
  "panel",
  "clients",
  "usage",
  "audit",
  "knowledge",
  "workstation",
  "team",
  "billing",
  "keys",
  "companion",
] as const;
export type PartnerModule = (typeof PARTNER_MODULES)[number];

export type PartnerAccessOut = {
  console_enabled: boolean;
  modules: PartnerModule[];
  catalog: { id: PartnerModule; kind: "nav" | "assistant" }[];
};

/** Spec 049: channels switched on for one partner before Meta approves them for all. */
export type BetaChannel = "instagram" | "messenger";
export type PartnerBetaChannelsOut = {
  channels: BetaChannel[];
  catalog: BetaChannel[];
  general_availability: boolean;
};

/** Spec 035: the messaging channels Auphere knows, and whether each can start. */
export type ChannelAvailability = "available" | "beta" | "pending" | "coming_soon";
export type ChannelCatalogEntry = {
  key: string;
  name: string;
  description: string;
  availability: ChannelAvailability;
  note: string | null;
};

export type GlobalChannel = {
  id: string;
  tenant_id: string;
  tenant_name: string;
  partner_id: string | null;
  partner_name: string | null;
  type: string;
  provider: string;
  provider_identifier: string;
  status: string;
  role: string | null;
  agent_enabled: boolean;
  name: string | null;
  created_at: string;
};

export type ConnectorInstall = { tenant_id: string; tenant_name: string; status: string };

/** Spec 041: a partner's card on file, how it is charged, and its charges. */
export type PartnerBillingView = {
  card: {
    brand: string | null;
    last4: string | null;
    exp_month: number | null;
    exp_year: number | null;
    /** When the partner saved (or last replaced) it. */
    saved_at?: string | null;
  } | null;
  mode: "manual" | "auto_recharge" | "postpaid";
  recharge_threshold_cents: number | null;
  recharge_amount_cents: number | null;
  credit_limit_cents: number;
  /** A failed postpaid charge froze the line at what is owed. */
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
    /** Stripe issued an invoice for it (owner, 2026-10-20). */
    has_invoice?: boolean;
    created_at: string;
    settled_at: string | null;
  }>;
};

/** Spec 040: a shareable WhatsApp signup link. `url` only on creation. */
export type SignupLink = {
  id: string;
  mode: "coexistence" | "cloud_api";
  url: string | null;
  state: "valid" | "used" | "expired" | "revoked" | "unknown";
  created_by: string;
  created_at: string;
  expires_at: string;
  consumed_at: string | null;
};

/** Spec 038: what every partner and every client consumed. */
export type UsageOverview = {
  since: string;
  until: string;
  totals: {
    spend_cents: number;
    /** Model cost of what was sold (channel + Companion), US$ decimal string. */
    cost_usd: string;
    profit_usd: string;
    margin_pct: number | null;
    /** «Cuánto se cobra sobre el coste»: sale ÷ cost − 1, in %. */
    markup_pct: number | null;
    effective_multiplier: number | null;
    configured_multiplier: string;
    /** Operators' Playground turns: Auphere pays, nobody is charged. */
    tests_cost_usd: string;
    net_profit_usd: string;
    unpriced_events: number;
    messages: number;
    conversations: number;
    active_clients: number;
  };
  partners: Array<{
    partner_id: string;
    name: string;
    status: string;
    clients: number;
    spend_cents: number;
    spend_outside_clients_cents: number;
    cost_usd: string;
    profit_usd: string;
    margin_pct: number | null;
    markup_pct: number | null;
    tests_cost_usd: string;
    messages: number;
    available_cents: number | null;
  }>;
  clients: Array<{
    tenant_id: string;
    name: string;
    status: string;
    partner_id: string | null;
    partner_name: string | null;
    spend_cents: number;
    cost_usd: string;
    profit_usd: string;
    margin_pct: number | null;
    markup_pct: number | null;
    tests_cost_usd: string;
    unpriced_events: number;
    messages_inbound: number;
    messages_outbound: number;
    conversations: number;
  }>;
  daily: Array<{ day: string; spend_cents: number; cost_usd: string; profit_usd: string; messages: number }>;
  unreadable: { partners: string[]; clients: string[] };
};

/** Spec 037: the client's capabilities — the partner console's «Habilidades». */
export type CapabilityKind = "tool" | "skill";
export type CapabilityMode = "always" | "blocked";
export type CapabilityModeChange = CapabilityMode | "default";
export type Capability = {
  key: string;
  kind: CapabilityKind;
  business_name: string;
  description: string;
  function: "appointments" | "orders" | "messages" | "escalation" | "knowledge" | "other";
  sectors: string[];
  recommended: boolean;
  other_sector: boolean;
  enabled: boolean;
  enabled_in_active: boolean;
  usable: boolean;
  activatable: boolean;
  connector: { slug: string; display_name: string; status: string } | null;
  mode: { default: CapabilityMode; override: CapabilityMode | null; effective: CapabilityMode; options: CapabilityMode[] } | null;
  read_only: boolean;
  destructive: boolean;
  technical: { name: string; kind: CapabilityKind; version: string | null; tags: string[] };
};
export type CapabilitiesOut = {
  sector: string | null;
  has_draft: boolean;
  version: number | null;
  active_version: number | null;
  hidden_by_sector: number;
  groups: Array<{ function: Capability["function"]; items: Capability[] }>;
};

/** Spec 036: what the client list scans for, per client. */
export type TenantHealth = {
  tenant_id: string;
  channels_active: number;
  channels_attention: number;
  /** The first channel that serves, else the first that is failing. */
  primary_channel: { type: string; identifier: string; status: string } | null;
  /** Published version of the principal agent; null = nothing published. */
  agent_version: number | null;
  open_conversations: number;
  conversations_7d: number;
  last_message_at: string | null;
  connectors_attention: number;
};

/** Spec 050 (5.5): one WhatsApp opt-out of a business, newest first. */
export type OptOut = {
  id: string;
  channel_id: string;
  channel_identifier: string | null;
  customer_id: string | null;
  customer_name: string | null;
  phone: string | null;
  scope: "marketing" | "all" | string;
  source: "meta" | "keyword" | "operator" | string;
  reason: string;
  opted_out_at: string;
  opted_in_at: string | null;
  lifted_by: string | null;
  liftable: boolean;
};

export type AdminInstance = {
  environment: string;
  schema_revision: string | null;
  commit: string;
  checks: Record<string, string>;
  /** Spec 050 (3.6): the Graph version, and its expiry when it is 60 days away or less. */
  meta_graph_version?: string;
  meta_graph_expires_on?: string | null;
  meta_graph_days_left?: number | null;
};

export type PartnerCreateInput = {
  name: string;
  slug: string;
  owner_email: string;
};

export type PartnerCreatedOut = PartnerOut & { invitation: OwnerInvitationResult };

export type PartnerUpdateInput = Partial<{
  name: string;
  status: PartnerStatus;
  contact_email: string | null;
  billing_email: string;
  broadcast_recipient_cap: number;
  rate_limit_mint_per_min: number;
  rate_limit_embed_per_min: number;
  // Blueprint (Fase 2b) — "" limpia el campo en el backend.
  default_seed_template: string;
  default_connector_slug: string;
  auto_activate: boolean;
}>;

export type PartnerClientUsage = {
  external_client_ref: string;
  client_name: string | null;
  tenant_id: string;
  tenant_status: string;
  whatsapp_connected: boolean;
  agent_version: number | null;
  agent_seed_template: string | null;
  broadcasts: number;
  broadcast_recipients: number;
  messages_inbound: number;
  messages_outbound: number;
  cost_usd: number;
  internal_cost_usd?: string;
  spend_cents?: number;
};

/** Spec 033: every amount a person reads is US$ cents. */
export type PartnerWalletOut = {
  /** The weekly pool (Companion and teammates). Not what clients spend. */
  included_cents: number;
  /** Recharged balance: what the clients' turns spend. */
  purchased_cents: number;
  available_cents: number;
  /** Sum of the clients' monthly caps. */
  assigned_cents: number;
  included_expires_at: string | null;
  exhausted: boolean;
  duplicate?: boolean;
};

export type LedgerKind =
  | "debit"
  | "credit_admin"
  | "credit_stripe"
  | "expiry"
  | "allocation_legacy"
  | "opening_credit"
  | "opening_debit"
  | "credit_manual"
  | "credit_reversal"
  | "absorbed"
  /** Spec 077: a fixed monthly charge to the partner's balance (the client's membership). */
  | "fixed_fee";

export type PartnerLedgerOut = {
  id: string;
  kind: LedgerKind;
  bucket: "included" | "purchased";
  amount_cents: number;
  tenant_id: string | null;
  client_name: string | null;
  created_at: string;
};

export type PartnerReconcileOut = {
  balanced: boolean;
  stored_cents: number;
  expected_cents: number;
  difference_credits: number;
  credits_cents: number;
  debits_cents: number;
  expiries_cents: number;
};

export type PartnerModelItemOut = {
  model_id: string;
  display_name: string;
  allowed: boolean;
};

export type PartnerModelsOut = {
  items: PartnerModelItemOut[];
};

export type PartnerLlmOut = {
  blocked: boolean;
};

export type AdminImpersonateOut = {
  id: string;
  partner_id: string;
  operator_id: string;
  reason: string;
  ttl_seconds: number;
  expires_at: string;
  revoked_at: string | null;
  created_at: string;
};

export type AdminImpersonateIn = {
  reason: string;
  ttl_seconds?: number;
};

// ── Spec 087: support tickets (mirror of `schemas/admin_tickets.py`) ────────

export type TicketKind = "bug" | "idea" | "question" | "task";
export type TicketPriority = "low" | "normal" | "high" | "urgent";
/** Bugs, questions and tasks use the first six; ideas the idea ones (and `closed` only from F4). */
export type TicketStatus =
  | "new"
  | "in_progress"
  | "blocked"
  | "waiting_on_partner"
  | "resolved"
  | "closed"
  | "under_review"
  | "planned"
  | "shipped"
  | "declined";
export type TicketView = "open" | "unassigned" | "mine" | "waiting" | "internal" | "resolved";
export type TicketSlaState = "running" | "overdue" | "paused" | "none";

export type AdminTicketRow = {
  ticket_ref: string;
  title: string;
  kind: TicketKind;
  /** `console`, `companion` or `panel`. */
  source: string;
  partner: { id: string; name: string; slug: string } | null;
  partner_visible: boolean;
  priority: TicketPriority;
  status: TicketStatus;
  assignee: { id: string; name: string } | null;
  labels: string[];
  sla: { state: TicketSlaState; due_at: string | null };
  /** A date (`YYYY-MM-DD`), not an instant. */
  due_on: string | null;
  last_activity_at: string;
  opened_at: string;
};

export type AdminTicketFilters = {
  view?: TicketView;
  kind?: TicketKind;
  partner_id?: string;
  priority?: TicketPriority;
  /** `none` or an operator id. */
  assignee?: string;
  label?: string;
  q?: string;
};

export type AdminTicketCounts = {
  views: Record<TicketView, number>;
  kinds: Record<TicketKind, number>;
  /** New and unassigned: the sidebar counter (6.5). */
  nav: number;
};

export type AdminTicketAttachment = {
  id: string;
  filename: string;
  content_type: string;
  width: number;
  height: number;
  /** `false` once retention deleted it (13.1). */
  available: boolean;
};

/** A message the partner sees, an internal note or an event. Fields not of its type come null. */
export type AdminTicketTimelineItem = {
  type: "message" | "note" | "event";
  id: string;
  created_at: string;
  author_kind?: string | null;
  author_name?: string | null;
  body?: string | null;
  attachments?: AdminTicketAttachment[];
  kind?: string | null;
  from_status?: string | null;
  to_status?: string | null;
  actor_name?: string | null;
  data?: Record<string, unknown>;
};

export type AdminTicketPartnerCard = {
  id: string;
  name: string;
  slug: string;
  balance_cents: number | null;
  clients: number;
  open_tickets: number;
  created_at: string;
  /** `consumo`, `modelos`, `conocimiento`, `auditoria`: panel paths. */
  links: Record<string, string>;
  other_tickets: { ticket_ref: string; title: string; status: TicketStatus }[];
};

export type AdminTicketDetail = AdminTicketRow & {
  body: string;
  impact: "blocking" | "not_blocking" | null;
  client_ref: string | null;
  opened_by: string;
  opened_by_name: string | null;
  /** Written by the partner's browser: painted as text, never as markup (8.9). */
  context: Record<string, unknown>;
  first_response_at: string | null;
  shipped_url: string | null;
  topic: string;
  related: { ticket_ref: string; title: string } | null;
  related_from: { ticket_ref: string; title: string }[];
  /** The ticket's own images (not of a message). */
  attachments: AdminTicketAttachment[];
  timeline: AdminTicketTimelineItem[];
  /** The statuses the team may pick for this kind. */
  statuses: TicketStatus[];
  partner_card: AdminTicketPartnerCard | null;
};

/** Only the fields sent change; `null` clears the assignee or the due date. */
export type AdminTicketPatch = {
  status?: TicketStatus;
  priority?: TicketPriority;
  assignee_operator_id?: string | null;
  labels?: string[];
  due_on?: string | null;
  shipped_url?: string | null;
  /** One way only: a visible ticket is never hidden again. */
  partner_visible?: true;
};

export type AdminTicketCreate = {
  kind: TicketKind;
  title: string;
  body: string;
  partner_id?: string;
  assignee_operator_id?: string;
  due_on?: string;
  partner_visible: boolean;
  upload_ids?: string[];
};

export type AdminTicketOperator = { id: string; name: string; email: string };

export type AdminTicketUpload = {
  id: string;
  content_type: string;
  size_bytes: number;
  width: number;
  height: number;
  filename: string;
};

export type KnowledgeKind = "file" | "url";
export type KnowledgeStatus = "pending" | "indexed" | "failed";
export type KnowledgeErrorCode =
  | "fetch_failed"
  | "unsupported_type"
  | "too_large"
  | "empty";

/** Mirror of console ``KnowledgeDocumentOut``. Never ``content_text``. */
export type KnowledgeDocumentOut = {
  id: string;
  kind: KnowledgeKind;
  title: string;
  source_url: string | null;
  mime: string;
  size_bytes: number;
  status: KnowledgeStatus;
  error_code: KnowledgeErrorCode | null;
  chunk_count: number;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  indexed_at: string | null;
};

/** Mirror of console ``KnowledgeListOut``. */
export type KnowledgeListOut = {
  items: KnowledgeDocumentOut[];
  total: number;
  indexed_chars: number;
  prompt_char_cap: number;
};

export type WorkflowCronOut = {
  hour: number;
  minute: number;
  timezone: string;
};

/** Mirror of console ``WorkflowPackOut``. */
export type WorkflowPackOut = {
  client_ref: string;
  is_set: boolean;
  version: number | null;
  trigger: "cron" | "event" | null;
  steps: string[];
  template_id: string | null;
  cron: WorkflowCronOut | null;
  enabled: boolean | null;
  end_time: string | null;
  stop: string | null;
};

export type WorkflowRunOut = {
  thread_id: string;
  status: string;
};

/** Mirror of console ``WorkflowRunsOut``. */
export type WorkflowRunsOut = {
  items: WorkflowRunOut[];
};

export type PartnerUsageOut = {
  partner_id: string;
  window_days: number;
  clients_total: number;
  clients_active: number;
  clients_whatsapp_connected: number;
  clients_with_agent: number;
  broadcasts: number;
  broadcast_recipients: number;
  messages_inbound: number;
  messages_outbound: number;
  cost_usd: number;
  /** Spec 033: Auphere's model cost, exact (decimal string). */
  internal_cost_usd?: string;
  /** Spec 033: what the clients spent at sale price, from the book. */
  spend_cents?: number;
  spend_outside_clients_cents?: number;
  clients: PartnerClientUsage[];
};

export type PartnerApiKeyType = "live" | "test";

export type PartnerApiKeyOut = {
  id: string;
  type: PartnerApiKeyType;
  prefix_snippet: string;
  scopes: string[];
  allowed_origins: string[];
  last_used_at: string | null;
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
  grace_expires_at: string | null;
};

/** Returned ONLY on key creation / rotation. ``plaintext`` is the single
 *  time the secret exists outside the partner's own storage — the panel
 *  shows it once in an un-dismissable dialog and never persists it. */
export type PartnerApiKeyCreatedOut = PartnerApiKeyOut & {
  plaintext: string;
};

export type PartnerApiKeyCreateInput = {
  type?: PartnerApiKeyType;
  scopes?: string[];
  allowed_origins?: string[];
  expires_at?: string | null;
};

export type PartnerTenantOut = {
  partner_id: string;
  external_client_ref: string;
  tenant_id: string;
  client_name: string | null;
  created_at: string;
};

export type PartnerTenantLinkInput = {
  external_client_ref: string;
  tenant_id: string;
  client_name?: string | null;
};

export type EmbedAuditEntryOut = {
  id: number;
  partner_id: string | null;
  api_key_id: string | null;
  tenant_id: string | null;
  event: string;
  payload: Record<string, unknown>;
  ip: string | null;
  origin: string | null;
  jti: string | null;
  created_at: string;
};

export type ReceiptSummaryOut = {
  invoice_id: string;
  period_year: number;
  period_month: number;
  total_usd: number;
  currency: string;
  status: string;
  issued_at: string | null;
  due_date: string;
};

export type ReceiptLineOut = {
  tenant_id: string;
  tenant_slug: string;
  tenant_name: string;
  model: string;
  description: string;
  amount_usd: number;
  commission_clp: number | null;
};

export type ReceiptOut = {
  invoice_id: string;
  partner_id: string;
  partner_slug: string;
  partner_name: string;
  billing_email: string | null;
  period_year: number;
  period_month: number;
  total_usd: number;
  currency: string;
  status: string;
  clp_per_usd: number | null;
  issued_at: string | null;
  due_date: string;
  created: boolean;
  lines: ReceiptLineOut[];
};

export type ReceiptGenerateInput = {
  period_year: number;
  period_month: number;
  send_email?: boolean;
};

export type ReceiptSendOut = {
  invoice_id: string;
  emailed: boolean;
  to: string | null;
};

export type BillingPlanOut = {
  id: string;
  code: string;
  name: string;
  monthly_amount_cents: number;
  active: boolean;
};

export type BillingPlanCreateInput = {
  code: string;
  name: string;
  monthly_amount_cents: number;
};

export type TenantBillingOut = {
  tenant_id: string;
  tenant_name: string;
  partner_id: string | null;
  partner_name: string | null;
  billing_plan_id: string | null;
  plan_name: string | null;
  plan_amount_cents: number | null;
  price_override_cents: number | null;
  billing_effective_from: string | null;
  effective_monthly_cents: number | null;
  model: string;
  /** Spec 088: the client's reference in its partner, or `null`. */
  external_client_ref?: string | null;
  /** Spec 088 (2.5): what this call repaired (`links_disagree`, `no_link`), or `[]`. */
  repaired?: string[];
  /**
   * Spec 088 (T097): what the repair closed of the partners that are not the
   * owner: API keys revoked, machine links and channel sign-up links. Zeros
   * when nothing closed.
   */
  closed?: { api_keys: number; machines: number; signup_links: number };
};

export type TenantBillingUpdateInput = {
  partner_id?: string | null;
  billing_plan_id?: string | null;
  price_override_cents?: number | null;
  billing_effective_from?: string | null;
  /** Spec 088 (1.2): the reference when a partner is assigned; without it, the API proposes one. */
  external_client_ref?: string;
};

/**
 * Spec 088 (contracts/admin-api.md §1): what moving a client to another
 * partner would do. Nothing is written until `confirmPartnerMove`.
 */
export type PartnerMovePreview = {
  tenant_id: string;
  tenant_name: string;
  from_partner: { id: string; name: string };
  to_partner: { id: string; name: string };
  /** The reference the move would use: the operator's, or the proposed one. */
  ref: string;
  /** The client's reference in its current partner. */
  ref_proposed: string;
  travels: {
    conversations: number;
    contacts: number;
    agents: number;
    channels: number;
    connectors: number;
  };
  closes: {
    api_keys: number;
    machines: number;
    signup_links: number;
    /**
     * I23 (Luis, 2026-12-03): the client's people do not travel. They lose their
     * access (active people, pending invitations, live app phones) and the
     * destination invites them again by the usual route.
     */
    people: number;
    invitations: number;
    phones: number;
    /** The bag's balance now; what is left at confirmation goes back. */
    bag_balance_micros: number;
    bag_currency: string;
  };
  keeps_answering: { answers: boolean; reason: "unlimited" | "needs_balance" | string };
  /** What the destination does not allow and the client uses today. It does not block. */
  not_allowed: {
    connectors: string[];
    models: { agent_name: string; model_id: string }[];
    channel_betas: string[];
  };
  repairs: string[];
  receipt_by_destination: boolean;
  blockers: { code: string }[];
  can_confirm: boolean;
  preview_hash: string;
};

export type PartnerMoveInput = {
  to_partner_id: string;
  external_client_ref: string;
  preview_hash: string;
};

/** Spec 088 (contracts/admin-api.md §2): what the move did. */
export type PartnerMoveResult = {
  tenant_id: string;
  from_partner_id: string;
  to_partner_id: string;
  ref: string;
  closed: {
    api_keys: number;
    machines: number;
    signup_links: number;
    people: number;
    invitations: number;
    phones: number;
    bag_returned_micros: number;
    bag_currency: string;
  };
  repaired: string[];
  moved_at: string;
};

export type TenantPaymentMethod =
  | "transfer"
  | "cash"
  | "zelle"
  | "paypal"
  | "crypto"
  | "other";

/** A client's monthly fee received outside the payment provider, paid by its
 *  partner. Since 2026-10-20 recording it credits the partner's balance. */
/** Owner, 2026-10-20: Auphere covers a partner's client's consumption. */
export type UnlimitedConsumption = {
  tenant_id: string;
  partner_id: string | null;
  partner_name: string | null;
  unlimited: boolean;
  /** What Auphere covered this month, US$ cents; `null` = unreadable. */
  absorbed_month_cents: number | null;
  /**
   * Spec 088 (8.1): turned off now, would the turn's gate stop answering?
   * `null`: it could not be read. Absent on an older API; the panel warns
   * unless it is `false`.
   */
  would_stop?: boolean | null;
};

export type TenantPaymentOut = {
  id: string;
  tenant_id: string;
  period_year: number;
  period_month: number;
  amount_cents: number;
  currency: string;
  method: TenantPaymentMethod;
  reference: string | null;
  paid_on: string;
  note: string | null;
  recorded_by: string;
  created_at: string;
  voided_at: string | null;
  voided_by: string | null;
  /** What it credited to the partner's balance. null: recorded before the
   *  change, a direct client, or the credit failed (retry with «Abonar»). */
  credited_cents?: number | null;
  /** Spec 088 (5.4): the partner it was recorded with; `null` for a direct client. */
  partner_id?: string | null;
};

export type PartnerPaymentOut = TenantPaymentOut & { client_name: string | null };

export type TenantPaymentInput = {
  period_year: number;
  period_month: number;
  amount_cents: number;
  method: TenantPaymentMethod;
  reference: string | null;
  paid_on: string;
  note: string | null;
};

// ── tenants ─────────────────────────────────────────────────────────────────

export const backend = {
  listTenants: () => call<Tenant[]>("/admin/tenants").then((r) => r ?? []),

  getTenant: (tenantId: string) =>
    call<Tenant>(`/admin/tenants/${tenantId}`, { optional: true }),

  // Spec 030: `agentId` picks one of the client's agents; without it, the principal.
  getAgentConfig: (tenantId: string, agentId?: string) =>
    call<AgentConfigBundle>(`/admin/tenants/${tenantId}/agent-config${agentQuery(agentId)}`).then(
      (r) => r ?? { active: null, versions: [] },
    ),

  listTenantAgents: (tenantId: string) =>
    call<TenantAgent[]>(`/admin/tenants/${tenantId}/agents`).then((r) => r ?? []),

  /** An agent without versions: its first one is staged from the editor or a
   *  template. The audit names the operator (X-Operator-Id required). */
  createTenantAgent: (tenantId: string, name: string, operatorId: string) =>
    call<TenantAgent>(`/admin/tenants/${tenantId}/agents`, {
      method: "POST",
      body: { name },
      headers: { "X-Operator-Id": operatorId },
    }),

  stageAgentConfig: (
    tenantId: string,
    body: {
      system_prompt_rendered: string;
      channels: Array<Record<string, unknown>>;
      tools: string[];
      policies: Record<string, unknown>;
      seed_template_ref?: string | null;
      kg_schema_id?: string | null;
    },
    agentId?: string,
  ) =>
    call<AgentConfig>(`/admin/tenants/${tenantId}/agent-config${agentQuery(agentId)}`, {
      method: "PUT",
      body,
    }),

  /** Promoting from the panel skips the gate (spec 047, R23): the API asks why. */
  promoteAgentConfig: (tenantId: string, version: number, reason: string) =>
    call<AgentConfig>(
      `/admin/tenants/${tenantId}/agent-config/${version}/promote`,
      { method: "POST", body: { reason } },
    ),

  rollbackAgentConfig: (tenantId: string, version: number) =>
    call<AgentConfig>(
      `/admin/tenants/${tenantId}/agent-config/${version}/rollback`,
      { method: "POST" },
    ),

  /** Update the runtime feature flags + skills + MCP servers of a
   *  STAGED agent_config. The backend refuses non-STAGED versions on
   *  purpose: capability changes are versioned through STAGED →
   *  ACTIVE so rollback stays atomic. */
  updateRuntimeCapabilities: (
    tenantId: string,
    version: number,
    body: RuntimeCapabilitiesInput,
  ) =>
    call<AgentConfig>(
      `/admin/tenants/${tenantId}/agent-config/${version}/runtime`,
      { method: "PATCH", body },
    ),

  /** List Anthropic Skills bundled with this deploy + their upload
   *  status. Empty ``skill_id`` means the skill has not been uploaded
   *  yet (apps/worker/scripts/upload_skill.py). */
  listAvailableSkills: () =>
    call<AvailableSkill[]>("/admin/skills/available").then((r) => r ?? []),

  /**
   * Block N — "Mejorar prompt". Sends the operator's draft + chosen
   * mode + optional feedback; receives the improved text + bullet
   * summary of changes for the diff view.
   */
  improveAgentPrompt: (
    tenantId: string,
    body: {
      prompt: string;
      mode?: ImprovePromptMode;
      feedback?: string | null;
    },
  ) =>
    call<ImprovePromptOut>(
      `/admin/tenants/${tenantId}/agent-config/improve-prompt`,
      { method: "POST", body },
    ),

  /**
   * Block O — "Probar agente" sandbox. Runs one turn against the latest
   * staged (or active) version without persisting anything and without
   * dispatching tools.
   */
  testAgentTurn: (
    tenantId: string,
    body: {
      user_message: string;
      history?: TestAgentHistoryMessage[];
      version?: number;
    },
  ) =>
    call<TestTurnOut>(`/admin/tenants/${tenantId}/agent-config/test`, {
      method: "POST",
      body,
    }),

  // ── Block P — Eval suite ─────────────────────────────────────────────────

  listEvalDatasets: (tenantId: string) =>
    call<EvalDataset[]>(`/admin/tenants/${tenantId}/eval-datasets`).then(
      (r) => r ?? [],
    ),

  createEvalDataset: (
    tenantId: string,
    body: {
      name: string;
      description?: string | null;
      pass_threshold?: number | null;
    },
  ) =>
    call<EvalDataset>(`/admin/tenants/${tenantId}/eval-datasets`, {
      method: "POST",
      body,
    }),

  getEvalDataset: (tenantId: string, datasetId: string) =>
    call<EvalDatasetDetail>(
      `/admin/tenants/${tenantId}/eval-datasets/${datasetId}`,
      { optional: true },
    ),

  createEvalCase: (
    tenantId: string,
    datasetId: string,
    body: {
      name: string;
      user_message: string;
      history?: Array<{ role: "user" | "assistant"; content: string }>;
      assertions: EvalCaseAssertions;
      idx?: number;
    },
  ) =>
    call<EvalCase>(
      `/admin/tenants/${tenantId}/eval-datasets/${datasetId}/cases`,
      { method: "POST", body },
    ),

  deleteEvalCase: (tenantId: string, caseId: string) =>
    call<null>(`/admin/tenants/${tenantId}/eval-cases/${caseId}`, {
      method: "DELETE",
    }),

  triggerEvalRun: (
    tenantId: string,
    datasetId: string,
    body: { agent_config_version?: number },
  ) =>
    call<EvalRunDetail>(
      `/admin/tenants/${tenantId}/eval-datasets/${datasetId}/run`,
      { method: "POST", body },
    ),

  getEvalRun: (tenantId: string, runId: string) =>
    call<EvalRunDetail>(`/admin/tenants/${tenantId}/eval-runs/${runId}`),

  listEvalRuns: (
    tenantId: string,
    opts: { agent_config_version?: number; limit?: number } = {},
  ) => {
    const qs = new URLSearchParams();
    if (opts.agent_config_version !== undefined) {
      qs.set("agent_config_version", String(opts.agent_config_version));
    }
    if (opts.limit !== undefined) qs.set("limit", String(opts.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return call<EvalRun[]>(`/admin/tenants/${tenantId}/eval-runs${suffix}`).then(
      (r) => r ?? [],
    );
  },

  // ── Block Q — Prompt library + seed metrics ──────────────────────────────

  listPromptLibrary: (opts: { vertical?: string; category?: string } = {}) => {
    const qs = new URLSearchParams();
    if (opts.vertical) qs.set("vertical", opts.vertical);
    if (opts.category) qs.set("category", opts.category);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return call<PromptSnippet[]>(`/admin/prompt-library${suffix}`).then(
      (r) => r ?? [],
    );
  },

  getSeedTemplateMetrics: (name: string) =>
    call<SeedTemplateMetrics>(`/admin/seed-templates/${name}/metrics`, {
      optional: true,
    }),

  /**
   * Block M.3 + Bloque C — toggle per-conversation agent control with
   * optimistic locking and optional operator briefing.
   *
   * ``agentActive=false`` puts the operator in the loop: inbound messages
   * are persisted but the pipeline is skipped until the operator flips
   * back to ``true``. The ``reason`` and ``notes`` (used only on pause)
   * land in ``conversations.takeover_context`` and the dispatcher uses
   * them on the first turn after resume to brief the LLM about the
   * intervention.
   *
   * ``expectedVersion`` (Bloque C) is the ``agent_active_version`` the
   * client last saw. The backend rejects the PATCH with 412 when the
   * counter has moved, preventing two operators from clobbering each
   * other's intent. Omit on first call after a hard reload.
   */
  toggleConversationAgent: (
    tenantId: string,
    conversationId: string,
    agentActive: boolean,
    opts?: {
      reason?: string | null;
      notes?: string | null;
      expectedVersion?: number;
    },
  ) =>
    call<ConversationOut>(
      `/admin/tenants/${tenantId}/conversations/${conversationId}/agent`,
      {
        method: "PATCH",
        body: {
          agent_active: agentActive,
          reason: opts?.reason ?? null,
          notes: opts?.notes ?? null,
        },
        headers:
          opts?.expectedVersion !== undefined
            ? { "If-Match": String(opts.expectedVersion) }
            : undefined,
      },
    ),

  /**
   * Bloque C — operator sends a free-form text reply on a paused
   * conversation. The endpoint refuses with 409 when ``agent_active``
   * is still true; pause before calling.
   */
  operatorSendMessage: (
    tenantId: string,
    conversationId: string,
    content: string,
  ) =>
    call<MessageOut>(
      `/admin/tenants/${tenantId}/conversations/${conversationId}/send`,
      { method: "POST", body: { content } },
    ),

  getConversation: (tenantId: string, conversationId: string) =>
    call<ConversationOut>(
      `/admin/tenants/${tenantId}/conversations/${conversationId}`,
      { optional: true },
    ),

  listConversationMessages: (tenantId: string, conversationId: string) =>
    call<MessageOut[]>(
      `/admin/tenants/${tenantId}/conversations/${conversationId}/messages`,
    ).then((r) => r ?? []),

  listConversations: (tenantId: string, cursor?: string, limit = 50) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (cursor) qs.set("cursor", cursor);
    return call<ConversationPage>(
      `/admin/tenants/${tenantId}/conversations?${qs.toString()}`,
    ).then((r) => r ?? { items: [], next_cursor: null });
  },

  listAuditLog: (
    tenantId: string,
    filters: {
      cursor?: string;
      limit?: number;
      actor?: string;
      action?: string;
      action_prefix?: string;
      target?: string;
      after?: string;
      before?: string;
    } = {},
  ) => {
    const qs = new URLSearchParams();
    qs.set("limit", String(filters.limit ?? 50));
    for (const k of ["cursor", "actor", "action", "action_prefix", "target", "after", "before"] as const) {
      const v = filters[k];
      if (v !== undefined && v !== "") qs.set(k, v);
    }
    return call<AuditLogPage>(
      `/admin/tenants/${tenantId}/audit-log?${qs.toString()}`,
    ).then((r) => r ?? { items: [], next_cursor: null });
  },

  listAuditActions: (tenantId: string) =>
    call<string[]>(
      `/admin/tenants/${tenantId}/audit-log/actions`,
    ).then((r) => r ?? []),

  // ── Auphere channels (global registry) ─────────────────────────────

  listAuphereChannels: (includeInactive = false) =>
    call<AuphereOwnerChannelOut[]>(
      `/admin/auphere/channels?include_inactive=${includeInactive}`,
    ).then((r) => r ?? []),

  getAuphereChannel: (id: string) =>
    call<AuphereOwnerChannelOut>(
      `/admin/auphere/channels/${id}`,
      { optional: true },
    ),

  // Spec 059 (6.4): every write names the operator (`X-Operator-Id`), and the
  // audit records that person; a change and a deactivation carry their reason.

  createAuphereChannel: (body: AuphereChannelCreateInput, operatorId: string) =>
    call<AuphereOwnerChannelOut>(
      "/admin/auphere/channels",
      { method: "POST", body, headers: { "X-Operator-Id": operatorId } },
    ),

  updateAuphereChannel: (id: string, body: AuphereChannelUpdateInput, operatorId: string) =>
    call<AuphereOwnerChannelOut>(
      `/admin/auphere/channels/${encodeURIComponent(id)}`,
      { method: "PATCH", body, headers: { "X-Operator-Id": operatorId } },
    ),

  deactivateAuphereChannel: (id: string, reason: string, operatorId: string) =>
    call<AuphereOwnerChannelOut>(
      `/admin/auphere/channels/${encodeURIComponent(id)}`,
      { method: "DELETE", body: { reason }, headers: { "X-Operator-Id": operatorId } },
    ),

  // ── Backchannel owners (per tenant) ────────────────────────────────

  listBackchannelOwners: (tenantId: string) =>
    call<OwnerPhoneIndexOut[]>(
      `/admin/tenants/${tenantId}/backchannel/owners`,
    ).then((r) => r ?? []),

  registerBackchannelOwner: (
    tenantId: string,
    body: BackchannelOwnerCreateInput,
  ) =>
    call<OwnerPhoneIndexOut>(
      `/admin/tenants/${tenantId}/backchannel/owners`,
      { method: "POST", body },
    ),

  updateBackchannelOwner: (
    tenantId: string,
    phoneE164: string,
    body: BackchannelOwnerUpdateInput,
  ) =>
    call<OwnerPhoneIndexOut>(
      `/admin/tenants/${tenantId}/backchannel/owners/${encodeURIComponent(phoneE164)}`,
      { method: "PATCH", body },
    ),

  deregisterBackchannelOwner: (tenantId: string, phoneE164: string) =>
    call<null>(
      `/admin/tenants/${tenantId}/backchannel/owners/${encodeURIComponent(phoneE164)}`,
      { method: "DELETE" },
    ),

  listToolCatalog: (includeDeprecated = false) =>
    call<ToolCatalog[]>(
      `/admin/tool-catalog?include_deprecated=${includeDeprecated}`,
    ).then((r) => r ?? []),

  /**
   * Tenant-scoped variant — each tool comes annotated with the connector
   * binding and the tenant's install status. Block M.2 endpoint.
   */
  listTenantToolCatalog: (tenantId: string, includeDeprecated = false) =>
    call<ToolWithInstallStatus[]>(
      `/admin/tenants/${tenantId}/tool-catalog?include_deprecated=${includeDeprecated}`,
    ).then((r) => r ?? []),

  getIsolationMetrics: (tenantId: string) =>
    call<IsolationMetricsOut>(
      `/admin/tenants/${tenantId}/isolation/metrics`,
    ),

  // ── Block J: onboarding wizard ──────────────────────────────────────────

  checkSlugAvailability: (slug: string) =>
    call<SlugAvailability>(
      `/admin/tenants/check-slug?slug=${encodeURIComponent(slug)}`,
    ),

  /** ``operatorId``: the API audits who created it (``X-Operator-Id``). */
  createTenant: (body: TenantCreateInput, operatorId?: string) =>
    call<Tenant>("/admin/tenants", {
      method: "POST",
      body,
      ...(operatorId ? { headers: { "X-Operator-Id": operatorId } } : {}),
    }),

  updateTenant: (tenantId: string, body: TenantUpdateInput) =>
    call<Tenant>(`/admin/tenants/${tenantId}`, { method: "PUT", body }),

  deleteTenant: (tenantId: string) =>
    call<null>(`/admin/tenants/${tenantId}`, { method: "DELETE" }),

  /** Complete an Embedded Signup v4 flow for a tenant. The browser already
   *  ran ``FB.login`` and captured ``code`` + ``data``; this call hands them
   *  off to the orchestrator which does the exchange + register + subscribe
   *  dance on the server. */
  metaSignup: (tenantId: string, body: MetaSignupInput) =>
    call<MetaSignupResult>(
      `/admin/tenants/${tenantId}/integrations/meta/signup`,
      { method: "POST", body },
    ),

  /** Connect a WhatsApp number the app OWNER already controls (a number
   *  under the portfolio that owns the Auphere app), via a permanent
   *  System User token — Embedded Signup refuses that portfolio. The
   *  operator supplies the token + WABA/phone/catalog ids. */
  metaConnectOwned: (tenantId: string, body: MetaConnectOwnedInput) =>
    call<MetaSignupResult>(
      `/admin/tenants/${tenantId}/integrations/meta/connect-owned`,
      { method: "POST", body },
    ),

  /** Mint the URL the business owner opens to authorise the Auphere TikTok
   *  app over their Business Account. The URL carries a signed, tenant-bound
   *  ``state``; TikTok redirects the browser straight back to the API
   *  callback, so — unlike Meta's Embedded Signup — the panel never handles
   *  the auth_code itself. */
  tiktokAuthorizeUrl: (tenantId: string) =>
    call<TikTokAuthorizeUrlResult>(
      `/admin/tenants/${tenantId}/integrations/tiktok/authorize-url`,
      { method: "POST" },
    ),

  /** Offboard the tenant from TikTok: delete the webhook registration,
   *  drop the credentials, mark the channel disconnected. */
  tiktokDisconnect: (tenantId: string) =>
    call<TikTokDisconnectResult>(
      `/admin/tenants/${tenantId}/integrations/tiktok`,
      { method: "DELETE" },
    ),

  /** Send a one-off test message from the tenant's connected Meta
   *  WhatsApp channel — defaults to the always-approved hello_world
   *  template so it works outside the 24h service window. Used by the
   *  "Enviar prueba" button in the connector card to smoke-test the
   *  BISUAT and to exercise whatsapp_business_messaging for App Review. */
  listWhatsAppTemplates: (tenantId: string) =>
    call<WhatsAppTemplateList>(
      `/admin/tenants/${tenantId}/whatsapp/templates`,
    ),

  createWhatsAppTemplate: (
    tenantId: string,
    body: WhatsAppTemplateCreateInput,
  ) =>
    call<WhatsAppTemplateCreateResult>(
      `/admin/tenants/${tenantId}/whatsapp/templates`,
      { method: "POST", body },
    ),

  deleteWhatsAppTemplate: (tenantId: string, name: string) =>
    call<{ name: string; deleted: boolean }>(
      `/admin/tenants/${tenantId}/whatsapp/templates/${encodeURIComponent(name)}`,
      { method: "DELETE" },
    ),

  /** Spec 075: replace one language of a template, by name and language. The
   *  audit names the operator (`X-Operator-Id`, required by the route). */
  editWhatsAppTemplate: (
    tenantId: string,
    name: string,
    language: string,
    body: WhatsAppTemplateEditInput,
    operatorId: string,
  ) =>
    call<WhatsAppTemplateEditResult>(
      `/admin/tenants/${encodeURIComponent(tenantId)}/whatsapp/templates/${encodeURIComponent(name)}/${encodeURIComponent(language)}`,
      { method: "PUT", body, headers: { "X-Operator-Id": operatorId } },
    ),

  /** Spec 049: what a person sent through an Instagram or Messenger channel is emptied. */
  erasePerson: (
    tenantId: string,
    channelId: string,
    body: { identifier: string; requested_by: string },
    operatorId: string,
  ) =>
    call<{ erased: boolean; messages_emptied: number }>(
      `/admin/tenants/${tenantId}/channels/${channelId}/erase-person`,
      { method: "POST", body, headers: { "X-Operator-Id": operatorId } },
    ),

  listOptOuts: (tenantId: string) =>
    call<OptOut[]>(`/admin/tenants/${tenantId}/opt-outs`).then((r) => r ?? []),

  liftOptOut: (tenantId: string, optOutId: string, reason: string) =>
    call<OptOut>(`/admin/tenants/${tenantId}/opt-outs/${optOutId}/lift`, {
      method: "POST",
      body: { reason },
    }),

  /** Spec 050: new two-step PIN for a Cloud API number. The PIN never comes back. */
  rotateWhatsAppPin: (tenantId: string, channelId: string) =>
    call<{ status: "rotated"; channel_id: string }>(
      `/admin/tenants/${tenantId}/channels/${channelId}/two-step-pin`,
      { method: "POST" },
    ),

  metaTestSend: (tenantId: string, body: MetaTestSendInput) =>
    call<MetaTestSendResult>(
      `/admin/tenants/${tenantId}/integrations/meta/test-send`,
      { method: "POST", body },
    ),

  listSeedTemplates: () =>
    call<SeedTemplate[]>("/admin/seed-templates").then((r) => r ?? []),

  applyAgentConfigSeed: (
    tenantId: string,
    body: { seed_template_ref: string; placeholders: Record<string, unknown> },
    agentId?: string,
  ) =>
    call<AgentConfig>(
      `/admin/tenants/${tenantId}/agent-config/from-seed${agentQuery(agentId)}`,
      { method: "POST", body },
    ),

  listChannels: (tenantId: string) =>
    call<ChannelOut[]>(`/admin/tenants/${tenantId}/channels`).then(
      (r) => r ?? [],
    ),

  /**
   * Assign what a WhatsApp number is for.
   *
   * `role` decides which line business-initiated sends (broadcasts, cobranza
   * reminders, the template API) leave from. `agent_enabled: false` makes the
   * line send-only: inbound is still stored and visible, but nothing answers
   * and no read receipt goes out.
   *
   * Omitted fields are left untouched; `role: null` clears the assignment.
   */
  updateChannelRole: (
    tenantId: string,
    channelId: string,
    body: { role?: ChannelRole | null; agent_enabled?: boolean },
  ) =>
    call<ChannelOut>(`/admin/tenants/${tenantId}/channels/${channelId}`, {
      method: "PATCH",
      body,
    }),

  // ── Connectors (Block L / ADR-011) ─────────────────────────────────────

  listConnectors: (params: { category?: string; status?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.category) q.set("category", params.category);
    if (params.status) q.set("status_filter", params.status);
    const qs = q.toString();
    return call<Connector[]>(
      `/admin/connectors${qs ? "?" + qs : ""}`,
    ).then((r) => r ?? []);
  },

  getConnector: (slug: string) =>
    call<Connector>(`/admin/connectors/${encodeURIComponent(slug)}`, {
      optional: true,
    }),

  listTenantConnectors: (tenantId: string) =>
    call<TenantConnector[]>(
      `/admin/tenants/${tenantId}/connectors`,
    ).then((r) => r ?? []),

  initiateConnectorConsent: (tenantId: string, slug: string) =>
    call<InitiateConsentOut>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/initiate-consent`,
      { method: "POST", body: {} },
    ),

  connectManualConnector: (
    tenantId: string,
    slug: string,
    body: { channel_id: string },
  ) =>
    call<TenantConnector>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/connect-manual`,
      { method: "POST", body },
    ),

  connectApiKeyConnector: (
    tenantId: string,
    slug: string,
    body: { secrets: Record<string, string>; endpoint_meta: Record<string, unknown> },
  ) =>
    call<TenantConnector>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/connect-api-key`,
      { method: "POST", body },
    ),

  syncConnector: (tenantId: string, slug: string) =>
    call<{ added: string[]; deprecated: string[]; unchanged_count: number }>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/sync`,
      { method: "POST", body: {} },
    ),

  disconnectConnector: (tenantId: string, slug: string) =>
    call<TenantConnector>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/disconnect`,
      { method: "POST", body: {} },
    ),

  pauseConnector: (tenantId: string, slug: string) =>
    call<TenantConnector>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/pause`,
      { method: "POST", body: {} },
    ),

  resumeConnector: (tenantId: string, slug: string) =>
    call<TenantConnector>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/resume`,
      { method: "POST", body: {} },
    ),

  reissueConnectorConsent: (tenantId: string, slug: string) =>
    call<InitiateConsentOut>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/reissue-consent`,
      { method: "POST", body: {} },
    ),

  /** Spec 061 (requisito 6): cuántas personas del cliente tienen su cuenta del
   *  conector vinculada. ``null`` si el conector no guarda cuentas por persona. */
  getCustomerAccounts: (tenantId: string, slug: string) =>
    call<CustomerAccountsSummary>(
      `/admin/tenants/${tenantId}/connectors/${encodeURIComponent(slug)}/customer-accounts`,
      { optional: true },
    ),

  listConnectorToolOverrides: (tenantId: string) =>
    call<ConnectorToolOverride[]>(
      `/admin/tenants/${tenantId}/connector-tool-overrides`,
    ).then((r) => r ?? []),

  putConnectorToolOverride: (
    tenantId: string,
    toolName: string,
    body: { mode: ConnectorToolMode; reason?: string | null },
  ) =>
    call<ConnectorToolOverride>(
      `/admin/tenants/${tenantId}/connector-tool-overrides/${encodeURIComponent(toolName)}`,
      { method: "PUT", body },
    ),

  deleteConnectorToolOverride: (tenantId: string, toolName: string) =>
    call<null>(
      `/admin/tenants/${tenantId}/connector-tool-overrides/${encodeURIComponent(toolName)}`,
      { method: "DELETE" },
    ),

  // ── Partners (ADR-028 — embed widget platform) ─────────────────────────

  // ── Altas autónomas (spec 006, R8) ─────────────────────────────────────
  listSignups: () =>
    call<SignupRowOut[]>("/admin/signups").then((r) => r ?? []),

  resendSignup: (signupId: string) =>
    call<SignupRowOut>(`/admin/signups/${signupId}/resend`, { method: "POST" }),

  listPartners: () =>
    call<PartnerOut[]>("/admin/partners").then((r) => r ?? []),

  getPartner: (partnerId: string) =>
    call<PartnerOut>(`/admin/partners/${partnerId}`, { optional: true }),

  createPartner: (body: PartnerCreateInput, operatorId: string) =>
    call<PartnerCreatedOut>("/admin/partners", {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  inviteOwner: (partnerId: string, email: string, operatorId: string) =>
    call<OwnerInvitationResult>(`/admin/partners/${partnerId}/invitations`, {
      method: "POST",
      body: { email },
      headers: { "X-Operator-Id": operatorId },
    }),

  resendOwnerInvitation: (partnerId: string, invitationId: string, operatorId: string) =>
    call<OwnerInvitationResult>(`/admin/partners/${partnerId}/invitations/${invitationId}/resend`, {
      method: "POST",
      body: {},
      headers: { "X-Operator-Id": operatorId },
    }),

  revokeOwnerInvitation: (partnerId: string, invitationId: string, operatorId: string) =>
    call<OwnerInvitationRevoked>(`/admin/partners/${partnerId}/invitations/${invitationId}/revoke`, {
      method: "POST",
      body: {},
      headers: { "X-Operator-Id": operatorId },
    }),

  listPartnerAuditLog: (partnerId: string, limit = 100) =>
    call<PartnerAuditLine[]>(`/admin/partners/${partnerId}/audit-log?limit=${limit}`).then((r) => r ?? []),

  updatePartner: (partnerId: string, body: PartnerUpdateInput) =>
    call<PartnerOut>(`/admin/partners/${partnerId}`, {
      method: "PATCH",
      body,
    }),

  listPartnerKeys: (partnerId: string) =>
    call<PartnerApiKeyOut[]>(`/admin/partners/${partnerId}/keys`).then(
      (r) => r ?? [],
    ),

  createPartnerKey: (partnerId: string, body: PartnerApiKeyCreateInput) =>
    call<PartnerApiKeyCreatedOut>(`/admin/partners/${partnerId}/keys`, {
      method: "POST",
      body,
    }),

  /** Mint a replacement key; the old one keeps authenticating until
   *  ``grace_expires_at`` (now + grace_hours) so the partner can deploy
   *  the new secret without downtime. */
  rotatePartnerKey: (
    partnerId: string,
    keyId: string,
    body: { grace_hours?: number },
  ) =>
    call<PartnerApiKeyCreatedOut>(
      `/admin/partners/${partnerId}/keys/${keyId}/rotate`,
      { method: "POST", body },
    ),

  /** Immediate revoke, no grace — the key and every session token minted
   *  with it die now. */
  revokePartnerKey: (partnerId: string, keyId: string) =>
    call<PartnerApiKeyOut>(
      `/admin/partners/${partnerId}/keys/${keyId}/revoke`,
      { method: "POST", body: {} },
    ),

  listPartnerTenants: (partnerId: string) =>
    call<PartnerTenantOut[]>(`/admin/partners/${partnerId}/tenants`).then(
      (r) => r ?? [],
    ),

  /** Spec 088 (1.5): assigning a client changes who owns it — `money`, with the operator. */
  linkPartnerTenant: (partnerId: string, body: PartnerTenantLinkInput, operatorId: string) =>
    call<PartnerTenantOut>(`/admin/partners/${partnerId}/tenants`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  listPartnerAudit: (partnerId: string, limit = 100) =>
    call<EmbedAuditEntryOut[]>(
      `/admin/partners/${partnerId}/audit?limit=${limit}`,
    ).then((r) => r ?? []),

  getPartnerWallet: (partnerId: string) =>
    call<PartnerWalletOut>(`/admin/partners/${partnerId}/wallet`, {
      optional: true,
    }),

  listPartnerWalletLedger: (partnerId: string, limit = 50) =>
    call<PartnerLedgerOut[]>(
      `/admin/partners/${partnerId}/wallet/ledger?limit=${limit}`,
    ).then((r) => r ?? []),

  /** Spec 033: cents, a key from the form (idempotent) and the operator. */
  rechargePartnerWallet: (
    partnerId: string,
    body: { amount_cents: number; idempotency_key: string },
    operatorId: string,
  ) =>
    call<PartnerWalletOut>(`/admin/partners/${partnerId}/wallet/purchased`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  getPartnerWalletReconcile: (partnerId: string) =>
    call<PartnerReconcileOut>(`/admin/partners/${partnerId}/wallet/reconcile`, {
      optional: true,
    }),

  getPartnerModels: (partnerId: string) =>
    call<PartnerModelsOut>(`/admin/partners/${partnerId}/models`, {
      optional: true,
    }),

  putPartnerModels: (partnerId: string, modelIds: string[]) =>
    call<PartnerModelsOut>(`/admin/partners/${partnerId}/models`, {
      method: "PUT",
      body: { model_ids: modelIds },
    }),

  getPartnerLlm: (partnerId: string) =>
    call<PartnerLlmOut>(`/admin/partners/${partnerId}/llm`),

  blockPartnerLlm: (partnerId: string, blocked: boolean) =>
    call<PartnerLlmOut>(`/admin/partners/${partnerId}/llm/block`, {
      method: "POST",
      body: { blocked },
    }),

  getPartnerKnowledge: (partnerId: string) =>
    call<KnowledgeListOut>(`/admin/partners/${partnerId}/knowledge`, {
      optional: true,
    }),

  getPartnerClientWorkflow: (partnerId: string, ref: string) =>
    call<WorkflowPackOut>(
      `/admin/partners/${partnerId}/clients/${encodeURIComponent(ref)}/workflow`,
      { optional: true },
    ),

  getPartnerClientWorkflowRuns: (partnerId: string, ref: string) =>
    call<WorkflowRunsOut>(
      `/admin/partners/${partnerId}/clients/${encodeURIComponent(ref)}/workflow/runs`,
      { optional: true },
    ).then((r) => r ?? { items: [] }),

  getPartnerUsage: (partnerId: string, windowDays = 30) =>
    call<PartnerUsageOut>(
      `/admin/partners/${partnerId}/usage?window_days=${windowDays}`,
      { optional: true },
    ),

  listPartnerReceipts: (partnerId: string) =>
    call<ReceiptSummaryOut[]>(`/admin/partners/${partnerId}/receipts`).then(
      (r) => r ?? [],
    ),

  getPartnerReceipt: (partnerId: string, invoiceId: string) =>
    call<ReceiptOut>(
      `/admin/partners/${partnerId}/receipts/${invoiceId}`,
      { optional: true },
    ),

  generatePartnerReceipt: (partnerId: string, body: ReceiptGenerateInput) =>
    call<ReceiptOut>(`/admin/partners/${partnerId}/receipts`, {
      method: "POST",
      body,
    }),

  sendPartnerReceipt: (partnerId: string, invoiceId: string) =>
    call<ReceiptSendOut>(
      `/admin/partners/${partnerId}/receipts/${invoiceId}/send`,
      { method: "POST", body: {} },
    ),

  // ── Spec 031: the panel's home and the partner's people ───────────
  getOverview: () => call<AdminOverview>("/admin/overview"),

  getInstance: () => call<AdminInstance>("/admin/instance"),

  // ── Spec 035: channels and connectors across every client ────────
  getChannelCatalog: () =>
    call<ChannelCatalogEntry[]>("/admin/channel-catalog").then((r) => r ?? []),

  listAllChannels: () =>
    call<{ channels: GlobalChannel[]; unreadable: string[] }>("/admin/channels"),

  getPartnerBilling: (partnerId: string) => call<PartnerBillingView>(`/admin/partners/${partnerId}/billing`),
  /** Stripe's invoice of one of the partner's card charges (owner, 2026-10-20). */
  getPartnerChargeInvoice: (partnerId: string, chargeId: string) =>
    call<{ url: string }>(`/admin/partners/${partnerId}/charges/${chargeId}/invoice`),

  setPartnerCharging: (
    partnerId: string,
    body: { mode: string; recharge_threshold_cents: number | null; recharge_amount_cents: number | null },
    operatorId: string,
  ) =>
    call<PartnerBillingView>(`/admin/partners/${partnerId}/charging`, {
      method: "PUT",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  setPartnerCreditLimit: (partnerId: string, creditLimitCents: number, operatorId: string) =>
    call<PartnerBillingView>(`/admin/partners/${partnerId}/credit-limit`, {
      method: "PUT",
      body: { credit_limit_cents: creditLimitCents },
      headers: { "X-Operator-Id": operatorId },
    }),

  /** Spec 040: a link the business owner opens to connect WhatsApp on their device. */
  createSignupLink: (tenantId: string, mode: "coexistence" | "cloud_api", operatorId: string) =>
    call<SignupLink>(`/admin/tenants/${tenantId}/channels/whatsapp/signup-link`, {
      method: "POST",
      body: { mode },
      headers: { "X-Operator-Id": operatorId },
    }),

  listSignupLinks: (tenantId: string) =>
    call<SignupLink[]>(`/admin/tenants/${tenantId}/channels/whatsapp/signup-links`).then((r) => r ?? []),

  revokeSignupLink: (tenantId: string, linkId: string, operatorId: string) =>
    call<null>(`/admin/tenants/${tenantId}/channels/whatsapp/signup-links/${linkId}`, {
      method: "DELETE",
      headers: { "X-Operator-Id": operatorId },
    }),

  getUsageOverview: (period: { days?: number; month?: boolean }) =>
    call<UsageOverview>(`/admin/usage?${period.month ? "month=true" : `days=${period.days ?? 30}`}`),

  getCapabilities: (tenantId: string, opts: { all?: boolean; agent?: string } = {}) => {
    const q = new URLSearchParams();
    if (opts.all) q.set("all", "true");
    if (opts.agent) q.set("agent", opts.agent);
    const qs = q.toString();
    return call<CapabilitiesOut>(`/admin/tenants/${tenantId}/capabilities${qs ? `?${qs}` : ""}`);
  },

  setCapability: (
    tenantId: string,
    body: { key: string; kind: CapabilityKind; enabled?: boolean; mode?: CapabilityModeChange },
    operatorId: string,
    agent?: string,
  ) =>
    call<{ capability: Capability; draft_created: boolean; version: number | null }>(
      `/admin/tenants/${tenantId}/capabilities${agent ? `?agent=${encodeURIComponent(agent)}` : ""}`,
      { method: "PUT", body, headers: { "X-Operator-Id": operatorId } },
    ),

  getTenantHealth: (tenantId: string) => call<TenantHealth>(`/admin/tenants-health/${tenantId}`),

  listTenantsHealth: () =>
    call<{ clients: TenantHealth[]; unreadable: string[] }>("/admin/tenants-health"),

  listConnectorInstalls: () =>
    call<Record<string, ConnectorInstall[]>>("/admin/connectors-installs").then((r) => r ?? {}),

  assignChannelAgent: (tenantId: string, channelId: string, agentId: string, operatorId: string) =>
    call<{ channel_id: string; agent_id: string }>(
      `/admin/tenants/${tenantId}/channels/${channelId}/agent`,
      { method: "PATCH", body: { agent_id: agentId }, headers: { "X-Operator-Id": operatorId } },
    ),

  getPartnerAccess: (partnerId: string) =>
    call<PartnerAccessOut>(`/admin/partners/${partnerId}/access`),

  setPartnerAccess: (
    partnerId: string,
    body: { console_enabled: boolean; modules: PartnerModule[] },
    operatorId: string,
  ) =>
    call<PartnerAccessOut>(`/admin/partners/${partnerId}/access`, {
      method: "PUT",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  // Spec 049: Instagram / Messenger in beta, per partner.
  getPartnerBetaChannels: (partnerId: string) =>
    call<PartnerBetaChannelsOut>(`/admin/partners/${partnerId}/beta-channels`),

  setPartnerBetaChannels: (partnerId: string, channels: BetaChannel[], operatorId: string) =>
    call<PartnerBetaChannelsOut>(`/admin/partners/${partnerId}/beta-channels`, {
      method: "PUT",
      body: { channels },
      headers: { "X-Operator-Id": operatorId },
    }),

  getPartnerMembers: (partnerId: string) =>
    call<PartnerMembersOut>(`/admin/partners/${partnerId}/members`),

  // ── Spec 087: support tickets. Reads need `read`, writes `operate`, and every
  //    call names the operator (`X-Operator-Id`, the API answers 400 without it).
  //    Callers validate the ref (`AU-n`) and ids before they reach a path.
  listTickets: (filters: AdminTicketFilters, operatorId: string) => {
    const qs = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (typeof value === "string" && value) qs.set(key, value);
    }
    const suffix = qs.toString() ? `?${qs}` : "";
    return call<{ items: AdminTicketRow[] }>(`/admin/tickets${suffix}`, {
      headers: { "X-Operator-Id": operatorId },
    }).then((r) => r?.items ?? []);
  },

  ticketCounts: (operatorId: string) =>
    call<AdminTicketCounts>("/admin/tickets/counts", { headers: { "X-Operator-Id": operatorId } }),

  listTicketOperators: (operatorId: string) =>
    call<AdminTicketOperator[]>("/admin/tickets/operators", {
      headers: { "X-Operator-Id": operatorId },
    }).then((r) => r ?? []),

  getTicket: (ticketRef: string, operatorId: string) =>
    call<AdminTicketDetail>(`/admin/tickets/${encodeURIComponent(ticketRef)}`, {
      optional: true,
      headers: { "X-Operator-Id": operatorId },
    }),

  patchTicket: (ticketRef: string, changes: AdminTicketPatch, operatorId: string) =>
    call<AdminTicketDetail>(`/admin/tickets/${encodeURIComponent(ticketRef)}`, {
      method: "PATCH",
      body: changes,
      headers: { "X-Operator-Id": operatorId },
    }),

  replyTicket: (ticketRef: string, body: string, uploadIds: string[], operatorId: string) =>
    call<AdminTicketTimelineItem>(`/admin/tickets/${encodeURIComponent(ticketRef)}/messages`, {
      method: "POST",
      body: { body, upload_ids: uploadIds },
      headers: { "X-Operator-Id": operatorId },
    }),

  addTicketNote: (ticketRef: string, body: string, operatorId: string) =>
    call<AdminTicketTimelineItem>(`/admin/tickets/${encodeURIComponent(ticketRef)}/notes`, {
      method: "POST",
      body: { body },
      headers: { "X-Operator-Id": operatorId },
    }),

  createTicket: (input: AdminTicketCreate, operatorId: string) =>
    call<{ ticket_ref: string }>("/admin/tickets", {
      method: "POST",
      body: input,
      headers: { "X-Operator-Id": operatorId },
    }),

  // ── Spec 030: acceso del cliente (X-Operator-Id obligatorio) ─────────────
  getClientAccess: (tenantId: string, operatorId: string) =>
    call<ClientAccessOut>(`/admin/tenants/${tenantId}/client-access`, {
      headers: { "X-Operator-Id": operatorId },
    }),
  setClientAccess: (tenantId: string, body: ClientAccessIn, operatorId: string) =>
    call<ClientAccessOut>(`/admin/tenants/${tenantId}/client-access`, {
      method: "PUT",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),
  inviteClientMember: (
    tenantId: string,
    body: { email: string; name?: string | null },
    operatorId: string,
  ) =>
    call<ClientInvitationOut>(`/admin/tenants/${tenantId}/client-members`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),
  resendClientInvitation: (tenantId: string, memberId: string, operatorId: string) =>
    call<ClientInvitationOut>(
      `/admin/tenants/${tenantId}/client-members/${memberId}/resend`,
      { method: "POST", body: {}, headers: { "X-Operator-Id": operatorId } },
    ),
  revokeClientMember: (tenantId: string, memberId: string, operatorId: string) =>
    call<null>(`/admin/tenants/${tenantId}/client-members/${memberId}/revoke`, {
      method: "POST",
      body: {},
      headers: { "X-Operator-Id": operatorId },
    }),

  listClientMemberPhones: (tenantId: string, memberId: string, operatorId: string) =>
    call<ClientPhoneOut[]>(`/admin/tenants/${tenantId}/client-members/${memberId}/phones`, {
      headers: { "X-Operator-Id": operatorId },
    }),
  closeClientMemberPhone: (tenantId: string, memberId: string, phoneId: string, operatorId: string) =>
    call<null>(`/admin/tenants/${tenantId}/client-members/${memberId}/phones/${phoneId}`, {
      method: "DELETE",
      headers: { "X-Operator-Id": operatorId },
    }),

  startImpersonation: (
    partnerId: string,
    body: AdminImpersonateIn,
    operatorId: string,
  ) =>
    call<AdminImpersonateOut>(`/admin/partners/${partnerId}/impersonate`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  revokeImpersonation: (sessionId: string, operatorId: string) =>
    call<AdminImpersonateOut>(`/admin/impersonate/${sessionId}/revoke`, {
      method: "POST",
      body: {},
      headers: { "X-Operator-Id": operatorId },
    }),

  listActiveImpersonations: (operatorId: string) =>
    call<AdminImpersonateOut[]>("/admin/impersonate/active", {
      headers: { "X-Operator-Id": operatorId },
    }).then((r) => r ?? []),

  // ── billing plans + per-tenant billing ────────────────────────────────
  listBillingPlans: () =>
    call<BillingPlanOut[]>("/admin/billing-plans").then((r) => r ?? []),

  createBillingPlan: (body: BillingPlanCreateInput) =>
    call<BillingPlanOut>("/admin/billing-plans", { method: "POST", body }),

  getTenantBilling: (tenantId: string) =>
    call<TenantBillingOut>(`/admin/tenants/${tenantId}/billing`, {
      optional: true,
    }),

  /** ``operatorId``: the API audits who changed it (``X-Operator-Id``). */
  updateTenantBilling: (tenantId: string, body: TenantBillingUpdateInput, operatorId?: string) =>
    call<TenantBillingOut>(`/admin/tenants/${tenantId}/billing`, {
      method: "PUT",
      body,
      ...(operatorId ? { headers: { "X-Operator-Id": operatorId } } : {}),
    }),

  // ── Spec 088: move a client to another partner (contracts/admin-api.md) ──
  /** Writes nothing. `ref`: the operator's reference when the proposed one is taken. */
  getPartnerMovePreview: (tenantId: string, toPartnerId: string, ref: string | undefined, operatorId: string) => {
    const query = new URLSearchParams({ to: toPartnerId });
    if (ref) query.set("ref", ref);
    return call<PartnerMovePreview>(
      `/admin/tenants/${encodeURIComponent(tenantId)}/partner-move?${query.toString()}`,
      { headers: { "X-Operator-Id": operatorId } },
    );
  },

  /** All or nothing; `preview_hash` from the preview the operator saw. */
  confirmPartnerMove: (tenantId: string, body: PartnerMoveInput, operatorId: string) =>
    call<PartnerMoveResult>(`/admin/tenants/${encodeURIComponent(tenantId)}/partner-move`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  // ── unlimited consumption (owner, 2026-10-20) ─────────────────────────
  getUnlimitedConsumption: (tenantId: string) =>
    call<UnlimitedConsumption>(`/admin/tenants/${tenantId}/consumption`),

  setUnlimitedConsumption: (tenantId: string, unlimited: boolean, operatorId: string) =>
    call<UnlimitedConsumption>(`/admin/tenants/${tenantId}/consumption`, {
      method: "PUT",
      body: { unlimited },
      headers: { "X-Operator-Id": operatorId },
    }),

  // ── monthly fees paid outside the provider ────────────────────────────
  listTenantPayments: (tenantId: string) =>
    call<TenantPaymentOut[]>(`/admin/tenants/${tenantId}/payments`).then(
      (r) => r ?? [],
    ),

  /** Live (not voided) payments of one month, across every client. */
  listPeriodPayments: (year: number, month: number) =>
    call<TenantPaymentOut[]>(
      `/admin/tenant-payments?year=${year}&month=${month}`,
    ).then((r) => r ?? []),

  recordTenantPayment: (
    tenantId: string,
    body: TenantPaymentInput,
    operatorId: string,
  ) =>
    call<TenantPaymentOut>(`/admin/tenants/${tenantId}/payments`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  voidTenantPayment: (
    tenantId: string,
    paymentId: string,
    operatorId: string,
  ) =>
    call<TenantPaymentOut>(
      `/admin/tenants/${tenantId}/payments/${paymentId}/void`,
      { method: "POST", headers: { "X-Operator-Id": operatorId } },
    ),

  // ── The partner's payments outside Stripe (owner, 2026-10-20) ─────────
  listPartnerPayments: (partnerId: string) =>
    call<PartnerPaymentOut[]>(`/admin/partners/${partnerId}/payments`).then((r) => r ?? []),

  recordPartnerPayment: (
    partnerId: string,
    body: TenantPaymentInput & { tenant_id: string },
    operatorId: string,
  ) =>
    call<PartnerPaymentOut>(`/admin/partners/${partnerId}/payments`, {
      method: "POST",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  voidPartnerPayment: (partnerId: string, paymentId: string, operatorId: string) =>
    call<PartnerPaymentOut>(`/admin/partners/${partnerId}/payments/${paymentId}/void`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  creditPartnerPayment: (partnerId: string, paymentId: string, operatorId: string) =>
    call<PartnerPaymentOut>(`/admin/partners/${partnerId}/payments/${paymentId}/credit`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  // ── Spec 077: send-only clients (contracts/admin-api.md) ───────────────
  setSendOnly: (tenantId: string, sendOnly: boolean, operatorId: string) =>
    call<Tenant>(`/admin/tenants/${tenantId}/send-only`, {
      method: "PATCH",
      body: { send_only: sendOnly },
      headers: { "X-Operator-Id": operatorId },
    }),

  getSendReadiness: (tenantId: string) =>
    call<SendReadinessOut>(`/admin/tenants/${tenantId}/send-readiness`),

  /** Every key bound to this client, from any partner (New Air's too). */
  listTenantApiKeys: (tenantId: string) =>
    call<TenantApiKeyOut[]>(`/admin/tenants/${tenantId}/api-keys`).then((r) => r ?? []),

  createTenantApiKey: (tenantId: string, operatorId: string) =>
    call<TenantApiKeyCreatedOut>(`/admin/tenants/${tenantId}/api-keys`, {
      method: "POST",
      body: {},
      headers: { "X-Operator-Id": operatorId },
    }),

  rotateTenantApiKey: (tenantId: string, keyId: string, graceHours: number, operatorId: string) =>
    call<TenantApiKeyCreatedOut>(`/admin/tenants/${tenantId}/api-keys/${keyId}/rotate`, {
      method: "POST",
      body: { grace_hours: graceHours },
      headers: { "X-Operator-Id": operatorId },
    }),

  revokeTenantApiKey: (tenantId: string, keyId: string, operatorId: string) =>
    call<TenantApiKeyOut>(`/admin/tenants/${tenantId}/api-keys/${keyId}/revoke`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  listTemplateMessages: (tenantId: string, limit = 50) =>
    call<TemplateMessageRowOut[]>(`/admin/tenants/${tenantId}/template-messages?limit=${limit}`).then(
      (r) => r ?? [],
    ),

  /** `null`: the client has no membership (404 `no_membership`). */
  getMembership: (tenantId: string) =>
    call<MembershipOut>(`/admin/tenants/${tenantId}/membership`, { optional: true }),

  putMembership: (tenantId: string, body: MembershipPutInput, operatorId: string) =>
    call<MembershipOut>(`/admin/tenants/${tenantId}/membership`, {
      method: "PUT",
      body,
      headers: { "X-Operator-Id": operatorId },
    }),

  /** 204: the row is archived, never deleted. */
  archiveMembership: (tenantId: string, operatorId: string) =>
    call<null>(`/admin/tenants/${tenantId}/membership/archive`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  membershipCheckout: (tenantId: string, operatorId: string) =>
    call<MembershipCheckoutOut>(`/admin/tenants/${tenantId}/membership/checkout`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  refreshMembership: (tenantId: string, operatorId: string) =>
    call<MembershipOut>(`/admin/tenants/${tenantId}/membership/refresh`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  chargeMembership: (tenantId: string, operatorId: string) =>
    call<MembershipOut>(`/admin/tenants/${tenantId}/membership/charge`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  cancelMembership: (tenantId: string, operatorId: string) =>
    call<MembershipOut>(`/admin/tenants/${tenantId}/membership/cancel`, {
      method: "POST",
      headers: { "X-Operator-Id": operatorId },
    }),

  listMembershipCharges: (tenantId: string) =>
    call<MembershipChargeOut[]>(`/admin/tenants/${tenantId}/membership/charges`).then((r) => r ?? []),
};

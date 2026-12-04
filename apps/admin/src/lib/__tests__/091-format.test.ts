/**
 * Spec 091 (6.2), T051 — the panel paints an hour in the right zone.
 *
 * - What belongs to one business (its conversations and messages, its
 *   WhatsApp opt-outs, its API sends and its audit) is painted in the
 *   business's zone and time format, from the tenant the page loads. A
 *   missing `clock` reads as 24 h.
 * - The lists that mix businesses (tickets, a partner's ledger and card
 *   charges) are painted in UTC, labelled «UTC».
 * - `lib/tickets.ts` no longer pins Europe/Madrid.
 *
 * The process runs in Tokyo: neither UTC (the server), nor Madrid (Auphere's
 * browsers), nor Caracas (the business). A formatter that falls back on the
 * process zone paints 10:30 and fails here. The instant flips the day:
 * 2026-12-05T01:30Z is 4 Dec, 9:30 p. m. in Caracas.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { render, screen } from "@testing-library/react";
import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";

const ORIGINAL_TZ = vi.hoisted(() => {
  const before = process.env.TZ;
  process.env.TZ = "Asia/Tokyo";
  return before;
});

const backend = vi.hoisted(() => ({
  getTenant: vi.fn(),
  listConversations: vi.fn(),
  getConversation: vi.fn(),
  listConversationMessages: vi.fn(),
  listChannels: vi.fn(),
  listSignupLinks: vi.fn(),
  listOptOuts: vi.fn(),
  listTenantApiKeys: vi.fn(),
  listTemplateMessages: vi.fn(),
  listAuditLog: vi.fn(),
  listAuditActions: vi.fn(),
  getPartner: vi.fn(),
  getPartnerWallet: vi.fn(),
  listPartnerWalletLedger: vi.fn(),
  getPartnerWalletReconcile: vi.fn(),
  getPartnerBilling: vi.fn(),
}));

vi.mock("@/lib/backend", () => ({ backend }));
vi.mock("@/lib/session", () => ({
  requireOperator: async () => ({ id: "op-1", access: "ok", role: "admin" }),
  requirePageOperator: async () => ({ id: "op-1", access: "ok", role: "admin" }),
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("notFound");
  },
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));
// Client pieces with their own fetches or actions: not what this test reads.
vi.mock("@/app/(dashboard)/tenants/[id]/conversations/agent-toggle", () => ({ AgentToggle: () => null }));
vi.mock("@/app/(dashboard)/tenants/[id]/conversations/live-indicator", () => ({ LiveIndicator: () => null }));
vi.mock("@/app/(dashboard)/tenants/[id]/conversations/[conv_id]/takeover-panel", () => ({ TakeoverPanel: () => null }));
vi.mock("@/app/(dashboard)/tenants/[id]/channels/actions", () => ({
  liftOptOutAction: vi.fn(),
  revokeSignupLinkAction: vi.fn(),
}));
vi.mock("@/app/(dashboard)/tenants/[id]/api/keys-panel", () => ({ ApiKeysPanel: () => null }));
vi.mock("@/app/(dashboard)/tenants/[id]/audit/filters", () => ({ AuditFilters: () => null }));
vi.mock("@/app/(dashboard)/partners/[id]/_sections/recharge-form", () => ({ RechargeWalletForm: () => null }));
vi.mock("@/app/(dashboard)/partners/[id]/_sections/charging-form", () => ({ ChargingForm: () => null }));
vi.mock("@/app/(dashboard)/partners/[id]/_sections/credit-limit-form", () => ({ CreditLimitForm: () => null }));

import ConversationDetailPage from "@/app/(dashboard)/tenants/[id]/conversations/[conv_id]/page";
import ConversationsPage from "@/app/(dashboard)/tenants/[id]/conversations/page";
import TenantChannelsPage from "@/app/(dashboard)/tenants/[id]/channels/page";
import TenantApiPage from "@/app/(dashboard)/tenants/[id]/api/page";
import AuditPage from "@/app/(dashboard)/tenants/[id]/audit/page";
import BillingCard from "@/app/(dashboard)/partners/[id]/_sections/billing-card";
import PartnerWalletPage from "@/app/(dashboard)/partners/[id]/_sections/wallet";
import { fullDateTime, utcDateTime } from "@/lib/format";
import { moment, monthYear } from "@/lib/tickets";

afterAll(() => {
  if (ORIGINAL_TZ === undefined) delete process.env.TZ;
  else process.env.TZ = ORIGINAL_TZ;
});

/** 21:30 of 4 Dec in Caracas (UTC−4); 01:30 of 5 Dec in UTC; 10:30 in Tokyo. */
const AT = "2026-12-05T01:30:00Z";
const CARACAS_12H = "4 dic 2026, 9:30 p. m.";
const CARACAS_24H = "4 dic 2026, 21:30";
const IN_UTC = "5 dic 2026, 01:30 UTC";

const tenant = (over: Record<string, unknown> = {}) => ({
  id: "t1",
  name: "Salón de prueba",
  slug: "salon-de-prueba",
  plan: "pro",
  status: "active",
  market: "VE",
  timezone: "America/Caracas",
  clock: "12h",
  business_hours: null,
  owner_phone: null,
  owner_email: null,
  cost_alert_threshold_usd_per_day: "5",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...over,
});

const message = {
  id: "m1",
  conversation_id: "c1",
  created_at: AT,
  direction: "inbound",
  content: "Hola",
  intent: null,
  cost_usd: null,
  latency_ms: null,
  model: null,
  trace_id: null,
  tool_calls: [],
  status: "delivered",
  delivered_at: null,
  read_at: null,
  failed_at: null,
  failure_code: null,
  last_error: null,
  attempts: 0,
  provider_message_id: null,
  pricing_category: null,
  media_kind: null,
  media_mime: null,
  media_filename: null,
  media_size_bytes: null,
  media_transcript: null,
  reaction_emoji: null,
  reaction_target_wamid: null,
  context_message_id: null,
  interactive_payload: null,
  outcome_overall: null,
  outcome_retries: null,
  outcome_feedback: null,
  actor_kind: null,
  actor_id: null,
};

const params = (id: string) => Promise.resolve({ id });

beforeEach(() => {
  for (const fn of Object.values(backend)) fn.mockReset();
  backend.getTenant.mockResolvedValue(tenant());
});

describe("the process is really in a fourth zone", () => {
  it("Tokyo, not UTC, Madrid or Caracas", () => {
    expect(new Date(AT).getHours()).toBe(10);
    expect(new Intl.DateTimeFormat("es").resolvedOptions().timeZone).toBe("Asia/Tokyo");
  });
});

describe("fullDateTime(at, {timeZone, clock}) — the business's zone and format", () => {
  const caracas = { timeZone: "America/Caracas" };

  it("12 h: the day and the hour of Caracas", () => {
    expect(fullDateTime(AT, { ...caracas, clock: "12h" })).toBe(CARACAS_12H);
  });

  it("24 h: the hour as %H:%M", () => {
    expect(fullDateTime(AT, { ...caracas, clock: "24h" })).toBe(CARACAS_24H);
    expect(fullDateTime("2026-12-04T13:05:00Z", { ...caracas, clock: "24h" })).toBe("4 dic 2026, 09:05");
  });

  it("a missing clock reads as 24 h", () => {
    expect(fullDateTime(AT, caracas)).toBe(CARACAS_24H);
    expect(fullDateTime(AT, { ...caracas, clock: null })).toBe(CARACAS_24H);
  });

  it("noon and midnight in 12 h", () => {
    expect(fullDateTime("2026-12-04T16:00:00Z", { ...caracas, clock: "12h" })).toBe("4 dic 2026, 12:00 p. m.");
    expect(fullDateTime("2026-12-05T04:00:00Z", { ...caracas, clock: "12h" })).toBe("5 dic 2026, 12:00 a. m.");
  });

  it("takes a Date as well as an ISO string", () => {
    expect(fullDateTime(new Date(AT), { ...caracas, clock: "12h" })).toBe(CARACAS_12H);
  });

  it("only plain spaces: no U+00A0 nor U+202F", () => {
    for (const out of [fullDateTime(AT, { ...caracas, clock: "12h" }), utcDateTime(AT)]) {
      expect(out).not.toMatch(/[  ]/);
    }
  });

  it("nothing to paint, or an instant without its offset, reads «—»", () => {
    expect(fullDateTime(null, { ...caracas, clock: "12h" })).toBe("—");
    expect(fullDateTime(undefined, { ...caracas, clock: "12h" })).toBe("—");
    expect(fullDateTime("no es una fecha", { ...caracas, clock: "12h" })).toBe("—");
    expect(fullDateTime("2026-12-05T01:30:00", { ...caracas, clock: "12h" })).toBe("—");
  });

  it("a zone the browser does not know falls back on UTC, as the server does, and the page stays up", () => {
    expect(fullDateTime(AT, { timeZone: "Marte/Olimpo", clock: "24h" })).toBe("5 dic 2026, 01:30");
  });
});

describe("utcDateTime — the lists that mix businesses", () => {
  it("UTC, 24 h, labelled", () => {
    expect(utcDateTime(AT)).toBe(IN_UTC);
  });

  it("nothing to paint reads «—»", () => {
    expect(utcDateTime(null)).toBe("—");
  });
});

describe("a business's pages paint in its zone and format", () => {
  it("conversations: «Empezó» in Caracas, 12 h", async () => {
    backend.listConversations.mockResolvedValue({
      items: [
        {
          id: "c1",
          status: "open",
          agent_active: true,
          customer_name: "Ana",
          customer_identifier: "+580000000001",
          created_at: AT,
          updated_at: AT,
          last_message_at: AT,
        },
      ],
      next_cursor: null,
    });
    render(await ConversationsPage({ params: params("t1") }));
    expect(screen.getByText(CARACAS_12H)).toBeInTheDocument();
    expect(backend.listConversations).toHaveBeenCalledWith("t1", undefined, 50);
  });

  it("conversations: a tenant without clock paints 24 h", async () => {
    backend.getTenant.mockResolvedValue(tenant({ clock: undefined }));
    backend.listConversations.mockResolvedValue({
      items: [{ id: "c1", status: "closed", agent_active: true, customer_name: "Ana", customer_identifier: null, created_at: AT, updated_at: AT, last_message_at: AT }],
      next_cursor: null,
    });
    render(await ConversationsPage({ params: params("t1") }));
    expect(screen.getByText(CARACAS_24H)).toBeInTheDocument();
  });

  it("message-bubble.tsx: each message of the conversation, in Caracas", async () => {
    backend.getConversation.mockResolvedValue({
      id: "c1",
      customer_id: "cust-1",
      status: "open",
      agent_active: true,
      agent_active_version: null,
      takeover_context: null,
      created_at: AT,
      updated_at: AT,
    });
    backend.listConversationMessages.mockResolvedValue([message]);
    render(await ConversationDetailPage({ params: Promise.resolve({ id: "t1", conv_id: "c1" }) }));
    expect(screen.getByTestId("message-bubble-m1")).toHaveTextContent(CARACAS_12H);
  });

  it("channels/opt-outs.tsx: when the person opted out, in Caracas", async () => {
    backend.listChannels.mockResolvedValue([
      { id: "ch1", type: "whatsapp", provider: "meta", provider_identifier: "+580000000002", status: "active", config: {} },
    ]);
    backend.listSignupLinks.mockResolvedValue([]);
    backend.listOptOuts.mockResolvedValue([
      {
        id: "o1",
        channel_id: "ch1",
        channel_identifier: "+580000000002",
        customer_id: null,
        customer_name: "Ana",
        phone: "580000000003",
        scope: "marketing",
        source: "keyword",
        reason: "keyword_stop",
        opted_out_at: AT,
        opted_in_at: null,
        lifted_by: null,
        liftable: true,
      },
    ]);
    render(await TenantChannelsPage({ params: params("t1"), searchParams: Promise.resolve({}) }));
    expect(screen.getByText(/4 dic 2026, 9:30 p\. m\./)).toBeInTheDocument();
    expect(backend.getTenant).toHaveBeenCalledWith("t1");
  });

  it("api/page.tsx: «Últimos envíos» in Caracas", async () => {
    backend.listTenantApiKeys.mockResolvedValue([]);
    backend.listTemplateMessages.mockResolvedValue([
      { id: "s1", created_at: AT, to_masked: "+58•••••01", template: "codigo_acceso", status: "sent", failure_code: null },
    ]);
    render(await TenantApiPage({ params: params("t1") }));
    expect(screen.getByText(CARACAS_12H)).toBeInTheDocument();
  });

  it("audit: each change of the business, in Caracas", async () => {
    backend.listAuditLog.mockResolvedValue({
      items: [
        {
          id: "a1",
          tenant_id: "t1",
          actor: "luis",
          action: "agent_config.promote",
          target: "agent_config:v3",
          before_json: null,
          after_json: null,
          created_at: AT,
        },
      ],
      next_cursor: null,
    });
    backend.listAuditActions.mockResolvedValue([]);
    render(await AuditPage({ params: params("t1"), searchParams: Promise.resolve({}) }));
    expect(screen.getByText(CARACAS_12H)).toBeInTheDocument();
  });

  it("none of them paints the process's hour nor a «UTC» label", async () => {
    backend.listTenantApiKeys.mockResolvedValue([]);
    backend.listTemplateMessages.mockResolvedValue([
      { id: "s1", created_at: AT, to_masked: "+58•••••01", template: null, status: "sent", failure_code: null },
    ]);
    const { container } = render(await TenantApiPage({ params: params("t1") }));
    expect(container.textContent).not.toMatch(/10:30/);
    expect(container.textContent).not.toMatch(/01:30 UTC/);
  });
});

describe("the lists that mix businesses paint in UTC, labelled", () => {
  it("a partner's ledger (one row per client)", async () => {
    backend.getPartner.mockResolvedValue({ id: "p1", name: "Partner de prueba" });
    backend.getPartnerWallet.mockResolvedValue({
      included_cents: 0,
      purchased_cents: 1000,
      available_cents: 1000,
      assigned_cents: 0,
      included_expires_at: null,
      exhausted: false,
    });
    backend.listPartnerWalletLedger.mockResolvedValue([
      { id: "l1", kind: "credit_admin", bucket: "purchased", amount_cents: 1000, tenant_id: "t1", client_name: "Salón de prueba", created_at: AT },
    ]);
    backend.getPartnerWalletReconcile.mockResolvedValue(null);
    render(await PartnerWalletPage({ params: params("p1") }));
    expect(screen.getByText(IN_UTC)).toBeInTheDocument();
  });

  it("a partner's card charges", async () => {
    backend.getPartnerBilling.mockResolvedValue({
      card: null,
      mode: "postpaid",
      recharge_threshold_cents: null,
      recharge_amount_cents: null,
      credit_limit_cents: 0,
      owed_cents: 0,
      paused_reason: null,
      failed_attempts: 0,
      charges: [
        {
          id: "ch1",
          kind: "postpaid",
          amount_cents: 5000,
          period: "2026-11",
          status: "paid",
          failure_code: null,
          has_invoice: false,
          created_at: AT,
          settled_at: AT,
        },
      ],
    });
    render(await BillingCard({ params: params("p1") }));
    expect(screen.getByText(/5 dic 2026, 01:30 UTC/)).toBeInTheDocument();
  });

  it("tickets: a moment in UTC, labelled, and a month in UTC", () => {
    expect(moment(AT)).toBe("5 dic, 01:30 UTC");
    // 23:30 UTC of 30 Nov is already December in Madrid.
    expect(monthYear("2026-11-30T23:30:00Z")).toBe("nov 2026");
    expect(monthYear("2026-09-03T10:00:00Z")).toBe("sept 2026");
  });

  it("lib/tickets.ts no longer pins Europe/Madrid", () => {
    const source = readFileSync(join(import.meta.dirname, "..", "tickets.ts"), "utf8");
    expect(source).not.toMatch(/Europe\/Madrid/);
  });
});

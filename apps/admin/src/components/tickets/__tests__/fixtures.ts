import type {
  AdminTicketCounts,
  AdminTicketDetail,
  AdminTicketOperator,
  AdminTicketRow,
} from "@/lib/backend";

/** 2026-12-01 10:00 UTC (11:00 in Madrid), a Tuesday. */
export const NOW = Date.parse("2026-12-01T10:00:00Z");

export const PARTNER = { id: "11111111-1111-4111-8111-111111111111", name: "Nodo Digital", slug: "nodo-digital" };
export const PARTNERS = [
  { id: PARTNER.id, name: PARTNER.name },
  { id: "22222222-2222-4222-8222-222222222222", name: "Kúbica Studio" },
];
export const LAURA: AdminTicketOperator = { id: "33333333-3333-4333-8333-333333333333", name: "Laura", email: "laura@auphere.com" };
export const DIEGO: AdminTicketOperator = { id: "44444444-4444-4444-8444-444444444444", name: "Diego", email: "diego@auphere.com" };
export const OPERATORS = [LAURA, DIEGO];

export function row(o: Partial<AdminTicketRow> = {}): AdminTicketRow {
  return {
    ticket_ref: "AU-134",
    title: "El agente de Spa Lumen no lee las fotos de WhatsApp",
    kind: "bug",
    source: "console",
    partner: PARTNER,
    partner_visible: true,
    priority: "normal",
    status: "new",
    assignee: null,
    labels: [],
    sla: { state: "running", due_at: new Date(NOW + 18 * 60_000).toISOString() },
    due_on: null,
    last_activity_at: "2026-12-01T09:00:00Z",
    opened_at: "2026-11-30T09:12:00Z",
    ...o,
  };
}

export const COUNTS: AdminTicketCounts = {
  views: { open: 7, unassigned: 2, mine: 3, waiting: 1, internal: 2, resolved: 14 },
  kinds: { bug: 3, idea: 1, question: 2, task: 1 },
  nav: 2,
};

export function detail(o: Partial<AdminTicketDetail> = {}): AdminTicketDetail {
  return {
    ...row({ status: "waiting_on_partner", priority: "high", assignee: { id: LAURA.id, name: "Laura" }, labels: ["whatsapp", "visión"], sla: { state: "paused", due_at: null } }),
    body: "Desde ayer, cuando un cliente manda una foto por WhatsApp el agente contesta «no puedo ver imágenes».",
    impact: "not_blocking",
    client_ref: "spa-lumen",
    opened_by: "console:marta@nodo.digital",
    opened_by_name: "Marta Ruiz",
    context: {
      path: "/clients/spa-lumen",
      shell: "v2",
      build: "5307688",
      browser: "Chrome 142 · macOS",
      viewport: "1440×900",
      language: "es",
      timezone: "Europe/Madrid",
      role: "owner",
      failed_request_ids: ["req_7f3a91c2"],
    },
    first_response_at: "2026-11-30T09:51:00Z",
    shipped_url: null,
    topic: "other.console_bug",
    related: null,
    related_from: [],
    attachments: [{ id: "55555555-5555-4555-8555-555555555555", filename: "clientes.png", content_type: "image/png", width: 1440, height: 900, available: true }],
    timeline: [
      { type: "event", id: "e1", created_at: "2026-11-30T09:12:00Z", kind: "open", to_status: "new", actor_name: "Marta Ruiz", data: {} },
      { type: "event", id: "e2", created_at: "2026-11-30T09:51:00Z", kind: "assign", actor_name: "Laura", data: { to: LAURA.id, to_name: "Laura" } },
      { type: "event", id: "e3", created_at: "2026-11-30T09:51:30Z", kind: "priority", actor_name: "Laura", data: { from: "normal", to: "high" } },
      { type: "note", id: "n1", created_at: "2026-11-30T10:30:00Z", author_name: "Laura", body: "Reproducido con una foto HEIC. Se lo paso a Diego." },
      { type: "message", id: "m1", created_at: "2026-12-01T08:20:00Z", author_kind: "operator", author_name: "Laura de Auphere", body: "Hola, Marta. ¿Nos confirmas si también pasa con fotos de Android?", attachments: [] },
      { type: "event", id: "e4", created_at: "2026-12-01T08:21:00Z", kind: "status", from_status: "in_progress", to_status: "waiting_on_partner", actor_name: "Laura de Auphere", data: { status: "waiting_on_partner" } },
    ],
    statuses: ["new", "in_progress", "blocked", "waiting_on_partner", "resolved", "closed"],
    partner_card: {
      id: PARTNER.id,
      name: PARTNER.name,
      slug: PARTNER.slug,
      balance_cents: 9640,
      clients: 12,
      open_tickets: 3,
      created_at: "2026-09-03T10:00:00Z",
      links: {
        consumo: `/partners/${PARTNER.id}/wallet`,
        modelos: `/partners/${PARTNER.id}/models`,
        conocimiento: `/partners/${PARTNER.id}/knowledge`,
        auditoria: `/partners/${PARTNER.id}/audit`,
      },
      other_tickets: [
        { ticket_ref: "AU-129", title: "La gráfica de Métricas sale vacía los domingos", status: "blocked" },
        { ticket_ref: "AU-127", title: "Exportar el consumo por cliente", status: "under_review" },
      ],
    },
    ...o,
  };
}

/**
 * Spec 087 — the words, tones and formats of the panel's tickets, and the
 * checks a ref or an id passes before it reaches a backend path. Pure (no
 * `server-only`): the pages, the client components and the tests share it.
 */
import { timeSaid } from "@nexus/ui";

import type {
  AdminTicketFilters,
  AdminTicketRow,
  TicketKind,
  TicketPriority,
  TicketStatus,
  TicketView,
} from "./backend";
import { UTC_LABEL, dayMonth, monthYearOf, wallTimeIn } from "./format";

// ── validation ──────────────────────────────────────────────────────────────

const TICKET_REF = /^AU-\d{1,9}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** `AU-134`. Anything else never reaches a backend path (it runs with the service token). */
export function isTicketRef(value: unknown): value is string {
  return typeof value === "string" && TICKET_REF.test(value);
}

export function isUuid(value: unknown): value is string {
  return typeof value === "string" && UUID.test(value);
}

export const TICKET_VIEWS = ["open", "unassigned", "mine", "waiting", "internal", "resolved"] as const satisfies readonly TicketView[];
export const TICKET_KINDS = ["bug", "idea", "question", "task"] as const satisfies readonly TicketKind[];
export const TICKET_PRIORITIES = ["low", "normal", "high", "urgent"] as const satisfies readonly TicketPriority[];

export const LABEL_MAX = 32;
export const LABELS_MAX = 10;
export const TITLE_MAX = 120;
export const BODY_MAX = 5000;
export const MAX_IMAGES = 5;
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"] as const;

type Params = Record<string, string | string[] | undefined>;

function one(params: Params, key: string): string {
  const raw = params[key];
  return (Array.isArray(raw) ? raw[0] : raw)?.trim() ?? "";
}

/**
 * The inbox's search params, whitelisted: the API answers 422 to any other key
 * or value, so only what it accepts is forwarded.
 */
export function inboxFilters(params: Params): AdminTicketFilters {
  const out: AdminTicketFilters = {};
  const view = one(params, "view");
  if ((TICKET_VIEWS as readonly string[]).includes(view)) out.view = view as TicketView;
  const kind = one(params, "kind");
  if ((TICKET_KINDS as readonly string[]).includes(kind)) out.kind = kind as TicketKind;
  const partner = one(params, "partner_id");
  if (isUuid(partner)) out.partner_id = partner;
  const priority = one(params, "priority");
  if ((TICKET_PRIORITIES as readonly string[]).includes(priority)) out.priority = priority as TicketPriority;
  const assignee = one(params, "assignee");
  if (assignee === "none" || isUuid(assignee)) out.assignee = assignee;
  const label = one(params, "label").toLowerCase();
  if (label && label.length <= LABEL_MAX) out.label = label;
  const q = one(params, "q");
  if (q) out.q = q.slice(0, 120);
  return out;
}

const FILTER_KEYS = ["view", "kind", "partner_id", "priority", "assignee", "label", "q"] as const;

/**
 * `/tickets?…` with `patch` applied (`undefined` or `""` drops a key). The
 * default view (`open`) is left out so «Todos abiertos» has one address.
 */
export function inboxHref(filters: AdminTicketFilters, patch: Partial<Record<keyof AdminTicketFilters, string | undefined>> = {}): string {
  const merged: Record<string, string | undefined> = { ...filters, ...patch };
  const qs = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const value = merged[key];
    if (!value || (key === "view" && value === "open")) continue;
    qs.set(key, value);
  }
  const s = qs.toString();
  return s ? `/tickets?${s}` : "/tickets";
}

/** Whether the list is narrowed by anything other than the view or the kind. */
export function hasFilters(filters: AdminTicketFilters): boolean {
  return Boolean(filters.partner_id || filters.priority || filters.assignee || filters.label || filters.q);
}

// ── words ───────────────────────────────────────────────────────────────────

export const KIND_WORD: Record<TicketKind, string> = {
  bug: "Fallo",
  idea: "Idea",
  question: "Pregunta",
  task: "Tarea",
};

export const KIND_PLURAL: Record<TicketKind, string> = {
  bug: "Fallos",
  idea: "Ideas",
  question: "Preguntas",
  task: "Tareas",
};

export const VIEW_WORD: Record<TicketView, string> = {
  open: "Todos abiertos",
  unassigned: "Sin asignar",
  mine: "Míos",
  waiting: "Esperando al partner",
  internal: "Internos",
  resolved: "Resueltos",
};

export const PRIORITY_WORD: Record<TicketPriority, string> = {
  low: "Baja",
  normal: "Normal",
  high: "Alta",
  urgent: "Urgente",
};

const STATUS_WORD: Record<TicketStatus, string> = {
  new: "Nuevo",
  in_progress: "En curso",
  blocked: "Bloqueado",
  waiting_on_partner: "Esperando al partner",
  resolved: "Resuelto",
  closed: "Cerrado",
  under_review: "En valoración",
  planned: "Planificada",
  shipped: "Disponible",
  declined: "Descartada",
};

/** The team's words. An idea is feminine: «Nueva», and «Cerrada» for the ones F4 closed. */
export function statusWord(kind: string, status: string): string {
  if (kind === "idea" && status === "new") return "Nueva";
  if (kind === "idea" && status === "closed") return "Cerrada";
  return STATUS_WORD[status as TicketStatus] ?? status;
}

export type TicketTone = "positive" | "warning" | "danger" | "info" | "muted";

const STATUS_TONE: Record<TicketStatus, TicketTone> = {
  new: "danger",
  in_progress: "info",
  blocked: "warning",
  waiting_on_partner: "info",
  resolved: "positive",
  closed: "muted",
  under_review: "info",
  planned: "info",
  shipped: "positive",
  declined: "muted",
};

export function statusTone(status: string): TicketTone {
  return STATUS_TONE[status as TicketStatus] ?? "muted";
}

/** Nothing more happens in these: the API refuses any move out of them. */
export function isFinalStatus(status: string): boolean {
  return status === "closed" || status === "shipped" || status === "declined";
}

export const IMPACT_WORD: Record<"blocking" | "not_blocking", string> = {
  blocking: "Le impide trabajar",
  not_blocking: "Puede seguir trabajando",
};

export const SOURCE_WORD: Record<string, string> = {
  console: "desde la consola",
  companion: "desde el Companion",
  panel: "creado en el panel",
};

/** «LM» for «Laura Martín», «L» for «Laura». */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return words
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
}

// ── time ────────────────────────────────────────────────────────────────────

/** «18 min», «1 h 50 min», «12 h», «1 d 4 h». Never less than a minute. */
export function span(ms: number): string {
  const minutes = Math.max(1, Math.round(Math.abs(ms) / 60_000));
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 24) return hours < 10 && rest ? `${hours} h ${rest} min` : `${hours} h`;
  const days = Math.floor(hours / 24);
  const h = hours % 24;
  return h ? `${days} d ${h} h` : `${days} d`;
}

const DUE_DATE = new Intl.DateTimeFormat("es", { day: "numeric", month: "short", timeZone: "UTC" });

/** A due date (`2026-12-15`) as «15 dic». In UTC: it is a date, not an instant. */
export function dueDate(isoDate: string): string {
  return DUE_DATE.format(new Date(`${isoDate.slice(0, 10)}T00:00:00Z`)).replace(".", "");
}

/**
 * «30 nov, 10:12 UTC». Tickets mix businesses and partners, so their hours
 * are UTC, labelled (spec 091, 6.2), never one office's zone.
 */
export function moment(iso: string): string {
  const at = wallTimeIn(iso, "UTC");
  if (!at) return "—";
  return `${dayMonth(at)}, ${timeSaid(at.hour, at.minute, { clock: "24h", language: "es" })} ${UTC_LABEL}`;
}

/** «sept 2026», the month in UTC. */
export function monthYear(iso: string): string {
  const at = wallTimeIn(iso, "UTC");
  return at ? monthYearOf(at) : "—";
}

export type SlaCell = { text: string; tone: "danger" | "muted" | "default"; icon: "clock" | "calendar" | "pause" | null };

/** What the inbox's SLA column says (7.5): the time left, «Vencido» and how much, «En pausa», the due date or «—». */
export function slaCell(row: Pick<AdminTicketRow, "sla" | "due_on">, now: number): SlaCell {
  const { state, due_at } = row.sla;
  if (state === "running" && due_at) return { text: `Vence en ${span(Date.parse(due_at) - now)}`, tone: "default", icon: "clock" };
  if (state === "overdue" && due_at) return { text: `Vencido ${span(now - Date.parse(due_at))}`, tone: "danger", icon: "clock" };
  if (state === "paused") return { text: "En pausa", tone: "muted", icon: "pause" };
  if (row.due_on) return { text: dueDate(row.due_on), tone: "muted", icon: "calendar" };
  return { text: "—", tone: "muted", icon: null };
}

/** The properties panel's SLA line: the first answer once given, otherwise the clock. */
export function slaLine(
  ticket: Pick<AdminTicketRow, "sla" | "due_on" | "kind" | "opened_at"> & { first_response_at: string | null },
  now: number,
): string {
  if (ticket.first_response_at) {
    return `1.ª respuesta en ${span(Date.parse(ticket.first_response_at) - Date.parse(ticket.opened_at))}`;
  }
  const cell = slaCell({ sla: ticket.sla, due_on: null }, now);
  if (cell.text !== "—") return cell.text;
  return ticket.kind === "idea" || ticket.kind === "task" ? "Sin reloj (ideas y tareas)" : "Sin reloj";
}

// ── money ───────────────────────────────────────────────────────────────────

const USD = new Intl.NumberFormat("es", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** «96,40 USD», or «—» when the balance could not be read. */
export function usd(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "—";
  return `${USD.format(cents / 100)} USD`;
}

// ── context ─────────────────────────────────────────────────────────────────

const CONTEXT_LABEL: Record<string, string> = {
  path: "Página",
  shell: "Consola",
  build: "Build",
  browser: "Navegador",
  viewport: "Ventana",
  language: "Idioma",
  timezone: "Zona horaria",
  role: "Rol",
  client_ref: "Cliente que miraba",
  failed_request_ids: "Peticiones fallidas",
};

/**
 * The attached context as label/text pairs. Every value becomes a plain
 * string: the partner's browser wrote it, so it is painted as text (8.9).
 */
export function contextRows(context: Record<string, unknown>): { key: string; label: string; text: string }[] {
  const known = Object.keys(CONTEXT_LABEL);
  const keys = [...known.filter((k) => k in context), ...Object.keys(context).filter((k) => !known.includes(k)).sort()];
  return keys
    .map((key) => {
      const value = context[key];
      let text: string;
      if (value === null || value === undefined) text = "";
      else if (Array.isArray(value)) text = value.map((v) => (typeof v === "string" ? v : JSON.stringify(v))).join(", ");
      else if (typeof value === "object") text = JSON.stringify(value);
      else text = String(value);
      return { key, label: CONTEXT_LABEL[key] ?? key, text };
    })
    .filter((row) => row.text !== "");
}

import { wallTime, zoneOrUtc } from "@nexus/ui";

import type { MessageKey } from "@/i18n/messages";
import type {
  AgentsSummary,
  Attention,
  AttentionCode,
  Bag,
  ClientAction,
  ClientAgent,
  ClientFilter,
  Lifecycle,
  Money,
  MissingSection,
  VisibleState,
} from "@/lib/backend/client-records";

/**
 * Spec 047 (T065, T067) — lo que la lista y el Panel del cliente pintan, sin
 * React. La API decide (la regla de atención, el estado visible, los días y lo
 * permitido); aquí solo se ponen las palabras y los enlaces.
 */

type T = (key: MessageKey, vars?: Record<string, string | number>) => string;

const COUNTED: ReadonlySet<AttentionCode> = new Set([
  "channel_problem",
  "integration_reauth",
  "agent_cap",
  "agent_without_channel",
]);

/** «Pausado · cliente archivado», «Atendiendo»… de `visible_state`. */
export function agentStateText(t: T, state: VisibleState): string {
  if (state.code === "paused") {
    const reason = state.pause_reason ? t(`clients.v2.pause.${state.pause_reason}` as MessageKey) : t("clients.v2.pause.manual");
    return t("clients.v2.agent.paused", { reason });
  }
  return t(`clients.v2.agent.${state.code}` as MessageKey);
}

/** El motivo de un cliente: el más grave, con su cuenta o sus días. */
export function reasonText(t: T, code: AttentionCode, count: number, bag: Bag | null): string {
  if (code === "low_balance") {
    return bag?.days_left != null ? t("clients.v2.attention.low_balance.days", { days: Math.round(bag.days_left) }) : t("clients.v2.attention.low_balance");
  }
  if (COUNTED.has(code)) {
    return t(`clients.v2.attention.${code}.${count === 1 ? "one" : "other"}` as MessageKey, { n: count });
  }
  return t(`clients.v2.attention.${code}` as MessageKey);
}

export type StateView = { label: string; tone: "danger" | "warn" | "info" | "muted" | "positive"; more: string[] };

/**
 * El tono de cada motivo, como el prototipo (`clientes.md` §1.5): sin saldo en
 * rojo, saldo bajo en ámbar, agentes sin canal en azul, sin agentes en gris. Los
 * motivos que solo tiene la consola van con su gravedad: canal con problemas en
 * rojo, conector por reconectar y tope en ámbar.
 */
const REASON_TONE: Record<AttentionCode, StateView["tone"]> = {
  no_balance: "danger",
  channel_problem: "danger",
  low_balance: "warn",
  integration_reauth: "warn",
  agent_cap: "warn",
  agent_without_channel: "info",
  no_agents: "muted",
};

/** Lo de los agentes ya lo dice su columna (Andrés, 2026-10-28). */
const AGENT_REASONS: ReadonlySet<AttentionCode> = new Set(["no_agents", "agent_without_channel", "agent_cap"]);

/**
 * La columna «Estado»: archivado o en pausa, o el motivo más grave del
 * cliente, o «Al día». Los motivos de sus agentes no cuentan aquí.
 */
export function stateView(t: T, lifecycle: Lifecycle, attention: Attention | null, bag: Bag | null): StateView {
  if (lifecycle === "archived") return { label: t("clients.v2.lifecycle.archived"), tone: "muted", more: [] };
  if (lifecycle === "paused") return { label: t("clients.v2.lifecycle.paused"), tone: "warn", more: [] };
  const [top, ...rest] = (attention?.reasons ?? []).filter((r) => !AGENT_REASONS.has(r.code));
  if (!top) return { label: t("clients.v2.ok"), tone: "positive", more: [] };
  return {
    label: reasonText(t, top.code, top.count, bag),
    tone: REASON_TONE[top.code] ?? "warn",
    more: rest.map((r) => reasonText(t, r.code, r.count, bag)),
  };
}

/** Los agentes que cuentan en la lista: todos menos los archivados. */
export function liveAgents(agents: readonly ClientAgent[]): ClientAgent[] {
  return agents.filter((a) => a.visible_state.code !== "archived");
}

/**
 * «3 agentes · 1 en prueba · 1 pausado» (prototipo §2.3, con plurales): el
 * total y, cuando los hay, los que están en prueba, en pausa o en borrador. Los
 * listos sin canal no suman texto. Sin el resumen de la API, se cuentan.
 */
export function agentsText(t: T, summary: AgentsSummary | null, agents: readonly ClientAgent[]): string {
  const s = summary ?? countAgents(agents);
  if (!s.total) return t("clients.v2.agents.none");
  const parts = [t(s.total === 1 ? "clients.proto.agents.one" : "clients.proto.agents.other", { n: s.total })];
  if (s.testing) parts.push(t("clients.proto.agents.testing", { n: s.testing }));
  if (s.paused) parts.push(t(s.paused === 1 ? "clients.proto.agents.paused.one" : "clients.proto.agents.paused.other", { n: s.paused }));
  if (s.draft) parts.push(t(s.draft === 1 ? "clients.proto.agents.draft.one" : "clients.proto.agents.draft.other", { n: s.draft }));
  return parts.join(" · ");
}

function countAgents(agents: readonly ClientAgent[]): AgentsSummary {
  const out: AgentsSummary = { total: 0, serving: 0, testing: 0, ready_no_channel: 0, draft: 0, paused: 0 };
  for (const a of liveAgents(agents)) {
    out.total += 1;
    const code = a.visible_state.code;
    if (code !== "archived") out[code] += 1;
  }
  return out;
}

export type BagBar = { pct: number; tone: "ok" | "warn" | "danger" };

/**
 * La minibarra de saldo de una bolsa — spec 072 (2.1, 2.3). Se llena con **lo
 * que queda** de lo asignado, como dice su texto («17,70 USD · quedan de 60,00
 * USD»). El tono sale de la regla de la API (`state`, el mismo criterio que
 * `low_balance` de la 071: menos del 20 % o menos de 7 días), no de un umbral
 * propio: ámbar con `low`, roja y vacía sin saldo o sin asignar. Sin límite (lo
 * cubre Auphere) no hay barra.
 */
export function bagBar(bag: Bag | null): BagBar | null {
  if (bag?.state === "unlimited") return null;
  if (!bag || bag.state === "unassigned" || !bag.assigned || bag.state === "empty") return { pct: 0, tone: "danger" };
  const left = bag.pct_left ?? (bag.pct_spent != null ? 100 - bag.pct_spent : 0);
  return { pct: clampPct(left), tone: bag.state === "low" ? "warn" : "ok" };
}

/**
 * Cuánto dura a este ritmo (spec 072, 2.2): «Unos 79 días a este ritmo». Si no
 * se puede estimar, dice qué falta. Sin bolsa, sin límite o sin saldo, nada:
 * eso ya lo dice su línea.
 */
export function bagPace(t: T, bag: Bag | null): string | null {
  if (!bag || bag.state === "unassigned" || bag.state === "unlimited" || bag.state === "empty" || !bag.assigned) return null;
  const days = bag.days_estimable ? roundDays(bag.days_left) : null;
  if (days == null) return t("clients.v2.bag.noPace");
  return days < 1 ? t("clients.v2.bag.paceLess") : t("clients.v2.bag.pace", { days });
}

function clampPct(n: number): number {
  return Math.min(100, Math.max(0, n));
}

/**
 * «1–25 oct»: del día 1 del periodo a hoy, sin pasar del fin de mes. `start` y
 * `end` son días de calendario (`YYYY-MM-DD`) y se pintan tal cual. «Hoy» es el
 * de `timeZone` (spec 091): la zona en la que la API cortó el periodo — la del
 * negocio para lo de un cliente; UTC, por defecto, para lo del partner.
 */
export function periodLabel(start: string, end: string, now: Date, locale: string, timeZone: string = "UTC"): string {
  const from = new Date(`${start}T00:00:00Z`);
  const last = new Date(`${end}T00:00:00Z`);
  const wall = wallTime(now, zoneOrUtc(timeZone));
  const today = new Date(Date.UTC(wall.year, wall.month - 1, wall.day));
  const to = today > last ? last : today < from ? from : today;
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", timeZone: "UTC" }).formatRange(from, to);
}

/**
 * «1–3 dic (UTC)»: el mes del gasto del partner, del día 1 a hoy. Es la suma de
 * todos sus clientes y la API lo corta en UTC (`usage_lines.month_bounds`), así
 * que se dice en UTC y rotulado (spec 091, 6.1), no en la zona del navegador ni
 * del servidor que lo pinta.
 */
export function partnerMonthLabel(now: Date, locale: string): string {
  const year = now.getUTCFullYear();
  const month = now.getUTCMonth();
  const first = `${year}-${String(month + 1).padStart(2, "0")}-01`;
  const last = new Date(Date.UTC(year, month + 1, 0)).toISOString().slice(0, 10);
  return `${periodLabel(first, last, now, locale, "UTC")} (UTC)`;
}

/** Cuánto lleva gastado de su tope, en %. */
export function capPct(spent: Money, cap: Money): number {
  return cap.amount_micros > 0 ? Math.round((spent.amount_micros / cap.amount_micros) * 100) : 0;
}

/** Los días, redondeados como los dice el Panel («unos 4 días»). */
export function roundDays(days: number | null): number | null {
  return days == null ? null : Math.max(0, Math.round(days));
}

export function filterHref(filter: ClientFilter, q: string): string {
  const params = new URLSearchParams();
  if (filter !== "all") params.set("filter", filter);
  if (q.trim()) params.set("q", q.trim());
  const s = params.toString();
  return s ? `/clients?${s}` : "/clients";
}

export const FILTERS: readonly ClientFilter[] = ["all", "attention", "active", "archived"];

export function parseFilter(raw: string | undefined): ClientFilter {
  return (FILTERS as readonly string[]).includes(raw ?? "") ? (raw as ClientFilter) : "all";
}

/** Dónde lleva cada acción del menú que es un enlace. */
export function actionHref(action: ClientAction, ref: string): string | null {
  const r = encodeURIComponent(ref);
  switch (action) {
    case "assign_balance":
      return `/usage?client=${r}&assign=1`;
    case "request_balance":
      return `/usage?client=${r}&request=1`;
    case "new_agent":
      return `/clients/${r}/agents?new=1`;
    default:
      return null;
  }
}

/**
 * El orden del menú ⋯ (requisito 7.6, prototipo §2.3): lo que la API permite,
 * en este orden. «Nuevo agente» ya no está: el botón de la cabecera del cliente
 * lo ofrece.
 */
export const MENU_ORDER: readonly ClientAction[] = ["edit", "assign_balance", "request_balance", "archive", "restore", "delete"];

/** Lo que va tras el separador del menú: archivar o restaurar, y eliminar. */
export const MENU_LIFECYCLE: ReadonlySet<ClientAction> = new Set(["archive", "restore", "delete"]);

export function menuActions(allowed: readonly ClientAction[]): ClientAction[] {
  return MENU_ORDER.filter((a) => allowed.includes(a));
}

/** La sección de Negocio donde se arregla lo que falta. */
export function missingHref(ref: string, section: MissingSection): string {
  return `/clients/${encodeURIComponent(ref)}/business#${section}`;
}

/** Los códigos de error de la API que la consola sabe decir. */
const KNOWN_ERRORS = new Set([
  "archive_first",
  "name_mismatch",
  "legal_retention",
  "already_archived",
  "not_archived",
  "revision_conflict",
  "invalid_timezone",
  "bag_currency_locked",
]);

export function errorText(t: T, code: string | null | undefined): string {
  return code && KNOWN_ERRORS.has(code) ? t(`clients.v2.error.${code}` as MessageKey) : t("clients.v2.error.generic");
}

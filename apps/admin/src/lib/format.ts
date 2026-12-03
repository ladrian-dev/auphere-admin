import { formatCurrency, timeSaid, wallTime, type ClockFormat } from "@nexus/ui";

import type { Tenant } from "./backend";

/**
 * Date / number / status formatters used across the panel.
 *
 * Rule: every relative time MUST go through ``relativeTime`` so the
 * panel's tone stays consistent ("hace 2 min" vs "2 minutes ago" vs
 * raw ISO strings would be unsightly mixed).
 *
 * Spec 091 (6.2): an hour that belongs to one business is painted in its
 * zone and time format (``fullDateTime(at, zone)``); the lists that mix
 * businesses, in UTC with the label (``utcDateTime``). What is the account's
 * or the system's (link expiries, versions) keeps ``fullDateTime(at)``.
 */

const ES_RTF = new Intl.RelativeTimeFormat("es", { numeric: "auto" });
const ES_DTF = new Intl.DateTimeFormat("es", {
  dateStyle: "medium",
  timeStyle: "short",
});

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["second", 60],
  ["minute", 60],
  ["hour", 24],
  ["day", 30],
  ["month", 12],
  ["year", Infinity],
];

export function relativeTime(input: string | Date | null | undefined): string {
  if (!input) return "—";
  const date = typeof input === "string" ? new Date(input) : input;
  let delta = (date.getTime() - Date.now()) / 1000;
  let unit: Intl.RelativeTimeFormatUnit = "second";
  for (const [u, divisor] of UNITS) {
    if (Math.abs(delta) < divisor) {
      unit = u;
      break;
    }
    delta /= divisor;
    unit = u;
  }
  return ES_RTF.format(Math.round(delta), unit);
}

/** A business's zone (IANA) and time format, as the API gives them. No `clock` reads as 24 h. */
export type BusinessZone = { timeZone: string; clock?: ClockFormat | null };

/** The zone of a tenant the page already loaded (`GET /admin/tenants/{id}`). */
export function tenantZone(tenant: Pick<Tenant, "timezone" | "clock">): BusinessZone {
  return { timeZone: tenant.timezone, clock: tenant.clock ?? "24h" };
}

/** The panel's words for the months: ours, not ICU's, so the server and the browser paint the same bytes. */
const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic"] as const;

/** The wall time of `input` in `timeZone`, or `null` when it is not an instant with its offset. */
export function wallTimeIn(input: string | Date, timeZone: string): ReturnType<typeof wallTime> | null {
  try {
    return wallTime(input, timeZone);
  } catch {
    return null;
  }
}

/** «5 dic». */
export function dayMonth({ day, month }: { day: number; month: number }): string {
  return `${day} ${MONTHS[month - 1] ?? ""}`;
}

/** «dic 2026». */
export function monthYearOf({ month, year }: { month: number; year: number }): string {
  return `${MONTHS[month - 1] ?? ""} ${year}`;
}

function zonedDateTime(input: string | Date, timeZone: string, clock: ClockFormat): string {
  const at = wallTimeIn(input, timeZone);
  if (!at) return "—";
  return `${dayMonth(at)} ${at.year}, ${timeSaid(at.hour, at.minute, { clock, language: "es" })}`;
}

/**
 * «9 may 2026, 12:00». With `zone`, in the business's zone and format
 * (spec 091, 6.2): «4 dic 2026, 9:30 p. m.» in Caracas at 12 h. A zone the
 * browser does not know falls back on UTC, as the server does. Without
 * `zone`, as before: for what is the account's or the system's.
 */
export function fullDateTime(input: string | Date | null | undefined, zone?: BusinessZone): string {
  if (!input) return "—";
  if (zone) return zonedDateTime(input, zone.timeZone, zone.clock ?? "24h");
  const date = typeof input === "string" ? new Date(input) : input;
  return ES_DTF.format(date);
}

/** What says that an hour is UTC (spec 091, 6.2). */
export const UTC_LABEL = "UTC";

/** «5 dic 2026, 01:30 UTC»: the lists that mix businesses (spec 091, 6.2), in UTC and 24 h, labelled. */
export function utcDateTime(input: string | Date | null | undefined): string {
  if (!input) return "—";
  const said = zonedDateTime(input, "UTC", "24h");
  return said === "—" ? said : `${said} ${UTC_LABEL}`;
}

const ES_LONG_DATE = new Intl.DateTimeFormat("es", { dateStyle: "long", timeZone: "UTC" });

/** «24 de noviembre de 2026». En UTC: es la fecha que dice el correo de una
 *  invitación, y no cambia entre el servidor y el navegador al hidratar. */
export function longDate(input: string | Date | null | undefined): string {
  if (!input) return "—";
  const date = typeof input === "string" ? new Date(input) : input;
  return ES_LONG_DATE.format(date);
}

export function planLabel(plan: string): string {
  switch (plan) {
    case "essential":
      return "Esencial";
    case "pro":
      return "Pro";
    case "business":
      return "Business";
    case "internal":
      return "Interno";
    default:
      return plan;
  }
}

/** Latency in ms → "423 ms" / "1.2 s" — small enough to live in the
 *  message bubble footer next to cost. */
export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

/** Cost in USD → "$0.0042" with up to 4 decimal places for small
 *  numbers, 2 for ≥$1 so totals read naturally. */
export function formatCostUsd(usd: number | null | undefined): string {
  if (usd === null || usd === undefined) return "—";
  if (usd >= 1) return `$${usd.toFixed(2)}`;
  if (usd === 0) return "$0";
  return `$${usd.toFixed(4)}`;
}

/** Byte count → "12 kB" / "3.4 MB". WhatsApp media is rarely >50 MB so
 *  GB is intentionally absent. */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} kB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function statusLabel(status: string): string {
  switch (status) {
    case "active":
      return "Activo";
    case "paused":
      return "Pausado";
    case "archived":
      return "Archivado";
    case "suspended":
      return "Suspendido";
    // A partner's client created before its WhatsApp signup finishes.
    case "provisioning":
      return "Preparando";
    case "escalated":
      return "Escalado";
    case "open":
      return "Abierto";
    case "closed":
      return "Cerrado";
    default:
      return status;
  }
}

/**
 * Spec 031: an amount the API gives in US$ cents, written exactly as the
 * console writes it (same formatter from @nexus/ui). ``null`` reads "—":
 * a figure we could not read is never shown as zero.
 */
export function formatCents(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "—";
  return formatCurrency(cents / 100, "USD", "es");
}

/**
 * Spec 041: the partner's saved payment method in a few words. Not every
 * method is a card — Link has no last four digits — so it is never left as
 * «···· » or read as «Sin tarjeta».
 */
export function cardLabel(brand: string | null | undefined, last4: string | null | undefined): string {
  if (last4) return `${(brand ?? "").toUpperCase()} ···· ${last4}`;
  if (brand === "link") return "Link";
  return brand ? brand.toUpperCase() : "Método de pago guardado";
}

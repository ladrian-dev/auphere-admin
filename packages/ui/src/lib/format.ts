/**
 * Formatting helpers — every number, date and unit the console shows goes
 * through ``Intl`` with the ACTIVE locale (PLAN-CONSOLE-V1 §5). Nothing
 * hand-rolls a thousands separator or a currency symbol.
 *
 * ``locale`` defaults to ``es``; the app passes the user's locale.
 */

import { timeSaid, wallTime, type ClockFormat } from "./clock";

export type Locale = "es" | "en";

const EM_DASH = "—";

/**
 * Spec 091 (T054; requisitos 6.2–6.5): an instant of a business, in its zone and
 * its format, as the API sends them (`timezone`, `clock`). Passing it is what
 * makes a date or an hour the business's: without it, a formatter paints in the
 * zone of the process (the browser, or UTC on the server), which is right only
 * for what belongs to the person or the account (a session, a key, a version).
 *
 * - `timeZone` missing, empty or not a zone: the business's zone is unknown. The
 *   instant is painted in UTC (the same on the server and in the browser) and the
 *   screen says it does not know the zone (`ZoneNote`, 6.5) — never a fixed guess.
 * - `clock` missing: 24 h, as an API from before 091 is read.
 */
export type ZonedFormat = { timeZone?: string | null; clock?: ClockFormat | null };

const VALID_ZONES = new Map<string, boolean>();

/** `true` if `timeZone` is a zone `Intl` knows. */
export function isTimeZone(timeZone: string | null | undefined): timeZone is string {
  const zone = timeZone?.trim();
  if (!zone) return false;
  let known = VALID_ZONES.get(zone);
  if (known === undefined) {
    try {
      new Intl.DateTimeFormat("en-US", { timeZone: zone });
      known = true;
    } catch {
      known = false;
    }
    VALID_ZONES.set(zone, known);
  }
  return known;
}

/** The business's zone, or UTC when it is not known (see {@link ZonedFormat}). */
export function zoneOrUtc(timeZone: string | null | undefined): string {
  return isTimeZone(timeZone) ? timeZone.trim() : "UTC";
}

function toDate(input: string | Date | null | undefined): Date | null {
  if (input == null) return null;
  const d = typeof input === "string" ? new Date(input) : input;
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatNumber(value: number | null | undefined, locale: Locale = "es", options?: Intl.NumberFormatOptions): string {
  if (value == null || Number.isNaN(value)) return EM_DASH;
  return new Intl.NumberFormat(locale, options).format(value);
}

export function formatCompact(value: number | null | undefined, locale: Locale = "es"): string {
  return formatNumber(value, locale, { notation: "compact", maximumFractionDigits: 1 });
}

export function formatPercent(ratio: number | null | undefined, locale: Locale = "es"): string {
  if (ratio == null || Number.isNaN(ratio)) return EM_DASH;
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(ratio);
}

/**
 * Las opciones de Intl para el dinero de la consola de partners — spec 072 (D1).
 * El dólar va con su código, nunca «US$» ni «$»: «10,00 USD» en español,
 * «USD 10.00» en inglés. Las demás monedas, con lo que dé Intl («€»; las que no
 * tienen símbolo propio salen con su código). Miles siempre agrupados, como
 * `formatMoney`. `formatCurrency` (el Admin) no cambia.
 */
export function currencyFormat(currency: string, options: Intl.NumberFormatOptions = {}): Intl.NumberFormatOptions {
  return {
    style: "currency",
    currency,
    currencyDisplay: currency.toUpperCase() === "USD" ? "code" : "symbol",
    useGrouping: true,
    ...options,
  };
}

/** El Admin: «1.234,50 US$». La consola de partners usa {@link currencyFormat}. */
export function formatCurrency(amount: number | null | undefined, currency = "USD", locale: Locale = "es"): string {
  if (amount == null || Number.isNaN(amount)) return EM_DASH;
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(amount);
}

/**
 * «3:00 p. m.» / «15:00»: the hour of `input` in the business's zone and format
 * (spec 091). The words are `timeSaid`'s, never ICU's (research D12).
 */
export function formatTime(input: string | Date | null | undefined, locale: Locale = "es", options: ZonedFormat = {}): string {
  const d = toDate(input);
  if (!d) return EM_DASH;
  const { hour, minute } = wallTime(d, zoneOrUtc(options.timeZone));
  return timeSaid(hour, minute, { clock: options.clock === "12h" ? "12h" : "24h", language: locale });
}

/**
 * «3 dic 2026, 15:00». With `options` (spec 091), the date in the business's
 * zone and the hour in its format: «3 dic 2026, 9:15 p. m.». Without them, as it
 * always was: the zone of the process and the locale's clock — for what is the
 * person's or the account's, not a business's.
 */
export function formatDateTime(input: string | Date | null | undefined, locale: Locale = "es", options?: ZonedFormat): string {
  const d = toDate(input);
  if (!d) return EM_DASH;
  if (!options) return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(d);
  const date = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: zoneOrUtc(options.timeZone) }).format(d);
  return `${date}, ${formatTime(d, locale, options)}`;
}

/**
 * «3 dic 2026». With `options.timeZone` (spec 091), the day in that zone. A
 * calendar day without an hour («2026-11-30», a week, a reset at midnight UTC)
 * goes with `timeZone: "UTC"`: read in the browser's zone, it slips to the day
 * before west of Greenwich.
 */
export function formatDate(input: string | Date | null | undefined, locale: Locale = "es", options?: Pick<ZonedFormat, "timeZone">): string {
  const d = toDate(input);
  if (!d) return EM_DASH;
  if (!options) return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(d);
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: zoneOrUtc(options.timeZone) }).format(d);
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["second", 60],
  ["minute", 60],
  ["hour", 24],
  ["day", 30],
  ["month", 12],
  ["year", Infinity],
];

export function formatRelative(input: string | Date | null | undefined, locale: Locale = "es", now: Date = new Date()): string {
  const d = toDate(input);
  if (!d) return EM_DASH;
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  let diff = (d.getTime() - now.getTime()) / 1000;
  for (const [unit, size] of UNITS) {
    if (Math.abs(diff) < size) return rtf.format(Math.round(diff), unit);
    diff /= size;
  }
  return rtf.format(Math.round(diff), "year");
}

export function formatDuration(seconds: number | null | undefined, locale: Locale = "es"): string {
  if (seconds == null || Number.isNaN(seconds)) return EM_DASH;
  const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 });
  if (seconds < 60) return `${nf.format(seconds)} s`;
  const minutes = seconds / 60;
  if (minutes < 60) return `${nf.format(minutes)} min`;
  const hours = minutes / 60;
  if (hours < 24) return `${new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(hours)} h`;
  return `${new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(hours / 24)} d`;
}

export function formatLatency(ms: number | null | undefined, locale: Locale = "es"): string {
  if (ms == null || Number.isNaN(ms)) return EM_DASH;
  if (ms < 1000) return `${formatNumber(Math.round(ms), locale)} ms`;
  return `${formatNumber(ms / 1000, locale, { maximumFractionDigits: 1 })} s`;
}

export function formatBytes(bytes: number | null | undefined, locale: Locale = "es"): string {
  if (bytes == null || Number.isNaN(bytes)) return EM_DASH;
  if (bytes < 1024) return `${formatNumber(bytes, locale)} B`;
  if (bytes < 1024 * 1024) return `${formatNumber(bytes / 1024, locale, { maximumFractionDigits: 0 })} kB`;
  if (bytes < 1024 ** 3) return `${formatNumber(bytes / 1024 ** 2, locale, { maximumFractionDigits: 1 })} MB`;
  return `${formatNumber(bytes / 1024 ** 3, locale, { maximumFractionDigits: 2 })} GB`;
}

export { EM_DASH };

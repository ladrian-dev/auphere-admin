import { localDay, wallOf } from "./biz-clock";

/**
 * The Panel's and the Consumo's pure rules, the same as the console's
 * (`apps/console/src/components/home/home-model.ts`), so the phone and the web
 * say the same thing about the same numbers (R4.3).
 */
export type Delta = { kind: "up" | "down" | "same" | "none"; pct: number };

/** Change against the previous period. No previous data: «none», never a fake +100 %. */
export function trendDelta(current: number, previous: number | null): Delta {
  if (previous === null || previous <= 0) return { kind: "none", pct: 0 };
  const pct = Math.round(((current - previous) / previous) * 100);
  if (pct === 0) return { kind: "same", pct: 0 };
  return { kind: pct > 0 ? "up" : "down", pct: Math.abs(pct) };
}

export type CreditRunway = { days: number; monthLeft: number; tone: "positive" | "warning" | "danger" };

/**
 * How many of the days left in the month the balance covers at the 7-day pace.
 * No spend in 7 days, or no balance: no gauge — the card says it in words.
 * Spec 091 (R6.1): the month is the business's, in its zone — today counts as
 * one of its days, as before.
 */
export function creditRunway(available: number | null, daysLeft: number | null, now: Date, timeZone: string): CreditRunway | null {
  if (available == null) return null;
  const w = wallOf(now, timeZone);
  const inMonth = w ? new Date(Date.UTC(w.year, w.month, 0)).getUTCDate() : 30;
  const monthLeft = Math.max(1, w ? inMonth - w.day + 1 : 1);
  if (available <= 0 || daysLeft == null) return null;
  const days = Math.min(monthLeft, Math.floor(daysLeft));
  const tone = days >= monthLeft ? "positive" : days < 7 ? "danger" : "warning";
  return { days, monthLeft, tone };
}

/** Shares of a whole, rounded so they add up to exactly 100 (largest remainder). */
export function shares(values: number[]): number[] {
  const total = values.reduce((a, b) => a + b, 0);
  if (total <= 0) return values.map(() => 0);
  const raw = values.map((v) => (v / total) * 100);
  const pcts = raw.map(Math.floor);
  let left = 100 - pcts.reduce((a, b) => a + b, 0);
  const order = raw.map((r, i) => [r - Math.floor(r), i] as const).sort((a, b) => b[0] - a[0]);
  for (const [, i] of order) {
    if (left <= 0) break;
    pcts[i] = (pcts[i] ?? 0) + 1;
    left -= 1;
  }
  return pcts;
}

/**
 * Spec 044, R13.1: the day the balance runs out, as Consumo says it — «sábado
 * 17» this month, «martes 3 de noviembre» another, with the year only when it
 * is not this one. Dates are wall dates (`YYYY-MM-DD`), read at noon UTC.
 */
export function untilDay(date: string, today: string, locale: "es" | "en"): string {
  const at = new Date(`${date}T12:00:00Z`);
  const opts = (o: Intl.DateTimeFormatOptions) => at.toLocaleDateString(locale, { ...o, timeZone: "UTC" });
  const weekday = opts({ weekday: "long" });
  const day = Number(date.slice(8, 10));
  const otherMonth = date.slice(0, 7) !== today.slice(0, 7);
  const otherYear = date.slice(0, 4) !== today.slice(0, 4);
  if (locale === "en") {
    const month = opts({ month: "long" });
    return otherMonth ? `${weekday}, ${month} ${day}${otherYear ? `, ${date.slice(0, 4)}` : ""}` : `${weekday} ${day}`;
  }
  const month = opts({ month: "long" });
  return `${weekday} ${day}${otherMonth ? ` de ${month}` : ""}${otherYear ? ` de ${date.slice(0, 4)}` : ""}`;
}

/**
 * The same day, short, for the one line of Consumo's balance (owner,
 * 2026-12-01: less text): «lunes 19» this month, «3 de noviembre» another,
 * «31 mar 2027» another year. The full day stays for the screen reader.
 */
export function untilDayShort(date: string, today: string, locale: "es" | "en"): string {
  if (date.slice(0, 7) === today.slice(0, 7)) return untilDay(date, today, locale);
  const at = new Date(`${date}T12:00:00Z`);
  const opts = (o: Intl.DateTimeFormatOptions) => at.toLocaleDateString(locale, { ...o, timeZone: "UTC" });
  const day = Number(date.slice(8, 10));
  const otherYear = date.slice(0, 4) !== today.slice(0, 4);
  if (otherYear) {
    const month = opts({ month: "short" }).replace(".", "");
    return locale === "en" ? `${month} ${day}, ${date.slice(0, 4)}` : `${day} ${month} ${date.slice(0, 4)}`;
  }
  const month = opts({ month: "long" });
  return locale === "en" ? `${month} ${day}` : `${day} de ${month}`;
}

/** The business's today, as a wall date (spec 091, R6.1): what «hasta el …» counts from. */
export function localToday(now: Date, timeZone: string): string {
  return localDay(now, timeZone);
}

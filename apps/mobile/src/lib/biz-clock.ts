import { useMemo } from "react";

import { timeSaid, wallTime, type ClockFormat, type ClockLanguage, type WallTime } from "./clock.gen";

/**
 * The business's clock on the phone (spec 091, R1.4, R6.2, R6.5; research D7,
 * D12): its zone and its format come from the API (`timezone`, `clock`); the
 * words — «a. m.» or «AM», «hoy» or «today» — are the app's language. The
 * phone's own zone is used only when the API gave none, and the screen says so
 * (`known: false`), never a fixed one. Everything that says an hour goes
 * through `clock.gen.ts`, the same code as the console's.
 */
export type BizClock = { timeZone: string; clock: ClockFormat; known: boolean };
export type { ClockFormat, ClockLanguage };

/** The API's `clock`; absent or unknown reads as 24 h, as the screens said before. */
export function clockOf(v: unknown): ClockFormat {
  return v === "12h" ? "12h" : "24h";
}

/** The phone's own zone (IANA); «UTC» when the runtime does not say. */
export function phoneZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** What carries a business's zone and format: `business` of `/console/lite/me`, Reservas' settings… */
type Zoned = { timezone?: string | null; clock?: string | null; [k: string]: unknown };

/** `business` of `/console/lite/me` (or any answer with `timezone` and `clock`) as the screens use it. */
export function bizClockOf(b: Zoned | null | undefined): BizClock {
  const zone = typeof b?.timezone === "string" ? b.timezone.trim() : "";
  return { timeZone: zone || phoneZone(), clock: clockOf(b?.clock), known: zone !== "" };
}

/** The same, kept while the zone and the format do not change (a memoised row or bubble gets the same object). */
export function useBizClockOf(b: Zoned | null | undefined): BizClock {
  const zone = b?.timezone;
  const clock = b?.clock;
  return useMemo(() => bizClockOf({ timezone: zone, clock }), [zone, clock]);
}

/** An instant read on the wall clock of a zone; `null` when it is empty or does not parse (never a throw). */
export function wallOf(at: string | number | Date | null | undefined, timeZone: string): WallTime | null {
  if (at === null || at === undefined || at === "") return null;
  const d = at instanceof Date ? at : new Date(at);
  return Number.isNaN(d.getTime()) ? null : wallTime(d, timeZone);
}

/** «YYYY-MM-DD» of a wall time. */
export function dateOf(w: Pick<WallTime, "year" | "month" | "day">): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${w.year}-${p(w.month)}-${p(w.day)}`;
}

/** «9:15 p. m.» / «21:15»: an instant's time in the business's zone and format; "" when it does not parse. */
export function instantTime(at: string | number | Date | null | undefined, biz: Pick<BizClock, "timeZone" | "clock">, language: ClockLanguage): string {
  const w = wallOf(at, biz.timeZone);
  return w ? timeSaid(w.hour, w.minute, { clock: biz.clock, language }) : "";
}

/** «HH:MM» of the wire (a wall time the API already wrote in the business's zone), said in its format. */
export function wireTime(hhmm: string, clock: ClockFormat, language: ClockLanguage): string {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm.trim());
  if (!m) return hhmm;
  const h = Number(m[1]);
  const min = Number(m[2]);
  if (h > 24 || min > 59 || (h === 24 && min !== 0)) return hhmm;
  // «24:00», a close at midnight, stays «24:00» in 24 h and is «12:00 a. m.» in 12 h (contracts/clock.md).
  return timeSaid(h, min, { clock, language });
}

/** A wall date («YYYY-MM-DD») as `toLocaleDateString` writes it, read at noon UTC so no zone moves it a day. */
export function dateSaid(date: string, locale: ClockLanguage, options: Intl.DateTimeFormatOptions): string {
  return new Date(`${date}T12:00:00Z`).toLocaleDateString(locale, { ...options, timeZone: "UTC" });
}

/** Whole calendar days from `at` to `now`, both on the zone's wall clock (0 today, 1 yesterday); `null` when `at` does not parse. */
export function daysBefore(at: string | number | Date | null | undefined, now: Date, timeZone: string): number | null {
  const a = wallOf(at, timeZone);
  const n = wallOf(now, timeZone);
  if (!a || !n) return null;
  return Math.round((Date.UTC(n.year, n.month - 1, n.day) - Date.UTC(a.year, a.month - 1, a.day)) / 86_400_000);
}

/**
 * A sentence that ends in «p. m.» or «a. m.» keeps that period as its own
 * (RAE: never «11:00 p. m..»). For texts that put a time before their final stop.
 */
export function oneFullStop(text: string): string {
  return text.replace(/\b([ap]\. m)\.\./g, "$1.");
}

/** The wall date («YYYY-MM-DD») of an instant in a zone; "" for an invalid `Date` (never a throw). */
export function localDay(at: Date, timeZone: string): string {
  const w = wallOf(at, timeZone);
  return w ? dateOf(w) : "";
}

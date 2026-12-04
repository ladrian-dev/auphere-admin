"use client";

import * as React from "react";

import type { Locale, MessageKey } from "@/i18n/messages";
import type { ContactSummary } from "@/lib/backend/contacts";
import type {
  Booking,
  BookingsPage,
  CapacityKind,
  Occupancy,
  ReservasBlock,
  ReservasService,
  ReservasSettings,
  SlotOffer,
  StaffMember,
  WaitlistPage,
} from "@/lib/backend/reservas";

import { capitalize, instantLocal, isOneOClock, relativeDay, timeLabel } from "./model/dates";
import type { ReservasUrl } from "./model/url-state";
import { kindOf } from "./model/vocab";

/**
 * What the page read on the server for this URL (spec 043, T022). Each part is
 * `null` when its read failed — the screen says so for that part and paints
 * the rest (the partial state), never an invented empty.
 */
export type ReservasData = {
  settings: ReservasSettings;
  staff: StaffMember[] | null;
  services: ReservasService[] | null;
  bookings: BookingsPage | null;
  occupancy: Occupancy | null;
  blocks: ReservasBlock[] | null;
  waitlist: WaitlistPage | null;
  offers: { running: SlotOffer[]; recent: SlotOffer[] } | null;
};

export type T = (key: MessageKey, vars?: Record<string, string | number>) => string;

/**
 * A new booking, prefilled from a free cell, an hour of the map, or nothing.
 * Spec 086 (3.2): from the Inbox's «Crear reserva», with the conversation's
 * contact already picked — or `contactMissing` when that contact could not be
 * found, so the dialog opens empty and says so. `contactLoading`: the dialog
 * opened at once and that contact is still being read; it lands in this same
 * dialog (UI review).
 */
export type NewPrefill = {
  date?: string;
  time?: string;
  staffId?: string;
  contact?: ContactSummary;
  contactMissing?: boolean;
  contactLoading?: boolean;
};

export type Overlay =
  | { kind: "detail"; id: string; booking: Booking | null }
  | { kind: "new"; prefill: NewPrefill }
  | { kind: "move"; booking: Booking }
  | { kind: "cancel"; booking: Booking }
  | { kind: "walkin" }
  | { kind: "block"; prefill: { date?: string; from?: string; until?: string } }
  | { kind: "hour"; date: string; time: string };

export type ReservasCtx = {
  data: ReservasData;
  settings: ReservasSettings;
  mode: ReservasSettings["mode"];
  kind: CapacityKind;
  url: ReservasUrl;
  today: string;
  nowMinutes: number;
  now: Date;
  locale: Locale;
  t: T;
  /** The person can open the Inbox: `conversation_id` becomes a link. */
  hasInbox: boolean;
  /** Bookings with the optimistic touch of a status change in flight. */
  bookings: Booking[];
  href: (patch: Partial<ReservasUrl>) => string;
  go: (patch: Partial<ReservasUrl>) => void;
  pending: boolean;
  refresh: () => void;
  open: (overlay: Overlay | null) => void;
  /** Mark a booking optimistically while its action travels; `null` takes the mark away. */
  touch: (id: string, patch: Partial<Booking> | null) => void;
  /**
   * Spec 086 (6.1): the session expired while something is open — where to sign
   * in and come back. The open dialog says so where the person is; `null` (or
   * absent) otherwise.
   */
  signIn?: string | null;
};

const Ctx = React.createContext<ReservasCtx | null>(null);

export function ReservasProvider({ value, children }: { value: ReservasCtx; children: React.ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useReservas(): ReservasCtx {
  const ctx = React.useContext(Ctx);
  if (!ctx) throw new Error("useReservas outside ReservasProvider");
  return ctx;
}

/** The words of time and of people the screens share, bound to the locale and «today». */
export function useWords() {
  const { t, locale, today, settings } = useReservas();
  const kind = kindOf(settings);
  return React.useMemo(() => {
    const rel = { today: t("reservas.day.today"), tomorrow: t("reservas.day.tomorrow"), yesterday: t("reservas.day.yesterday") };
    /** «hoy», «mañana», «jue 8» — inside a sentence. */
    const day = (date: string) => {
      const out = relativeDay(date, today, locale, rel);
      return locale === "es" ? out.toLocaleLowerCase() : out;
    };
    /** «Hoy», «Mañana», «Jue 8» — a chip or a heading. */
    const dayTitle = (date: string) => capitalize(relativeDay(date, today, locale, rel));
    /** «3:00 p. m.» or «15:00»: an `HH:MM` of the business in its format (spec 091, 1.4). */
    const time = (hhmm: string) => timeLabel(hhmm, { clock: settings.clock, language: locale });
    /**
     * The hour with its article where the language has one: «las 3:00 p. m.»,
     * «la 1:00 p. m.» (only the 1 in 12 h, contracts/clock.md), «las 15:00»;
     * «3:00 PM» in English. The sentences that say «a las…», «hasta las…» take
     * it as `{theTime}`.
     */
    const theTime = (hhmm: string) =>
      t(isOneOClock(hhmm, { clock: settings.clock }) ? "reservas.when.theTime.one" : "reservas.when.theTime", { time: time(hhmm) });
    /** «mañana a las 10:00», «hoy a la 1:00 p. m.». */
    const at = (date: string, hhmm: string) => t("reservas.when.at", { day: day(date), theTime: theTime(hhmm) });
    const instant = (iso: string) => {
      const local = instantLocal(iso, settings.timezone);
      return t("reservas.when.instant", { day: day(local.date), time: time(local.time) });
    };
    const unitKeyFor = (n: number) => (n === 1 ? `reservas.kind.${kind}.one` : `reservas.kind.${kind}.unit`) as MessageKey;
    /** «4 comensales», «1 plaza». */
    const people = (n: number) => t("reservas.people", { count: n, unit: t(unitKeyFor(n)) });
    const bookings = (n: number) => (n === 1 ? t("reservas.count.bookings.one") : t("reservas.count.bookings.other", { count: n }));
    return { day, dayTitle, time, theTime, at, instant, people, bookings, unit: t(unitKeyFor(2)), unitFor: (n: number) => t(unitKeyFor(n)) };
  }, [t, locale, today, settings.timezone, settings.clock, kind]);
}

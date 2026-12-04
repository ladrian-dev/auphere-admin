"use client";

import * as React from "react";

import type { ClockFormat, ZonedFormat } from "@nexus/ui";

/** What the Inbox page knows of the business: `liteMe().business`, or `null` when it could not be read. */
export type InboxBusiness = { timezone: string | null; clock?: ClockFormat | null };

/** The business's zone and clock for the formatters; an unknown business is an unknown zone (6.5). */
export function inboxZone(business: InboxBusiness | null | undefined): ZonedFormat {
  return { timeZone: business?.timezone || null, clock: business?.clock === "12h" ? "12h" : "24h" };
}

/** Unknown until the view says otherwise: UTC, and the header says it does not know the zone. */
const InboxZoneContext = React.createContext<ZonedFormat>({ timeZone: null, clock: "24h" });

/**
 * Spec 091 (T055; requisitos 6.2–6.4): every hour and day of the Inbox — the
 * list, the thread, the contact panel, the composer — in the business's zone and
 * format, the same on the server and in any browser. `InboxView` sets it once.
 */
export function InboxZoneProvider({ zone, children }: { zone: ZonedFormat; children: React.ReactNode }) {
  const value = React.useMemo(() => ({ timeZone: zone.timeZone ?? null, clock: zone.clock ?? "24h" }), [zone.timeZone, zone.clock]);
  return <InboxZoneContext.Provider value={value}>{children}</InboxZoneContext.Provider>;
}

export function useInboxZone(): ZonedFormat {
  return React.useContext(InboxZoneContext);
}

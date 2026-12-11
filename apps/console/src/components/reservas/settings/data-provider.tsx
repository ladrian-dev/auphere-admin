"use client";

import * as React from "react";

import { useLocale, useT } from "@/i18n/client";
import type { ReservasBlock, ReservasService, ReservasSettings, StaffMember } from "@/lib/backend/reservas";

import { BlockDialog } from "../capacity/block-dialog";
import { ReservasProvider, type Overlay, type ReservasCtx } from "../context";
import { localClock, onePeriod } from "../model/dates";
import { kindOf } from "../model/vocab";

const nothing = () => undefined;

/**
 * Spec 097 (T016): the data of Reservas for its pieces when they live outside
 * the Reservas screen — the partner's Negocio mounts the team and its
 * calendars with this. It carries only what configuring needs: the settings,
 * the team and, if any, the services and the blocks. Never the bookings, the
 * waitlist nor the offers (spec 11.1): those stay `null`, and the pieces that
 * need them are not mounted here.
 *
 * There is no agenda, so there is no URL to move: `go` does nothing, and
 * `open` hosts only the dialog of a block (Aforo › Bloqueos, spec 097 5.2).
 */
export function ReservasPiecesProvider({
  settings,
  staff,
  services = null,
  blocks = null,
  refresh,
  children,
}: {
  settings: ReservasSettings;
  /** `null`: the team could not be read, and its pieces say so. */
  staff: StaffMember[] | null;
  services?: ReservasService[] | null;
  /** Aforo's blocks ahead; `null`: not read (or not Aforo), and Bloqueos says so. */
  blocks?: ReservasBlock[] | null;
  /** Read again what the pieces show, after a change. */
  refresh: () => void;
  children: React.ReactNode;
}) {
  const raw = useT();
  // Spec 091: «… a la 1:30 p. m.» ends the sentence with the hour's own period, as in Reservas.
  const t = React.useCallback<typeof raw>((key, vars) => onePeriod(raw(key, vars)), [raw]);
  const locale = useLocale();
  const [now] = React.useState(() => new Date());
  const [overlay, setOverlay] = React.useState<Overlay | null>(null);
  const ctx = React.useMemo<ReservasCtx>(() => {
    const clock = localClock(now, settings.timezone);
    return {
      data: { settings, staff, services, bookings: null, occupancy: null, blocks, waitlist: null, offers: null },
      settings,
      mode: settings.mode,
      kind: kindOf(settings),
      url: { tab: "settings", view: "list", period: "day", date: clock.date, staff: null },
      today: clock.date,
      nowMinutes: clock.minutes,
      now,
      locale,
      t,
      hasInbox: false,
      bookings: [],
      href: () => "#",
      go: nothing,
      pending: false,
      refresh,
      open: setOverlay,
      touch: nothing,
      signIn: null,
    };
  }, [settings, staff, services, blocks, now, locale, t, refresh]);
  return (
    <ReservasProvider value={ctx}>
      {children}
      {overlay?.kind === "block" ? <BlockDialog prefill={overlay.prefill} onClose={() => setOverlay(null)} /> : null}
    </ReservasProvider>
  );
}

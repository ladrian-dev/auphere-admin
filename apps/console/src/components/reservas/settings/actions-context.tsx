"use client";

import * as React from "react";

import type { ActionResult } from "@/lib/actions";
import type { Hours } from "@/lib/backend/business-sections";
import type {
  BlockCreated,
  BlockInput,
  BusinessHoursPatch,
  CenterCalendar,
  ReservasService,
  ReservasSettings,
  ReservasSettingsPatch,
  ServiceInput,
  ServicePatch,
  StaffCalendarOption,
  StaffCalendarShare,
  StaffInput,
  StaffMember,
  StaffPatch,
} from "@/lib/backend/reservas";
import type { ReservasTemplates } from "@/lib/backend/reservas-templates";

/**
 * What an action answers, seen from the browser: the `ActionResult` of a
 * Server Action, or the failure `settleAction` makes of a call that never got
 * its answer.
 */
export type SettingsResult<T> = ActionResult<T>;

type Act<I, T> = (input: I) => Promise<SettingsResult<T>>;

/**
 * Spec 097 (T015; requisito 1.4): what the pieces of Reservas › Ajustes can do,
 * handed to them by whoever mounts them. The client's console injects the
 * lite's (`app/(console)/reservas/settings-actions.ts`); the partner's Negocio
 * injects its own, bound to the client it is looking at.
 *
 * Every action is optional: one that is not injected is not offered — no
 * button, no menu entry. That is how the analyst sees everything without a
 * control to change it (1.3), and how the partner never gets «Ir a Google» nor
 * «Elegir calendario» (decision 4, spec 9.3).
 *
 * These are Server Actions handed over as values: the lint rule
 * `nexus-ui/settle-server-actions` cannot see them, so each piece wraps every
 * call in `settleAction` where it makes it.
 */
export type ReservasSettingsActions = {
  // ── the settings (spec 097, H2) ───────────────────────────────────────
  /** Save with the version read (`If-Match`); a 412 says someone changed them. */
  patchSettings?: Act<{ version: number; patch: ReservasSettingsPatch }, ReservasSettings>;
  /** The business's week from Ajustes: the client's console only (the partner edits it in Negocio › Horario). */
  patchBusinessHours?: Act<BusinessHoursPatch, Hours>;
  /** Blocks of Aforo: with the same `idempotencyKey`, a single block. */
  createBlock?: Act<BlockInput & { idempotencyKey: string }, BlockCreated>;
  removeBlock?: Act<{ id: string }, null>;
  /** How the WhatsApp templates of Reservas stand in Meta: a read, injected to whoever may see them. */
  templates?: () => Promise<SettingsResult<ReservasTemplates>>;
  // ── the team (Servicios) ──────────────────────────────────────────────
  createStaff?: Act<StaffInput & { idempotencyKey: string }, StaffMember>;
  updateStaff?: Act<StaffPatch & { id: string }, StaffMember>;
  archiveStaff?: Act<{ id: string }, null>;
  // ── the services of Reservas (the client's console only) ──────────────
  createService?: Act<ServiceInput & { idempotencyKey: string }, ReservasService>;
  updateService?: Act<ServicePatch & { id: string }, ReservasService>;
  archiveService?: Act<{ id: string }, null>;
  // ── each professional's calendar ──────────────────────────────────────
  /** «Ir a Google», for whoever is in front of the console now (the client's console only). */
  connectStaffCalendar?: Act<{ id: string }, { redirect_url: string }>;
  /** Spec 097 (7.1): the 7-day link to send («Enviar enlace», «Copiar enlace», «Copiar de nuevo»). */
  linkStaffCalendar?: Act<{ id: string }, StaffCalendarShare>;
  /** «Anular»: the live link stops working. */
  revokeStaffCalendarLink?: Act<{ id: string }, null>;
  /** «Desconectar» (spec 9.1): the same for the client and the partner. */
  disconnectStaffCalendar?: Act<{ id: string }, unknown>;
  /** «Comprobar», «Reintentar», and the look on coming back from Google. */
  refreshStaffCalendar?: Act<{ id: string }, StaffMember>;
  /** The calendars of that person's account: only with `setStaffCalendar`, to choose one. */
  staffCalendars?: Act<{ id: string }, { calendars: StaffCalendarOption[] }>;
  /** Choose a calendar (the client's console only: the partner never chooses, spec 9.3). */
  setStaffCalendar?: Act<{ id: string; calendar_id: string | null }, StaffMember>;
  // ── the all-bookings calendar (spec 100), one per client: no id ───────
  /** «Ir a Google» (the client's console only, 4.5). */
  connectCenterCalendar?: () => Promise<SettingsResult<{ redirect_url: string }>>;
  /** The 7-day link («Enviar enlace», «Copiar enlace», «Copiar de nuevo»), for the partner and the client (4.1 to 4.3). */
  linkCenterCalendar?: () => Promise<SettingsResult<StaffCalendarShare>>;
  /** «Anular»: the live link stops working. */
  revokeCenterCalendarLink?: () => Promise<SettingsResult<null>>;
  /** «Desconectar» (7.1): the partner's own route; the client's chooses none. */
  disconnectCenterCalendar?: () => Promise<SettingsResult<unknown>>;
  /** «Comprobar», «Reintentar», and the look on coming back from Google. */
  refreshCenterCalendar?: () => Promise<SettingsResult<CenterCalendar>>;
  /** The account's calendars, each with who uses it: only with `setCenterCalendar` (the partner has neither, 6.4). */
  centerCalendars?: () => Promise<SettingsResult<{ items: StaffCalendarOption[] }>>;
  /** Choose or change the calendar (the client's console only, 6.5). */
  setCenterCalendar?: Act<{ calendar_id: string | null }, CenterCalendar>;
};

const Ctx = React.createContext<ReservasSettingsActions>({});

export function ReservasSettingsActionsProvider({ value, children }: { value: ReservasSettingsActions; children: React.ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** The actions injected here; without a provider, none: the pieces only read. */
export function useReservasSettingsActions(): ReservasSettingsActions {
  return React.useContext(Ctx);
}

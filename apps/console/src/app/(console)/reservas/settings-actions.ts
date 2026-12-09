import type { ReservasSettingsActions } from "@/components/reservas/settings/actions-context";
import { settleAction } from "@/lib/settle-action";

import {
  archiveServiceAction,
  archiveStaffAction,
  connectStaffCalendarAction,
  createBlockAction,
  createServiceAction,
  createStaffAction,
  patchBusinessHoursAction,
  patchSettingsAction,
  refreshStaffCalendarAction,
  removeBlockAction,
  revokeStaffCalendarLinkAction,
  staffCalendarAction,
  staffCalendarLinkAction,
  staffCalendarsAction,
  updateServiceAction,
  updateStaffAction,
} from "./actions";
import { reservasTemplatesAction } from "./templates-actions";

/**
 * Spec 097 (T015): what the client's console injects into the pieces of
 * Reservas › Ajustes — the lite's Server Actions, with the person of the
 * client. Handed over as values: each piece wraps its call in `settleAction`.
 * The partner's Negocio injects its own (`clients/[ref]/business/reservas-actions.ts`).
 */
export const LITE_SETTINGS_ACTIONS: ReservasSettingsActions = {
  patchSettings: patchSettingsAction,
  patchBusinessHours: patchBusinessHoursAction,
  createBlock: createBlockAction,
  removeBlock: removeBlockAction,
  templates: reservasTemplatesAction,
  createStaff: createStaffAction,
  updateStaff: updateStaffAction,
  archiveStaff: archiveStaffAction,
  createService: createServiceAction,
  updateService: updateServiceAction,
  archiveService: archiveServiceAction,
  connectStaffCalendar: connectStaffCalendarAction,
  refreshStaffCalendar: refreshStaffCalendarAction,
  staffCalendars: staffCalendarsAction,
  setStaffCalendar: staffCalendarAction,
  linkStaffCalendar: staffCalendarLinkAction,
  revokeStaffCalendarLink: revokeStaffCalendarLinkAction,
  // The client's console lets the calendar go by choosing none; the partner's has its own route.
  disconnectStaffCalendar: (input) => settleAction(staffCalendarAction({ ...input, calendar_id: null })),
};

import type { Call } from "../backend";
import {
  reservasQuery,
  type BlockCreated,
  type CenterCalendar,
  type BlockInput,
  type ReservasBlock,
  type ReservasSettings,
  type ReservasSettingsPatch,
  type StaffCalendarShare,
  type StaffInput,
  type StaffMember,
  type StaffPatch,
} from "./reservas";
import type { ReservasTemplates } from "./reservas-templates";

/**
 * Spec 097 (T016; `contracts/partner-reservas.md`): the client's Reservas from
 * the partner's console, under `/console/clients/{ref}/reservas/*`. The client
 * comes out of `ref` through the partner's membership (an opaque 404 for one it
 * does not carry); reading needs `clients:read`, writing `clients:write` (the
 * analyst gets 403). The shapes are the lite's (`./reservas.ts`).
 *
 * `GET …/staff` also says how Reservas stands: 409 `not_configured` when it is
 * off, 409 `wrong_mode` in the mode of tables. Nothing here carries bookings,
 * the waitlist nor any end customer (spec 11.1).
 *
 * The settings answer 409 `not_configured` when Reservas is off. Their PATCH
 * needs `If-Match` with the version read (428 without it, 412 `stale` with
 * `version` when someone changed them). Blocks are Aforo's (409 `wrong_mode`
 * in Servicios) and read at most 62 days at a time.
 *
 * Each professional's calendar (H3): the 7-day link, voiding it, disconnecting
 * and looking again. Never «Ir a Google», the account's calendars nor choosing
 * one (decision 4, spec 9.3): the partner's API has none of them.
 *
 * Spec 100: the all-bookings calendar («calendario del centro») has the same four,
 * under `…/reservas/center-calendar`, and nothing to list or choose (6.4). Its
 * status comes with `calendar_name: null`.
 */
export function reservasPartnerApi(call: Call) {
  const enc = encodeURIComponent;
  const base = (ref: string) => `/console/clients/${enc(ref)}/reservas`;
  return {
    partnerStaff: (ref: string) => call<{ items: StaffMember[] }>(`${base(ref)}/staff?archived=false`),
    /** With the same `Idempotency-Key`, the same answer and a single person. */
    partnerCreateStaff: (ref: string, body: StaffInput, key: string) =>
      call<StaffMember>(`${base(ref)}/staff`, { method: "POST", body, headers: { "Idempotency-Key": key } }),
    partnerUpdateStaff: (ref: string, id: string, body: StaffPatch) =>
      call<StaffMember>(`${base(ref)}/staff/${enc(id)}`, { method: "PATCH", body }),
    /** 204; 409 `live_reservations` with `count` when they have bookings ahead. */
    partnerArchiveStaff: (ref: string, id: string) => call<null>(`${base(ref)}/staff/${enc(id)}/archive`, { method: "POST" }),

    partnerSettings: (ref: string) => call<ReservasSettings>(`${base(ref)}/settings`),
    partnerPatchSettings: (ref: string, body: ReservasSettingsPatch, version: number) =>
      call<ReservasSettings>(`${base(ref)}/settings`, { method: "PATCH", body, headers: { "If-Match": String(version) } }),
    /** `from`–`to` (both included), at most 62 days apart. */
    partnerBlocks: (ref: string, from: string, to: string) => call<{ items: ReservasBlock[] }>(`${base(ref)}/blocks${reservasQuery({ from, to })}`),
    partnerCreateBlock: (ref: string, body: BlockInput, key: string) =>
      call<BlockCreated>(`${base(ref)}/blocks`, { method: "POST", body, headers: { "Idempotency-Key": key } }),
    /** 204. */
    partnerRemoveBlock: (ref: string, id: string) => call<null>(`${base(ref)}/blocks/${enc(id)}/remove`, { method: "POST" }),
    /** Only the templates Reservas needs (spec 6.1), with `whatsapp: false` when there is no Meta number. */
    partnerTemplates: (ref: string) => call<ReservasTemplates>(`${base(ref)}/templates`),

    /** 201; 409 `calendar_already_connected` (disconnect first), `calendar_disconnecting` or `calendar_unavailable`. */
    partnerStaffCalendarLink: (ref: string, id: string) =>
      call<StaffCalendarShare>(`${base(ref)}/staff/${enc(id)}/calendar/link`, { method: "POST" }),
    /** 204: the live link stops working. */
    partnerRevokeStaffCalendarLink: (ref: string, id: string) =>
      call<null>(`${base(ref)}/staff/${enc(id)}/calendar/link`, { method: "DELETE" }),
    /** 204, as the client's disconnect (spec 9.1); 404 with nothing to disconnect. */
    partnerDisconnectStaffCalendar: (ref: string, id: string) => call<null>(`${base(ref)}/staff/${enc(id)}/calendar`, { method: "DELETE" }),
    partnerRefreshStaffCalendar: (ref: string, id: string) =>
      call<StaffMember>(`${base(ref)}/staff/${enc(id)}/calendar/refresh`, { method: "POST" }),

    /** Spec 100 (4.1, 4.2): 201; 409 `calendar_already_connected`, `calendar_disconnecting` or `calendar_unavailable`. */
    partnerCenterCalendarLink: (ref: string) => call<StaffCalendarShare>(`${base(ref)}/center-calendar/link`, { method: "POST" }),
    /** 204, also with no live link. */
    partnerRevokeCenterCalendarLink: (ref: string) => call<null>(`${base(ref)}/center-calendar/link`, { method: "DELETE" }),
    /** 204 (7.1); 404 with no calendar of the centre. */
    partnerDisconnectCenterCalendar: (ref: string) => call<null>(`${base(ref)}/center-calendar`, { method: "DELETE" }),
    partnerRefreshCenterCalendar: (ref: string) => call<CenterCalendar>(`${base(ref)}/center-calendar/refresh`, { method: "POST" }),
  };
}

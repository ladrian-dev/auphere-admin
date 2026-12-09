"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";

import { run, type ActionResult } from "@/lib/actions";
import { callFor } from "@/lib/backend";
import type { ReservasRead } from "@/components/business/sections/reservas-model";
import type { BlockCreated, CenterCalendar, ReservasSettings, StaffCalendarShare, StaffMember } from "@/lib/backend/reservas";
import { reservasPartnerApi } from "@/lib/backend/reservas-partner";
import type { ReservasTemplates } from "@/lib/backend/reservas-templates";
import { can, requirePrincipal } from "@/lib/principal";
import { blockFields, fromNotAfterUntil, settingsPatchSchema } from "@/lib/reservas-settings-schema";
import { staffInSchema, staffPatchSchema } from "@/lib/reservas-staff-schema";

import { readPartnerReservas } from "./reservas-read";

/**
 * Spec 097 (T016, T025) — what the partner's Negocio injects into the pieces
 * of Reservas: the team, the settings, the blocks and the templates of the
 * client it is looking at. Zod here with the same shapes as the client's
 * console (`lib/reservas-staff-schema.ts`, `lib/reservas-settings-schema.ts`);
 * the API checks again, audits with `console:<correo>` and decides.
 *
 * Reading needs `clients:read`; writing `clients:write` (owner, admin and
 * builder). The analyst gets 403 here and from the API, and the screen does not
 * offer what it cannot do (spec 1.3).
 *
 * Each professional's calendar (H3, T035): the 7-day link, voiding it,
 * disconnecting and looking again. The partner never chooses a calendar nor
 * goes to Google (decision 4): there is no action for it.
 *
 * Spec 100: the all-bookings calendar of the client has the same four, and
 * the same absence (6.4).
 */

const forbidden = { ok: false as const, status: 403, message: "forbidden" };
const ref = z.string().min(1).max(255).regex(/^[A-Za-z0-9._:-]+$/);
const id = z.string().uuid();
const key = z.string().uuid();

async function partner(permission: Parameters<typeof can>[1]) {
  const principal = await requirePrincipal();
  if (principal.kind !== "partner" || !can(principal.role, permission)) return null;
  return principal;
}

async function write<T>(r: string, fn: (api: ReturnType<typeof reservasPartnerApi>) => Promise<T>): Promise<ActionResult<T>> {
  const principal = await partner("clients:write");
  if (!principal) return forbidden;
  const res = await run(() => fn(reservasPartnerApi(callFor(principal))));
  if (res.ok) revalidatePath(`/clients/${r}/business`);
  return res;
}

async function read<T>(raw: unknown, fn: (api: ReturnType<typeof reservasPartnerApi>, r: string) => Promise<T>): Promise<ActionResult<T>> {
  const { ref: r } = z.object({ ref }).parse(raw);
  const principal = await partner("clients:read");
  if (!principal) return forbidden;
  return run(() => fn(reservasPartnerApi(callFor(principal)), r));
}

/**
 * Reservas again — its settings, and the team or the blocks of its mode —,
 * after a change, on «Reintentar» or on «Recargar». How it stands (off, a
 * failed read) comes inside, as the page reads it (`reservas-read.ts`).
 */
export async function partnerReservasAction(raw: unknown): Promise<ActionResult<ReservasRead>> {
  return read(raw, (api, r) => readPartnerReservas(api, r));
}

/** The WhatsApp templates Reservas needs and how each stands in Meta (6.1): the analyst reads them too. */
export async function partnerTemplatesAction(raw: unknown): Promise<ActionResult<ReservasTemplates>> {
  return read(raw, (api, r) => api.partnerTemplates(r));
}

/**
 * The settings, with the version read: 412 `stale` with `version` when someone
 * changed them meanwhile — the screen offers to reload. Nothing is revalidated
 * then: what was written stays on the screen (4.3). `mode` and `capacity_kind`
 * are not part of the shape: they stay in Acceso (1.5).
 */
export async function patchPartnerSettingsAction(raw: unknown): Promise<ActionResult<ReservasSettings>> {
  const { ref: r, version, patch } = z.object({ ref, version: z.number().int().min(0), patch: settingsPatchSchema }).parse(raw);
  return write(r, (api) => api.partnerPatchSettings(r, patch, version));
}

/** A block of Aforo; with the same key, the same block. What was booked stays: the answer says how many. */
export async function createPartnerBlockAction(raw: unknown): Promise<ActionResult<BlockCreated>> {
  const { ref: r, idempotencyKey, ...body } = blockFields
    .extend({ ref, idempotencyKey: key })
    .refine(...fromNotAfterUntil)
    .parse(raw);
  return write(r, (api) => api.partnerCreateBlock(r, body, idempotencyKey));
}

export async function removePartnerBlockAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref: r, id: blockId } = z.object({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerRemoveBlock(r, blockId));
}

export async function createPartnerStaffAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const { ref: r, idempotencyKey, ...body } = staffInSchema.extend({ ref, idempotencyKey: key }).parse(raw);
  return write(r, (api) => api.partnerCreateStaff(r, body, idempotencyKey));
}

export async function updatePartnerStaffAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const { ref: r, id: staffId, ...body } = staffPatchSchema.extend({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerUpdateStaff(r, staffId, body));
}

/** Archives, lets the calendar go and voids its live link; 409 `live_reservations` with `count`. */
export async function archivePartnerStaffAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref: r, id: staffId } = z.object({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerArchiveStaff(r, staffId));
}

/** Spec 097 (7.1): the 7-day link for that professional; asking again voids the last one. */
export async function partnerStaffCalendarLinkAction(raw: unknown): Promise<ActionResult<StaffCalendarShare>> {
  const { ref: r, id: staffId } = z.object({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerStaffCalendarLink(r, staffId));
}

export async function revokePartnerStaffCalendarLinkAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref: r, id: staffId } = z.object({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerRevokeStaffCalendarLink(r, staffId));
}

/** Spec 097 (9.1): exactly what the client's disconnect does. */
export async function disconnectPartnerStaffCalendarAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref: r, id: staffId } = z.object({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerDisconnectStaffCalendar(r, staffId));
}

/** «Comprobar» and «Reintentar»: how that calendar stands now. */
export async function refreshPartnerStaffCalendarAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const { ref: r, id: staffId } = z.object({ ref, id }).parse(raw);
  return write(r, (api) => api.partnerRefreshStaffCalendar(r, staffId));
}

// ── the all-bookings calendar (spec 100) ─────────────────────────────────

/** Spec 100 (4.1, 4.2): the 7-day link of the client's all-bookings calendar; asking again voids the last one. */
export async function partnerCenterCalendarLinkAction(raw: unknown): Promise<ActionResult<StaffCalendarShare>> {
  const { ref: r } = z.object({ ref }).parse(raw);
  return write(r, (api) => api.partnerCenterCalendarLink(r));
}

export async function revokePartnerCenterCalendarLinkAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref: r } = z.object({ ref }).parse(raw);
  return write(r, (api) => api.partnerRevokeCenterCalendarLink(r));
}

/** Spec 100 (7.1): it stops being written at once; the next pass takes the bookings ahead out of it. */
export async function disconnectPartnerCenterCalendarAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref: r } = z.object({ ref }).parse(raw);
  return write(r, (api) => api.partnerDisconnectCenterCalendar(r));
}

/** «Comprobar» and «Reintentar»: how the all-bookings calendar stands now, without its name. */
export async function refreshPartnerCenterCalendarAction(raw: unknown): Promise<ActionResult<CenterCalendar>> {
  const { ref: r } = z.object({ ref }).parse(raw);
  return write(r, (api) => api.partnerRefreshCenterCalendar(r));
}

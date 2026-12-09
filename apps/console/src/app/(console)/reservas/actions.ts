"use server";

import { z } from "zod";

import { validPhone } from "@/components/reservas/model/phone";
import type { SearchParams } from "@/components/reservas/model/url-state";
import type { ReservasInitial } from "@/components/reservas/reservas-view";
import { run, type ActionResult } from "@/lib/actions";
import { backendFor } from "@/lib/backend";
import type { Hours } from "@/lib/backend/business-sections";
import type { ContactSummary, ContactsPage } from "@/lib/backend/contacts";
import {
  type BlockCreated,
  type Booking,
  type CenterCalendar,
  type BookingDetail,
  type CancelledBooking,
  type CancelPreview,
  type CapacitySlots,
  type ReservasService,
  type ReservasSettings,
  type ServicesSlots,
  type SlotOffer,
  type StaffCalendarOption,
  type StaffCalendarShare,
  type StaffMember,
  type WaitlistEntry,
} from "@/lib/backend/reservas";
import { checkCategory, checkDay, checkDuration, checkPrice, type Checked, type RuleProblem } from "@/lib/business-rules";
import { resolvePrincipal, type ClientPrincipal } from "@/lib/principal";
import { staffInSchema, staffPatchSchema as staffPatchFields } from "@/lib/reservas-staff-schema";
import { blockFields, fromNotAfterUntil, settingsPatchSchema } from "@/lib/reservas-settings-schema";

import { readReservas } from "./read";

/**
 * Server Actions of Reservas (spec 043, T021). Zod on the server, a fresh 60 s
 * token per call; the API decides and its answer travels back as
 * `{ok:false,status,code,info}` — a 409 names the case (`slot_taken` with its
 * `first_fit`, `invalid_transition`, `live_reservations` with its `count`…), a
 * 412 is `stale`.
 *
 * Only the person of a client with the `reservas` module may call these; the
 * API answers 403 to anyone else, and the console says it first.
 *
 * Writes that create take the `idempotencyKey` the screen generated for that
 * submit (and keeps on a retry); writes that change a booking or the settings
 * take the `version` the screen read, sent as `If-Match`.
 *
 * Spec 086 (UI-3): without a session the answer is `401 session_expired`, so
 * the screen can send the person to sign in and back; without the module (or a
 * usable membership) it stays `403`, and the screen says Reservas is gone.
 */
const forbidden = { ok: false as const, status: 403, message: "forbidden" };
const sessionExpired = { ok: false as const, status: 401, message: "unauthenticated", code: "session_expired" };
type Denied = typeof forbidden | typeof sessionExpired;

async function reservasPrincipal(): Promise<ClientPrincipal | Denied> {
  const res = await resolvePrincipal();
  if (res.kind === "anonymous") return sessionExpired;
  if (res.kind !== "ok" || res.principal.kind !== "client") return forbidden;
  return res.principal.modules.includes("reservas") ? res.principal : forbidden;
}

function denied(p: ClientPrincipal | Denied): p is Denied {
  return "ok" in p;
}

/**
 * Spec 086 (R6, R7): the client's contacts belong to its Inbox. Searching them,
 * reading one or sending one picked with a booking needs Reservas **and** the
 * Inbox — Reservas alone must not become a way to read the Inbox's contacts.
 * The API answers 403 too; the console says it first.
 */
async function contactsPrincipal(): Promise<ClientPrincipal | Denied> {
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return principal.modules.includes("inbox") ? principal : forbidden;
}

/** A write that carries a contact picked: Reservas and the Inbox. Without one: Reservas, as always. */
function writerFor(customerId: string | undefined): Promise<ClientPrincipal | Denied> {
  return customerId ? contactsPrincipal() : reservasPrincipal();
}

const id = z.string().uuid();
const key = z.string().uuid();
const version = z.number().int().min(0);
const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);
const time = z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/);
const name = z.string().trim().min(1).max(120);
const phone = z
  .string()
  .trim()
  .max(32)
  .regex(/^\+?[0-9 ()-]{6,24}$/)
  .nullable();
/**
 * Spec 064 (requisito 3): a booking made by hand carries a phone with its
 * country prefix. The form says it first, and this is what holds: the action is
 * the console's last word before the API, which still takes none (the mobile
 * app of today sends it empty).
 */
const bookingPhone = z.string().trim().max(32).refine(validPhone);
const note = z.string().trim().max(500).nullable();
/** Spec 086 (contract §3): the contact picked in the client field; absent = none. */
const customerId = id.optional();
const party = z.number().int().min(1).max(1000);

// ── reads ────────────────────────────────────────────────────────────────

/**
 * Spec 082 (R1.1, R1.2): what the screen shows for a URL, read again. React
 * Query calls this on every re-read (after a write, on a `reservations.changed`
 * notice, every 45 s); it reads **exactly** what the page painted first,
 * through `readReservas`. `booking` is not part of it: the page's link opens a
 * panel once, a re-read never does. `date: null` is a URL without a date: the
 * business's today at the time of the re-read, not of the first paint.
 */
const screenSchema = z.object({
  tab: z.enum(["agenda", "waitlist", "settings"]),
  view: z.enum(["grid", "list"]),
  period: z.enum(["day", "week", "month"]),
  date: day.nullable(),
  staff: id.nullable(),
});
export async function reservasScreenAction(raw: unknown): Promise<ActionResult<ReservasInitial>> {
  const { staff, date, ...rest } = screenSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  const sp: SearchParams = { ...rest, ...(date ? { date } : {}), ...(staff ? { staff } : {}) };
  return run(() => readReservas(principal, sp, new Date().toISOString()));
}

const idSchema = z.object({ id });

export async function bookingDetailAction(raw: unknown): Promise<ActionResult<BookingDetail>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasBooking(p.id));
}

const serviceSlotsSchema = z.object({ date: day, service_id: id, staff_id: id.optional(), exclude: id.optional() });
export async function serviceSlotsAction(raw: unknown): Promise<ActionResult<ServicesSlots>> {
  const p = serviceSlotsSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasServiceSlots(p));
}

const capacitySlotsSchema = z.object({ date: day, party_size: party, walkin: z.boolean().optional(), exclude: id.optional() });
export async function capacitySlotsAction(raw: unknown): Promise<ActionResult<CapacitySlots>> {
  const p = capacitySlotsSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCapacitySlots(p));
}

export async function cancelPreviewAction(raw: unknown): Promise<ActionResult<CancelPreview>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCancelPreview(p.id));
}

// ── the client's contacts (spec 086, R6) ─────────────────────────────────

/** `GET /console/lite/contacts?q=` takes 2 to 80 characters. */
const contactsSearchSchema = z.object({ q: z.string().trim().min(2).max(80) });
export async function searchContactsAction(raw: unknown): Promise<ActionResult<ContactsPage>> {
  const p = contactsSearchSchema.parse(raw);
  const principal = await contactsPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).searchContacts(p.q));
}

/** One contact, for «Crear reserva» from the Inbox; 404 when it is not (or no longer) the client's. */
export async function getContactAction(raw: unknown): Promise<ActionResult<ContactSummary>> {
  const p = idSchema.parse(raw);
  const principal = await contactsPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).getContact(p.id));
}

// ── bookings ─────────────────────────────────────────────────────────────

const createSchema = z.object({
  date: day,
  time,
  staff_id: id.nullable().optional(),
  service_id: id.nullable().optional(),
  party_size: party.nullable().optional(),
  contact: z.object({ name, phone: bookingPhone, customer_id: customerId }),
  note: note.default(null),
  join_waitlist: z.boolean().default(false),
  notify: z.boolean().default(true),
  idempotencyKey: key,
});
export async function createBookingAction(raw: unknown): Promise<ActionResult<Booking>> {
  const { idempotencyKey, ...body } = createSchema.parse(raw);
  const principal = await writerFor(body.contact.customer_id);
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCreateBooking(body, idempotencyKey));
}

const moveSchema = z.object({
  id,
  version,
  date: day.optional(),
  time: time.optional(),
  staff_id: id.optional(),
  party_size: party.optional(),
  // Enmienda 2026-10-22: absent leaves the note as it is, `null` clears it.
  note: note.optional(),
  notify: z.boolean().default(true),
});
export async function moveBookingAction(raw: unknown): Promise<ActionResult<Booking>> {
  const { id: bookingId, version: v, ...body } = moveSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasMoveBooking(bookingId, body, v));
}

const cancelSchema = z.object({ id, version, notify: z.boolean().default(true), offer_slot: z.boolean().default(false) });
export async function cancelBookingAction(raw: unknown): Promise<ActionResult<CancelledBooking>> {
  const { id: bookingId, version: v, ...body } = cancelSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCancelBooking(bookingId, body, v));
}

const transitionSchema = z.object({
  id,
  version,
  action: z.enum(["confirm", "request_confirmation", "arrive", "noshow", "undo"]),
});
export async function bookingTransitionAction(raw: unknown): Promise<ActionResult<Booking>> {
  const p = transitionSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasTransition(p.id, p.action, p.version));
}

/** Spec 086 (contract §3): a walk-in may carry the contact picked and, optional, a real phone for it. */
const walkinSchema = z.object({
  party_size: party,
  name: name.nullable(),
  customer_id: customerId,
  phone: bookingPhone.optional(),
  idempotencyKey: key,
});
export async function walkinAction(raw: unknown): Promise<ActionResult<Booking>> {
  const { idempotencyKey, ...body } = walkinSchema.parse(raw);
  const principal = await writerFor(body.customer_id);
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasWalkin(body, idempotencyKey));
}

// ── blocks (Aforo) ───────────────────────────────────────────────────────

// Spec 097: the block's shape is shared with the partner's Negocio (`lib/reservas-settings-schema.ts`).
const blockSchema = blockFields.extend({ idempotencyKey: key }).refine(...fromNotAfterUntil);
export async function createBlockAction(raw: unknown): Promise<ActionResult<BlockCreated>> {
  const { idempotencyKey, ...body } = blockSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCreateBlock(body, idempotencyKey));
}

export async function removeBlockAction(raw: unknown): Promise<ActionResult<null>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasRemoveBlock(p.id));
}

// ── waitlist and offers ──────────────────────────────────────────────────

/**
 * Spec 064 (3.7): putting someone on the waitlist needs the phone, as booking
 * does — an offer of a slot only reaches them by WhatsApp. Someone who is there,
 * at the door of an Aforo business (`in_person`), is called by their name.
 */
const waitlistSchema = z.union([
  z
    .object({
      name,
      phone,
      party_size: party,
      date: day,
      time,
      in_person: z.boolean().default(false),
      customer_id: customerId,
      idempotencyKey: key,
    })
    .refine((v) => v.in_person || (v.phone !== null && validPhone(v.phone)), { path: ["phone"] }),
  z.object({
    name,
    phone: bookingPhone,
    service_id: id,
    staff_id: id.nullable(),
    date: day.nullable(),
    until: day.nullable(),
    customer_id: customerId,
    idempotencyKey: key,
  }),
]);
export async function addWaitlistAction(raw: unknown): Promise<ActionResult<WaitlistEntry>> {
  const { idempotencyKey, ...body } = waitlistSchema.parse(raw);
  const principal = await writerFor(body.customer_id);
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasAddWaitlist(body, idempotencyKey));
}

export async function removeWaitlistAction(raw: unknown): Promise<ActionResult<null>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasRemoveWaitlist(p.id));
}

export async function offerWaitlistAction(raw: unknown): Promise<ActionResult<SlotOffer>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasOfferWaitlist(p.id));
}

export async function stopOfferAction(raw: unknown): Promise<ActionResult<SlotOffer>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasStopOffer(p.id));
}

// ── settings, hours, team, services ──────────────────────────────────────

const settingsSchema = z.object({ version, patch: settingsPatchSchema });
export async function patchSettingsAction(raw: unknown): Promise<ActionResult<ReservasSettings>> {
  const p = settingsSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasPatchSettings(p.patch, p.version));
}

/**
 * Spec 056 (5.6): a value that breaks a rule of `lib/business-rules.ts` (the
 * API's, the ficha's) answers as the API would, `422 {code, field, day?}`, so the
 * screen says which value fails and why. A shape that is not the screen's (a
 * programming error) still throws.
 */
function refused(problem: RuleProblem): ActionResult<never> {
  return { ok: false, status: 422, message: "invalid", code: problem.code, info: { field: problem.field, ...(problem.day ? { day: problem.day } : {}) } };
}

const firstProblem = (...checks: (Checked<unknown> | null)[]): RuleProblem | null => {
  for (const c of checks) if (c && !c.ok) return c.problem;
  return null;
};

const shiftIn = z.object({ open: z.string(), close: z.string() }).strict();
const hoursPatchSchema = z
  .object({
    revision: version,
    days: z.record(z.enum(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]), z.array(shiftIn).max(50)),
  })
  .strict();
/** Spec 056 (5.1, 5.3): the ficha's week, only the touched days, with the revision read. */
export async function patchBusinessHoursAction(raw: unknown): Promise<ActionResult<Hours>> {
  const p = hoursPatchSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  const problem = firstProblem(...Object.entries(p.days).map(([day, shifts]) => checkDay(shifts ?? [], day)));
  if (problem) return refused(problem);
  return run(() => backendFor(principal).reservasPatchBusinessHours(p));
}

// Spec 097 (T016): the team's shape is shared with the partner's Negocio (`lib/reservas-staff-schema.ts`).
const staffSchema = staffInSchema.extend({ idempotencyKey: key });
export async function createStaffAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const { idempotencyKey, ...body } = staffSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCreateStaff(body, idempotencyKey));
}

const staffPatchSchema = staffPatchFields.extend({ id });
export async function updateStaffAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const { id: staffId, ...body } = staffPatchSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasUpdateStaff(staffId, body));
}

export async function archiveStaffAction(raw: unknown): Promise<ActionResult<null>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasArchiveStaff(p.id));
}

// ── each professional's calendar (§8, R12) ───────────────────────────────

/** «Ir a Google» for whoever is here now. The link to send is `staffCalendarLinkAction` (spec 097, 7.5). */
export async function connectStaffCalendarAction(raw: unknown): Promise<ActionResult<{ redirect_url: string }>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasConnectStaffCalendar(p.id));
}

/** Spec 097 (7.1, 7.5): the 7-day link to send to the professional; a new one voids the last. */
export async function staffCalendarLinkAction(raw: unknown): Promise<ActionResult<StaffCalendarShare>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasStaffCalendarLink(p.id));
}

export async function revokeStaffCalendarLinkAction(raw: unknown): Promise<ActionResult<null>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasRevokeStaffCalendarLink(p.id));
}

export async function refreshStaffCalendarAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasRefreshStaffCalendar(p.id));
}

export async function staffCalendarsAction(raw: unknown): Promise<ActionResult<{ calendars: StaffCalendarOption[] }>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasStaffCalendars(p.id));
}

/** `calendar_id: null` lets the calendar go. */
const staffCalendarSchema = z.object({ id, calendar_id: z.string().trim().min(1).max(255).nullable() });
export async function staffCalendarAction(raw: unknown): Promise<ActionResult<StaffMember>> {
  const p = staffCalendarSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasSetStaffCalendar(p.id, p.calendar_id));
}

// ── the all-bookings calendar (spec 100) ─────────────────────────────────
// One per client, so no id travels: the API takes the client from the person.

/** «Ir a Google» for whoever is here now (4.5); Google sends them back with `calendar_return=center`. */
export async function connectCenterCalendarAction(): Promise<ActionResult<{ redirect_url: string }>> {
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasConnectCenterCalendar());
}

/** «Copiar enlace», «Copiar de nuevo» (4.1 to 4.3): 7 days, one use; the last one stops working. */
export async function centerCalendarLinkAction(): Promise<ActionResult<StaffCalendarShare>> {
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCenterCalendarLink());
}

export async function revokeCenterCalendarLinkAction(): Promise<ActionResult<null>> {
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasRevokeCenterCalendarLink());
}

export async function refreshCenterCalendarAction(): Promise<ActionResult<CenterCalendar>> {
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasRefreshCenterCalendar());
}

/** The account's calendars one can write to, each with the professional that uses it (6.1). */
export async function centerCalendarsAction(): Promise<ActionResult<{ items: StaffCalendarOption[] }>> {
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasCenterCalendars());
}

/** Choose or change it (6.5); `calendar_id: null` disconnects it (7.1). */
const centerCalendarSchema = z.object({ calendar_id: z.string().trim().min(1).max(255).nullable() });
export async function centerCalendarAction(raw: unknown): Promise<ActionResult<CenterCalendar>> {
  const p = centerCalendarSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasSetCenterCalendar(p.calendar_id));
}

const price = z
  .object({ kind: z.enum(["none", "free", "amount"]), amount_minor: z.number().int().optional() })
  .strict();
const serviceSchema = z.object({
  name,
  duration_minutes: z.number().int(),
  price,
  price_currency: z.string().regex(/^[A-Z]{3}$/).optional(),
  category: z.string().nullable().optional(),
  staff_ids: z.array(id).max(200).nullable(),
  idempotencyKey: key,
});
/** Spec 056 (5.2): the ficha's rules — 5 to 480 minutes in steps of 5, an amount up to 10¹², a category of 40. */
function serviceProblem(body: { duration_minutes?: number; price?: z.infer<typeof price>; category?: string | null }): RuleProblem | null {
  return firstProblem(
    body.duration_minutes === undefined ? null : checkDuration(body.duration_minutes),
    body.price === undefined ? null : checkPrice(body.price.kind, body.price.amount_minor),
    body.category == null ? null : checkCategory(body.category),
  );
}

export async function createServiceAction(raw: unknown): Promise<ActionResult<ReservasService>> {
  const { idempotencyKey, ...body } = serviceSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  const problem = serviceProblem(body);
  if (problem) return refused(problem);
  return run(() => backendFor(principal).reservasCreateService(body, idempotencyKey));
}

/** Only what changed (5.3); never the name: Reservas does not rename (5.4). */
const servicePatchSchema = z
  .object({
    id,
    duration_minutes: z.number().int().optional(),
    price: price.optional(),
    price_currency: z.string().regex(/^[A-Z]{3}$/).optional(),
    category: z.string().nullable().optional(),
    staff_ids: z.array(id).max(200).nullable().optional(),
    position: z.number().int().min(0).optional(),
  })
  .strict();
export async function updateServiceAction(raw: unknown): Promise<ActionResult<ReservasService>> {
  const { id: serviceId, ...body } = servicePatchSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  const problem = serviceProblem(body);
  if (problem) return refused(problem);
  return run(() => backendFor(principal).reservasUpdateService(serviceId, body));
}

export async function archiveServiceAction(raw: unknown): Promise<ActionResult<null>> {
  const p = idSchema.parse(raw);
  const principal = await reservasPrincipal();
  if (denied(principal)) return principal;
  return run(() => backendFor(principal).reservasArchiveService(p.id));
}

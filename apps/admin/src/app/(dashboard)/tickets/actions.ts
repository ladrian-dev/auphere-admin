"use server";

/**
 * Spec 087 (T037, T058) — the panel's ticket writes. Each one needs `operate`
 * (admin and qa_operator) and names the operator to the API. The calls run with
 * the service token, so a ref or an id is checked here before it becomes part
 * of a backend path, and only the contract's fields travel.
 */

import { revalidatePath } from "next/cache";

import { BackendError, backend } from "@/lib/backend";
import type { AdminTicketCreate, AdminTicketPatch } from "@/lib/backend";
import { requireOperator } from "@/lib/session";
import {
  BODY_MAX,
  LABEL_MAX,
  LABELS_MAX,
  MAX_IMAGES,
  TICKET_KINDS,
  TICKET_PRIORITIES,
  TITLE_MAX,
  isTicketRef,
  isUuid,
} from "@/lib/tickets";

export type TicketActionResult<T> = { ok: true; data: T } | { ok: false; error: string };

const STATUSES = new Set([
  "new",
  "in_progress",
  "blocked",
  "waiting_on_partner",
  "resolved",
  "closed",
  "under_review",
  "planned",
  "shipped",
  "declined",
]);
const DATE = /^\d{4}-\d{2}-\d{2}$/;

const fail = (error: string): { ok: false; error: string } => ({ ok: false, error });

/** The API's refusal, in words the team reads. */
function explain(e: unknown): { ok: false; error: string } {
  if (e instanceof BackendError) {
    const detail = (e.body as { detail?: unknown } | null)?.detail;
    const code = typeof detail === "string" ? detail : "";
    if (e.status === 403) return fail("Tu rol no puede cambiar los tickets.");
    if (e.status === 404) return fail("Ese ticket ya no existe.");
    if (code === "ticket_hidden") return fail("El partner no ve este ticket: no se le puede responder.");
    if (code === "upload_not_available") return fail("Una de las imágenes ya no está disponible: quítala y vuelve a pegarla.");
    if (code.startsWith("invalid transition")) return fail("Ese cambio no se puede hacer desde el estado actual.");
    if (code.startsWith("invalid shipped_url")) return fail("El enlace solo vale para una idea «Disponible», y con https://.");
    if (code.startsWith("invalid labels")) return fail(`Las etiquetas: hasta ${LABELS_MAX}, de ${LABEL_MAX} caracteres como mucho.`);
    if (code.startsWith("invalid assignee")) return fail("Esa persona ya no puede llevar tickets.");
    if (code.startsWith("invalid partner")) return fail("Ese partner ya no existe.");
    if (e.status === 422) return fail("La API no aceptó los datos. Revisa los campos.");
    return fail("La API no respondió. Vuelve a intentarlo en un momento.");
  }
  return fail("No se pudo completar. Vuelve a intentarlo en un momento.");
}

function cleanPatch(input: AdminTicketPatch): AdminTicketPatch | string {
  const out: AdminTicketPatch = {};
  if (input.status !== undefined) {
    if (!STATUSES.has(input.status)) return "Estado desconocido.";
    out.status = input.status;
  }
  if (input.priority !== undefined) {
    if (!(TICKET_PRIORITIES as readonly string[]).includes(input.priority)) return "Prioridad desconocida.";
    out.priority = input.priority;
  }
  if (input.assignee_operator_id !== undefined) {
    if (input.assignee_operator_id !== null && !isUuid(input.assignee_operator_id)) return "Persona desconocida.";
    out.assignee_operator_id = input.assignee_operator_id;
  }
  if (input.labels !== undefined) {
    if (!Array.isArray(input.labels) || input.labels.length > LABELS_MAX) return `Hasta ${LABELS_MAX} etiquetas.`;
    const labels = input.labels.map((l) => String(l).trim().toLowerCase()).filter(Boolean);
    if (labels.some((l) => l.length > LABEL_MAX)) return `Una etiqueta tiene ${LABEL_MAX} caracteres como mucho.`;
    out.labels = [...new Set(labels)];
  }
  if (input.due_on !== undefined) {
    if (input.due_on !== null && !DATE.test(input.due_on)) return "Fecha no válida.";
    out.due_on = input.due_on;
  }
  if (input.shipped_url !== undefined) {
    if (input.shipped_url !== null) {
      let url: URL;
      try {
        url = new URL(input.shipped_url);
      } catch {
        return "Tiene que empezar por https://";
      }
      if (url.protocol !== "https:") return "Tiene que empezar por https://";
    }
    out.shipped_url = input.shipped_url;
  }
  if (input.partner_visible !== undefined) {
    // One way only (9.4): a visible ticket is never hidden again.
    if (input.partner_visible !== true) return "Un ticket visible no se vuelve a ocultar.";
    out.partner_visible = true;
  }
  return Object.keys(out).length > 0 ? out : "Nada que cambiar.";
}

/** One or more properties of a ticket: status, priority, person, labels, due date, link, visibility. */
export async function patchTicketAction(ticketRef: string, changes: AdminTicketPatch): Promise<TicketActionResult<null>> {
  const operator = await requireOperator("operate");
  if (!isTicketRef(ticketRef)) return fail("Ticket desconocido.");
  const clean = cleanPatch(changes ?? {});
  if (typeof clean === "string") return fail(clean);
  try {
    await backend.patchTicket(ticketRef, clean, operator.id);
  } catch (e) {
    return explain(e);
  }
  revalidatePath("/tickets");
  revalidatePath(`/tickets/${ticketRef}`);
  return { ok: true, data: null };
}

/** A public reply, signed «{first name} de Auphere» before the partner (8.6). */
export async function replyTicketAction(ticketRef: string, body: string, uploadIds: string[]): Promise<TicketActionResult<null>> {
  const operator = await requireOperator("operate");
  if (!isTicketRef(ticketRef)) return fail("Ticket desconocido.");
  const text = typeof body === "string" ? body.trim() : "";
  if (!text) return fail("Escribe la respuesta.");
  if (text.length > BODY_MAX) return fail(`La respuesta tiene ${BODY_MAX} caracteres como mucho.`);
  const ids = Array.isArray(uploadIds) ? uploadIds : [];
  if (ids.length > MAX_IMAGES) return fail(`Hasta ${MAX_IMAGES} imágenes por respuesta.`);
  if (!ids.every(isUuid)) return fail("Una de las imágenes no es válida: quítala y vuelve a pegarla.");
  try {
    await backend.replyTicket(ticketRef, text, ids, operator.id);
  } catch (e) {
    return explain(e);
  }
  revalidatePath("/tickets");
  revalidatePath(`/tickets/${ticketRef}`);
  return { ok: true, data: null };
}

/** An internal note: text only, never seen by the partner. */
export async function addTicketNoteAction(ticketRef: string, body: string): Promise<TicketActionResult<null>> {
  const operator = await requireOperator("operate");
  if (!isTicketRef(ticketRef)) return fail("Ticket desconocido.");
  const text = typeof body === "string" ? body.trim() : "";
  if (!text) return fail("Escribe la nota.");
  if (text.length > BODY_MAX) return fail(`La nota tiene ${BODY_MAX} caracteres como mucho.`);
  try {
    await backend.addTicketNote(ticketRef, text, operator.id);
  } catch (e) {
    return explain(e);
  }
  revalidatePath(`/tickets/${ticketRef}`);
  return { ok: true, data: null };
}

/** «Nuevo ticket»: internal without a partner, or opened for one (historia 6). */
export async function createTicketAction(input: AdminTicketCreate): Promise<TicketActionResult<{ ticket_ref: string }>> {
  const operator = await requireOperator("operate");
  if (!input || !(TICKET_KINDS as readonly string[]).includes(input.kind)) return fail("Elige el tipo.");
  const title = typeof input.title === "string" ? input.title.trim() : "";
  const body = typeof input.body === "string" ? input.body.trim() : "";
  if (!title || title.length > TITLE_MAX) return fail(`El título va de 1 a ${TITLE_MAX} caracteres.`);
  if (!body || body.length > BODY_MAX) return fail(`La descripción va de 1 a ${BODY_MAX} caracteres.`);
  if (input.partner_id !== undefined && !isUuid(input.partner_id)) return fail("Partner desconocido.");
  if (input.assignee_operator_id !== undefined && !isUuid(input.assignee_operator_id)) return fail("Persona desconocida.");
  if (input.due_on !== undefined && !DATE.test(input.due_on)) return fail("Fecha no válida.");
  const visible = input.partner_visible === true;
  // 9.2: without a partner the ticket is internal, always.
  if (visible && !input.partner_id) return fail("Elige un partner para poder mostrárselo.");
  const clean: AdminTicketCreate = { kind: input.kind, title, body, partner_visible: visible };
  if (input.partner_id) clean.partner_id = input.partner_id;
  if (input.assignee_operator_id) clean.assignee_operator_id = input.assignee_operator_id;
  if (input.due_on) clean.due_on = input.due_on;
  let created: { ticket_ref: string } | null;
  try {
    created = await backend.createTicket(clean, operator.id);
  } catch (e) {
    return explain(e);
  }
  if (!created || !isTicketRef(created.ticket_ref)) return fail("La API no devolvió el ticket.");
  revalidatePath("/tickets");
  revalidatePath("/", "layout");
  return { ok: true, data: { ticket_ref: created.ticket_ref } };
}

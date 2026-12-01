"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";

import { run, type ActionResult } from "@/lib/actions";
import { backendFor } from "@/lib/backend";
import type {
  TicketDetail,
  TicketList,
  TicketOpened,
  TicketTimelineItem,
} from "@/lib/backend/support";
import { can, requirePartnerPrincipal } from "@/lib/principal";

/**
 * Soporte desde la pantalla (spec 087, historias 1 y 3).
 *
 * `partner:read`, que tienen los cinco roles: abrir un ticket no cambia nada
 * del partner, y negarlo por rol dejaría sin voz justo a quien topa con algo.
 * Las personas de un cliente no llegan aquí (`requirePartnerPrincipal`, D3).
 *
 * Los límites se repiten aquí **además** de en la API para no perder lo
 * escrito por un 422: la API sigue siendo quien decide.
 */
const TITLE_MAX = 120;
const BODY_MAX = 5000;

const context = z
  .object({
    path: z.string().max(300).nullish(),
    shell: z.enum(["v1", "v2"]).nullish(),
    build: z.string().max(40).nullish(),
    browser: z.string().max(120).nullish(),
    viewport: z.string().max(20).nullish(),
    language: z.string().max(16).nullish(),
    timezone: z.string().max(64).nullish(),
    client_ref: z.string().max(255).nullish(),
    failed_request_ids: z.array(z.string().min(1).max(64)).max(5).optional(),
  })
  .strict();

const openSchema = z
  .object({
    kind: z.enum(["bug", "idea", "question"]),
    title: z.string().trim().min(1).max(TITLE_MAX),
    body: z.string().trim().min(1).max(BODY_MAX),
    impact: z.enum(["blocking", "not_blocking"]).nullable(),
    client_ref: z.string().min(1).max(255).nullable(),
    upload_ids: z.array(z.string().uuid()).max(5),
    related_ref: z.string().min(1).max(32).nullable(),
    context,
  })
  .strict();

const replySchema = z.object({
  ref: z.string().min(1).max(32),
  body: z.string().trim().min(1).max(BODY_MAX),
  upload_ids: z.array(z.string().uuid()).max(5),
});

const refSchema = z.object({ ref: z.string().min(1).max(32) });
const transitionSchema = z.object({ ref: z.string().min(1).max(32), action: z.enum(["resolve", "close", "reopen"]) });
const listSchema = z.object({ state: z.enum(["open", "resolved"]), q: z.string().max(120).optional() });

const forbidden = { ok: false, status: 403, message: "forbidden" } as const;

async function reader() {
  const principal = await requirePartnerPrincipal();
  return can(principal.role, "partner:read") ? principal : null;
}

function refresh(ref?: string): void {
  revalidatePath("/soporte");
  if (ref) revalidatePath(`/soporte/${ref}`);
}

export async function openTicketAction(raw: unknown): Promise<ActionResult<TicketOpened>> {
  const body = openSchema.parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  const res = await run(() => backendFor(principal).openTicket(body));
  if (res.ok) refresh();
  return res;
}

export async function discardUploadAction(raw: unknown): Promise<ActionResult<null>> {
  const { id } = z.object({ id: z.string().uuid() }).parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  return run(() => backendFor(principal).discardUpload(id));
}

/** Los clientes que puede elegir en «Cliente afectado». Sin `clients:read`
 *  (facturación) la lista va vacía y el campo no se pinta: la ausencia se diseña. */
export async function supportClientsAction(): Promise<ActionResult<{ ref: string; name: string }[]>> {
  const principal = await reader();
  if (!principal) return forbidden;
  if (!can(principal.role, "clients:read")) return { ok: true, data: [] };
  return run(async () => {
    const page = await backendFor(principal).listClients({ limit: 200, sort: "name", order: "asc" });
    return page.items
      .filter((c) => c.status !== "archived")
      .map((c) => ({ ref: c.external_client_ref, name: c.name }));
  });
}

export async function listTicketsAction(raw: unknown): Promise<ActionResult<TicketList>> {
  const filters = listSchema.parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  return run(() => backendFor(principal).listTickets(filters));
}

export async function getTicketAction(raw: unknown): Promise<ActionResult<TicketDetail>> {
  const { ref } = refSchema.parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  return run(() => backendFor(principal).getTicket(ref));
}

export async function replyTicketAction(raw: unknown): Promise<ActionResult<TicketTimelineItem>> {
  const { ref, ...body } = replySchema.parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  const res = await run(() => backendFor(principal).replyTicket(ref, body));
  if (res.ok) refresh(ref);
  return res;
}

export async function transitionTicketAction(raw: unknown): Promise<ActionResult<TicketDetail>> {
  const { ref, action } = transitionSchema.parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  const res = await run(() => backendFor(principal).transitionTicket(ref, action));
  if (res.ok) refresh(ref);
  return res;
}

export async function markTicketReadAction(raw: unknown): Promise<ActionResult<null>> {
  const { ref } = refSchema.parse(raw);
  const principal = await reader();
  if (!principal) return forbidden;
  return run(() => backendFor(principal).markTicketRead(ref));
}

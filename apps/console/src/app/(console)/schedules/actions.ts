"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";

import { run, type ActionResult } from "@/lib/actions";
import { backendFor } from "@/lib/backend";
import type {
  RunQueued,
  Schedule,
  SchedulePreview,
  ScheduleRunPage,
} from "@/lib/backend/schedules-types";
import { can, requirePartnerPrincipal } from "@/lib/principal";

/**
 * Las rutinas, desde la pantalla (spec 082, T021 y T030).
 *
 * Los límites de nombre e instrucción se escriben aquí **además** de en la
 * API. No es desconfianza: un 422 del servidor llega cuando ya se perdió lo
 * escrito, y el contador de la caja de texto necesita el mismo número para no
 * contradecir a quien dice que no.
 *
 * Lo que **no** está es tan importante como lo que está: no hay borrar. Una
 * rutina se archiva y vuelve, que es la regla de la casa (constitución §IV).
 */
const NAME_MAX = 60;
const INSTRUCTION_MAX = 2000;

const when = {
  cadence: z.enum(["daily", "weekly", "monthly", "once"]),
  local_time: z.string().regex(/^\d{2}:\d{2}$/),
  // Lunes 0, como la API. JavaScript cuenta desde el domingo y la pantalla lo
  // traduce: aquí ya viaja en el idioma del servidor.
  weekdays: z.array(z.number().int().min(0).max(6)).max(7).nullish(),
  day_of_month: z.number().int().min(1).max(28).nullish(),
  run_date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/).nullish(),
};

const createSchema = z.object({
  ref: z.string().min(1).max(255),
  agent_id: z.string().uuid(),
  name: z.string().trim().min(1).max(NAME_MAX),
  instruction: z.string().trim().min(1).max(INSTRUCTION_MAX),
  email: z.boolean().optional(),
  ...when,
});

const patchSchema = z.object({
  ref: z.string().min(1).max(255),
  id: z.string().uuid(),
  name: z.string().trim().min(1).max(NAME_MAX).optional(),
  instruction: z.string().trim().min(1).max(INSTRUCTION_MAX).optional(),
  email: z.boolean().optional(),
  cadence: when.cadence.optional(),
  local_time: when.local_time.optional(),
  weekdays: when.weekdays,
  day_of_month: when.day_of_month,
  run_date: when.run_date,
});

const previewSchema = z.object({ ref: z.string().min(1).max(255), ...when });
const oneSchema = z.object({ ref: z.string().min(1).max(255), id: z.string().uuid() });
const trySchema = z.object({
  ref: z.string().min(1).max(255),
  agent_id: z.string().uuid(),
  instruction: z.string().trim().min(1).max(INSTRUCTION_MAX),
});

async function writer(): Promise<
  { ok: true; principal: Awaited<ReturnType<typeof requirePartnerPrincipal>> } | { ok: false }
> {
  const principal = await requirePartnerPrincipal();
  return can(principal.role, "schedules:write") ? { ok: true, principal } : { ok: false };
}

const forbidden = { ok: false, status: 403, message: "forbidden" } as const;

/** La lista entera: el alta, la pausa y las demás mueven las cuentas de arriba. */
function refresh(): void {
  revalidatePath("/schedules");
}

export async function createScheduleAction(raw: unknown): Promise<ActionResult<Schedule>> {
  const { ref, ...body } = createSchema.parse(raw);
  const who = await writer();
  if (!who.ok) return forbidden;
  const res = await run(() => backendFor(who.principal).createSchedule(ref, body));
  if (res.ok) refresh();
  return res;
}

export async function patchScheduleAction(raw: unknown): Promise<ActionResult<Schedule>> {
  const { ref, id, ...body } = patchSchema.parse(raw);
  const who = await writer();
  if (!who.ok) return forbidden;
  const res = await run(() => backendFor(who.principal).patchSchedule(ref, id, body));
  if (res.ok) refresh();
  return res;
}

/** Las próximas ejecuciones antes de guardar. No escribe nada, así que basta
 *  con poder leer: se enseña mientras se escribe el alta. */
export async function previewScheduleAction(raw: unknown): Promise<ActionResult<SchedulePreview>> {
  const { ref, ...body } = previewSchema.parse(raw);
  const principal = await requirePartnerPrincipal();
  if (!can(principal.role, "schedules:read")) return forbidden;
  return run(() => backendFor(principal).previewSchedule(ref, body));
}

export async function pauseScheduleAction(raw: unknown): Promise<ActionResult<Schedule>> {
  return transition(raw, "pauseSchedule");
}

export async function resumeScheduleAction(raw: unknown): Promise<ActionResult<Schedule>> {
  return transition(raw, "resumeSchedule");
}

export async function archiveScheduleAction(raw: unknown): Promise<ActionResult<Schedule>> {
  return transition(raw, "archiveSchedule");
}

export async function restoreScheduleAction(raw: unknown): Promise<ActionResult<Schedule>> {
  return transition(raw, "restoreSchedule");
}

async function transition(
  raw: unknown,
  method: "pauseSchedule" | "resumeSchedule" | "archiveSchedule" | "restoreSchedule",
): Promise<ActionResult<Schedule>> {
  const { ref, id } = oneSchema.parse(raw);
  const who = await writer();
  if (!who.ok) return forbidden;
  const res = await run(() => backendFor(who.principal)[method](ref, id));
  if (res.ok) {
    refresh();
    revalidatePath(`/schedules/${encodeURIComponent(id)}`);
  }
  return res;
}

/** «Ejecutar ahora»: la misma rutina, fuera de su hora. Deja su ejecución en
 *  el hilo como cualquier otra, con `trigger: "manual"`. */
export async function runScheduleAction(raw: unknown): Promise<ActionResult<RunQueued>> {
  const { ref, id } = oneSchema.parse(raw);
  const who = await writer();
  if (!who.ok) return forbidden;
  const res = await run(() => backendFor(who.principal).runSchedule(ref, id));
  if (res.ok) revalidatePath(`/schedules/${encodeURIComponent(id)}`);
  return res;
}

/** «Probar ahora», antes de que exista la rutina: se ejecuta y se contesta,
 *  sin guardar nada. Cuesta lo mismo, así que se cobra igual. */
export async function tryScheduleAction(raw: unknown): Promise<ActionResult<RunQueued>> {
  const { ref, agent_id: agentId, instruction } = trySchema.parse(raw);
  const who = await writer();
  if (!who.ok) return forbidden;
  return run(() => backendFor(who.principal).trySchedule(ref, agentId, instruction));
}

/** El hilo, página a página, desde el cliente (el botón «Ver más»). */
export async function listRunsAction(raw: unknown): Promise<ActionResult<ScheduleRunPage>> {
  const { ref, id, cursor } = oneSchema.extend({ cursor: z.string().optional() }).parse(raw);
  const principal = await requirePartnerPrincipal();
  if (!can(principal.role, "schedules:read")) return forbidden;
  return run(() => backendFor(principal).listRuns(ref, id, { cursor }));
}

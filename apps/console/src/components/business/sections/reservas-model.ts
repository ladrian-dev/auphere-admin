import { addDays, localClock } from "@/components/reservas/model/dates";
import type { ReservasBlock, ReservasSettings, StaffMember } from "@/lib/backend/reservas";

/** What an action answers (`lib/actions.ts`), as the page and the browser see it. */
type Answer<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; message?: string; code?: string | null; info?: unknown; requestId?: string | null };

/**
 * Spec 097 (requisitos 1.1, 1.2 y 5.3): how Reservas stands for this client,
 * as Negocio shows it. `GET …/reservas/settings` says it — the partner cannot
 * read Acceso (it needs `client_access:manage`):
 *
 * - 200: on, with its mode → Equipo (Servicios only) and Reservas;
 * - 409 `not_configured`: off → neither, and a notice of where it is turned on;
 * - anything else: it could not be read → both say so and let retry.
 *
 * The team comes only in Servicios and the blocks only in Aforo; `null` there
 * means that read failed, and only its piece says so.
 */
export type ReservasRead =
  | { state: "services"; settings: ReservasSettings; staff: StaffMember[] | null }
  | { state: "capacity"; settings: ReservasSettings; blocks: ReservasBlock[] | null }
  | { state: "off" }
  | { state: "error" };

export function reservasReadOf(r: {
  settings: Answer<ReservasSettings>;
  staff?: Answer<{ items: StaffMember[] }> | null;
  blocks?: Answer<{ items: ReservasBlock[] }> | null;
}): ReservasRead {
  const { settings } = r;
  if (!settings.ok) return settings.status === 409 && settings.code === "not_configured" ? { state: "off" } : { state: "error" };
  if (settings.data.mode === "services") {
    return { state: "services", settings: settings.data, staff: r.staff?.ok ? r.staff.data.items : null };
  }
  return { state: "capacity", settings: settings.data, blocks: r.blocks?.ok ? r.blocks.data.items : null };
}

/**
 * The blocks Negocio reads: from the business's today, 62 days (both ends
 * included) — the most the partner's API serves at once (`(to − from) < 62`).
 * The client's console reads 90; past the 62nd day the partner sees them in
 * the client's console, or when that day comes nearer.
 */
export const BLOCKS_AHEAD_DAYS = 61;

export function blocksRange(settings: Pick<ReservasSettings, "timezone">, now: Date): { from: string; to: string } {
  const today = localClock(now, settings.timezone).date;
  return { from: today, to: addDays(today, BLOCKS_AHEAD_DAYS) };
}

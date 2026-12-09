import "server-only";

import { blocksRange, reservasReadOf, type ReservasRead } from "@/components/business/sections/reservas-model";
import { run } from "@/lib/actions";
import type { reservasPartnerApi } from "@/lib/backend/reservas-partner";

/**
 * Spec 097 (T025): what Negocio shows of Reservas, read the same way by the
 * page and by «Reintentar» or a reload (`partnerReservasAction`). The settings
 * and the team in parallel — the team's 409 in Aforo is ignored —, then the
 * blocks, only in Aforo: their range starts on the business's today, which
 * comes with the settings.
 */
export async function readPartnerReservas(api: ReturnType<typeof reservasPartnerApi>, ref: string, now = new Date()): Promise<ReservasRead> {
  const [settings, staff] = await Promise.all([run(() => api.partnerSettings(ref)), run(() => api.partnerStaff(ref))]);
  if (!settings.ok || settings.data.mode !== "capacity") return reservasReadOf({ settings, staff });
  const range = blocksRange(settings.data, now);
  const blocks = await run(() => api.partnerBlocks(ref, range.from, range.to));
  return reservasReadOf({ settings, blocks });
}

import { z } from "zod";

import { WEEKDAYS } from "@/lib/backend/reservas";

/**
 * Spec 097 (T016; requisito 1.4): the shape of a person of the team, the same
 * for the client's console (`app/(console)/reservas/actions.ts`) and for the
 * partner's Negocio (`clients/[ref]/business/reservas-actions.ts`). One copy,
 * so the two doors cannot drift apart; the API checks it again and decides.
 *
 * A name of 1 to 120, an optional e-mail (RFC 5321, 254) and a week with up to
 * two ranges a day that do not overlap; `hours: null` is the business's.
 */
const time = z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/);
const range = z
  .object({ from: time, to: time })
  .refine((r) => r.from < r.to, { message: "from must be before to" });
const dayHours = z
  .array(range)
  .max(2)
  .refine((rs) => rs.length < 2 || rs[0]!.to <= rs[1]!.from, { message: "ranges overlap" });
export const weekHoursSchema = z.object(
  Object.fromEntries(WEEKDAYS.map((d) => [d, dayHours])) as Record<(typeof WEEKDAYS)[number], typeof dayHours>,
);

const name = z.string().trim().min(1).max(120);
const email = z.string().trim().email().max(254).nullable();

/** `POST …/staff`. */
export const staffInSchema = z.object({ name, email, hours: weekHoursSchema.nullable() });

/** `PATCH …/staff/{id}`: only what changes. */
export const staffPatchSchema = z.object({
  name: name.optional(),
  email: email.optional(),
  hours: weekHoursSchema.nullable().optional(),
  position: z.number().int().min(0).optional(),
});

import { z } from "zod";

/**
 * Spec 097 (requisitos 1.4 y 4.1): the shapes of a change to the settings of
 * Reservas and of a block, the same for the client's console
 * (`app/(console)/reservas/actions.ts`) and the partner's Negocio
 * (`app/(console)/clients/[ref]/business/reservas-actions.ts`). Only the
 * shape: the ranges are the API's, which answers 422 with the field.
 *
 * `.strict()` everywhere: `mode` and `capacity_kind` are not part of a change
 * (they stay in Acceso, 1.5), and an unknown key throws instead of leaving.
 */

const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);
const time = z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/);

const shift = z.object({ name: z.string().trim().min(1).max(40), from: time, to: time });
const scheduleSchema = z.union([
  z.object({
    model: z.literal("shifts"),
    step_minutes: z.union([z.literal(15), z.literal(30), z.literal(60), z.literal(90), z.literal(120)]),
    shifts: z.array(shift).min(1).max(6),
  }),
  z.object({
    model: z.literal("slots"),
    step_minutes: z.union([z.literal(15), z.literal(30), z.literal(60), z.literal(90), z.literal(120)]),
    from: time,
    to: time,
  }),
]);
export const settingsPatchSchema = z
  .object({
    waitlist: z
      .object({
        enabled: z.boolean().optional(),
        lead_minutes: z.union([z.literal(60), z.literal(120), z.literal(240), z.literal(1440)]).optional(),
      })
      .strict()
      .optional(),
    agent: z
      .object({
        // Spec 064 (1.2): the seven values the API takes; 0 is «sin antelación».
        min_notice_minutes: z
          .union([z.literal(0), z.literal(15), z.literal(30), z.literal(60), z.literal(120), z.literal(240), z.literal(1440)])
          .optional(),
        max_days_ahead: z.number().int().min(1).max(365).optional(),
      })
      .strict()
      .optional(),
    confirmation: z
      .object({ enabled: z.boolean().optional(), when: z.enum(["24h", "same_day_12", "3h"]).optional() })
      .strict()
      .optional(),
    reminder_enabled: z.boolean().optional(),
    release_unconfirmed: z.boolean().optional(),
    // Spec 091 (5.1): los dos avisos y la franja sin avisos. Los márgenes los
    // comprueba la API (422 con su `field`); aquí solo la forma.
    notices: z
      .object({
        first: z.object({ enabled: z.boolean().optional(), hours: z.number().int().optional() }).strict().optional(),
        second: z.object({ enabled: z.boolean().optional(), hours: z.number().int().optional() }).strict().optional(),
        quiet: z.object({ from: z.number().int().optional(), until: z.number().int().optional() }).strict().optional(),
      })
      .strict()
      .optional(),
    slot_step_minutes: z.union([z.literal(15), z.literal(30), z.literal(60)]).optional(),
    capacity: z
      .object({
        seats: z.number().int().min(1).max(10000).optional(),
        stay_minutes: z
          .number()
          .int()
          .min(30)
          .max(480)
          .refine((m) => m % 15 === 0)
          .optional(),
        max_party: z.number().int().min(1).optional(),
        walkin_hold: z.number().int().min(0).optional(),
        schedule: scheduleSchema.optional(),
      })
      .strict()
      .optional(),
  })
  .strict();

/** A block of Aforo: a day, from–until as arrival times (the last included) and a reason. */
export const blockFields = z.object({ date: day, from: time, until: time, label: z.string().trim().min(1).max(120) });
/** `.refine(...fromNotAfterUntil)` on whatever extends `blockFields`. */
export const fromNotAfterUntil = [(b: { from: string; until: string }) => b.from <= b.until, { message: "from must not be after until" }] as const;

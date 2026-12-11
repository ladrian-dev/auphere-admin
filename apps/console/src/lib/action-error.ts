import type { MessageKey } from "@/i18n/messages";
import { recordFailedRequest } from "@/lib/failed-requests";

/** Any failed action. Its `message` is accepted and never read. */
type Failed = { ok: false; status: number; message?: string; code?: string | null; requestId?: string | null };
type T = (key: MessageKey, vars?: Record<string, string | number>) => string;

/**
 * Codes whose sentence the console writes, whatever the status (spec 047,
 * amendment of 2026-10-30; `contracts/console-api.md` §11). They reach the
 * screens of before that still use this function: the draft save bar
 * (`structured_agent`) and the old ways of starting an agent from a template
 * (`seed_template_retired`).
 */
const WORDED: Readonly<Record<string, MessageKey>> = {
  structured_agent: "common.error.structured_agent",
  seed_template_retired: "common.error.seed_template_retired",
  facts_unavailable: "common.error.facts_unavailable",
  // Spec 063 (4.4): «Desde una plantilla» que no dio borrador.
  draft_invalid: "builder.new.error.draft_invalid",
  gate_blocked: "common.error.gate_blocked",
  spec_invalid: "common.error.spec_invalid",
  tool_in_use: "common.error.tool_in_use",
  connect_from_reservas: "common.error.connect_from_reservas",
};

/** A refusal the console has no sentence for, by its status. */
const BY_STATUS: Readonly<Record<number, MessageKey>> = {
  400: "common.error.invalid",
  401: "common.forbidden",
  403: "common.forbidden",
  404: "common.error.gone",
  409: "common.error.conflict",
  410: "common.error.gone",
  412: "common.error.stale",
  413: "common.error.tooLarge",
  422: "common.error.invalid",
  429: "common.error.slowDown",
};

/**
 * What to tell a person when a server action fails. A code the console has
 * words for wins; otherwise the status says what kind of refusal it was, and
 * anything else (our fault, no answer) says "try again".
 *
 * ``message`` is never shown (bug mensaje-del-servidor-en-pantalla,
 * 2026-12-09). It is the API's ``detail``: a sentence for developers, in
 * English, good for a log (`ActionResult`). It used to pass through on a plain
 * 4xx, and some 43 screens showed it to partners. A screen with a better
 * sentence for its own case says it before calling this.
 */
export function actionErrorText(res: Failed, t: T): string {
  // Spec 087 (R15): the one place failed actions are read, so the place a
  // ticket learns which requests failed in this tab.
  if (res.requestId) recordFailedRequest(res.requestId);
  const worded = res.code ? WORDED[res.code] : undefined;
  if (worded) return t(worded);
  return t(BY_STATUS[res.status] ?? "common.error.backend");
}

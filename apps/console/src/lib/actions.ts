import "server-only";

import { unstable_rethrow } from "next/navigation";

import { BackendError } from "./backend";
import { logRequestError } from "./request-error-log";

/** Uniform result for Server Actions: never throw a backend error to the client. */
export type ActionResult<T = null> =
  | { ok: true; data: T }
  | {
      ok: false;
      status: number;
      message: string;
      /** Closed-vocabulary code when the endpoint sent a structured detail.
       *  The screen writes the sentence from this; ``message`` is for logs,
       *  never for a person (principle III). */
      code?: string | null;
      info?: Record<string, unknown>;
      /** Spec 087 (R15): the API's request id, for the ticket's context. */
      requestId?: string | null;
    };

/**
 * Runs a Server Action's body and never lets it throw to the browser.
 *
 * - A `BackendError` keeps its status, code and request id.
 * - `redirect()`, `notFound()` and Next's other control-flow errors go on
 *   (`unstable_rethrow`): they are not failures.
 * - Anything else (the API unreachable, a timeout, a bug) is logged here,
 *   with the same line as `instrumentation.ts`, and answers 500
 *   `unexpected`. It used to be rethrown: the browser's `await` then threw,
 *   and every `setBusy(true) … setBusy(false)` without a `finally` stayed busy
 *   for good, a console that looks frozen (AU-5, 2026-12-07).
 */
export async function run<T>(fn: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    return { ok: true, data: await fn() };
  } catch (err) {
    if (err instanceof BackendError) {
      return { ok: false, status: err.status, message: err.detail, code: err.code, info: err.info, requestId: err.requestId };
    }
    unstable_rethrow(err);
    logRequestError(err, { routePath: "server-action", routeType: "action" });
    return { ok: false, status: 500, message: "unexpected error", code: "unexpected" };
  }
}

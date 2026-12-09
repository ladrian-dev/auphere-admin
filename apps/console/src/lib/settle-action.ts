import { unstable_rethrow } from "next/navigation";

import { t } from "@/i18n/messages";
import { reportIfStaleBuild } from "@/lib/stale-build";

/**
 * The failure a call that never got the action's answer becomes. Fits
 * `ActionResult` and the builder's `Result`: `requestId` is there so code that
 * reads it on any failure keeps compiling, and is never set (there was no
 * answer to take it from).
 *
 * `message` is a sentence for a person, in the page's language: some 40
 * screens show a failure's `message` as is, and «Failed to fetch» is not
 * something to show. What the browser threw stays in `info.cause`, for logs.
 */
export type UnsettledCall = {
  ok: false;
  status: 0;
  message: string;
  code: "unreachable" | "stale_build";
  info?: Record<string, unknown>;
  requestId?: string | null;
};

function unsettled(err: unknown): UnsettledCall {
  unstable_rethrow(err);
  // On the server (a server component calling an action) there is no button
  // to free and no page language: the error goes on as it was thrown.
  if (typeof document === "undefined") throw err;
  const code = reportIfStaleBuild(err) ? "stale_build" : "unreachable";
  const locale = document.documentElement.lang === "en" ? "en" : "es";
  const cause = err instanceof Error ? err.message : String(err);
  return { ok: false, status: 0, message: t(locale, "common.error.backend"), code, info: { cause } };
}

/**
 * A Server Action called from the browser, as a result that never throws
 * (AU-5, 2026-12-08). The lint rule `nexus-ui/settle-server-actions` asks for it
 * on every call.
 *
 * `run()` (`lib/actions.ts`) keeps what fails inside the action on the server
 * as `{ ok: false }`. What fails before that reaches the browser as a rejected
 * promise instead:
 *
 * - the request gets no answer: no network, a laptop waking up, a deploy
 *   cutting it;
 * - the answer is not the action's (an error page from the edge): Next throws
 *   «An unexpected response was received from the server»;
 * - the tab is from an older deployment and the action no longer exists
 *   (`UnrecognizedActionError`): the tab guard also offers to reload.
 *
 * A `setBusy(true) … setBusy(false)` without a `finally` then stayed busy for
 * good, with nothing said. Here those become `{ ok: false, status: 0 }`, and
 * the caller's own `!res.ok` branch says it and frees the button. Next's own
 * control flow (`redirect()`, `notFound()`) still goes through.
 *
 * An action whose failures speak another vocabulary (the sign-in forms'
 * `reason`) passes `asFailure`, which says what an unanswered call means in it.
 */
export async function settleAction<R extends { ok: boolean }>(call: Promise<R>): Promise<R | UnsettledCall>;
export async function settleAction<R extends { ok: boolean }, F extends { ok: false }>(
  call: Promise<R>,
  asFailure: (failure: UnsettledCall) => F,
): Promise<R | F>;
export async function settleAction<R extends { ok: boolean }, F extends { ok: false }>(
  call: Promise<R>,
  asFailure?: (failure: UnsettledCall) => F,
): Promise<R | F | UnsettledCall> {
  try {
    return await call;
  } catch (err) {
    const failure = unsettled(err);
    return asFailure ? asFailure(failure) : failure;
  }
}

import { unstable_rethrow } from "next/navigation";

import { reportIfStaleBuild } from "@/components/shell/tab-guard";

/** The failure a call that never got the action's answer becomes. Fits `ActionResult` and the builder's `Result`. */
export type UnsettledCall = { ok: false; status: 0; message: string; code: "unreachable" | "stale_build" };

/**
 * A Server Action called from the browser, as a result that never throws
 * (AU-5, 2026-12-08).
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
 */
export async function settleAction<R extends { ok: boolean }>(call: Promise<R>): Promise<R | UnsettledCall> {
  try {
    return await call;
  } catch (err) {
    unstable_rethrow(err);
    if (reportIfStaleBuild(err)) return { ok: false, status: 0, message: "stale build", code: "stale_build" };
    return { ok: false, status: 0, message: err instanceof Error ? err.message : String(err), code: "unreachable" };
  }
}

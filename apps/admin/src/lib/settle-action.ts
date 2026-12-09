import { unstable_isUnrecognizedActionError, unstable_rethrow } from "next/navigation";
import { toast } from "sonner";

/**
 * The failure a call that never got the action's answer becomes. It fits the
 * panel's `Failure` (`lib/action-result.ts`): `error` is a sentence for the
 * operator, because screens show it as is. What the browser threw stays in
 * `info.cause`, for logs.
 */
export type UnsettledCall = {
  ok: false;
  error: string;
  code: "unreachable" | "stale_build";
  info?: Record<string, unknown>;
};

const UNREACHABLE = "No se pudo hablar con el servidor. Inténtalo de nuevo.";
const STALE_BUILD = "El panel se actualizó. Recarga la página.";

function unsettled(err: unknown): UnsettledCall {
  unstable_rethrow(err);
  // On the server (a server component calling an action) there is no button
  // to free: the error goes on as it was thrown.
  if (typeof document === "undefined") throw err;
  const cause = err instanceof Error ? err.message : String(err);
  if (unstable_isUnrecognizedActionError(err)) {
    // The panel has no tab guard (the console's `TabGuard`): one notice with
    // the way out, however many calls fail.
    toast.error(STALE_BUILD, {
      id: "admin-stale-build",
      duration: Infinity,
      action: { label: "Recargar", onClick: () => window.location.reload() },
    });
    return { ok: false, error: STALE_BUILD, code: "stale_build", info: { cause } };
  }
  return { ok: false, error: UNREACHABLE, code: "unreachable", info: { cause } };
}

/**
 * A Server Action called from the browser, as a result that never throws
 * (bug panel-sin-settle-action, 2026-12-09). The console's `settleAction`
 * (AU-5) with the panel's failure; the lint rule
 * `nexus-ui/settle-server-actions` asks for it on every call.
 *
 * What fails before the action answers rejects the promise in the browser:
 * no network, an error page from the edge («An unexpected response was
 * received from the server»), or a tab from an older deployment whose action
 * no longer exists (`UnrecognizedActionError`). A `setBusy(true) …
 * setBusy(false)` without a `finally` then stayed busy for good, with nothing
 * said. Here those become `{ ok: false, error }`, and the caller's own
 * `!res.ok` branch says it and frees the button. Next's own control flow
 * (`redirect()`, `notFound()`) still goes through.
 *
 * Not shared with the console through `@nexus/ui`: it needs `next`, which
 * that package does not depend on, and what a failure looks like is each
 * app's (`docs/admin.md`).
 *
 * An action whose answer speaks another vocabulary passes `asFailure`, which
 * says what an unanswered call means in it. Unlike the console's, here that
 * answer need not have `ok`: five of the panel's actions predate the
 * convention (the login's `{ error }`, `{ available }` of the slug, the new
 * client's `{ kind }`, the send-only setup's `{ notSaved }`, the palette's
 * index), and rewriting them is not what this fix is about.
 */
export async function settleAction<R extends { ok: boolean }>(call: Promise<R>): Promise<R | UnsettledCall>;
export async function settleAction<R, F>(call: Promise<R>, asFailure: (failure: UnsettledCall) => F): Promise<R | F>;
export async function settleAction<R, F>(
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

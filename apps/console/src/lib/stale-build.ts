import { unstable_isUnrecognizedActionError } from "next/navigation";

/**
 * A tab from an older deployment (AU-5, 2026-12-07). Older than the 12 hours of
 * Skew Protection, its Server Actions no longer exist and Next throws
 * `UnrecognizedActionError`. Nothing can retry that: `TabGuard` listens for
 * this event and offers to reload, once.
 *
 * Here, not in the shell, because `settleAction` (and through it every call
 * from the browser to a Server Action) depends on it.
 */
export const STALE_BUILD_EVENT = "nexus-console:stale-build";

/** `true`, and the tab offers to reload, when `error` comes from an older deployment. */
export function reportIfStaleBuild(error: unknown): boolean {
  if (!unstable_isUnrecognizedActionError(error)) return false;
  window.dispatchEvent(new Event(STALE_BUILD_EVENT));
  return true;
}

/**
 * Spec 087 (1.8, research R15): the last requests that failed in this tab, so
 * a support ticket can say which ones. Only their ids (`x-request-id`), at most
 * five and fifteen minutes old, in `sessionStorage`: this tab, never the API.
 *
 * It never throws. A private window or blocked storage just means the ticket
 * goes without them.
 */
const KEY = "nexus-console.failed-requests";
const MAX = 5;
const TTL_MS = 15 * 60 * 1000;

type Entry = { id: string; at: number };

function read(): Entry[] {
  try {
    const raw = typeof sessionStorage === "undefined" ? null : sessionStorage.getItem(KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (e): e is Entry => typeof e === "object" && e !== null && typeof (e as Entry).id === "string" && typeof (e as Entry).at === "number",
    );
  } catch {
    return [];
  }
}

function fresh(entries: Entry[], now: number): Entry[] {
  return entries.filter((e) => now - e.at <= TTL_MS);
}

/** Note a failed request's id. Repeats move to the front. */
export function recordFailedRequest(id: string): void {
  const clean = id.trim().slice(0, 64);
  if (!clean) return;
  const now = Date.now();
  const next = [{ id: clean, at: now }, ...fresh(read(), now).filter((e) => e.id !== clean)].slice(0, MAX);
  try {
    if (typeof sessionStorage !== "undefined") sessionStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // Storage blocked: the ticket goes without them.
  }
}

/** The ids, newest first. */
export function recentFailedRequests(): string[] {
  return fresh(read(), Date.now()).map((e) => e.id);
}

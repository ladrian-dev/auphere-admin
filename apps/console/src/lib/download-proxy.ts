import "server-only";

import { tokenFor } from "./backend";
import { env } from "./env";
import { can, resolvePrincipal, type ClientModule, type Permission } from "./principal";

function json(status: number, detail: string): Response {
  return new Response(JSON.stringify({ detail }), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });
}

/**
 * Stream a downloadable backend resource (CSV, receipt) to the browser
 * (lane home-usage: CP-22/25/28). The browser never talks to the API: the
 * handler verifies the principal + permission, mints a 60 s token and
 * pipes the upstream body untouched, forwarding only `content-type` and
 * `content-disposition` — and, since spec 103 (D5), the byte-range headers a
 * `<video>` needs (`Range` up; `206`, `Content-Range`, `Accept-Ranges` and
 * `Content-Length` down).
 */
export async function proxyDownload(request: Request, permission: Permission, backendPath: string): Promise<Response> {
  const res = await resolvePrincipal();
  if (res.kind !== "ok") return json(401, "Not signed in");
  if (!can(res.principal.role, permission)) return json(403, `Missing permission ${permission}`);
  return pipe(request, await tokenFor(res.principal), backendPath);
}

/**
 * Spec 030: the same, for a client user. Its only permission is the module of
 * its client; a partner member gets 403 here (and from the API).
 */
export async function proxyClientDownload(request: Request, module: ClientModule, backendPath: string): Promise<Response> {
  const res = await resolvePrincipal();
  if (res.kind !== "ok") return json(401, "Not signed in");
  if (res.principal.kind !== "client" || !res.principal.modules.includes(module)) return json(403, `Missing module ${module}`);
  return pipe(request, await tokenFor(res.principal), backendPath);
}

async function pipe(request: Request, token: string, backendPath: string): Promise<Response> {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  // Spec 103 (D5): a video asks for byte ranges — Safari and iOS do not play
  // one without a 206, and Chrome cannot seek. Only what the browser asked for
  // goes on: a CSV or a receipt (no `Range`) is the same request as always.
  const range = request.headers.get("range");
  if (range) {
    headers.Range = range;
    const ifRange = request.headers.get("if-range");
    if (ifRange) headers["If-Range"] = ifRange;
    // A range counts bytes of the stored file, not of a compressed body.
    headers["Accept-Encoding"] = "identity";
  }
  const upstream = await fetch(`${env().NEXUS_BACKEND_URL}${backendPath}`, {
    headers,
    cache: "no-store",
    signal: request.signal,
  });
  if (!upstream.ok || !upstream.body) {
    const text = await upstream.text().catch(() => "");
    let detail = "Download unavailable";
    try {
      const parsed = JSON.parse(text) as { detail?: unknown };
      if (typeof parsed.detail === "string") detail = parsed.detail;
    } catch {
      /* not JSON */
    }
    const res = json(upstream.status || 502, detail);
    // 416: the size there is, so the player can ask again.
    const size = upstream.status === 416 ? upstream.headers.get("content-range") : null;
    if (size) res.headers.set("content-range", size);
    return res;
  }
  const out = new Headers({ "cache-control": "no-store" });
  for (const h of ["content-type", "content-disposition", "accept-ranges", "content-range"]) {
    const v = upstream.headers.get(h);
    if (v) out.set(h, v);
  }
  // `fetch` hands over the body already decompressed: its length would be another.
  const length = upstream.headers.get("content-length");
  if (length && !upstream.headers.get("content-encoding")) out.set("content-length", length);
  return new Response(upstream.body, { status: upstream.status === 206 ? 206 : 200, headers: out });
}

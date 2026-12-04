import { SUPPORT_UPLOADS_PATH } from "@/lib/backend/support";
import { tokenFor } from "@/lib/backend";
import { env } from "@/lib/env";
import { can, resolvePrincipal } from "@/lib/principal";

export const dynamic = "force-dynamic";

/** The browser normalises every image under 4 MB (spec 087, R2); anything
 *  above is refused here, before Vercel's 4.5 MB cap answers for us. */
const MAX_BYTES = 4 * 1024 * 1024;
const TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

function json(status: number, body: unknown, requestId?: string | null): Response {
  const headers: Record<string, string> = { "content-type": "application/json", "cache-control": "no-store" };
  if (requestId) headers["x-request-id"] = requestId;
  return new Response(JSON.stringify(body), { status, headers });
}

/**
 * Spec 087 (2.1, research R2): one image for a ticket, uploaded on its own. A
 * route handler and not a server action because the body is a file and a
 * server action is a Vercel function with the same 4.5 MB cap. The type and
 * size are checked here too, so a wrong file is refused before it travels; the
 * API checks the real bytes and decides.
 *
 * Only a partner's person (D3): a client's person has no Soporte.
 */
export async function POST(request: Request): Promise<Response> {
  const res = await resolvePrincipal();
  if (res.kind !== "ok") return json(401, { detail: "Not signed in" });
  const principal = res.principal;
  if (principal.kind !== "partner" || !can(principal.role, "partner:read")) return json(403, { detail: "forbidden" });

  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return json(422, { detail: "Invalid form" });
  }
  const file = form.get("file");
  if (!(file instanceof File)) return json(422, { detail: "Missing file" });
  if (!TYPES.has(file.type)) return json(415, { detail: "unsupported_type" });
  if (file.size > MAX_BYTES) return json(413, { detail: "too_large" });

  const out = new FormData();
  out.set("file", file, file.name);
  const upstream = await fetch(`${env().NEXUS_BACKEND_URL}${SUPPORT_UPLOADS_PATH}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${await tokenFor(principal)}`, Accept: "application/json" },
    body: out,
    cache: "no-store",
    signal: request.signal,
  });
  const text = await upstream.text();
  const headers: Record<string, string> = { "content-type": "application/json", "cache-control": "no-store" };
  const requestId = upstream.headers.get("x-request-id");
  if (requestId) headers["x-request-id"] = requestId;
  return new Response(text || "{}", { status: upstream.status, headers });
}

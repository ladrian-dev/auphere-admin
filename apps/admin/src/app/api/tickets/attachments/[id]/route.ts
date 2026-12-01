/**
 * Spec 087 (T034; requisitos 2.4 y 13.1; research R2) — an attachment's bytes
 * for the panel. The API decides who may see it; this handler adds the service
 * token and the operator, and sets its own `nosniff` and sandbox CSP because a
 * proxy that only copies the type would drop the API's.
 */
import { adminToken } from "@/lib/admin-token";
import { routeOperator } from "@/lib/session";
import { IMAGE_TYPES, isUuid } from "@/lib/tickets";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const BACKEND_URL = process.env.NEXUS_BACKEND_URL ?? "http://localhost:8000";

const SAFE_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "Content-Security-Policy": "sandbox; default-src 'none'",
  "Cache-Control": "private, no-store",
};

function notFound(): Response {
  return new Response(null, { status: 404, headers: SAFE_HEADERS });
}

export async function GET(_request: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const operator = await routeOperator("read");
  if (operator instanceof Response) return operator;
  const { id } = await ctx.params;
  if (!isUuid(id)) return notFound();

  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/admin/tickets/attachments/${id}`, {
      headers: { Authorization: `Bearer ${adminToken()}`, "X-Operator-Id": operator.id },
      cache: "no-store",
    });
  } catch {
    return new Response(null, { status: 502, headers: SAFE_HEADERS });
  }
  if (upstream.status === 404) return notFound();
  if (!upstream.ok || !upstream.body) return new Response(null, { status: 502, headers: SAFE_HEADERS });

  const declared = (upstream.headers.get("content-type") ?? "").split(";")[0]!.trim().toLowerCase();
  const type = (IMAGE_TYPES as readonly string[]).includes(declared) ? declared : "application/octet-stream";
  return new Response(upstream.body, {
    status: 200,
    headers: { ...SAFE_HEADERS, "Content-Type": type, "Content-Disposition": "inline" },
  });
}

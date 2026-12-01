/**
 * Spec 087 (T034; research R2) — one image up, for a reply or a new ticket.
 *
 * A route handler and not a server action: the body is multipart, and the API's
 * status and reason (413 too large, 415 not an image) go back to the browser as
 * they are. The service token is added here and never reaches the browser. The
 * API checks the bytes and re-encodes; the checks below only spare it junk.
 */
import { adminToken } from "@/lib/admin-token";
import { routeOperator } from "@/lib/session";
import { IMAGE_TYPES, MAX_IMAGE_BYTES } from "@/lib/tickets";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const BACKEND_URL = process.env.NEXUS_BACKEND_URL ?? "http://localhost:8000";

export async function POST(request: Request): Promise<Response> {
  const operator = await routeOperator("operate");
  if (operator instanceof Response) return operator;

  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return Response.json({ detail: "missing_file" }, { status: 400 });
  }
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return Response.json({ detail: "missing_file" }, { status: 400 });
  if (file.size > MAX_IMAGE_BYTES) return Response.json({ detail: "too_large" }, { status: 413 });
  if (!(IMAGE_TYPES as readonly string[]).includes(file.type)) {
    return Response.json({ detail: "unsupported_type" }, { status: 415 });
  }

  const upstreamForm = new FormData();
  upstreamForm.set("file", file, file.name.slice(0, 120) || "imagen");
  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/admin/tickets/uploads`, {
      method: "POST",
      headers: { Authorization: `Bearer ${adminToken()}`, Accept: "application/json", "X-Operator-Id": operator.id },
      body: upstreamForm,
      cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "upstream_unavailable" }, { status: 502 });
  }
  const text = await upstream.text();
  let body: unknown = { detail: "upstream_error" };
  try {
    body = text ? JSON.parse(text) : body;
  } catch {
    // Not JSON: keep the generic detail, never echo an HTML page.
  }
  return Response.json(body, { status: upstream.status });
}

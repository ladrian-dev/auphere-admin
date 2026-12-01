import { z } from "zod";

import { tokenFor } from "@/lib/backend";
import { supportAttachmentPath } from "@/lib/backend/support";
import { env } from "@/lib/env";
import { can, resolvePrincipal } from "@/lib/principal";

export const dynamic = "force-dynamic";

const params = z.object({ id: z.string().uuid() });

function notFound(): Response {
  return new Response(JSON.stringify({ detail: "Unknown attachment" }), {
    status: 404,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

/**
 * Spec 087 (2.4): the bytes of a ticket's image, with the person's session. The
 * API decides who reaches it (its ticket's RLS); the browser never gets a storage
 * URL. `nosniff` and `sandbox` are set here: `pipe()` in `download-proxy.ts`
 * only forwards the type and the disposition (research R2).
 */
export async function GET(_request: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const res = await resolvePrincipal();
  if (res.kind !== "ok" || res.principal.kind !== "partner" || !can(res.principal.role, "partner:read")) {
    return new Response(null, { status: res.kind === "anonymous" ? 401 : 403 });
  }
  const p = params.safeParse(await ctx.params);
  if (!p.success) return notFound();
  const upstream = await fetch(`${env().NEXUS_BACKEND_URL}${supportAttachmentPath(p.data.id)}`, {
    headers: { Authorization: `Bearer ${await tokenFor(res.principal)}` },
    cache: "no-store",
  });
  if (!upstream.ok) return upstream.status === 404 ? notFound() : new Response(null, { status: upstream.status });
  const type = upstream.headers.get("content-type") ?? "application/octet-stream";
  if (!["image/png", "image/jpeg", "image/webp"].includes(type)) return notFound();
  return new Response(upstream.body, {
    status: 200,
    headers: {
      "content-type": type,
      "content-disposition": "inline",
      "cache-control": "private, no-store",
      "x-content-type-options": "nosniff",
      "content-security-policy": "sandbox; default-src 'none'",
    },
  });
}

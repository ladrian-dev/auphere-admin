import { BackendError, backendFor } from "@/lib/backend";
import { can, resolvePrincipal } from "@/lib/principal";

export const dynamic = "force-dynamic";

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

/**
 * `GET /api/support/unread` — el punto del icono de Soporte (spec 087, 4.9):
 * tickets con algo de Auphere que esta persona no ha leído. Una lectura en
 * segundo plano como la de la campana, y por lo mismo: una acción de servidor
 * pasa por la cola del router y puede devolver a la página de la que se salió.
 * Solo una persona de un partner: una de cliente no tiene Soporte (D3).
 */
export async function GET(): Promise<Response> {
  const res = await resolvePrincipal();
  if (res.kind === "anonymous") return json(401, { detail: "Not signed in" });
  if (res.kind !== "ok" || res.principal.kind !== "partner" || !can(res.principal.role, "partner:read")) {
    return json(403, { detail: "Forbidden" });
  }
  try {
    return json(200, await backendFor(res.principal).supportUnread());
  } catch (err) {
    if (err instanceof BackendError) return json(err.status, { detail: "Unread failed" });
    return json(502, { detail: "Unread failed" });
  }
}

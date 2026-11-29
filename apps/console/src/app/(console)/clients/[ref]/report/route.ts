import { NextResponse } from "next/server";

import { can, resolvePrincipal } from "@/lib/principal";

export const dynamic = "force-dynamic";

/**
 * Spec 083, enmienda del 2026-11-27 (requisito 11.8, D22): la pestaña «Informe»
 * ya no existe; sus cifras viven en Métricas. Un enlace viejo lleva allí con este
 * cliente elegido.
 *
 * Spec 086 (UI-6, 7.5): un manejador de ruta, no una página. Una página pasaba
 * antes por el layout de la ficha del cliente, que exige `clients:read`, y
 * mandaba a facturación al Panel en vez de a Métricas. Aquí se mira lo que pide
 * Métricas (`usage:read`), como `app/api/billing/charges/[id]/invoice/route.ts`:
 * sin sesión, a iniciar sesión con la vuelta a esta dirección; sin membresía, a
 * `/no-access`, como `requirePrincipal`; sin `usage:read`, a `/`, que decide.
 */
export async function GET(request: Request, ctx: { params: Promise<{ ref: string }> }): Promise<Response> {
  const { ref } = await ctx.params;
  const to = (path: string) => NextResponse.redirect(new URL(path, request.url), 303);
  const res = await resolvePrincipal();
  if (res.kind === "anonymous") return to(`/login?from=${encodeURIComponent(`/clients/${encodeURIComponent(ref)}/report`)}`);
  if (res.kind !== "ok") return to("/no-access");
  if (!can(res.principal.role, "usage:read")) return to("/");
  return to(`/usage?client=${encodeURIComponent(ref)}`);
}

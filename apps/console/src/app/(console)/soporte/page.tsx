import { redirect } from "next/navigation";

import { SupportList } from "@/components/support/support-list";
import { pageTitle } from "@/i18n/metadata";
import { can, requirePartnerPrincipal } from "@/lib/principal";

export const generateMetadata = () => pageTitle("support.page.title");

/**
 * Soporte (spec 087, historia 3): los tickets de todo el equipo del partner.
 * Llega desde el menú del perfil, los auriculares de la barra y «Mis tickets» del
 * diálogo. Una persona de cliente no llega aquí (D3).
 */
export default async function SoportePage() {
  const principal = await requirePartnerPrincipal("/soporte");
  if (!can(principal.role, "partner:read")) redirect("/");
  return <SupportList partnerName={principal.partnerName} />;
}

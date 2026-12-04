import { notFound } from "next/navigation";

import { ErrorState } from "@nexus/ui";

import { TicketThread } from "@/components/support/ticket-thread";
import { pageTitle } from "@/i18n/metadata";
import { getT } from "@/i18n/server";
import { BackendError, backendFor } from "@/lib/backend";
import type { TicketDetail } from "@/lib/backend/support";
import { can, requirePartnerPrincipal } from "@/lib/principal";

export const generateMetadata = () => pageTitle("support.page.title");

/**
 * Un ticket (spec 087, historia 3), en su propia dirección: a donde llevan los
 * avisos de la campana. Uno que el partner no alcanza (de otro partner, interno,
 * oculto o inexistente) es el mismo 404 de la consola, sin decir cuál.
 */
export default async function TicketPage({ params }: { params: Promise<{ ticketRef: string }> }) {
  const { ticketRef } = await params;
  const principal = await requirePartnerPrincipal(`/soporte/${ticketRef}`);
  if (!can(principal.role, "partner:read")) notFound();
  let ticket: TicketDetail | null = null;
  try {
    ticket = await backendFor(principal).getTicket(ticketRef);
  } catch (err) {
    if (err instanceof BackendError && err.status === 404) notFound();
  }
  if (ticket) return <TicketThread initial={ticket} />;
  const { t } = await getT(principal.locale);
  return <ErrorState title={t("support.detail.error.title")} description={t("support.list.error.body")} />;
}

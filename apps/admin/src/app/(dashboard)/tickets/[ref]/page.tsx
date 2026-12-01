import { notFound } from "next/navigation";

import { PageHeader } from "@nexus/ui";

import { CrumbName } from "@/components/shell/crumb-names";
import { ReadError } from "@/components/states/read-error";
import { TicketDetail } from "@/components/tickets/ticket-detail";
import { backend, type AdminTicketDetail } from "@/lib/backend";
import { can } from "@/lib/permissions";
import { requirePageOperator } from "@/lib/session";
import { isTicketRef } from "@/lib/tickets";

export const dynamic = "force-dynamic";

type Params = Promise<{ ref: string }>;

export async function generateMetadata({ params }: { params: Params }) {
  const { ref } = await params;
  return { title: isTicketRef(ref) ? ref : "Ticket" };
}

function requestTime(): number {
  return Date.now();
}

/**
 * Spec 087 (T037; requisito 8) — one ticket, by its `AU-n` (replaces F4's
 * `[id]`). Anything that is not a ref is «no encontrado» before it reaches the
 * API. A viewer reads it all; only `operate` gets the composer and controls.
 */
export default async function TicketPage({ params }: { params: Params }) {
  const operator = await requirePageOperator("read");
  const { ref } = await params;
  if (!isTicketRef(ref)) notFound();
  const canOperate = can(operator, "operate");

  let ticket: AdminTicketDetail | null;
  const operatorsRead = canOperate ? backend.listTicketOperators(operator.id).catch(() => null) : Promise.resolve(null);
  try {
    ticket = await backend.getTicket(ref, operator.id);
  } catch {
    return (
      <>
        <CrumbName id={ref} label={ref} />
        <PageHeader title={ref} />
        <ReadError title="No se pudo leer el ticket" description="La API no respondió. Vuelve a intentarlo en un momento." />
      </>
    );
  }
  if (!ticket) notFound();
  const operators = await operatorsRead;

  return (
    <>
      {/* The top bar names the record by its AU-n, not «Ticket». */}
      <CrumbName id={ref} label={ref} />
      <TicketDetail
        ticket={ticket}
        operators={operators}
        canOperate={canOperate}
        canImpersonate={can(operator, "impersonate")}
        now={requestTime()}
      />
    </>
  );
}

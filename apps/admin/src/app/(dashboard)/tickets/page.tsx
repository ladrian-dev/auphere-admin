import { TicketInbox } from "@/components/tickets/ticket-inbox";
import { backend } from "@/lib/backend";
import { can } from "@/lib/permissions";
import { requirePageOperator } from "@/lib/session";
import { inboxFilters } from "@/lib/tickets";

export const metadata = { title: "Tickets" };
export const dynamic = "force-dynamic";

type SearchParams = Record<string, string | string[] | undefined>;

/** The instant the SLA column counts from: one per request, shared by every row. */
function requestTime(): number {
  return Date.now();
}

/**
 * Spec 087 (T036; requisito 6) — the inbox that replaces F4's table. The views,
 * filters and search live in the address and are whitelisted before they reach
 * the API. A read that fails leaves its own part out and says so.
 */
export default async function TicketsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const operator = await requirePageOperator("read");
  const filters = inboxFilters(await searchParams);
  const [rows, counts, partners, operators] = await Promise.all([
    backend.listTickets(filters, operator.id).catch(() => null),
    backend.ticketCounts(operator.id).catch(() => null),
    backend
      .listPartners()
      .then((all) => all.map((p) => ({ id: p.id, name: p.name })).sort((a, b) => a.name.localeCompare(b.name, "es")))
      .catch(() => null),
    backend.listTicketOperators(operator.id).catch(() => null),
  ]);
  return (
    <TicketInbox
      filters={filters}
      rows={rows}
      counts={counts}
      partners={partners}
      operators={operators}
      canOperate={can(operator, "operate")}
      now={requestTime()}
    />
  );
}

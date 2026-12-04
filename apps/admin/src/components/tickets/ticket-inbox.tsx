import { CircleCheck, CircleDashed, Inbox, Lock, Reply, UserRound, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { EmptyState, PageHeader, Table, TableBody, TableHead, TableHeader, TableRow, buttonVariants, cn } from "@nexus/ui";

import { ReadError } from "@/components/states/read-error";
import type { AdminTicketCounts, AdminTicketFilters, AdminTicketOperator, AdminTicketRow, TicketKind, TicketView } from "@/lib/backend";
import { KIND_PLURAL, TICKET_KINDS, TICKET_VIEWS, VIEW_WORD, hasFilters, inboxHref } from "@/lib/tickets";

import { NewTicketDialog } from "./new-ticket-dialog";
import { KIND_ICON } from "./ticket-bits";
import { TicketFilters } from "./ticket-filters";
import { TicketRow } from "./ticket-row";

type Props = {
  filters: AdminTicketFilters;
  /** `null`: the list could not be read (error state). */
  rows: AdminTicketRow[] | null;
  /** `null`: the numbers could not be read; the list still shows (partial). */
  counts: AdminTicketCounts | null;
  partners: { id: string; name: string }[] | null;
  operators: AdminTicketOperator[] | null;
  canOperate: boolean;
  now: number;
};

const VIEW_ICON: Record<TicketView, LucideIcon> = {
  open: Inbox,
  unassigned: CircleDashed,
  mine: UserRound,
  waiting: Reply,
  internal: Lock,
  resolved: CircleCheck,
};

const EMPTY_VIEW: Record<TicketView, string> = {
  open: "No hay tickets abiertos",
  unassigned: "Nada sin asignar",
  mine: "No llevas ningún ticket",
  waiting: "Ningún ticket espera al partner",
  internal: "No hay tickets internos abiertos",
  resolved: "Todavía no hay tickets resueltos",
};

/**
 * Spec 087 (T036; requisitos 6.1–6.6, 7.5) — the panel's inbox: saved views on
 * the left, filters and search over the list, the list in the API's order
 * (overdue first, then what is due soonest, then the rest by last activity).
 */
export function TicketInbox({ filters, rows, counts, partners, operators, canOperate, now }: Props) {
  const view: TicketView = filters.view ?? "open";
  const heading = filters.kind ? `${KIND_PLURAL[filters.kind]} abiertos` : VIEW_WORD[view];
  const missing = [partners ? null : "partner", operators ? null : "persona"].filter(Boolean);

  return (
    <>
      <PageHeader
        title="Tickets"
        description="Lo que cuentan los partners y lo pendiente del equipo. Lo que vence antes, arriba."
        actions={canOperate ? <NewTicketDialog partners={partners} operators={operators} /> : null}
      />
      <div className="grid min-w-0 gap-6 lg:grid-cols-[13rem_minmax(0,1fr)]">
        <TicketViews filters={filters} counts={counts} />
        <section aria-labelledby="ticket-list-heading" className="flex min-w-0 flex-col gap-4">
          <div className="flex min-w-0 flex-wrap items-baseline justify-between gap-2">
            <h2 id="ticket-list-heading" className="text-base font-semibold text-balance">
              {heading}
            </h2>
            <p className="text-xs text-muted-foreground">Ordenado por SLA</p>
          </div>
          <TicketFilters filters={filters} partners={partners} operators={operators} />
          {missing.length > 0 ? (
            <p role="status" className="text-sm text-pretty text-muted-foreground">
              Sin los filtros de {missing.join(" y de ")}: no se pudo leer la lista. Lo demás funciona.
            </p>
          ) : null}
          {rows === null ? (
            <ReadError title="No se pudieron leer los tickets" description="La API no respondió. Vuelve a intentarlo en un momento." />
          ) : rows.length === 0 ? (
            <InboxEmpty filters={filters} view={view} canOperate={canOperate} partners={partners} operators={operators} />
          ) : (
            <div className="min-w-0 rounded-md border border-border bg-card">
              <Table>
                <caption className="sr-only">{heading}</caption>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="w-8 pl-4">
                      <span className="sr-only">Prioridad</span>
                    </TableHead>
                    <TableHead>Ticket</TableHead>
                    <TableHead>Título</TableHead>
                    <TableHead>Partner</TableHead>
                    <TableHead>SLA</TableHead>
                    <TableHead>Estado</TableHead>
                    <TableHead className="pr-4">
                      <span className="sr-only">Asignado</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((row) => (
                    <TicketRow key={row.ticket_ref} row={row} now={now} />
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}

function TicketViews({ filters, counts }: { filters: AdminTicketFilters; counts: AdminTicketCounts | null }) {
  const view: TicketView = filters.view ?? "open";
  const item = (href: string, label: string, Icon: LucideIcon, n: number | undefined, active: boolean) => (
    <li key={href}>
      <Link
        href={href}
        aria-current={active ? "page" : undefined}
        className={cn(
          "flex min-h-8 min-w-0 items-center gap-2 rounded-md px-2 text-sm text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring",
          active && "bg-muted font-medium text-foreground",
        )}
      >
        <Icon aria-hidden="true" className="size-4 shrink-0" />
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {n === undefined ? null : <span className="text-xs tabular-nums">{n}</span>}
      </Link>
    </li>
  );
  return (
    <nav aria-label="Vistas" className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="px-2 text-xs font-medium text-muted-foreground">Bandeja</h2>
        <ul className="grid grid-cols-2 gap-1 sm:grid-cols-3 lg:grid-cols-1">
          {TICKET_VIEWS.map((v) =>
            item(inboxHref(filters, { view: v, kind: undefined }), VIEW_WORD[v], VIEW_ICON[v], counts?.views[v], !filters.kind && view === v),
          )}
        </ul>
      </div>
      <div className="flex flex-col gap-1">
        <h2 className="px-2 text-xs font-medium text-muted-foreground">Por tipo</h2>
        <ul className="grid grid-cols-2 gap-1 sm:grid-cols-4 lg:grid-cols-1">
          {TICKET_KINDS.map((k: TicketKind) =>
            item(inboxHref(filters, { view: undefined, kind: k }), KIND_PLURAL[k], KIND_ICON[k], counts?.kinds[k], filters.kind === k),
          )}
        </ul>
      </div>
      {counts ? null : (
        <p role="status" className="px-2 text-xs text-pretty text-muted-foreground">
          No se pudieron leer los números de cada vista.
        </p>
      )}
    </nav>
  );
}

function InboxEmpty({
  filters,
  view,
  canOperate,
  partners,
  operators,
}: {
  filters: AdminTicketFilters;
  view: TicketView;
  canOperate: boolean;
  partners: { id: string; name: string }[] | null;
  operators: AdminTicketOperator[] | null;
}) {
  if (hasFilters(filters)) {
    return (
      <EmptyState
        title="Ningún ticket con estos filtros"
        description="Prueba con otra búsqueda o quita los filtros."
        action={
          <Link href={inboxHref({ view: filters.view, kind: filters.kind })} className={buttonVariants({ variant: "outline" })}>
            Quitar filtros
          </Link>
        }
      />
    );
  }
  const title = filters.kind ? `No hay ${KIND_PLURAL[filters.kind].toLowerCase()} abiertos` : EMPTY_VIEW[view];
  if (view === "open" && !filters.kind) {
    return canOperate ? (
      <EmptyState
        title={title}
        description="Cuando un partner abra uno desde su consola o el Companion, aparece aquí."
        action={<NewTicketDialog partners={partners} operators={operators} />}
      />
    ) : (
      <EmptyState title={title} description="Cuando un partner abra uno desde su consola o el Companion, aparece aquí." readonly />
    );
  }
  return (
    <EmptyState
      title={title}
      action={
        <Link href="/tickets" className={buttonVariants({ variant: "outline" })}>
          Ver todos los abiertos
        </Link>
      }
    />
  );
}

import { EyeOff, Lock } from "lucide-react";
import Link from "next/link";

import { TableCell, TableRow } from "@nexus/ui";

import type { AdminTicketRow } from "@/lib/backend";

import { AssigneeMark, KindBadge, PriorityBars, SlaText, TicketStatus } from "./ticket-bits";

/**
 * Spec 087 (6.3) — one row of the inbox: priority, AU-n, title and kind,
 * partner (or «Interno»), clock, status and person. The title's link covers
 * the row, so the whole row opens the ticket with a single tab stop.
 */
export function TicketRow({ row, now }: { row: AdminTicketRow; now: number }) {
  return (
    <TableRow>
      <TableCell className="w-8 pl-4">
        <PriorityBars priority={row.priority} />
      </TableCell>
      <TableCell className="font-mono text-xs text-muted-foreground tabular-nums">{row.ticket_ref}</TableCell>
      <TableCell className="min-w-64 whitespace-normal">
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <Link
            href={`/tickets/${row.ticket_ref}`}
            className="min-w-0 font-medium text-pretty break-words outline-none after:absolute after:inset-0 after:rounded-sm hover:underline focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
          >
            {row.title}
          </Link>
          <KindBadge kind={row.kind} />
        </span>
      </TableCell>
      <TableCell className="max-w-48 whitespace-normal">
        {row.partner ? (
          <span className="flex min-w-0 items-center gap-1">
            <span className="min-w-0 truncate">{row.partner.name}</span>
            {row.partner_visible ? null : (
              <span className="inline-flex shrink-0 text-muted-foreground" title="El partner no lo ve">
                <EyeOff aria-hidden="true" className="size-4" />
                <span className="sr-only">El partner no lo ve</span>
              </span>
            )}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-muted-foreground">
            <Lock aria-hidden="true" className="size-4" />
            <span>Interno</span>
          </span>
        )}
      </TableCell>
      <TableCell>
        <SlaText row={row} now={now} />
      </TableCell>
      <TableCell>
        <TicketStatus kind={row.kind} status={row.status} />
      </TableCell>
      <TableCell className="pr-4">
        <AssigneeMark assignee={row.assignee} />
      </TableCell>
    </TableRow>
  );
}

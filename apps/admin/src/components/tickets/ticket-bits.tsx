/**
 * Spec 087 — the small pieces a ticket is drawn with in the inbox, the detail
 * and the partner card: kind, status, priority, person and clock. No hooks, so
 * they render on the server and inside client components alike.
 */
import { Bug, CalendarDays, CircleHelp, Clock, Lightbulb, Pause, SquareCheck, type LucideIcon } from "lucide-react";

import { Badge, StatusBadge, cn } from "@nexus/ui";

import type { AdminTicketRow, TicketKind, TicketPriority } from "@/lib/backend";
import { KIND_WORD, PRIORITY_WORD, initials, slaCell, statusTone, statusWord } from "@/lib/tickets";

export const KIND_ICON: Record<TicketKind, LucideIcon> = {
  bug: Bug,
  idea: Lightbulb,
  question: CircleHelp,
  task: SquareCheck,
};

export function KindBadge({ kind }: { kind: TicketKind }) {
  const Icon = KIND_ICON[kind] ?? CircleHelp;
  return (
    <Badge variant="outline" className="shrink-0">
      <Icon aria-hidden="true" />
      {KIND_WORD[kind] ?? kind}
    </Badge>
  );
}

export function TicketStatus({ kind, status }: { kind: string; status: string }) {
  return <StatusBadge tone={statusTone(status)}>{statusWord(kind, status)}</StatusBadge>;
}

const FILLED: Record<TicketPriority, number> = { low: 1, normal: 2, high: 3, urgent: 3 };
const BAR_HEIGHT = ["h-1", "h-2", "h-3"] as const;

/** Three bars, red when urgent (maqueta H). */
export function PriorityBars({ priority }: { priority: TicketPriority }) {
  const word = PRIORITY_WORD[priority] ?? priority;
  const urgent = priority === "urgent";
  const filled = FILLED[priority] ?? 0;
  return (
    <span
      role="img"
      aria-label={`Prioridad ${word.toLowerCase()}`}
      title={word}
      data-urgent={urgent ? "true" : undefined}
      className="inline-flex h-3 shrink-0 items-end gap-px"
    >
      {BAR_HEIGHT.map((height, i) => (
        <span
          key={height}
          className={cn(
            "w-1 rounded-sm",
            height,
            i < filled ? (urgent ? "bg-status-danger" : "bg-foreground/70") : "bg-border",
          )}
        />
      ))}
    </span>
  );
}

/** The person who has it, or a dashed circle that says nobody does. */
export function AssigneeMark({ assignee }: { assignee: { name: string } | null }) {
  if (!assignee) {
    return (
      <span className="inline-flex items-center">
        <span aria-hidden="true" title="Sin asignar" className="inline-block size-6 rounded-full border border-dashed border-muted-foreground" />
        <span className="sr-only">Sin asignar</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center">
      <span
        aria-hidden="true"
        title={assignee.name}
        className="inline-grid size-6 place-items-center rounded-full bg-secondary text-xs font-medium text-secondary-foreground"
      >
        {initials(assignee.name)}
      </span>
      <span className="sr-only">{assignee.name}</span>
    </span>
  );
}

const SLA_ICON = { clock: Clock, calendar: CalendarDays, pause: Pause } as const;

/** The SLA column (7.5): time left, overdue, paused, the due date or a dash. */
export function SlaText({ row, now }: { row: Pick<AdminTicketRow, "sla" | "due_on">; now: number }) {
  const cell = slaCell(row, now);
  if (!cell.icon) {
    return (
      <span className="text-muted-foreground">
        <span aria-hidden="true">—</span>
        <span className="sr-only">Sin plazo</span>
      </span>
    );
  }
  const Icon = SLA_ICON[cell.icon];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 tabular-nums",
        cell.tone === "danger" && "font-medium text-status-danger-text",
        cell.tone === "muted" && "text-muted-foreground",
      )}
    >
      <Icon aria-hidden="true" className="size-4 shrink-0" />
      <span>{cell.text}</span>
    </span>
  );
}

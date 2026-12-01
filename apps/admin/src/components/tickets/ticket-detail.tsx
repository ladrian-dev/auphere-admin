import {
  ArrowRight,
  Bell,
  CalendarDays,
  Eye,
  History,
  ImageOff,
  Info,
  Link2,
  Lock,
  Tag,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";

import { Badge, cn } from "@nexus/ui";

import type { AdminTicketAttachment, AdminTicketDetail, AdminTicketOperator, AdminTicketTimelineItem } from "@/lib/backend";
import { IMPACT_WORD, PRIORITY_WORD, SOURCE_WORD, contextRows, dueDate, initials, moment, statusWord } from "@/lib/tickets";

import { AttachmentImage } from "./attachment-image";
import { PartnerCard } from "./partner-card";
import { KindBadge } from "./ticket-bits";
import { TicketComposer } from "./ticket-composer";
import { TicketProperties } from "./ticket-properties";

type Props = {
  ticket: AdminTicketDetail;
  operators: AdminTicketOperator[] | null;
  canOperate: boolean;
  canImpersonate: boolean;
  now: number;
};

/**
 * Spec 087 (T037; requisitos 8.1–8.9) — the working view of a ticket: what was
 * opened and with which context, the conversation with the partner, the team's
 * internal notes and every change, in order; the composer; the properties and
 * the partner beside it.
 */
export function TicketDetail({ ticket, operators, canOperate, canImpersonate, now }: Props) {
  const canReply = Boolean(ticket.partner) && ticket.partner_visible;
  // The opening is drawn as the first card; its event would say it twice.
  const timeline = ticket.timeline.filter((item) => !(item.type === "event" && item.kind === "open"));

  return (
    <div className="grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="flex min-w-0 flex-col gap-6">
        <header className="flex min-w-0 flex-col gap-2">
          <p className="font-mono text-xs text-muted-foreground tabular-nums">
            {ticket.ticket_ref} · {SOURCE_WORD[ticket.source] ?? ticket.source}
          </p>
          <h1 className="text-2xl font-semibold text-balance break-words">{ticket.title}</h1>
          <div className="flex min-w-0 flex-wrap gap-2">
            <KindBadge kind={ticket.kind} />
            {ticket.impact ? <Badge variant="outline">{IMPACT_WORD[ticket.impact]}</Badge> : null}
            {ticket.client_ref ? (
              <Badge variant="outline" className="max-w-full">
                <span className="truncate">Cliente: {ticket.client_ref}</span>
              </Badge>
            ) : null}
            {!ticket.partner ? (
              <Badge variant="outline">
                <Lock aria-hidden="true" />
                Interno · solo equipo
              </Badge>
            ) : null}
          </div>
          {ticket.related || ticket.related_from.length > 0 ? (
            <ul className="flex min-w-0 flex-col gap-1 text-sm text-muted-foreground">
              {ticket.related ? (
                <li>
                  Sigue a <RefLink {...ticket.related} />
                </li>
              ) : null}
              {ticket.related_from.map((r) => (
                <li key={r.ticket_ref}>
                  Continúa en <RefLink {...r} />
                </li>
              ))}
            </ul>
          ) : null}
        </header>

        <Opening ticket={ticket} />
        <ContextBlock context={ticket.context} />

        <section aria-labelledby="ticket-history" className="flex min-w-0 flex-col gap-3">
          <h2 id="ticket-history" className="text-sm font-semibold">
            Conversación e historial
          </h2>
          {timeline.length === 0 ? (
            <p className="text-sm text-muted-foreground">Todavía no hay respuestas ni notas.</p>
          ) : (
            <ol className="flex min-w-0 flex-col gap-3">
              {timeline.map((item) => (
                <TimelineItem key={`${item.type}-${item.id}`} item={item} kind={ticket.kind} />
              ))}
            </ol>
          )}
        </section>

        {canOperate ? <TicketComposer ticketRef={ticket.ticket_ref} canReply={canReply} /> : null}
      </div>

      <div className="flex min-w-0 flex-col gap-4">
        <TicketProperties ticket={ticket} operators={operators} canOperate={canOperate} now={now} />
        {ticket.partner_card ? <PartnerCard card={ticket.partner_card} ticketRef={ticket.ticket_ref} canImpersonate={canImpersonate} /> : null}
      </div>
    </div>
  );
}

function RefLink({ ticket_ref, title }: { ticket_ref: string; title: string }) {
  return (
    <Link href={`/tickets/${ticket_ref}`} className="rounded-sm text-primary-text underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring">
      <span className="font-mono">{ticket_ref}</span> · {title}
    </Link>
  );
}

function Avatar({ name, internal = false }: { name: string; internal?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-grid size-8 shrink-0 place-items-center rounded-full text-xs font-medium",
        internal ? "bg-status-warning-bg text-foreground" : "bg-secondary text-secondary-foreground",
      )}
    >
      {initials(name) || "?"}
    </span>
  );
}

function Chip({ icon: Icon, children, className }: { icon: LucideIcon; children: React.ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1 text-xs font-medium text-muted-foreground", className)}>
      <Icon aria-hidden="true" className="size-4 shrink-0" />
      {children}
    </span>
  );
}

function Time({ iso }: { iso: string }) {
  return (
    <time dateTime={iso} className="text-xs text-muted-foreground tabular-nums">
      {moment(iso)}
    </time>
  );
}

function Attachments({ items }: { items: AdminTicketAttachment[] | undefined }) {
  if (!items || items.length === 0) return null;
  return (
    <ul aria-label="Imágenes" className="flex min-w-0 flex-wrap gap-2">
      {items.map((a) => (
        <li key={a.id} className="min-w-0">
          <AttachmentImage attachment={a} />
        </li>
      ))}
    </ul>
  );
}

function Opening({ ticket }: { ticket: AdminTicketDetail }) {
  const author = ticket.opened_by_name?.trim() || (ticket.source === "panel" ? "Auphere" : "Partner");
  const tag =
    ticket.source === "panel" ? (
      ticket.partner && ticket.partner_visible ? (
        <Chip icon={Eye}>Lo ve el partner</Chip>
      ) : (
        <Chip icon={Lock}>Solo equipo</Chip>
      )
    ) : (
      <Chip icon={Eye}>Partner</Chip>
    );
  return (
    <article aria-label={`Apertura de ${ticket.ticket_ref}`} className="flex min-w-0 gap-3">
      <Avatar name={author} />
      <div className="flex min-w-0 flex-1 flex-col gap-3 rounded-md border border-border bg-card p-4">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="min-w-0 font-medium break-words">{author}</span>
          {ticket.partner ? <span className="text-xs text-muted-foreground">{ticket.partner.name}</span> : null}
          <Time iso={ticket.opened_at} />
          <span className="flex-1" />
          {tag}
        </div>
        <p className="text-sm whitespace-pre-wrap text-pretty break-words">{ticket.body}</p>
        <Attachments items={ticket.attachments} />
      </div>
    </article>
  );
}

/** 8.9: the partner's browser wrote this. Text inside `<dd>`, never a link or markup. */
function ContextBlock({ context }: { context: Record<string, unknown> }) {
  const rows = contextRows(context ?? {});
  if (rows.length === 0) return null;
  return (
    <details open className="group min-w-0 rounded-md border border-border bg-card">
      <summary className="flex min-h-10 cursor-pointer items-center gap-2 rounded-md px-4 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <Info aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
        Contexto adjunto
        <span className="flex-1" />
        <span className="text-xs font-normal text-muted-foreground">capturado al enviar</span>
      </summary>
      <div role="group" aria-label="Contexto adjunto" className="border-t border-border px-4 py-3">
        <dl className="grid min-w-0 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          {rows.map((row) => (
            <div key={row.key} className="flex min-w-0 flex-col">
              <dt className="text-xs text-muted-foreground">{row.label}</dt>
              <dd className="min-w-0 font-mono text-xs break-all">{row.text}</dd>
            </div>
          ))}
        </dl>
      </div>
    </details>
  );
}

const EVENT_ICON: Record<string, LucideIcon> = {
  status: History,
  priority: ArrowRight,
  assign: UserRound,
  labels: Tag,
  due: CalendarDays,
  visibility: Eye,
  reminder: Bell,
  link: Link2,
  purge: ImageOff,
};

function priorityWord(value: unknown): string {
  return typeof value === "string" ? (PRIORITY_WORD[value as keyof typeof PRIORITY_WORD] ?? value) : "—";
}

/** One line per change, in the team's words. Unknown kinds still say something. */
export function eventText(item: AdminTicketTimelineItem, kind: string): string {
  const actor = item.actor_name?.trim() || "El sistema";
  const data = item.data ?? {};
  switch (item.kind) {
    case "status":
      return `${actor} cambió el estado: ${item.from_status ? statusWord(kind, item.from_status) : "—"} → ${item.to_status ? statusWord(kind, item.to_status) : "—"}`;
    case "priority":
      return `${actor} cambió la prioridad: ${priorityWord(data.from)} → ${priorityWord(data.to)}`;
    case "assign":
      return typeof data.to_name === "string" && data.to_name ? `${actor} lo asignó a ${data.to_name}` : `${actor} lo dejó sin asignar`;
    case "labels": {
      const labels = Array.isArray(data.labels) ? data.labels.filter((l): l is string => typeof l === "string") : [];
      return labels.length > 0 ? `${actor} dejó las etiquetas: ${labels.join(", ")}` : `${actor} quitó las etiquetas`;
    }
    case "due":
      return typeof data.due_on === "string" && data.due_on ? `${actor} puso la fecha límite: ${dueDate(data.due_on)}` : `${actor} quitó la fecha límite`;
    case "visibility":
      return `${actor} lo mostró al partner`;
    case "reminder":
      return "Recordatorio al partner: lleva 3 días sin responder";
    case "link":
      return "Enlazado con otro ticket";
    case "purge":
      return "Se borraron las capturas, 90 días después de cerrar";
    default:
      return `${actor}: ${item.kind ?? "cambio"}`;
  }
}

function TimelineItem({ item, kind }: { item: AdminTicketTimelineItem; kind: string }) {
  if (item.type === "event") {
    const text = eventText(item, kind);
    const Icon = EVENT_ICON[item.kind ?? ""] ?? History;
    return (
      <li aria-label={text} className="flex min-w-0 items-start gap-2 px-2 text-xs text-muted-foreground">
        <Icon aria-hidden="true" className="size-4 shrink-0" />
        <span className="min-w-0 text-pretty break-words">
          {text} · <Time iso={item.created_at} />
        </span>
      </li>
    );
  }

  const author = item.author_name?.trim() || (item.type === "note" ? "Equipo" : "Auphere");
  if (item.type === "note") {
    return (
      <li aria-label={`Nota interna de ${author}`} className="flex min-w-0 gap-3">
        <Avatar name={author} internal />
        <div data-internal className="flex min-w-0 flex-1 flex-col gap-2 rounded-md border border-status-warning-border bg-status-warning-bg p-4">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span className="min-w-0 font-medium break-words">{author}</span>
            <Time iso={item.created_at} />
            <span className="flex-1" />
            <Chip icon={Lock} className="text-foreground">
              Nota interna · solo equipo
            </Chip>
          </div>
          <p className="text-sm whitespace-pre-wrap text-pretty break-words">{item.body}</p>
        </div>
      </li>
    );
  }

  const fromPartner = item.author_kind === "partner";
  return (
    <li aria-label={`Mensaje de ${author}`} className="flex min-w-0 gap-3">
      <Avatar name={author} />
      <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-md border border-border bg-card p-4">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="min-w-0 font-medium break-words">{author}</span>
          <Time iso={item.created_at} />
          <span className="flex-1" />
          <Chip icon={Eye}>{fromPartner ? "Partner" : "Lo ve el partner"}</Chip>
        </div>
        <p className="text-sm whitespace-pre-wrap text-pretty break-words">{item.body}</p>
        <Attachments items={item.attachments} />
      </div>
    </li>
  );
}

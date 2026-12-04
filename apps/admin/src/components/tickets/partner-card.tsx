import { Building2 } from "lucide-react";
import Link from "next/link";

import type { AdminTicketPartnerCard } from "@/lib/backend";
import { monthYear, statusWord, usd } from "@/lib/tickets";

import { ViewAsButton } from "./view-as-button";

const LINKS: { key: string; label: string }[] = [
  { key: "consumo", label: "Consumo" },
  { key: "modelos", label: "Modelos" },
  { key: "conocimiento", label: "Conocimiento" },
  { key: "auditoria", label: "Auditoría" },
];

/** Only panel paths: the card is the API's, but a link here never leaves the panel. */
const isPanelPath = (href: string | undefined): href is string => typeof href === "string" && /^\/partners\/[0-9a-f-]{36}\/[a-z]+$/i.test(href);

/**
 * Spec 087 (8.7) — the partner next to its ticket: balance, clients, open
 * tickets, since when, its tabs in the panel and its other tickets. «Ver como»
 * opens F5's audited overlay, only for whoever holds `impersonate`.
 */
export function PartnerCard({ card, ticketRef, canImpersonate }: { card: AdminTicketPartnerCard; ticketRef: string; canImpersonate: boolean }) {
  const titleId = `partner-card-${card.id}`;
  const othersId = `partner-others-${card.id}`;
  return (
    <>
      <section aria-labelledby={titleId} className="flex min-w-0 flex-col gap-3 rounded-md border border-border bg-card p-4">
        <div className="flex min-w-0 items-start gap-2">
          <Building2 aria-hidden="true" className="mt-px size-4 shrink-0 text-muted-foreground" />
          <div className="flex min-w-0 flex-col">
            <h2 id={titleId} className="text-sm font-semibold text-balance break-words">
              {card.name}
            </h2>
            <span className="truncate font-mono text-xs text-muted-foreground">{card.slug}</span>
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-3 text-sm">
          <div className="flex min-w-0 flex-col">
            <dt className="text-xs text-muted-foreground">Saldo</dt>
            <dd className="tabular-nums">{usd(card.balance_cents)}</dd>
          </div>
          <div className="flex min-w-0 flex-col">
            <dt className="text-xs text-muted-foreground">Clientes</dt>
            <dd className="tabular-nums">{card.clients.toLocaleString("es")}</dd>
          </div>
          <div className="flex min-w-0 flex-col">
            <dt className="text-xs text-muted-foreground">Abiertos</dt>
            <dd className="tabular-nums">{card.open_tickets === 1 ? "1 ticket" : `${card.open_tickets.toLocaleString("es")} tickets`}</dd>
          </div>
          <div className="flex min-w-0 flex-col">
            <dt className="text-xs text-muted-foreground">Alta</dt>
            <dd>{monthYear(card.created_at)}</dd>
          </div>
        </dl>
        <ul aria-label={`Pestañas de ${card.name}`} className="flex flex-wrap gap-x-3 gap-y-1 text-sm">
          {LINKS.map(({ key, label }) => {
            const href = card.links[key];
            return isPanelPath(href) ? (
              <li key={key}>
                <Link href={href} className="inline-flex min-h-6 items-center rounded-sm text-primary-text underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring">
                  {label}
                </Link>
              </li>
            ) : null;
          })}
        </ul>
        {canImpersonate ? <ViewAsButton partnerId={card.id} partnerName={card.name} ticketRef={ticketRef} /> : null}
      </section>

      <section aria-labelledby={othersId} className="flex min-w-0 flex-col gap-2 rounded-md border border-border bg-card p-4">
        <h2 id={othersId} className="text-sm font-semibold text-balance break-words">
          Otros tickets de {card.name}
        </h2>
        {card.other_tickets.length === 0 ? (
          <p className="text-sm text-muted-foreground">No tiene otros tickets.</p>
        ) : (
          <ul className="flex flex-col gap-1">
            {card.other_tickets.map((o) => (
              <li key={o.ticket_ref}>
                <Link
                  href={`/tickets/${o.ticket_ref}`}
                  className="flex min-h-6 min-w-0 items-baseline gap-2 rounded-sm text-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <span className="shrink-0 font-mono text-xs text-muted-foreground tabular-nums">{o.ticket_ref}</span>
                  <span className="min-w-0 truncate">{o.title}</span>
                  <span className="ml-auto shrink-0 text-xs text-muted-foreground">{statusWord("", o.status)}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        <Link
          href={`/tickets?partner_id=${card.id}`}
          className="inline-flex min-h-6 w-fit items-center rounded-sm text-sm text-primary-text underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          Ver sus tickets abiertos
        </Link>
      </section>
    </>
  );
}

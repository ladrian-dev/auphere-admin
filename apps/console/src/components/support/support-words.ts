import type { MessageKey } from "@/i18n/messages";
import type { PartnerTicketStatus, TicketKind } from "@/lib/backend/support";

/** Spec 087: the partner's words for a ticket's status (never «Bloqueado»). */
export function statusKey(kind: TicketKind, status: PartnerTicketStatus | string): MessageKey {
  if (kind === "idea" && (status === "new" || status === "closed")) return `support.status.${status}.idea` as MessageKey;
  return `support.status.${status}` as MessageKey;
}

export function kindKey(kind: TicketKind): MessageKey {
  return `support.kind.${kind}` as MessageKey;
}

/** «hace 3 h», «ayer», «26 nov» — the last activity of a row. */
export function whenText(iso: string, locale: "es" | "en", now: Date = new Date()): string {
  const at = new Date(iso);
  const minutes = Math.round((now.getTime() - at.getTime()) / 60_000);
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto", style: "short" });
  if (minutes < 1) return rtf.format(0, "minute");
  if (minutes < 60) return rtf.format(-minutes, "minute");
  const hours = Math.round(minutes / 60);
  if (hours < 24) return rtf.format(-hours, "hour");
  const days = Math.round(hours / 24);
  if (days < 7) return rtf.format(-days, "day");
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(at);
}

/** «30 nov, 10:12» — when a message or event happened. */
export function stampText(iso: string, locale: "es" | "en"): string {
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

/** «8 de diciembre» — the day a resolved ticket closes by itself. */
export function dayText(isoDate: string, locale: "es" | "en"): string {
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(`${isoDate}T00:00:00Z`));
}

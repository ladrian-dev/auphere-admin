import { formatTime, wallTime, zoneOrUtc, type Locale, type ZonedFormat } from "@nexus/ui";

import type { InboxAuthor, InboxDetail, InboxThreadItem } from "@/lib/backend/inbox";

/**
 * The Inbox's pure decisions (spec 030, US5–US10). No React, no requests:
 * what the composer offers, how a time reads in the list, where the day
 * separators go, whether a file may be sent. Everything here is what the
 * screen must not get wrong, so it is tested without rendering.
 */

// ── composer ──────────────────────────────────────────────────────────

export type ComposerMode =
  /** Resolved: the box says so and offers to reopen. */
  | { kind: "resolved" }
  /** The agent asked for help and nobody took it yet. `code`: the column's (spec 056, 7.1). */
  | { kind: "waiting"; reason: string | null; code?: string | null }
  /** The agent answers; the person may take over. `windowClosed`: it no longer can (m-24h). */
  | { kind: "agent"; windowClosed?: true; personUntil?: string }
  /** Another person of the business answers. */
  | { kind: "other"; name: string | null }
  /** This person answers; `blocked` says why WhatsApp would refuse a send. */
  | { kind: "mine"; blocked: "window_closed" | "channel_disconnected" | null };

export function composerMode(
  detail: Pick<InboxDetail, "state" | "assignee" | "waiting_reason" | "waiting_code" | "window" | "channel">,
): ComposerMode {
  if (detail.state === "resolved") return { kind: "resolved" };
  if (detail.state === "waiting" && !detail.assignee) return { kind: "waiting", reason: detail.waiting_reason, code: detail.waiting_code ?? null };
  if (detail.state === "agent") {
    if (!detail.window.open) return { kind: "agent", windowClosed: true };
    // Spec 049 (7.3): Instagram / Messenger with Human Agent — past 24 h the
    // agent cannot answer, a person can until the window closes.
    if (detail.window.agent_open === false && detail.window.closes_at) return { kind: "agent", personUntil: detail.window.closes_at };
    return { kind: "agent" };
  }
  if (detail.assignee && !detail.assignee.is_me) return { kind: "other", name: detail.assignee.name };
  if (!detail.channel.connected) return { kind: "mine", blocked: "channel_disconnected" };
  if (!detail.window.open) return { kind: "mine", blocked: "window_closed" };
  return { kind: "mine", blocked: null };
}

/** The API's 409 codes on a send, mapped to the sentence the composer says. */
export const SEND_ERRORS = ["not_assigned_to_you", "window_closed", "channel_disconnected"] as const;
export type SendError = (typeof SEND_ERRORS)[number];
export function sendErrorOf(code: string | null | undefined): SendError | "generic" {
  return (SEND_ERRORS as readonly string[]).includes(code ?? "") ? (code as SendError) : "generic";
}

// ── attachments (R10.3) ───────────────────────────────────────────────

const MB = 1024 * 1024;
/** Same subset the API accepts: checked here first so nobody waits for an upload that will be refused. */
export const ATTACH_RULES: Record<string, { kind: "image" | "document"; maxBytes: number }> = {
  "image/jpeg": { kind: "image", maxBytes: 5 * MB },
  "image/png": { kind: "image", maxBytes: 5 * MB },
  "application/pdf": { kind: "document", maxBytes: 16 * MB },
};
export const ATTACH_ACCEPT = Object.keys(ATTACH_RULES).join(",");

export type AttachCheck = { ok: true } | { ok: false; reason: "type" } | { ok: false; reason: "size"; maxMb: number };

export function checkAttachment(file: { type: string; size: number }): AttachCheck {
  const rule = ATTACH_RULES[file.type];
  if (!rule) return { ok: false, reason: "type" };
  if (file.size > rule.maxBytes) return { ok: false, reason: "size", maxMb: rule.maxBytes / MB };
  return { ok: true };
}

// ── time ──────────────────────────────────────────────────────────────
//
// Spec 091 (T055; requisitos 6.2–6.4): every day and hour of the Inbox is the
// business's — its zone and its format (`zone`, from `liteMe().business`) — and
// never the browser's or the server's. Without a zone, UTC, and the header says
// it does not know it (6.5). The same instant gives the same text anywhere.

type Day = { n: number; year: number };

/** The calendar day of `at` in the business's zone (days since 1970), or `null` if it is not an instant. */
function dayOf(at: string | Date, zone: ZonedFormat): Day | null {
  const d = typeof at === "string" ? new Date(at) : at;
  if (Number.isNaN(d.getTime())) return null;
  const w = wallTime(d, zoneOrUtc(zone.timeZone));
  return { n: Date.UTC(w.year, w.month - 1, w.day) / 86_400_000, year: w.year };
}

export type DayLabel = { kind: "today" } | { kind: "yesterday" } | { kind: "date"; text: string };

/** The day separator of the thread: «Hoy», «Ayer» or the date, in the business's calendar. */
export function dayLabel(at: string, now: Date, locale: Locale, zone: ZonedFormat): DayLabel {
  const day = dayOf(at, zone);
  const today = dayOf(now, zone);
  if (!day || !today) return { kind: "date", text: "—" };
  if (day.n === today.n) return { kind: "today" };
  if (day.n === today.n - 1) return { kind: "yesterday" };
  const sameYear = day.year === today.year;
  return {
    kind: "date",
    text: new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "long",
      ...(sameYear ? {} : { year: "numeric" }),
      timeZone: zoneOrUtc(zone.timeZone),
    }).format(new Date(at)),
  };
}

/** The time in a row of the list: the hour today, then «Ayer», then the date. */
export function listTime(at: string, now: Date, locale: Locale, zone: ZonedFormat): DayLabel | { kind: "time"; text: string } {
  const day = dayOf(at, zone);
  const today = dayOf(now, zone);
  if (day && today && day.n === today.n) return { kind: "time", text: clock(at, locale, zone) };
  return dayLabel(at, now, locale, zone);
}

/** Spec 049 (7.3): «sábado, 27 de noviembre, 11:00» — until when a person can still answer. */
export function untilLabel(at: string, locale: Locale, zone: ZonedFormat): string {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return "—";
  const date = new Intl.DateTimeFormat(locale, { weekday: "long", day: "numeric", month: "long", timeZone: zoneOrUtc(zone.timeZone) }).format(d);
  return `${date}${locale === "en" ? " at " : ", "}${clock(at, locale, zone)}`;
}

/** «9:15 p. m.» or «21:15»: the hour in the business's zone and format. */
export function clock(at: string, locale: Locale, zone: ZonedFormat): string {
  return formatTime(at, locale, zone);
}

/** Spec 045 (R3.1): how long a conversation has waited for a person, in whole units. */
export type WaitingFor = { unit: "now" | "min" | "h" | "d"; n: number };

export function waitingFor(since: string, now: Date): WaitingFor | null {
  const start = new Date(since).getTime();
  if (Number.isNaN(start)) return null;
  // A browser clock a little ahead of the server's must not read as a negative wait.
  const minutes = Math.floor(Math.max(0, now.getTime() - start) / 60_000);
  if (minutes < 1) return { unit: "now", n: 0 };
  if (minutes < 60) return { unit: "min", n: minutes };
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return { unit: "h", n: hours };
  return { unit: "d", n: Math.floor(hours / 24) };
}

/** Thread items with a separator wherever the business's day changes. */
export type ThreadRow = { kind: "day"; key: string; at: string } | { kind: "item"; key: string; item: InboxThreadItem };

export function withDaySeparators(items: InboxThreadItem[], zone: ZonedFormat): ThreadRow[] {
  const rows: ThreadRow[] = [];
  let last: number | null | undefined;
  for (const item of items) {
    const day = dayOf(item.at, zone)?.n ?? null;
    if (last === undefined || day !== last) rows.push({ kind: "day", key: `day-${item.at}`, at: item.at });
    rows.push({ kind: "item", key: item.id, item });
    last = day;
  }
  return rows;
}

// ── who ───────────────────────────────────────────────────────────────

export function initialsOf(name: string | null | undefined): string {
  const parts = (name ?? "").split(/\s+/).filter((p) => /^\p{L}/u.test(p));
  if (!parts.length) return "·";
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase();
}

/** Spec 082 (5.4): the WhatsApp username as «@usuario», whether or not Meta sent the «@». */
export function atUsername(username: string | null | undefined): string | null {
  const bare = (username ?? "").trim().replace(/^@+/, "");
  return bare ? `@${bare}` : null;
}

/** Same person in two readings — a list row and the thread — compares equal. */
export function isMe(author: InboxAuthor | null | undefined): boolean {
  return Boolean(author && author.kind === "member" && author.is_me);
}

/** Spec 064 (requisito 5.1): the terms the Inbox offers for closing a silent conversation, in hours. */
export const INBOX_AUTOCLOSE_HOURS = [24, 72, 168, 720] as const;
export type InboxAutoclose = (typeof INBOX_AUTOCLOSE_HOURS)[number];

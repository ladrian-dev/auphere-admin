"use client";

import { MessageSquareOff } from "lucide-react";
import * as React from "react";

import { cn } from "@nexus/ui";

import { useT } from "@/i18n/client";
import type { InboxAuthor, InboxNoReplyReason, InboxQuote, InboxReaction } from "@/lib/backend/inbox";

/**
 * Spec 103: what goes around a message — the one it answers (1.4), the
 * reactions it got (1.5, 2.4) and why the agent did not answer it (4.1).
 */

type T = ReturnType<typeof useT>;

function whoWrote(author: InboxAuthor, t: T): string {
  switch (author.kind) {
    case "contact":
      return t("inbox.who.customer");
    case "member":
      return author.is_me ? t("inbox.who.you") : (author.name ?? t("inbox.who.someone"));
    case "operator":
      return t("inbox.who.operator");
    default:
      return t("inbox.who.agent");
  }
}

/**
 * A piece of the quoted message, resolved by the API inside this conversation
 * only (D4). Not stored: «Mensaje anterior». Deleted: «Mensaje eliminado», and
 * never its text.
 */
export function Quote({ quote }: { quote: InboxQuote }) {
  const t = useT();
  return (
    <blockquote data-slot="quote" className="flex max-w-full min-w-0 flex-col border-l-2 border-border pl-2 text-xs text-muted-foreground">
      <span className="sr-only">{`${t("inbox.quote")}: `}</span>
      {!quote.deleted && !quote.missing && quote.text ? (
        <>
          {quote.author ? <span className="font-medium text-foreground">{whoWrote(quote.author, t)}</span> : null}
          <span dir="auto" className="line-clamp-2 [overflow-wrap:anywhere]">
            {quote.text}
          </span>
        </>
      ) : (
        <span className="italic">{quote.deleted ? t("inbox.quote.deleted") : t("inbox.quote.missing")}</span>
      )}
    </blockquote>
  );
}

function reactionBy(author: InboxAuthor, t: T): string {
  switch (author.kind) {
    case "contact":
      return t("inbox.reaction.customer");
    case "member":
      return author.is_me ? t("inbox.reaction.you") : author.name ? t("inbox.reaction.member", { name: author.name }) : t("inbox.reaction.team");
    case "operator":
      return t("inbox.reaction.operator");
    default:
      return t("inbox.reaction.agent");
  }
}

/** The last reaction of each author, on the message it answers (D3). The screen reader hears whose. */
export function Reactions({ reactions, align }: { reactions: InboxReaction[]; align: "start" | "end" }) {
  const t = useT();
  if (!reactions.length) return null;
  return (
    <ul aria-label={t("inbox.reactions")} className={cn("flex flex-wrap gap-1", align === "end" ? "justify-end" : "justify-start")}>
      {reactions.map((r, i) => (
        <li key={`${r.emoji}-${i}`} className="inline-flex min-h-6 items-center rounded-full bg-card px-2 text-sm leading-none ring-1 ring-border">
          {r.emoji}
          <span className="sr-only">{reactionBy(r.author, t)}</span>
        </li>
      ))}
    </ul>
  );
}

/** The words of each reason of the 102. A code the console does not know says nothing — never the code itself. */
export function noReplyText(reason: InboxNoReplyReason | string | null | undefined, t: T): string | null {
  switch (reason) {
    case "reaction":
      return t("inbox.noReply.reaction");
    case "edit":
      return t("inbox.noReply.edit");
    case "delete":
      return t("inbox.noReply.delete");
    case "closing":
      return t("inbox.noReply.closing");
    case "unreadable_repeat":
      return t("inbox.noReply.unreadable_repeat");
    case "human_takeover":
      return t("inbox.noReply.human_takeover");
    case "paused":
      return t("inbox.noReply.paused");
    default:
      return null;
  }
}

/**
 * «El agente no respondió: …», a quiet line under the message that caused it
 * (4.1): a correct silence must not look like a failure.
 */
export function NoReplyLine({ reason, side }: { reason: InboxNoReplyReason | null | undefined; side: "start" | "end" }) {
  const t = useT();
  const text = noReplyText(reason, t);
  if (!text) return null;
  return (
    <p
      data-slot="no-reply"
      className={cn(
        "flex max-w-[72%] items-start gap-1 text-xs text-muted-foreground text-pretty",
        // Under the bubble, past the contact's avatar (size-7 + gap-2).
        side === "start" ? "self-start pl-9" : "self-end",
      )}
    >
      <MessageSquareOff className="mt-px size-3 shrink-0" aria-hidden="true" />
      {text}
    </p>
  );
}

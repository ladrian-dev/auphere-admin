import { AlertTriangle } from "lucide-react";
import * as React from "react";

import { Button, Skeleton } from "@nexus/ui";

import { useLocale, useT } from "@/i18n/client";
import type { InboxThreadItem } from "@/lib/backend/inbox";

import { escalatedText, eventText } from "./event-text";
import { noReplyText } from "./formats";
import { clock, dayLabel, withDaySeparators } from "./inbox-model";
import { useInboxZone } from "./inbox-zone";
import type { LoadCommentPost } from "./comment-post";
import { MessageBubble } from "./message-bubble";

/**
 * The messages of one conversation, oldest at the top (spec 030, R8).
 * Messages and what happened to the conversation (the agent asked for
 * help, someone took over…) are interleaved in the order they happened.
 * «Ver mensajes anteriores» pages backwards; a new message scrolls to the
 * bottom only when the reader was already there — never yanks someone who
 * is reading further up.
 */
export function Thread({
  items,
  hasOlder,
  loadingOlder,
  contactId,
  contactInitials,
  now,
  onOlder,
  onCorrect,
  loadCommentPost,
}: {
  items: InboxThreadItem[];
  hasOlder: boolean;
  loadingOlder: boolean;
  /** Spec 082 (5.1): the conversation id, which gives the contact their colour. */
  contactId?: string;
  contactInitials: string;
  now: Date;
  onOlder: () => void;
  /** Spec 047 (52.1): «Corregir esta respuesta» sobre cada respuesta del agente. */
  onCorrect?: (item: InboxThreadItem) => void;
  loadCommentPost?: LoadCommentPost;
}) {
  const t = useT();
  const locale = useLocale();
  const zone = useInboxZone();
  const ref = React.useRef<HTMLDivElement>(null);
  const atBottom = React.useRef(true);
  const lastId = items[items.length - 1]?.id;

  React.useLayoutEffect(() => {
    const el = ref.current;
    if (el && atBottom.current) el.scrollTop = el.scrollHeight;
  }, [lastId]);

  // Spec 103 (D3): a reaction sits on its message. Its own row only paints the
  // reason the agent did not answer — without one it is nothing, and leaves no
  // date header behind.
  const rows = withDaySeparators(
    items.filter((i) => !(i.type === "message" && i.format === "reaction" && !noReplyText(i.no_reply_reason, t))),
    zone,
  );
  return (
    <div
      ref={ref}
      role="log"
      aria-label={t("inbox.thread")}
      aria-live="polite"
      // A thread with no link or button inside still scrolls: it takes the
      // focus so the keyboard can scroll it (WCAG 2.1.1, axe
      // `scrollable-region-focusable`).
      tabIndex={0}
      onScroll={(e) => {
        const el = e.currentTarget;
        atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
      }}
      className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-5 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring md:px-6"
    >
      {hasOlder ? (
        <Button type="button" variant="ghost" size="sm" className="self-center" disabled={loadingOlder} onClick={onOlder}>
          {t("inbox.thread.older")}
        </Button>
      ) : null}
      {rows.map((row) => {
        if (row.kind === "day") {
          const d = dayLabel(row.at, now, locale, zone);
          return (
            <p key={row.key} className="self-center py-1 text-xs font-medium text-muted-foreground">
              {d.kind === "today" ? t("inbox.time.today") : d.kind === "yesterday" ? t("inbox.time.yesterday") : d.text}
            </p>
          );
        }
        const item = row.item;
        return item.type === "event" ? (
          <EventLine key={row.key} item={item} time={clock(item.at, locale, zone)} />
        ) : (
          <MessageBubble
            key={row.key}
            item={item}
            contactId={contactId}
            contactInitials={contactInitials}
            loadCommentPost={loadCommentPost}
            onCorrect={onCorrect && item.direction === "outbound" && item.author?.kind === "agent" ? () => onCorrect(item) : undefined}
          />
        );
      })}
    </div>
  );
}

/** What happened to the conversation, in its place in the thread. */
function EventLine({ item, time }: { item: InboxThreadItem; time: string }) {
  const t = useT();
  if (item.kind === "escalated") {
    return (
      <p
        role="note"
        className="flex max-w-xl items-start gap-2 self-center rounded-md bg-status-warning-bg px-3 py-2 text-sm text-status-warning-text ring-1 ring-status-warning-border ring-inset"
      >
        <AlertTriangle className="mt-px size-4 shrink-0" aria-hidden="true" />
        <span className="text-pretty">
          {escalatedText(item.detail, t)} · {time}
        </span>
      </p>
    );
  }
  const text = eventText(item.kind, item.author, item.detail, t);
  return (
    <p className="self-center px-3 text-center text-xs text-muted-foreground text-pretty">
      {text} · {time}
    </p>
  );
}

export function ThreadSkeleton({ label }: { label: string }) {
  return (
    <div role="status" aria-label={label} className="flex min-h-0 flex-1 flex-col gap-3 px-4 py-5 md:px-6">
      <Skeleton className="h-10 w-3/5 self-start" />
      <Skeleton className="h-16 w-1/2 self-end" />
      <Skeleton className="h-10 w-2/5 self-start" />
      <Skeleton className="h-12 w-3/5 self-end" />
    </div>
  );
}

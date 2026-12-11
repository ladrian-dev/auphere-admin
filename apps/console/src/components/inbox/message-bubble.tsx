import { AlertTriangle, PencilLine } from "lucide-react";

import { useLocale, useT } from "@/i18n/client";
import type { InboxThreadItem } from "@/lib/backend/inbox";

import { CommentPost, type LoadCommentPost } from "./comment-post";
import { ContactAvatar } from "./contact-avatar";
import { MessageBody, NoReplyLine, Quote, Reactions } from "./formats";

import { clock } from "./inbox-model";
import { useInboxZone } from "./inbox-zone";

/**
 * One message of the thread (spec 030, R8). The contact on the left; the
 * agent, a person of the business and the Auphere team on the right, each
 * in its own tone so a glance says who wrote. An outbound says whether it
 * arrived; a failed one says why (R8.4).
 *
 * Spec 103: inside, each format as what it is (`formats/`), with the message
 * it answers above, its reactions below, «editado», and — under the bubble —
 * why the agent did not answer it. A reaction, an edit or a deletion of
 * WhatsApp is not a bubble of its own: a reaction sits on its message, the
 * other two are a quiet line.
 */
export function MessageBubble({
  item,
  contactId,
  contactInitials,
  onCorrect,
  loadCommentPost,
}: {
  loadCommentPost?: LoadCommentPost;
  item: InboxThreadItem;
  /** Spec 082 (5.1): the conversation id — the same colour as the list, the header and the panel. */
  contactId?: string;
  contactInitials: string;
  /** Spec 047 (52.1): «Corregir esta respuesta», solo sobre una respuesta del agente. */
  onCorrect?: () => void;
}) {
  const t = useT();
  const locale = useLocale();
  const time = clock(item.at, locale, useInboxZone());
  const inbound = item.direction === "inbound";
  const author = item.author;

  const deleted = Boolean(item.deleted || item.unsent);
  const edited = item.edited && !deleted ? ` · ${t("inbox.message.edited")}` : "";

  // Spec 103: the rows of a change are not bubbles (D3).
  if (item.format === "reaction") return <NoReplyLine reason={item.no_reply_reason} side={inbound ? "start" : "end"} />;
  if (item.format === "edit" || item.format === "delete") {
    return (
      <>
        <p data-slot="message-change" className="self-start pl-9 text-xs text-muted-foreground italic text-pretty">
          {item.format === "edit" ? t("inbox.format.edit") : t("inbox.format.delete")} · {time}
        </p>
        <NoReplyLine reason={item.no_reply_reason} side="start" />
      </>
    );
  }

  if (inbound) {
    return (
      <>
        <div data-slot="message-bubble" className="flex max-w-[72%] items-end gap-2 self-start">
          <ContactAvatar conversationId={contactId ?? ""} initials={contactInitials} className="mb-5 size-7 text-xs" />
          <div className="flex min-w-0 flex-col items-start gap-1">
            {item.comment && loadCommentPost ? <CommentPost messageId={item.id} load={loadCommentPost} /> : null}
            {item.quote && !deleted ? <Quote quote={item.quote} /> : null}
            {/* Deleted (decision 2): emptied, and it says so — once, not with the API's sentence as well. */}
            {deleted ? (
              <span className="text-sm text-muted-foreground italic">{t("inbox.message.unsent")}</span>
            ) : (
              <MessageBody item={item} textTone="contact" />
            )}
            {item.opted_out ? <span className="text-sm text-muted-foreground italic">{t("inbox.message.opted_out")}</span> : null}
            {item.reactions?.length ? <Reactions reactions={item.reactions} align="start" /> : null}
            <span className="text-xs text-muted-foreground">
              {time}
              {edited}
            </span>
          </div>
        </div>
        <NoReplyLine reason={item.no_reply_reason} side="start" />
      </>
    );
  }

  const who =
    author?.kind === "member"
      ? author.is_me
        ? t("inbox.who.you")
        : (author.name ?? t("inbox.who.someone"))
      : author?.kind === "operator"
        ? t("inbox.who.operator")
        : t("inbox.who.agent");
  const tone = author?.kind === "agent" || !author ? "agent" : "person";
  const failed = item.delivery === "failed";

  return (
    <div data-slot="message-bubble" className="flex max-w-[72%] min-w-0 flex-col items-end gap-1 self-end">
      {item.quote ? <Quote quote={item.quote} /> : null}
      <MessageBody item={item} textTone={tone} />
      {item.reactions?.length ? <Reactions reactions={item.reactions} align="end" /> : null}
      <span className="flex flex-wrap items-center justify-end gap-1 text-xs text-muted-foreground">
        <span>
          {who} · {time}
          {edited}
        </span>
        {item.delivery && !failed ? <span>· {deliveryText(item.delivery, t)}</span> : null}
      </span>
      {failed ? (
        <span role="status" className="flex items-center gap-1 text-xs text-status-danger-text">
          <AlertTriangle className="size-3" aria-hidden="true" />
          {failureText(item.failure_reason, t)}
        </span>
      ) : null}
      {onCorrect && author?.kind === "agent" ? (
        <button
          type="button"
          onClick={onCorrect}
          data-slot="correct-answer"
          className="inline-flex min-h-6 items-center gap-1 rounded-sm px-1 text-xs font-medium text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <PencilLine className="size-3" aria-hidden="true" />
          {t("lite.correct.open")}
        </button>
      ) : null}
    </div>
  );
}

function deliveryText(d: NonNullable<InboxThreadItem["delivery"]>, t: ReturnType<typeof useT>): string {
  switch (d) {
    case "pending":
      return t("inbox.delivery.pending");
    case "sent":
      return t("inbox.delivery.sent");
    case "delivered":
      return t("inbox.delivery.delivered");
    case "read":
      return t("inbox.delivery.read");
    default:
      return t("inbox.delivery.failed");
  }
}

/** What the provider answered goes to the logs: a person reads why in their words (INC-59). */
const RAW_FAILURE = /MetaAPIError|Meta API error|Exception|Traceback|\(#\d+\)/;

function failureText(reason: string | null | undefined, t: ReturnType<typeof useT>): string {
  if (reason?.includes("HUMAN_AGENT")) return t("inbox.delivery.failed.human_agent");
  if (!reason || RAW_FAILURE.test(reason)) return t("inbox.delivery.failed");
  return t("inbox.delivery.failed.reason", { reason });
}

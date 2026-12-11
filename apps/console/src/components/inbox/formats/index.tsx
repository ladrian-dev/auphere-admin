"use client";

import * as React from "react";

import { cn } from "@nexus/ui";

import type { InboxFormat, InboxThreadItem } from "@/lib/backend/inbox";

import { ContactsCard, InteractiveCard, LocationCard, OrderCard, ReplyCard, SharedCard, StoryCard, TemplateCard, UnsupportedCard } from "./cards";
import { FileBody, fileKind } from "./files";
import type { Tone } from "./frame";
import { FILE_FORMATS, readContacts, readInteractive, readLocation, readOrder, readReply, readShared, readTemplate, readUnsupported } from "./read";

export { NoReplyLine, Quote, Reactions, noReplyText } from "./around";

/**
 * Spec 103: each message painted as what it is (requisitos 1 y 2).
 *
 * One rule decides what shows, so nothing reads twice. The API's `text` is
 * always a readable sentence (for the 1.3.1 app, 5.2), and for a card format it
 * already says what the card says («Ubicación: Casa»):
 *
 * - **a file** (image, sticker, audio, video, document): the file, and `text`
 *   under it as its caption — both, never one instead of the other (1.3);
 * - **a card** (location, contacts, choice, order, post, story, template,
 *   buttons, unsupported): the card from `details`; `text` only if `details`
 *   did not come or is unusable;
 * - **a post or a story**: the card and the customer's own words (`caption`);
 * - **text**, or an API without `format` (before the 103): `text`, as always.
 */
export function formatOf(item: InboxThreadItem): InboxFormat {
  if (item.format) return item.format;
  // An API before the 103: the file says what it is, the rest is text.
  return item.media?.kind ? fileKind(item.media.kind) : "text";
}

/** Rows that are not a bubble of their own: a reaction sits on its message (D3), an edit or a deletion is a line. */
export function isChangeRow(item: InboxThreadItem): boolean {
  return item.type === "message" && (item.format === "reaction" || item.format === "edit" || item.format === "delete");
}

type TextTone = "contact" | "agent" | "person";

export function MessageBody({ item, textTone }: { item: InboxThreadItem; textTone: TextTone }) {
  const format = formatOf(item);
  // Files keep the surface they always had: the agent's on muted, a person's on ink.
  const fileTone: Tone = textTone === "person" ? "inverse" : "muted";
  const cardTone: Tone = textTone === "contact" ? "muted" : textTone === "agent" ? "agent" : "inverse";
  const text = item.text || null;

  if (FILE_FORMATS.has(format) || format === "text") {
    return (
      <>
        <FileBody item={item} tone={fileTone} />
        {text ? <MessageText tone={textTone}>{text}</MessageText> : null}
      </>
    );
  }

  const card = cardFor(format, item, cardTone);
  if (format === "shared" || format === "story") {
    const caption = card ? readShared(item.details)?.caption : text;
    return (
      <>
        <FileBody item={item} tone={fileTone} />
        {card}
        {caption ? <MessageText tone={textTone}>{caption}</MessageText> : null}
      </>
    );
  }
  return (
    <>
      <FileBody item={item} tone={fileTone} />
      {card ?? (text ? <MessageText tone={textTone}>{text}</MessageText> : null)}
    </>
  );
}

function cardFor(format: InboxFormat, item: InboxThreadItem, tone: Tone): React.ReactNode {
  const d = item.details;
  switch (format) {
    case "location": {
      const view = readLocation(d);
      return view ? <LocationCard view={view} tone={tone} /> : null;
    }
    case "contacts": {
      const contacts = readContacts(d);
      return contacts ? <ContactsCard contacts={contacts} tone={tone} /> : null;
    }
    case "interactive_reply": {
      const title = readReply(d);
      return title ? <ReplyCard title={title} tone={tone} /> : null;
    }
    case "order": {
      const view = readOrder(d);
      return view ? <OrderCard view={view} tone={tone} /> : null;
    }
    case "shared": {
      const view = readShared(d);
      return view ? <SharedCard view={view} tone={tone} /> : null;
    }
    case "story": {
      const view = readShared(d);
      return view ? <StoryCard view={view} tone={tone} /> : null;
    }
    case "unsupported": {
      const what = readUnsupported(d);
      return what ? <UnsupportedCard what={what} tone={tone} /> : null;
    }
    case "template": {
      const view = readTemplate(d);
      return view ? <TemplateCard view={view} tone={tone} /> : null;
    }
    case "interactive": {
      const view = readInteractive(d);
      return view ? <InteractiveCard view={view} tone={tone} /> : null;
    }
    default:
      return null;
  }
}

/**
 * The words of a message. `dir="auto"`: a message in Arabic or Hebrew runs
 * right to left inside its bubble; a long word or a run of emojis wraps.
 */
export function MessageText({ tone, children }: { tone: TextTone; children: string }) {
  return (
    <p
      dir="auto"
      className={cn(
        "max-w-full rounded-md px-3 py-2 text-sm leading-relaxed whitespace-pre-wrap text-pretty [overflow-wrap:anywhere]",
        tone === "contact" && "bg-muted text-foreground",
        // Primary at 15 % — not `accent-soft`: that pistachio does not follow
        // the theme, and under dark `text-foreground` it read light on light.
        tone === "agent" && "bg-primary/15 text-foreground",
        tone === "person" && "bg-bg-inverse text-fg-on-dark",
      )}
    >
      {children}
    </p>
  );
}

import type { ReactNode } from "react";

import type { ThreadItem } from "@/api/endpoints";
import type { Locale, T } from "@/i18n/t";
import type { Palette } from "@/theme/tokens.gen";
import { Text } from "@/ui/text";

import { ContactsCard, InteractiveCard, LocationCard, OrderCard, orderLine, ReplyCard, SharedCard, storyTitle, StoryCard, TemplateCard, UnsupportedCard, money } from "./cards";
import { FileBody, kindName, playsHere } from "./files";
import {
  docType,
  FILE_FORMATS,
  fileKind,
  fileSize,
  formatKey,
  knownKind,
  formatOf,
  readContacts,
  readInteractive,
  readLocation,
  readOrder,
  readReply,
  readShared,
  readTemplate,
  readUnsupported,
  type Format,
} from "./read";

export { ChangeLine, NoReplyLine, QuoteBlock, ReactionPills, quoteWords, reactionWords } from "./around";
export { BubbleActionsProvider, InsetProvider, useBubbleActions } from "./frame";
export { formatKey, formatOf, isChangeRow, isDeleted, visibleItems } from "./read";

/**
 * Spec 103: each message painted as what it is (requisitos 1 y 2), the same
 * rule as the console's (`apps/console/src/components/inbox/formats/index.tsx`),
 * so nothing reads twice. The API's `text` is always a readable sentence (for
 * the 1.3.1 app, 5.2), and for a card it already says what the card says:
 *
 * - **a file** (image, sticker, audio, video, document): the file, and `text`
 *   under it as its caption — both, never one instead of the other (1.3);
 * - **a card** (place, contact, choice, order, template, buttons,
 *   unsupported): the card from `details`; `text` only if `details` did not
 *   come or is unusable;
 * - **a post or a story**: the card and the customer's own words (`caption`);
 * - **text**, or an API without `format` (before the 103): `text`, as always.
 */
type Inks = { tone: keyof Palette; quiet: keyof Palette };

export function MessageBody({ item, inks, t, locale, onOpen }: { item: ThreadItem; inks: Inks; t: T; locale: Locale; onOpen: (messageId: string, mime: string | null) => void }) {
  const format = formatOf(item);
  const text = item.text || null;
  // 6.1: any `media`, even one with no kind, is drawn — a file not kept says so, never an empty space.
  const file = item.media ? (
    <FileBody id={item.id} media={item.media} tone={inks.tone} t={t} locale={locale} onOpen={onOpen} storyCopy={format === "story"} />
  ) : null;
  const words = (s: string | null | undefined) =>
    s ? (
      <Text variant="body" tone={inks.tone} selectable>
        {s}
      </Text>
    ) : null;
  if (FILE_FORMATS.has(format) || format === "text") {
    return (
      <>
        {file}
        {words(text)}
      </>
    );
  }
  if (format === "shared" || format === "story") {
    // The file of a post or a story (its picture, or that it could not be kept) goes inside its card.
    const view = readShared(item.details);
    const Card = format === "story" ? StoryCard : SharedCard;
    if (!view) {
      return (
        <>
          {file}
          {words(text)}
        </>
      );
    }
    return (
      <>
        <Card view={view} {...inks} t={t}>
          {file}
        </Card>
        {words(view.caption)}
      </>
    );
  }
  const card = cardFor(format, item, inks, t, locale);
  return (
    <>
      {file}
      {card ?? words(text)}
    </>
  );
}

function cardFor(format: Format, item: ThreadItem, inks: Inks, t: T, locale: Locale): ReactNode {
  const d = item.details;
  const p = { ...inks, t };
  switch (format) {
    case "location": {
      const view = readLocation(d);
      return view ? <LocationCard view={view} {...p} /> : null;
    }
    case "contacts": {
      const view = readContacts(d);
      return view ? <ContactsCard view={view} {...p} /> : null;
    }
    case "interactive_reply": {
      const view = readReply(d);
      return view ? <ReplyCard view={view} {...p} /> : null;
    }
    case "order": {
      const view = readOrder(d);
      return view ? <OrderCard view={view} {...p} locale={locale} /> : null;
    }
    case "unsupported": {
      const view = readUnsupported(d);
      return view ? <UnsupportedCard view={view} {...p} /> : null;
    }
    case "template": {
      const view = readTemplate(d);
      return view ? <TemplateCard view={view} {...p} /> : null;
    }
    case "interactive": {
      const view = readInteractive(d);
      return view ? <InteractiveCard view={view} {...p} /> : null;
    }
    default:
      return null;
  }
}

/**
 * What the screen reader hears of a message's body (7.1): its format by name,
 * what its card or file says, and the words shown — in the order they are
 * drawn, each part once.
 */
export function bodyWords(item: ThreadItem, t: T, locale: Locale): string[] {
  const format = formatOf(item);
  const out: (string | null | undefined)[] = [];
  const key = formatKey(format);
  const media = item.media;
  if (media) {
    // A story's picture not kept comes as a «document»: it is «Archivo» (see `FileBody`).
    const known = format === "story" && media.stored === false ? null : knownKind(media.kind);
    out.push(kindName(known, t));
    const kind = fileKind(media.kind);
    if (media.stored === false) out.push(t("inbox.file.missing"));
    else if (kind === "document") out.push(media.filename, [docType(media.mime, media.filename), fileSize(media.size_bytes, locale)].filter(Boolean).join(" · "));
    // The partial state is known before anything loads (the type and the phone): it is said, not only drawn (T037).
    else if ((kind === "audio" || kind === "video") && !playsHere(kind, media.mime)) out.push(t("inbox.file.unplayable"));
  }
  if (FILE_FORMATS.has(format) || format === "text") {
    out.push(item.text, media?.transcript ? t("inbox.media.transcript", { text: media.transcript }) : null);
    return clean(out);
  }
  const card = cardWords(format, item, t, locale);
  if (!card) {
    if (!media && key) out.push(t(key));
    out.push(item.text);
    return clean(out);
  }
  if (format === "shared" || format === "story") {
    // Read in the order it is drawn: the card's title, its file (inside the card), the rest of the card.
    const [title, ...rest] = card;
    return clean([title, ...out, ...rest, readShared(item.details)?.caption]);
  }
  out.push(...card);
  return clean(out);
}

function cardWords(format: Format, item: ThreadItem, t: T, locale: Locale): (string | null | undefined)[] | null {
  const d = item.details;
  switch (format) {
    case "location": {
      const v = readLocation(d);
      return v ? [t("inbox.format.location"), v.name, v.address] : null;
    }
    case "contacts": {
      const v = readContacts(d);
      return v ? [t("inbox.format.contacts"), ...v.flatMap((c) => [c.name, ...c.phones])] : null;
    }
    case "interactive_reply": {
      const v = readReply(d);
      return v ? [t("inbox.format.reply.chose", { title: v })] : null;
    }
    case "order": {
      const v = readOrder(d);
      if (!v) return null;
      const more = v.items.length - 3;
      return [
        t("inbox.format.order"),
        ...v.items.slice(0, 3).map((i) => orderLine(i, locale)),
        more > 0 ? t("inbox.format.order.more", { count: more }) : null,
        v.total ? t("inbox.format.order.total", { amount: money(v.total.amount, v.total.currency, locale) }) : null,
        v.note ? t("inbox.format.order.note", { note: v.note }) : null,
      ];
    }
    case "shared": {
      const v = readShared(d);
      return v ? [t("inbox.format.shared"), v.text] : null;
    }
    case "story": {
      const v = readShared(d);
      return v ? [storyTitle(v, t), v.text] : null;
    }
    case "unsupported": {
      const v = readUnsupported(d);
      return v ? [t("inbox.format.unsupported.what", { what: v })] : null;
    }
    case "template": {
      const v = readTemplate(d);
      return v ? [t("inbox.format.template.name", { name: v.name }), ...v.values.map((x) => (x.name ? `${x.name}: ${x.value}` : x.value))] : null;
    }
    case "interactive": {
      const v = readInteractive(d);
      return v ? [v.header, v.body, v.footer, ...v.options, v.cta?.text] : null;
    }
    default:
      return null;
  }
}

function clean(parts: (string | null | undefined)[]): string[] {
  return parts.filter((p): p is string => Boolean(p && p.trim()));
}

"use client";

import { CircleDashed, HelpCircle, LayoutTemplate, MapPin, MousePointerClick, Share2, ShoppingBag, UserRound } from "lucide-react";
import * as React from "react";

import { cn } from "@nexus/ui";

import { useLocale, useT } from "@/i18n/client";
import { formatUnits } from "@/lib/amount";

import { CardTitle, FormatCard, OutsideLink, quiet, type Tone } from "./frame";
import type { ContactView, InteractiveView, LocationView, OrderView, SharedView, TemplateView } from "./read";

/**
 * Spec 103 (1.1, 2.1, 2.2): what is not a file, as a card. Each one paints the
 * `details` the API checked; the bubble falls back to the readable `text` when
 * they do not come (see `index.tsx`). Nothing here is a new action: the Inbox
 * shows (decision 1) — the only links lead out, to a map or a post.
 */

/** A place: its name, its address and «Abrir en el mapa» — only with valid coordinates (D6). */
export function LocationCard({ view, tone }: { view: LocationView; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.location")} format="location" tone={tone} wide>
      <CardTitle icon={MapPin}>{view.name ?? t("inbox.format.location")}</CardTitle>
      {view.address ? <span className={cn("text-xs", quiet[tone])}>{view.address}</span> : null}
      {view.map ? (
        <OutsideLink href={view.map} tone={tone}>
          {t("inbox.format.location.map")}
        </OutsideLink>
      ) : null}
    </FormatCard>
  );
}

/** A contact card: the name and the phones. Without a phone, only the name. */
export function ContactsCard({ contacts, tone }: { contacts: ContactView[]; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.contacts")} format="contacts" tone={tone} wide>
      {contacts.map((c, i) => (
        <span key={i} className="flex min-w-0 flex-col gap-1">
          <CardTitle icon={UserRound}>{c.name}</CardTitle>
          {c.phones.length ? (
            <ul aria-label={t("inbox.format.contacts.phones", { name: c.name })} className={cn("flex flex-col pl-6 text-xs tabular-nums", quiet[tone])}>
              {c.phones.map((p, j) => (
                <li key={j}>{p}</li>
              ))}
            </ul>
          ) : null}
        </span>
      ))}
    </FormatCard>
  );
}

/** The button or list option the customer picked. */
export function ReplyCard({ title, tone }: { title: string; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.reply")} format="interactive_reply" tone={tone}>
      <CardTitle icon={MousePointerClick}>{t("inbox.format.reply.chose", { title })}</CardTitle>
    </FormatCard>
  );
}

/** A WhatsApp cart: the first three products with their quantity, «y N más», and the total if it came. */
export function OrderCard({ view, tone }: { view: OrderView; tone: Tone }) {
  const t = useT();
  const locale = useLocale();
  const shown = view.items.slice(0, 3);
  const more = view.items.length - shown.length;
  return (
    <FormatCard label={t("inbox.format.order")} format="order" tone={tone} wide>
      <CardTitle icon={ShoppingBag}>{t("inbox.format.order")}</CardTitle>
      <ul className="flex flex-col gap-1 pl-6 tabular-nums">
        {shown.map((item, i) => (
          <li key={i}>
            {item.quantity !== null ? `${item.quantity} × ${item.product}` : item.product}
            {item.price !== null && item.currency ? ` · ${formatUnits(item.price, item.currency, locale)}` : ""}
          </li>
        ))}
      </ul>
      {more > 0 ? <span className={cn("pl-6 text-xs", quiet[tone])}>{t("inbox.format.order.more", { count: more })}</span> : null}
      {view.total ? (
        <span className="pl-6 font-medium tabular-nums">
          {t("inbox.format.order.total", { amount: formatUnits(view.total.amount, view.total.currency, locale) })}
        </span>
      ) : null}
      {view.note ? <span className={cn("pl-6 text-xs", quiet[tone])}>{t("inbox.format.order.note", { note: view.note })}</span> : null}
    </FormatCard>
  );
}

/**
 * A post or reel shared from Instagram or Messenger: the link, never a preview
 * (6.3, decision 2 without Luis). An address that is not `http(s)` is text.
 */
export function SharedCard({ view, tone }: { view: SharedView; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.shared")} format="shared" tone={tone} wide>
      <CardTitle icon={Share2}>{t("inbox.format.shared")}</CardTitle>
      <LinkOrText view={view} tone={tone} label={t("inbox.format.shared.open")} />
    </FormatCard>
  );
}

/** A mention in a story or a reply to one. Its picture, if a copy was kept, comes as the message's file (6.2). */
export function StoryCard({ view, tone }: { view: SharedView; tone: Tone }) {
  const t = useT();
  const title = view.relation === "reply" ? t("inbox.format.story.reply") : view.relation === "mention" ? t("inbox.format.story.mention") : t("inbox.format.story");
  return (
    <FormatCard label={t("inbox.format.story")} format="story" tone={tone} wide>
      <CardTitle icon={CircleDashed}>{title}</CardTitle>
      <LinkOrText view={view} tone={tone} label={t("inbox.format.story.open")} />
    </FormatCard>
  );
}

function LinkOrText({ view, tone, label }: { view: SharedView; tone: Tone; label: string }) {
  if (view.url) {
    return (
      <OutsideLink href={view.url} tone={tone}>
        {label}
      </OutsideLink>
    );
  }
  return view.text ? <span className={cn("text-xs break-all", quiet[tone])}>{view.text}</span> : null;
}

/** What the platform does not let anyone see (a poll, a view-once photo), named in words. */
export function UnsupportedCard({ what, tone }: { what: string; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.unsupported")} format="unsupported" tone={tone}>
      <CardTitle icon={HelpCircle}>{t("inbox.format.unsupported.what", { what })}</CardTitle>
    </FormatCard>
  );
}

/** A template the agent sent: its name and the values it carried. A one-time code carries none (the API drops it). */
export function TemplateCard({ view, tone }: { view: TemplateView; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.template")} format="template" tone={tone}>
      <CardTitle icon={LayoutTemplate}>{t("inbox.format.template.name", { name: view.name })}</CardTitle>
      {view.values.length ? (
        <ul className="flex flex-col gap-1 pl-6">
          {view.values.map((v, i) => (
            <li key={i}>{v.name ? `${v.name}: ${v.value}` : v.value}</li>
          ))}
        </ul>
      ) : null}
    </FormatCard>
  );
}

/**
 * The agent's buttons or list: its text and the options the customer saw.
 * The options are not buttons here — the Inbox shows what was sent (2.1).
 */
export function InteractiveCard({ view, tone }: { view: InteractiveView; tone: Tone }) {
  const t = useT();
  return (
    <FormatCard label={t("inbox.format.interactive")} format="interactive" tone={tone}>
      {view.header ? <span className="font-medium">{view.header}</span> : null}
      <span dir="auto" className="whitespace-pre-wrap">
        {view.body}
      </span>
      {view.footer ? <span className={cn("text-xs", quiet[tone])}>{view.footer}</span> : null}
      {view.options.length ? (
        <ul aria-label={t("inbox.format.interactive.options")} className="flex flex-wrap gap-1 pt-1">
          {view.options.map((o, i) => (
            <li key={i} className="rounded-full bg-background px-2 py-1 text-xs font-medium text-foreground ring-1 ring-border">
              {o}
            </li>
          ))}
        </ul>
      ) : null}
      {view.cta ? (
        <OutsideLink href={view.cta.url} tone={tone}>
          {view.cta.text}
        </OutsideLink>
      ) : null}
    </FormatCard>
  );
}

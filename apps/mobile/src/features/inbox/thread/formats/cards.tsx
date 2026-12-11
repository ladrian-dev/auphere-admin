import type { ReactNode } from "react";
import { StyleSheet, View } from "react-native";

import type { Locale, T } from "@/i18n/t";
import { useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";
import { icons } from "@/ui/icon";
import { Text } from "@/ui/text";

import { CardTitle, FormatCard, OutsideLink } from "./frame";
import type { ContactView, InteractiveView, LocationView, OrderItem, OrderView, SharedView, TemplateView } from "./read";

/**
 * Spec 103 (1.1, 2.1, 2.2): what is not a file, as a card inside the bubble.
 * Each one paints the `details` the API checked; the bubble falls back to the
 * readable `text` when they do not come (`index.tsx`). Nothing here is a new
 * action — the Bandeja shows (decision 1): the only links lead out, to a map
 * or a post, opened by the system.
 */

type CardProps<V> = { view: V; tone: keyof Palette; quiet: keyof Palette; t: T };

/** An amount in units of its currency («45,00 €»); a code `Intl` refuses is written as it came. */
export function money(amount: number, currency: string, locale: Locale): string {
  if (!/^[A-Z]{3}$/.test(currency)) return `${new Intl.NumberFormat(locale).format(amount)} ${currency}`;
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(amount);
}

export function orderLine(item: OrderItem, locale: Locale): string {
  const what = item.quantity !== null ? `${item.quantity} × ${item.product}` : item.product;
  return item.price !== null && item.currency ? `${what} · ${money(item.price, item.currency, locale)}` : what;
}

/** A place: its name, its address and «Abrir en el mapa» — only with valid coordinates (D6). */
export function LocationCard({ view, tone, quiet, t }: CardProps<LocationView>) {
  return (
    <FormatCard format="location">
      <CardTitle icon={icons.location} tone={tone}>
        {view.name ?? t("inbox.format.location")}
      </CardTitle>
      {view.address ? (
        <Text variant="footnote" tone={quiet} selectable>
          {view.address}
        </Text>
      ) : null}
      {view.map ? <OutsideLink href={view.map} label={t("inbox.format.location.map")} action="map" tone={tone} t={t} /> : null}
    </FormatCard>
  );
}

/** A contact card: the name and the phones. Without a phone, only the name. */
export function ContactsCard({ view, tone, quiet }: CardProps<ContactView[]>) {
  return (
    <FormatCard format="contacts">
      {view.map((c, i) => (
        <View key={i} style={styles.block}>
          <CardTitle icon={icons.contact} tone={tone}>
            {c.name}
          </CardTitle>
          {c.phones.map((p, j) => (
            <Text key={j} variant="footnote" tone={quiet} selectable style={[styles.indent, styles.figures]}>
              {p}
            </Text>
          ))}
        </View>
      ))}
    </FormatCard>
  );
}

/** The button or list option the customer picked. */
export function ReplyCard({ view, tone, t }: CardProps<string>) {
  return (
    <FormatCard format="interactive_reply">
      <CardTitle icon={icons.reply} tone={tone}>
        {t("inbox.format.reply.chose", { title: view })}
      </CardTitle>
    </FormatCard>
  );
}

/** A WhatsApp cart: the first three products with their quantity, «y N más», and the total if it came. */
export function OrderCard({ view, tone, quiet, t, locale }: CardProps<OrderView> & { locale: Locale }) {
  const shown = view.items.slice(0, 3);
  const more = view.items.length - shown.length;
  return (
    <FormatCard format="order">
      <CardTitle icon={icons.order} tone={tone}>
        {t("inbox.format.order")}
      </CardTitle>
      {shown.map((item, i) => (
        <Text key={i} variant="footnote" tone={tone} style={[styles.indent, styles.figures]}>
          {orderLine(item, locale)}
        </Text>
      ))}
      {more > 0 ? (
        <Text variant="footnote" tone={quiet} style={styles.indent}>
          {t("inbox.format.order.more", { count: more })}
        </Text>
      ) : null}
      {view.total ? (
        <Text variant="subhead" tone={tone} style={[styles.indent, styles.figures]}>
          {t("inbox.format.order.total", { amount: money(view.total.amount, view.total.currency, locale) })}
        </Text>
      ) : null}
      {view.note ? (
        <Text variant="footnote" tone={quiet} style={styles.indent}>
          {t("inbox.format.order.note", { note: view.note })}
        </Text>
      ) : null}
    </FormatCard>
  );
}

/**
 * A post or reel shared from Instagram or Messenger: the link, never a preview (6.3). An address that is not
 * `http(s)` is text. `children` is its file, if it came with one — or the notice that it could not be kept (6.1).
 */
export function SharedCard({ view, tone, quiet, t, children }: CardProps<SharedView> & { children?: ReactNode }) {
  return (
    <FormatCard format="shared">
      <CardTitle icon={icons.shared} tone={tone}>
        {t("inbox.format.shared")}
      </CardTitle>
      {children}
      <LinkOrText view={view} tone={tone} quiet={quiet} t={t} label={t("inbox.format.shared.open")} />
    </FormatCard>
  );
}

/**
 * A mention in a story or a reply to one. Its picture, if a copy was kept, comes as the message's file (6.2) and
 * sits inside the card (`children`); if the download failed, the card says so there (6.1).
 */
export function StoryCard({ view, tone, quiet, t, children }: CardProps<SharedView> & { children?: ReactNode }) {
  return (
    <FormatCard format="story">
      <CardTitle icon={icons.story} tone={tone}>
        {storyTitle(view, t)}
      </CardTitle>
      {children}
      <LinkOrText view={view} tone={tone} quiet={quiet} t={t} label={t("inbox.format.story.open")} />
    </FormatCard>
  );
}

export function storyTitle(view: SharedView, t: T): string {
  return view.relation === "reply" ? t("inbox.format.story.reply") : view.relation === "mention" ? t("inbox.format.story.mention") : t("inbox.format.story");
}

function LinkOrText({ view, tone, quiet, t, label }: CardProps<SharedView> & { label: string }) {
  if (view.url) return <OutsideLink href={view.url} label={label} action="link" tone={tone} t={t} />;
  return view.text ? (
    <Text variant="footnote" tone={quiet} selectable>
      {view.text}
    </Text>
  ) : null;
}

/** What the platform does not let anyone see (a poll, a view-once photo), named in words. */
export function UnsupportedCard({ view, tone, t }: CardProps<string>) {
  return (
    <FormatCard format="unsupported">
      <CardTitle icon={icons.unsupported} tone={tone}>
        {t("inbox.format.unsupported.what", { what: view })}
      </CardTitle>
    </FormatCard>
  );
}

/** A template the agent sent: its name and the values it carried. A one-time code carries none (the API drops it). */
export function TemplateCard({ view, tone, t }: CardProps<TemplateView>) {
  return (
    <FormatCard format="template">
      <CardTitle icon={icons.template} tone={tone}>
        {t("inbox.format.template.name", { name: view.name })}
      </CardTitle>
      {view.values.map((v, i) => (
        <Text key={i} variant="footnote" tone={tone} style={styles.indent}>
          {v.name ? `${v.name}: ${v.value}` : v.value}
        </Text>
      ))}
    </FormatCard>
  );
}

/**
 * The agent's buttons or list: its text and the options the customer saw.
 * The options are not buttons here — the Bandeja shows what was sent (2.1).
 */
export function InteractiveCard({ view, tone, quiet, t }: CardProps<InteractiveView>) {
  const { colors, radius } = useTheme();
  return (
    <FormatCard format="interactive">
      {view.header ? (
        <Text variant="subhead" tone={tone}>
          {view.header}
        </Text>
      ) : null}
      <Text variant="body" tone={tone} selectable>
        {view.body}
      </Text>
      {view.footer ? (
        <Text variant="footnote" tone={quiet}>
          {view.footer}
        </Text>
      ) : null}
      {view.options.length ? (
        <View style={styles.options}>
          {view.options.map((o, i) => (
            <View key={i} style={[styles.option, { borderRadius: radius.full, borderColor: colors.border, backgroundColor: colors.card }]}>
              <Text variant="footnote" tone="foreground">
                {o}
              </Text>
            </View>
          ))}
        </View>
      ) : null}
      {view.cta ? <OutsideLink href={view.cta.url} label={view.cta.text} action="cta" tone={tone} t={t} /> : null}
    </FormatCard>
  );
}

const styles = StyleSheet.create({
  block: { gap: 2 },
  indent: { paddingLeft: 22 },
  figures: { fontVariant: ["tabular-nums"] },
  options: { flexDirection: "row", flexWrap: "wrap", gap: 6, paddingTop: 2 },
  option: { paddingHorizontal: 10, paddingVertical: 4, borderWidth: StyleSheet.hairlineWidth * 2 },
});

import { StyleSheet, View } from "react-native";

import type { Author, ThreadItem } from "@/api/endpoints";
import type { T } from "@/i18n/t";
import { useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";
import { Icon, icons } from "@/ui/icon";
import { Text } from "@/ui/text";

import { whoOf } from "../../model";
import { noReplyKey } from "./read";

/**
 * Spec 103: what goes around a message — the one it answers (1.4), the
 * reactions it got (1.5, 2.4), and why the agent did not answer it (4.1).
 */

type Quote = NonNullable<ThreadItem["quote"]>;
type Reaction = NonNullable<ThreadItem["reactions"]>[number];

/** Who wrote the quoted message: the customer is «El cliente», as the console says it. */
function whoWrote(author: Author | null | undefined, t: T): string | null {
  if (!author) return null;
  return author.kind === "contact" ? t("inbox.who.customer") : whoOf(author, t);
}

/** The quote in words: a piece of it, «Mensaje anterior» or «Mensaje eliminado» — never a deleted one's text. */
export function quoteWords(quote: Quote, t: T): string {
  if (quote.deleted) return t("inbox.quote.deleted");
  if (quote.missing || !quote.text) return t("inbox.quote.missing");
  const who = whoWrote(quote.author, t);
  return who ? `${who}: ${quote.text}` : quote.text;
}

/** A piece of the quoted message, resolved by the API inside this conversation only (D4). */
export function QuoteBlock({ quote, tone, quiet, t }: { quote: Quote; tone: keyof Palette; quiet: keyof Palette; t: T }) {
  const { colors } = useTheme();
  const shown = !quote.deleted && !quote.missing && quote.text;
  const who = shown ? whoWrote(quote.author, t) : null;
  return (
    <View testID="quote" style={[styles.quote, { borderLeftColor: colors[quiet] }]}>
      {who ? (
        <Text variant="caption" tone={tone} numberOfLines={1}>
          {who}
        </Text>
      ) : null}
      {shown ? (
        <Text variant="footnote" tone={quiet} numberOfLines={2}>
          {quote.text}
        </Text>
      ) : (
        <Text variant="footnote" tone={quiet} style={styles.italic}>
          {quote.deleted ? t("inbox.quote.deleted") : t("inbox.quote.missing")}
        </Text>
      )}
    </View>
  );
}

function reactionBy(author: Author, t: T): string {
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

/** «Reacciones: ❤️ del cliente, 👍 tuya», for the bubble's sentence. */
export function reactionWords(reactions: readonly Reaction[], t: T): string | null {
  if (!reactions.length) return null;
  return t("app.inbox.reactions.said", { list: reactions.map((r) => `${r.emoji} ${reactionBy(r.author, t)}`).join(", ") });
}

/** The last reaction of each author, on the message it answers (D3). */
export function ReactionPills({ reactions, align }: { reactions: readonly Reaction[]; align: "start" | "end" }) {
  const { colors, radius } = useTheme();
  if (!reactions.length) return null;
  return (
    <View testID="reactions" style={[styles.reactions, align === "end" ? styles.end : null]}>
      {reactions.map((r, i) => (
        <View key={`${r.emoji}-${i}`} style={[styles.pill, { backgroundColor: colors.card, borderColor: colors.border, borderRadius: radius.full }]}>
          <Text variant="footnote">{r.emoji}</Text>
        </View>
      ))}
    </View>
  );
}

/**
 * «El agente no respondió: …», a quiet line under the message that caused it
 * (4.1): a correct silence must not look like a failure. A reason this version
 * does not know says nothing — never the code.
 */
export function NoReplyLine({ reason, side, t }: { reason: string | null | undefined; side: "start" | "end"; t: T }) {
  const key = noReplyKey(reason);
  if (!key) return null;
  return (
    <View testID="no-reply" style={[styles.line, side === "end" ? styles.end : null]}>
      <Icon name={icons.noReply} size={12} tone="mutedForeground" />
      <Text variant="caption" tone="mutedForeground" style={styles.shrink}>
        {t(key)}
      </Text>
    </View>
  );
}

/** An edit or a deletion of WhatsApp (102, D9): not a bubble, a quiet line with its time. */
export function ChangeLine({ text }: { text: string }) {
  return (
    <View testID="message-change" style={styles.line}>
      <Text variant="caption" tone="mutedForeground" style={[styles.italic, styles.shrink]}>
        {text}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  quote: { borderLeftWidth: 2, paddingLeft: 8, gap: 1, maxWidth: "100%" },
  italic: { fontStyle: "italic" },
  shrink: { flexShrink: 1, minWidth: 0 },
  reactions: { flexDirection: "row", flexWrap: "wrap", gap: 4 },
  end: { justifyContent: "flex-end", alignSelf: "flex-end" },
  pill: { minHeight: 24, minWidth: 28, paddingHorizontal: 6, alignItems: "center", justifyContent: "center", borderWidth: StyleSheet.hairlineWidth * 2 },
  line: { flexDirection: "row", alignItems: "center", gap: 4, paddingHorizontal: 4, paddingTop: 2, maxWidth: "100%" },
});

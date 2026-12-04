import { Image } from "expo-image";
import { memo, useEffect, useState } from "react";
import { Pressable, StyleSheet, View } from "react-native";
import Animated from "react-native-reanimated";

import type { ThreadItem } from "@/api/endpoints";
import type { Locale, MessageKey, T } from "@/i18n/t";
import { instantTime, oneFullStop, type BizClock } from "@/lib/biz-clock";
import { useMotion } from "@/motion/use-motion";
import { slopFor, useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";
import { Icon, icons, type IconName } from "@/ui/icon";
import { Text } from "@/ui/text";

import { eventText, isMe, whoOf } from "../model";
import { mediaHeaders, mediaUrl } from "./media";

const MEDIA_ICON: Record<string, IconName> = {
  image: icons.image,
  document: icons.document,
  audio: icons.audio,
  video: icons.video,
};

const DELIVERY: Record<string, MessageKey> = {
  pending: "inbox.delivery.pending",
  sent: "inbox.delivery.sent",
  delivered: "inbox.delivery.delivered",
  read: "inbox.delivery.read",
};

/** A message not yet confirmed by the API: shown at once, kept if it fails (R6.6). */
export type Pending = {
  key: string;
  /** A text is retried with the same key; a file is picked again. */
  kind: "text" | "file";
  text: string;
  at: string;
  status: "sending" | "failed";
  /** What the failure was, for the line under the bubble. */
  reason: string | null;
};

/**
 * One message (R5.3). The contact's on the left, the business's on the right
 * — the agent's and the people's alike, each one named. Files open in the
 * system's viewer. An outgoing message says how it went, in words — «Leído»
 * only when the API says so (spec 069, R21.3).
 *
 * Spec 069 (design §4.4): the agent's answer in its mint bubble under its
 * name, from the data; this person's in the primary green; the contact's on
 * the card. A failed one keeps a light ground so its reason reads.
 */
type Look = { bg: keyof Palette; border: keyof Palette; text: keyof Palette; meta: keyof Palette };
const LOOK: Record<"contact" | "agent" | "mine" | "team" | "failed", Look> = {
  contact: { bg: "card", border: "border", text: "foreground", meta: "mutedForeground" },
  agent: { bg: "bubbleAgent", border: "highlightSoft", text: "foreground", meta: "mutedForeground" },
  mine: { bg: "primary", border: "primary", text: "primaryForeground", meta: "primaryForeground" },
  team: { bg: "secondary", border: "secondary", text: "foreground", meta: "mutedForeground" },
  failed: { bg: "dangerBg", border: "danger", text: "foreground", meta: "dangerText" },
};
export const MessageBubble = memo(function MessageBubble({
  item,
  biz,
  t,
  locale,
  onOpen,
  onCorrect,
}: {
  item: ThreadItem;
  /** Spec 091 (R6.2): the business's zone and format — the time is the business's, not the phone's. */
  biz: Pick<BizClock, "timeZone" | "clock">;
  t: T;
  locale: Locale;
  onOpen: (messageId: string, mime: string | null) => void;
  /** Spec 047 (T176, 52.1): «Corregir esta respuesta», under each answer of the agent. */
  onCorrect?: (messageId: string) => void;
}) {
  const { colors, radius } = useTheme();
  const out = item.direction === "outbound";
  const who = out ? whoOf(item.author, t) : null;
  const media = item.media ?? null;
  const delivery = item.delivery ?? null;
  const status =
    delivery === "failed"
      ? item.failure_reason?.includes("HUMAN_AGENT")
        ? t("inbox.delivery.failed.human_agent")
        : item.failure_reason && !/MetaAPIError|Meta API error|Exception|Traceback|\(#\d+\)/.test(item.failure_reason)
          ? t("inbox.delivery.failed.reason", { reason: item.failure_reason })
          : t("inbox.delivery.failed")
      : delivery && DELIVERY[delivery]
        ? t(DELIVERY[delivery])
        : null;
  const time = instantTime(item.at, biz, locale);
  // «9:15 p. m.» before the next part keeps one stop (spec 091).
  const spoken = oneFullStop(
    [who ?? t("inbox.who.contact"), item.text, media ? t(`inbox.media.${media.kind ?? "document"}` as "inbox.media.document") : null, time, status]
      .filter(Boolean)
      .join(". "),
  );
  const correctable = out && item.author?.kind === "agent" && !!item.text && !!onCorrect;
  const agent = out && item.author?.kind === "agent";
  const mine = out && isMe(item.author);
  const look = LOOK[delivery === "failed" ? "failed" : !out ? "contact" : agent ? "agent" : mine ? "mine" : "team"];
  return (
    <View style={[styles.line, out ? styles.right : styles.left]}>
      <View style={[styles.column, out ? styles.columnRight : null]}>
      <View
        accessible
        accessibilityLabel={spoken}
        style={[
          styles.bubble,
          styles.inColumn,
          {
            backgroundColor: colors[look.bg],
            borderColor: colors[look.border],
            borderRadius: radius.md * 2,
          },
          out ? { borderBottomRightRadius: radius.sm } : { borderBottomLeftRadius: radius.sm },
        ]}
      >
        {who && !mine ? (
          <View style={styles.who}>
            {agent ? <Icon name={icons.bot} size={14} tone="highlightInk" /> : null}
            <Text variant="caption" tone="primaryText">
              {who}
            </Text>
          </View>
        ) : null}
        {item.unsent ? (
          <Text variant="body" tone="muted">
            {t("inbox.message.unsent")}
          </Text>
        ) : null}
        {item.opted_out ? (
          <Text variant="body" tone="muted">
            {t("inbox.message.opted_out")}
          </Text>
        ) : null}
        {media ? <MediaChip id={item.id} kind={media.kind ?? null} name={media.filename ?? null} t={t} onOpen={onOpen} /> : null}
        {media?.transcript ? (
          <Text variant="footnote" tone="mutedForeground">
            {t("inbox.media.transcript", { text: media.transcript })}
          </Text>
        ) : null}
        {item.text ? (
          <Text variant="body" tone={look.text} selectable>
            {item.text}
          </Text>
        ) : null}
        <View style={styles.meta}>
          <Text variant="caption" tone={look.meta}>
            {time}
          </Text>
          {out && status ? (
            <Text variant="caption" tone={delivery === "failed" ? "dangerText" : look.meta}>
              {`· ${status}`}
            </Text>
          ) : null}
        </View>
      </View>
      {correctable ? <CorrectLink label={t("corregir.action")} spoken={t("corregir.action.label")} onPress={() => onCorrect!(item.id)} /> : null}
      </View>
    </View>
  );
});

/**
 * «Corregir» under an answer of the agent (spec 047, T176, 52.1): quiet, so the
 * thread still reads as a conversation, and a full 44 pt target with its slop;
 * the screen reader hears «Corregir esta respuesta».
 */
function CorrectLink({ label, spoken, onPress }: { label: string; spoken: string; onPress: () => void }) {
  const { colors, radius } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={spoken}
      onPress={onPress}
      // 32 tall: to 44 pt on iOS and 48 dp on Android (R3.3, review H21).
      hitSlop={{ ...slopFor(32), left: 4, right: 4 }}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={({ pressed }) => [styles.correct, { borderRadius: radius.full, backgroundColor: pressed ? colors.muted : "transparent" }]}
      testID="correct-answer"
    >
      <Icon name={icons.edit} size={14} tone="primaryText" />
      <Text variant="footnote" tone="primaryText">
        {label}
      </Text>
    </Pressable>
  );
}

function MediaChip({
  id,
  kind,
  name,
  t,
  onOpen,
}: {
  id: string;
  kind: string | null;
  name: string | null;
  t: T;
  onOpen: (messageId: string, mime: string | null) => void;
}) {
  const { colors, radius } = useTheme();
  const label = name ?? t(`inbox.media.${kind ?? "document"}` as "inbox.media.document");
  const [headers, setHeaders] = useState<Record<string, string> | null>(null);
  // An image that can't be loaded falls back to its file tile, which still opens (R3.1).
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (kind === "image") void mediaHeaders().then(setHeaders);
  }, [kind]);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={t("inbox.media.open", { name: label })}
      onPress={() => onOpen(id, kind === "document" ? "application/pdf" : null)}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={{ borderRadius: radius.md, overflow: "hidden" }}
    >
      {({ pressed }) => (
        <>
          {kind === "image" && headers && !failed ? (
            <Image
              source={{ uri: mediaUrl(id), headers }}
              onError={() => setFailed(true)}
              style={[styles.image, { borderRadius: radius.md, backgroundColor: colors.muted }]}
              contentFit="cover"
              transition={120}
              // A customer's picture lives in memory only, never on disk (031).
              cachePolicy="memory"
              accessible={false}
            />
          ) : (
            <View style={[styles.file, { backgroundColor: colors.muted, borderRadius: radius.md }]}>
              <Icon name={MEDIA_ICON[kind ?? ""] ?? icons.document} size={20} tone="primaryText" />
              <Text variant="subhead" numberOfLines={2} style={styles.fileName}>
                {label}
              </Text>
            </View>
          )}
          {/* The press is a scrim over the attachment, never a drop in opacity (spec 042, R7.2). */}
          {pressed ? <View pointerEvents="none" style={[StyleSheet.absoluteFill, { backgroundColor: colors.scrim }]} /> : null}
        </>
      )}
    </Pressable>
  );
}

/** The design's icon for each event (§4.4): who took it, who gave it back, resolved, asked for help. */
const EVENT_ICON: Record<string, IconName> = {
  takeover: icons.person,
  released: icons.bot,
  resolved: icons.circleCheck,
  reopened: icons.reopen,
  escalated: icons.hand,
};

/** What happened to the conversation, in one centred line (R5.3). */
export const EventLine = memo(function EventLine({ item, t }: { item: ThreadItem; t: T }) {
  const { colors, radius } = useTheme();
  const escalated = item.kind === "escalated";
  const icon = EVENT_ICON[item.kind ?? ""];
  return (
    <View style={styles.event}>
      <View
        style={[
          styles.eventPill,
          { backgroundColor: escalated ? colors.warningBg : colors.card, borderColor: escalated ? colors.warningBg : colors.border, borderRadius: radius.full },
        ]}
      >
        {icon ? <Icon name={icon} size={14} tone={escalated ? "warningText" : "primaryText"} /> : null}
        <Text variant="caption" tone={escalated ? "warningText" : "mutedForeground"} style={styles.eventText}>
          {eventText(item.kind ?? null, item.author ?? null, item.detail ?? null, t)}
        </Text>
      </View>
    </View>
  );
});

/** The day between messages: «Hoy», «Ayer» or the date. */
export function DayLine({ label }: { label: string }) {
  return (
    <View style={styles.event} accessibilityRole="header">
      <Text variant="caption" tone="mutedForeground">
        {label}
      </Text>
    </View>
  );
}

/** A message on its way, or one that did not go: tap to retry, the text is never lost (R6.4, R6.6). */
export function PendingBubble({ p, t, onRetry, onDismiss }: { p: Pending; t: T; onRetry: (key: string) => void; onDismiss: (key: string) => void }) {
  const { colors, radius } = useTheme();
  const motion = useMotion();
  const failed = p.status === "failed";
  const body = (
    <View
      style={[
        styles.bubble,
        {
          // Spec 069: on its way it is already this person's green; failed, a light ground so the reason reads.
          backgroundColor: failed ? colors.dangerBg : colors.primary,
          borderColor: failed ? colors.danger : colors.primary,
          borderRadius: radius.md * 2,
          borderBottomRightRadius: radius.sm,
          opacity: failed ? 1 : 0.85,
        },
      ]}
    >
      <Text variant="body" tone={failed ? "foreground" : "primaryForeground"}>
        {p.text}
      </Text>
      <View style={styles.meta}>
        {failed ? <Icon name={icons.failed} size={14} tone="dangerText" /> : null}
        <Text variant="caption" tone={failed ? "dangerText" : "primaryForeground"}>
          {failed ? (p.reason ?? t("app.inbox.sendFailed")) : t("inbox.delivery.pending")}
        </Text>
      </View>
    </View>
  );
  return (
    <Animated.View entering={motion.enter} style={[styles.line, styles.right]}>
      {failed ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${p.text}. ${p.reason ?? t("app.inbox.sendFailed")}`}
          accessibilityHint={p.kind === "text" ? t("app.inbox.retry") : t("app.close")}
          onPress={() => (p.kind === "text" ? onRetry(p.key) : onDismiss(p.key))}
        >
          {body}
        </Pressable>
      ) : (
        <View accessible accessibilityLabel={`${p.text}. ${t("inbox.delivery.pending")}`} accessibilityState={{ busy: true }}>
          {body}
        </View>
      )}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  line: { paddingHorizontal: 12, paddingVertical: 3, flexDirection: "row" },
  column: { maxWidth: "82%", alignItems: "flex-start" },
  columnRight: { alignItems: "flex-end" },
  // The column already keeps the 82 % of the line; the bubble fills what it needs of it.
  inColumn: { maxWidth: "100%" },
  correct: { flexDirection: "row", alignItems: "center", gap: 4, minHeight: 32, minWidth: 44, paddingHorizontal: 10, justifyContent: "center" },
  left: { justifyContent: "flex-start" },
  right: { justifyContent: "flex-end" },
  bubble: { maxWidth: "82%", paddingHorizontal: 12, paddingVertical: 8, gap: 4, borderWidth: StyleSheet.hairlineWidth * 2 },
  meta: { flexDirection: "row", alignItems: "center", gap: 4, flexWrap: "wrap", alignSelf: "flex-end" },
  image: { width: 220, height: 220, maxWidth: "100%" },
  file: { flexDirection: "row", alignItems: "center", gap: 8, padding: 10, minHeight: 48, minWidth: 180 },
  fileName: { flex: 1, minWidth: 0 },
  event: { alignItems: "center", paddingVertical: 8, paddingHorizontal: 24 },
  eventPill: { flexDirection: "row", alignItems: "center", gap: 6, paddingHorizontal: 12, paddingVertical: 6, borderWidth: StyleSheet.hairlineWidth, maxWidth: 320 },
  eventText: { textAlign: "center", flexShrink: 1 },
  who: { flexDirection: "row", alignItems: "center", gap: 4 },
});

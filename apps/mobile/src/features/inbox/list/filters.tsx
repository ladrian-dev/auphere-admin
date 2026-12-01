import { use, useState, type ReactNode } from "react";
import { Modal, Pressable, ScrollView, StyleSheet, View } from "react-native";
import Animated from "react-native-reanimated";

import { sheetIn } from "@/motion/sheet-in";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import type { Counts, InboxFilter } from "@/api/endpoints";
import type { MessageKey, T } from "@/i18n/t";
import { haptics } from "@/motion/haptics";
import { SHEET_RADIUS, TOUCH, useTheme } from "@/theme/theme";
import { ChannelMark, type ChannelKind } from "@/ui/brand-icons";
import { Button } from "@/ui/button";
import { Icon, icons } from "@/ui/icon";
import { Text } from "@/ui/text";

const FILTERS: InboxFilter[] = ["all", "unread", "waiting", "resolved"];

/** The states' words: the console's, except «Esperan a una persona», the design's (spec 069, R9.2). */
const LABEL: Record<InboxFilter, MessageKey> = {
  all: "inbox.filter.all",
  unread: "inbox.filter.unread",
  waiting: "v13.inbox.filter.waiting",
  resolved: "inbox.filter.resolved",
};

export type ChannelChoice = { kind: string; name: string; mark: ChannelKind | null };
export type AgentChoice = { id: string; name: string };

/**
 * The list's filters (spec 031 R5.2; spec 069 R9.2; owner, 2026-12-01: «hay
 * varias opciones y están en scroll»): one «Filtros» button under the title
 * with what is chosen beside it — «Abiertas · WhatsApp» — that opens a sheet
 * with the status, the channel (with its logo) and the agent, each a radio
 * group. A choice applies at once, with the selection tick; «Quitar filtros»
 * goes back to the open ones of every channel and agent. Only the counts the
 * API gives are said — unread and waiting — never a loose zero. While
 * searching, the status steps aside (the search spans them all, R10.2); the
 * channel and the agent still apply. A channel appears only when the client
 * has more than one; an agent, when it has more than one.
 */
export function Filters({
  filter,
  onFilter,
  counts,
  showStates = true,
  channels,
  channel,
  onChannel,
  agents,
  agent,
  onAgent,
  t,
}: {
  filter: InboxFilter;
  onFilter: (f: InboxFilter) => void;
  counts: Counts | null;
  showStates?: boolean;
  /** The client's channels; with fewer than two (and none chosen) there is no channel section. */
  channels: readonly ChannelChoice[];
  channel: string | null;
  onChannel: (kind: string | null) => void;
  agents: readonly AgentChoice[];
  agent: string | null;
  onAgent: (id: string | null) => void;
  t: T;
}) {
  const { colors } = useTheme();
  const bottomInset = use(SafeAreaInsetsContext)?.bottom ?? 0;
  const [open, setOpen] = useState(false);
  const count = (f: InboxFilter): number | undefined => {
    const n = f === "unread" ? counts?.unread : f === "waiting" ? counts?.waiting : undefined;
    return n && n > 0 ? n : undefined;
  };
  const showChannels = channels.length > 1 || channel !== null;
  const showAgents = agents.length > 1 || agent !== null;
  const channelName = channels.find((c) => c.kind === channel)?.name ?? channel;
  const agentName = agents.find((a) => a.id === agent)?.name ?? null;
  const summary = [showStates ? t(LABEL[filter]) : null, channel ? channelName : null, agentName].filter(Boolean).join(" · ") || t("inbox.filter.channel.all");
  const changed = (showStates && filter !== "all") || channel !== null || agent !== null;

  const choose = <V,>(now: V, next: V, apply: (v: V) => void) => {
    if (now !== next) haptics.select();
    apply(next);
  };

  return (
    <View style={styles.wrap}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={t("demo.filters.button", { summary })}
        accessibilityState={{ expanded: open }}
        onPress={() => {
          haptics.select();
          setOpen(true);
        }}
        android_ripple={{ color: colors.ripple, foreground: true }}
        testID="inbox-filters"
        style={[
          styles.button,
          changed
            ? { backgroundColor: colors.chipOn, borderColor: colors.chipOn }
            : { backgroundColor: colors.card, borderColor: colors.controlBorder },
        ]}
      >
        <Icon name={icons.filter} size={18} tone={changed ? "onChipOn" : "foreground"} />
        <Text variant="subhead" tone={changed ? "onChipOn" : "foreground"} style={styles.strong}>
          {t("inbox.filters")}
        </Text>
        <Text variant="subhead" tone={changed ? "onChipOn" : "mutedForeground"} numberOfLines={1} style={styles.summary}>
          {summary}
        </Text>
        <Icon name={icons.chevronDown} size={16} tone={changed ? "onChipOn" : "mutedForeground"} />
      </Pressable>

      {/* Owner, 2026-12-01: the dark ground covers the whole screen, behind the sheet's rounded corners too;
          it fades in while the sheet rises. */}
      <Modal visible={open} transparent animationType="fade" onRequestClose={() => setOpen(false)} statusBarTranslucent navigationBarTranslucent>
        <View style={styles.backdrop}>
          <Pressable accessibilityLabel={t("app.close")} style={[StyleSheet.absoluteFill, { backgroundColor: colors.scrim }]} onPress={() => setOpen(false)} />
          <Animated.View
            entering={sheetIn}
            accessibilityViewIsModal
            testID="inbox-filters-sheet"
          style={[styles.sheet, { backgroundColor: colors.card, borderTopLeftRadius: SHEET_RADIUS, borderTopRightRadius: SHEET_RADIUS, paddingBottom: bottomInset + 12 }]}
        >
          <View style={[styles.grabber, { backgroundColor: colors.border }]} />
          <Text variant="title" accessibilityRole="header" style={styles.sheetTitle}>
            {t("inbox.filters")}
          </Text>
          <ScrollView contentContainerStyle={styles.sections} bounces={false}>
            {showStates ? (
              <Section title={t("demo.filters.state")}>
                {FILTERS.map((f) => {
                  const n = count(f);
                  const label = t(LABEL[f]);
                  return (
                    <Option
                      key={f}
                      label={label}
                      spoken={n !== undefined ? t("v13.inbox.chip.count", { label, n }) : label}
                      count={n}
                      on={filter === f}
                      onPress={() => choose(filter, f, onFilter)}
                      testID={`filter-${f}`}
                    />
                  );
                })}
              </Section>
            ) : null}
            {showChannels ? (
              <Section title={t("inbox.filter.channel")}>
                <Option
                  label={t("inbox.filter.channel.all")}
                  leading={<Icon name={icons.allChannels} size={20} tone="primaryText" />}
                  on={channel === null}
                  onPress={() => choose<string | null>(channel, null, onChannel)}
                />
                {channels.map((c) => (
                  <Option
                    key={c.kind}
                    label={c.name}
                    leading={c.mark ? <ChannelMark kind={c.mark} size={20} /> : null}
                    on={channel === c.kind}
                    onPress={() => choose<string | null>(channel, c.kind, onChannel)}
                  />
                ))}
              </Section>
            ) : null}
            {showAgents ? (
              <Section title={t("inbox.filter.agent")}>
                <Option
                  label={t("inbox.filter.agent.all")}
                  leading={<Icon name={icons.bot} size={20} tone="mutedForeground" />}
                  on={agent === null}
                  onPress={() => choose<string | null>(agent, null, onAgent)}
                />
                {agents.map((a) => (
                  <Option
                    key={a.id}
                    label={a.name}
                    leading={<Icon name={icons.bot} size={20} tone="primaryText" />}
                    on={agent === a.id}
                    onPress={() => choose<string | null>(agent, a.id, onAgent)}
                  />
                ))}
              </Section>
            ) : null}
          </ScrollView>
          <View style={styles.footer}>
            {changed ? (
              <View style={styles.flex}>
                <Button
                  label={t("demo.filters.clear")}
                  variant="secondary"
                  full
                  onPress={() => {
                    haptics.select();
                    onFilter("all");
                    onChannel(null);
                    onAgent(null);
                  }}
                />
              </View>
            ) : null}
            <View style={styles.flex}>
              <Button label={t("demo.filters.done")} full onPress={() => setOpen(false)} />
            </View>
          </View>
          </Animated.View>
        </View>
      </Modal>
    </View>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={title} style={styles.section}>
      <Text variant="footnote" tone="mutedForeground" accessibilityRole="header" style={styles.sectionTitle}>
        {title}
      </Text>
      {children}
    </View>
  );
}

/** One choice: its mark, its word, its count, and the round radio — filled when chosen (never colour alone). */
function Option({
  label,
  spoken,
  count,
  leading,
  on,
  onPress,
  testID,
}: {
  label: string;
  spoken?: string;
  count?: number;
  leading?: ReactNode;
  on: boolean;
  onPress: () => void;
  testID?: string;
}) {
  const { colors } = useTheme();
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityLabel={spoken ?? label}
      accessibilityState={{ checked: on }}
      onPress={onPress}
      android_ripple={{ color: colors.ripple, foreground: true }}
      testID={testID}
      style={[styles.option, { borderColor: on ? colors.primary : colors.border, backgroundColor: on ? colors.chipOn : "transparent" }]}
    >
      {leading ?? null}
      <Text variant="body" tone={on ? "onChipOn" : "foreground"} style={[styles.flex, on ? styles.strong : null]}>
        {label}
      </Text>
      {count !== undefined ? (
        <Text variant="subhead" tone={on ? "onChipOn" : "mutedForeground"} style={styles.count}>
          {count}
        </Text>
      ) : null}
      <View style={[styles.radio, { borderColor: on ? colors.primary : colors.subtle }]}>
        {on ? <View style={[styles.dot, { backgroundColor: colors.primary }]} /> : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  wrap: { paddingHorizontal: 16, paddingVertical: 8 },
  button: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: TOUCH, paddingHorizontal: 14, borderRadius: 999, borderWidth: 1, overflow: "hidden", alignSelf: "flex-start", maxWidth: "100%" },
  strong: { fontWeight: "600" },
  summary: { flexShrink: 1 },
  backdrop: { flex: 1, justifyContent: "flex-end" },
  sheet: { paddingTop: 8, paddingHorizontal: 16, maxHeight: "85%", overflow: "hidden" },
  grabber: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, marginBottom: 8 },
  sheetTitle: { paddingHorizontal: 4, paddingBottom: 8 },
  sections: { gap: 16, paddingBottom: 12 },
  section: { gap: 8 },
  sectionTitle: { paddingHorizontal: 4 },
  option: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 52, paddingHorizontal: 14, borderRadius: 16, borderWidth: 1, overflow: "hidden" },
  count: { fontVariant: ["tabular-nums"] },
  radio: { width: 22, height: 22, borderRadius: 11, borderWidth: 2, alignItems: "center", justifyContent: "center" },
  dot: { width: 12, height: 12, borderRadius: 6 },
  footer: { flexDirection: "row", gap: 12, paddingTop: 8 },
  flex: { flex: 1 },
});

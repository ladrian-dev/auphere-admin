import { useState } from "react";
import { Image, type ImageSource } from "expo-image";
import { Pressable, StyleSheet, View } from "react-native";
import Animated from "react-native-reanimated";

import { TOUCH, useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";

import { ChannelBadge, type ChannelKind } from "./brand-icons";
import { Icon, icons, type IconName } from "./icon";
import { PressableOption, useSlidingThumb } from "./sliding-thumb";
import { Text } from "./text";

/** A small label that says a state, in words (never colour alone, WCAG 1.4.1). */
export function Badge({ label, tone }: { label: string; tone: "danger" | "warning" | "positive" | "info" | "neutral" }) {
  const { colors, radius } = useTheme();
  const map: Record<typeof tone, [keyof Palette, keyof Palette]> = {
    danger: ["dangerBg", "dangerText"],
    warning: ["warningBg", "warningText"],
    positive: ["positiveBg", "positiveText"],
    info: ["infoBg", "infoText"],
    neutral: ["muted", "mutedForeground"],
  };
  const [bg, fg] = map[tone];
  return (
    <View style={[styles.badge, { backgroundColor: colors[bg], borderRadius: radius.sm }]}>
      <Text variant="caption" tone={fg}>
        {label}
      </Text>
    </View>
  );
}

/** Initials in a circle — a contact has no photo here. */
export function Avatar({
  initials,
  size = 40,
  photo,
  channel,
}: {
  initials: string;
  size?: number;
  /** The contact's photo (Instagram, Messenger), with the phone's credential when it comes from the API. */
  photo?: ImageSource | null;
  /** The channel the conversation is on, as a small badge (spec 069, R9.1). */
  channel?: ChannelKind | null;
}) {
  const { colors } = useTheme();
  const [failed, setFailed] = useState(false);
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ width: size, height: size }}>
      <View style={[styles.avatar, { width: size, height: size, borderRadius: size / 2, backgroundColor: colors.accentSoft }]}>
        {photo && !failed ? (
          <Image
            source={photo}
            style={{ width: size, height: size, borderRadius: size / 2 }}
            contentFit="cover"
            transition={120}
            // Spec 031: what belongs to the business's customers lives in memory, never on disk.
            cachePolicy="memory"
            onError={() => setFailed(true)}
            testID="avatar-photo"
          />
        ) : /\p{L}/u.test(initials) ? (
          <Text variant="subhead" tone="accentDeep" maxFontSizeMultiplier={1.4}>
            {initials}
          </Text>
        ) : (
          // Known only by number: a person, not a dot that reads as an error.
          <View testID="avatar-person">
            <Icon name={icons.person} size={Math.round(size * 0.5)} tone="accentDeep" />
          </View>
        )}
      </View>
      {channel ? (
        <View style={styles.channel} testID={`avatar-channel-${channel}`}>
          <ChannelBadge kind={channel} size={Math.max(12, Math.round(size * 0.36))} ring={colors.card} />
        </View>
      ) : null}
    </View>
  );
}

/** A progress bar with its meaning in words for screen readers. */
export function Meter({ value, max, tone, label }: { value: number; max: number; tone: "positive" | "warning" | "danger"; label: string }) {
  const { colors } = useTheme();
  const pct = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  const fill: keyof Palette = tone === "positive" ? "positive" : tone === "warning" ? "warningSolid" : "danger";
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityValue={{ min: 0, max, now: value }}
      style={[styles.track, { backgroundColor: colors.muted }]}
    >
      <View style={[styles.fill, { width: `${pct * 100}%`, backgroundColor: colors[fill] }]} />
    </View>
  );
}

/**
 * A choice of a few, as the demo draws it (spec 087, R9.2; amends 069 R3.5):
 * a rounded track and a filled thumb under the chosen one, without a border.
 * What is chosen is not told by the thumb alone: its word is in the ink and
 * heavier. A radio group for screen readers.
 *
 * Owner, 2026-12-01: it moves as the tab bar does — the thumb slides to the
 * new option and stretches a touch on the way (`useSlidingThumb`), and an
 * option's content shrinks a touch under the finger (`PressableOption`).
 */
export function Segmented<T extends string | number>({
  options,
  value,
  onChange,
  label,
}: {
  /** An option may carry an icon before its word (the demo's Apariencia: Sistema, Claro, Oscuro). */
  options: { value: T; label: string; icon?: IconName }[];
  value: T;
  onChange: (v: T) => void;
  label: string;
}) {
  const { colors } = useTheme();
  const [width, setWidth] = useState(0);
  const index = Math.max(0, options.findIndex((o) => o.value === value));
  const cell = options.length > 0 && width > 0 ? (width - SEGMENT_PAD * 2) / options.length : 0;
  const thumb = useSlidingThumb(index, cell);
  return (
    <View
      accessibilityRole="radiogroup"
      accessibilityLabel={label}
      onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
      style={[styles.segments, { backgroundColor: colors.segTrack }]}
    >
      <Animated.View
        testID="segmented-thumb"
        pointerEvents="none"
        style={[
          styles.thumb,
          {
            width: cell,
            opacity: cell > 0 ? 1 : 0,
            backgroundColor: colors.segThumb,
            boxShadow: [{ offsetX: 0, offsetY: 2, blurRadius: 8, spreadDistance: -2, color: colors.glassShadow }],
          },
          thumb,
        ]}
      />
      {options.map((o) => {
        const on = o.value === value;
        return (
          <PressableOption
            key={String(o.value)}
            accessibilityRole="radio"
            accessibilityState={{ checked: on }}
            accessibilityLabel={o.label}
            onPress={() => onChange(o.value)}
            hitSlop={SEGMENT_SLOP}
            style={styles.segment}
          >
            {o.icon ? <Icon name={o.icon} size={16} tone={on ? "foreground" : "mutedForeground"} /> : null}
            {/* One line: with large text a word shrinks to fit its segment rather than break in two (spec 044). */}
            <Text
              variant="subhead"
              tone={on ? "foreground" : "mutedForeground"}
              style={on ? styles.segmentOn : styles.segmentOff}
              numberOfLines={1}
              adjustsFontSizeToFit
              minimumFontScale={0.6}
            >
              {o.label}
            </Text>
          </PressableOption>
        );
      })}
    </View>
  );
}

/**
 * A tappable row of a settings group, 48 pt minimum (spec 042, R6, D12). Its
 * shape says what it does: `push` goes somewhere in the app (chevron),
 * `external` leaves it (the external-link icon, and the subtitle says where),
 * `action` does something here (no indicator). The press shows as a tint on
 * the row, never as a drop in opacity.
 */
export function RowButton({
  title,
  subtitle,
  icon,
  tone = "foreground",
  onPress,
  accessibilityHint,
  testID,
  ...rest
}: {
  title: string;
  icon?: IconName;
  tone?: keyof Palette;
  onPress: () => void;
  accessibilityHint?: string;
  testID?: string;
} & ({ kind?: "push" | "action"; subtitle?: string } | { kind: "external"; subtitle: string })) {
  const { colors } = useTheme();
  const kind = rest.kind ?? "push";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={subtitle ? `${title}. ${subtitle}` : title}
      accessibilityHint={accessibilityHint}
      onPress={onPress}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={({ pressed }) => [styles.rowButton, pressed ? { backgroundColor: colors.muted } : null]}
      testID={testID}
    >
      {icon ? <Icon name={icon} size={20} tone={tone} /> : null}
      <View style={styles.rowText}>
        <Text variant="body" tone={tone}>
          {title}
        </Text>
        {subtitle ? (
          <Text variant="footnote" tone="mutedForeground">
            {subtitle}
          </Text>
        ) : null}
      </View>
      {kind === "push" ? (
        <View testID="row-indicator-push">
          <Icon name={icons.chevron} size={14} tone="subtle" />
        </View>
      ) : kind === "external" ? (
        <View testID="row-indicator-external">
          <Icon name={icons.external} size={16} tone="subtle" />
        </View>
      ) : null}
    </Pressable>
  );
}

export function Divider() {
  const { colors } = useTheme();
  return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: colors.border }} />;
}

/** The demo's 36-high segment still answers over 48 (Android's least target). */
const SEGMENT_SLOP = { top: 6, bottom: 6 };
/** The track's inner padding: the thumb sits this far inside it. */
const SEGMENT_PAD = 3;

const styles = StyleSheet.create({
  channel: { position: "absolute", right: -3, bottom: -3 },
  badge: { paddingHorizontal: 8, paddingVertical: 2, alignSelf: "flex-start" },
  avatar: { alignItems: "center", justifyContent: "center" },
  track: { height: 6, borderRadius: 3, overflow: "hidden" },
  fill: { height: "100%", borderRadius: 3 },
  segments: { flexDirection: "row", padding: SEGMENT_PAD, borderRadius: 999 },
  thumb: { position: "absolute", top: SEGMENT_PAD, bottom: SEGMENT_PAD, left: SEGMENT_PAD, borderRadius: 999 },
  // The chosen one is told by a 3:1 edge too, not by a white card on grey alone (WCAG 1.4.11).
  segment: { flex: 1, minHeight: 36, paddingHorizontal: 8 },
  segmentOn: { fontWeight: "600" },
  segmentOff: { fontWeight: "500" },
  rowButton: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: TOUCH, paddingHorizontal: 16, paddingVertical: 12 },
  rowText: { flex: 1, minWidth: 0, gap: 2 },
});

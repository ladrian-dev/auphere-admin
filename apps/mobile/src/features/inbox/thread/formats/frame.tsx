import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Linking, Pressable, StyleSheet, View } from "react-native";

import type { T } from "@/i18n/t";
import { MIN_TARGET, slopFor, useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";
import { Icon, icons, type IconName } from "@/ui/icon";
import { Text } from "@/ui/text";

/**
 * Spec 103: the pieces every format shares, inside the bubble that already
 * exists — the card each one sits in, the link out, the notices of a file
 * (6.1), and the bubble's accessibility actions.
 *
 * The bubble is one element for VoiceOver and TalkBack (spec 031, R14.5): its
 * sentence says who, what and when. What a format lets you do — play, open,
 * retry, open the map — is also one of its actions (7.2), so the rotor reaches
 * it without leaving the message.
 */

// ── the bubble's actions ──────────────────────────────────────────────

export type BubbleAction = { name: string; label: string; run: () => void };
type Register = (key: string, action: BubbleAction | null) => void;
const ActionsContext = createContext<Register | null>(null);

/** Where a bubble's formats register their actions. */
export const BubbleActionsProvider = ActionsContext.Provider;

/** The bubble collects what its formats let you do, in the order they register. */
export function useBubbleActions(): { actions: BubbleAction[]; register: Register } {
  const [byKey, setByKey] = useState<Record<string, BubbleAction>>({});
  const register = useCallback<Register>((key, action) => {
    setByKey((prev) => {
      if (!action) {
        if (!(key in prev)) return prev;
        const rest = { ...prev };
        delete rest[key];
        return rest;
      }
      const same = prev[key];
      if (same && same.name === action.name && same.label === action.label) return prev;
      return { ...prev, [key]: action };
    });
  }, []);
  return { actions: Object.values(byKey), register };
}

/** One action of the bubble while `action` is not null; its `run` is always the latest. */
export function useBubbleAction(key: string, action: BubbleAction | null): void {
  const register = useContext(ActionsContext);
  const latest = useRef(action);
  // Its `run` is always the latest without registering it again on every render.
  useLayoutEffect(() => {
    latest.current = action;
  });
  const name = action?.name ?? null;
  const label = action?.label ?? null;
  useEffect(() => {
    if (!register) return;
    register(key, name && label ? { name, label, run: () => latest.current?.run() } : null);
    return () => register(key, null);
  }, [register, key, name, label]);
}

// ── surfaces ──────────────────────────────────────────────────────────

const InsetContext = createContext<keyof Palette>("borderSoft");

/**
 * The ground of what sits inside a bubble (a card, a file's box), chosen by
 * the bubble (T037): a quiet ground over most of them, the card over the
 * agent's mint, where the quiet one left a card's quiet line at 3.96:1 in dark.
 */
export const InsetProvider = InsetContext.Provider;
export function useInset(): keyof Palette {
  return useContext(InsetContext);
}

/** A card inside the bubble, on the bubble's own colour plus a quiet ground so it reads as one thing. */
export function FormatCard({ format, children }: { format: string; children: ReactNode }) {
  const { colors, radius } = useTheme();
  const inset = useInset();
  return (
    <View testID={`format-${format}`} style={[styles.card, { backgroundColor: colors[inset], borderRadius: radius.md }]}>
      {children}
    </View>
  );
}

/** The first line of a card: its icon and what it is. */
export function CardTitle({ icon, tone, children }: { icon: IconName; tone: keyof Palette; children: string }) {
  return (
    <View style={styles.title}>
      <Icon name={icon} size={16} tone={tone} />
      <Text variant="subhead" tone={tone} style={styles.shrink}>
        {children}
      </Text>
    </View>
  );
}

/**
 * A link out of the app (6.4): `http(s)` only — the caller passes what
 * `httpUrl` or `mapUrl` let through — opened by the system, never inside the
 * Bandeja. 44 pt tall (7.2) and one of the bubble's actions.
 */
export function OutsideLink({ href, label, action, tone, t }: { href: string; label: string; action: string; tone: keyof Palette; t: T }) {
  const { colors, radius } = useTheme();
  const open = () => void Linking.openURL(href).catch(() => undefined);
  useBubbleAction(`link-${action}`, { name: action, label, run: open });
  return (
    <Pressable
      accessibilityRole="link"
      accessibilityLabel={label}
      accessibilityHint={t("app.inbox.link.hint")}
      onPress={open}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={({ pressed }) => [styles.link, { borderRadius: radius.md, backgroundColor: pressed ? colors.scrim : "transparent" }]}
    >
      <Text variant="subhead" tone={tone} style={[styles.shrink, styles.underline]}>
        {label}
      </Text>
      <Icon name={icons.external} size={14} tone={tone} />
    </Pressable>
  );
}

/**
 * A plain control inside a format (Reintentar, Abrir): 44 pt with its slop, a scrim when pressed. Its edge is
 * the bubble's ink, so it reads at 3:1 on every bubble — on the own green bubble `controlBorder` was 1.4:1 (T037).
 */
export function FileButton({ label, spoken, icon, onPress, tone }: { label: string; spoken?: string; icon?: IconName; onPress: () => void; tone: keyof Palette }) {
  const { colors, radius } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={spoken ?? label}
      onPress={onPress}
      hitSlop={slopFor(36)}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={({ pressed }) => [styles.button, { borderRadius: radius.full, borderColor: colors[tone], backgroundColor: pressed ? colors.scrim : "transparent" }]}
    >
      {icon ? <Icon name={icon} size={14} tone={tone} /> : null}
      <Text variant="footnote" tone={tone}>
        {label}
      </Text>
    </Pressable>
  );
}

/**
 * What stands for a file that is not shown (6.1): empty (no copy was kept),
 * error (it did not load) or partial (this phone does not play that format).
 * It always says what kind of file it was.
 */
export function FileNotice({ name, icon, message, tone, children }: { name: string; icon: IconName; message: string; tone: keyof Palette; children?: ReactNode }) {
  const { colors, radius } = useTheme();
  const inset = useInset();
  return (
    <View testID="file-notice" style={[styles.notice, { backgroundColor: colors[inset], borderRadius: radius.md }]}>
      <View style={styles.title}>
        <Icon name={icon} size={16} tone={tone} />
        <Text variant="subhead" tone={tone} numberOfLines={2} style={styles.shrink}>
          {name}
        </Text>
      </View>
      <View style={styles.title}>
        <Icon name={icons.warning} size={14} tone={tone} />
        <Text variant="footnote" tone={tone} style={styles.shrink}>
          {message}
        </Text>
      </View>
      {children ? <View style={styles.actions}>{children}</View> : null}
    </View>
  );
}

/** A file's box while it loads: its final size, busy, named (6.1) — no spinner in the middle of nothing. */
export function LoadingCover({ label }: { label: string }) {
  const { colors } = useTheme();
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityState={{ busy: true }}
      pointerEvents="none"
      style={[StyleSheet.absoluteFill, { backgroundColor: colors.muted }]}
    />
  );
}

export const TARGET = MIN_TARGET;

const styles = StyleSheet.create({
  card: { gap: 4, paddingHorizontal: 10, paddingVertical: 8, minWidth: 200, maxWidth: "100%" },
  title: { flexDirection: "row", alignItems: "center", gap: 6, minWidth: 0 },
  shrink: { flexShrink: 1, minWidth: 0 },
  underline: { textDecorationLine: "underline" },
  // A target both ways (T037): a short link («Ir») or button is still 44 pt wide.
  link: { flexDirection: "row", alignItems: "center", gap: 4, minHeight: MIN_TARGET, minWidth: MIN_TARGET, alignSelf: "flex-start" },
  button: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 4, minHeight: 36, minWidth: MIN_TARGET, paddingHorizontal: 12, borderWidth: StyleSheet.hairlineWidth * 2 },
  notice: { gap: 6, padding: 10, minWidth: 200, maxWidth: "100%" },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, paddingTop: 2 },
});

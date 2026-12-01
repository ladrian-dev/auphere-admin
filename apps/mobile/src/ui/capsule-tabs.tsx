import { createContext, useContext, useEffect, useRef, useState } from "react";
import {
  Pressable,
  StyleSheet,
  View,
  type LayoutChangeEvent,
  type ViewStyle,
} from "react-native";
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withSequence,
  withTiming,
} from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { haptics } from "@/motion/haptics";
import { useSystemAppearance } from "@/theme/system-appearance";
import { useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";
import { Icon, type IconName } from "@/ui/icon";
import { Text } from "@/ui/text";

/** How long the lens takes to reach the new tab (micro 1): the design's 240 ms, never bouncing; its leading edge in 180. */
export const LENS_MS = 240;
const LENS_LEAD_MS = 180;
/** How much the lens stretches on its way to the new tab. */
const LENS_STRETCH = 1.12;
/** A press shows at once and lets go a little slower, so a quick tap is still seen. */
const PRESS_IN_MS = 80;
const PRESS_OUT_MS = 200;

export type CapsuleTab = { name: string; label: string; icon: IconName };

/**
 * The tabs on Android (spec 087, Requisito 5, as amended by R10.7): a
 * floating capsule — almost opaque, with a light rim and a wide shadow, so it
 * stands out from the ground and from a button passing under it — across the
 * screen's width: search lives in the Bandeja's header (owner, 2026-12-01).
 * Each tab has its icon and its name under it;
 * the lens, a lighter ground (white on light, a light veil on dark), slides under the current one in 240 ms, never
 * bouncing (the owner tried the name only on the current tab and kept it
 * under every icon, 2026-12-01). No blur on Android (069, R4.3).
 */
export function CapsuleTabs({
  tabs,
  active,
  onSelect,
  badge,
  onHeight,
}: {
  tabs: readonly CapsuleTab[];
  active: string;
  onSelect: (name: string) => void;
  badge?: { name: string; count: number; label: string };
  /** The capsule's height, for the room each tab leaves at its end (`TabBarSpace`). */
  onHeight?: (height: number) => void;
}) {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const { reduceMotion } = useSystemAppearance();
  const [width, setWidth] = useState(0);
  const index = Math.max(
    0,
    tabs.findIndex((t) => t.name === active),
  );
  const cell = tabs.length > 0 ? (width - INNER * 2 - RIM * 2) / tabs.length : 0;
  // The lens moves by transforms only — never its width: a layout prop animated on the UI thread waits for
  // React's commit of the new screen and froze the bar for 450 ms on every tab change (measured in production).
  // It travels in 240 ms and stretches a touch on the way (to 1.12 and back, never below 1: no bounce).
  const x = useSharedValue(0);
  const stretch = useSharedValue(1);
  // Whether the lens has been placed once: the first time it appears where it belongs, without travelling.
  const placed = useRef(false);

  useEffect(() => {
    if (cell === 0) return;
    const to = lensEdges(index, cell).left;
    if (!placed.current || reduceMotion) {
      x.value = to;
      stretch.value = 1;
    } else {
      x.value = withTiming(to, { duration: LENS_MS, easing: Easing.inOut(Easing.cubic), reduceMotion: ReduceMotion.Never });
      stretch.value = withSequence(
        withTiming(LENS_STRETCH, { duration: LENS_LEAD_MS / 2, easing: Easing.out(Easing.quad), reduceMotion: ReduceMotion.Never }),
        withTiming(1, { duration: LENS_MS - LENS_LEAD_MS / 2, easing: Easing.inOut(Easing.cubic), reduceMotion: ReduceMotion.Never }),
      );
    }
    placed.current = true;
  }, [index, cell, reduceMotion, x, stretch]);
  const lens = useAnimatedStyle(() => ({
    transform: [{ translateX: x.value }, { scaleX: stretch.value }],
  }));

  const surface = barSurface(colors);
  return (
    // Floating over the content, as in the demo: the bar has no ground of its own; each tab leaves room for it (`useTabBarSpace`).
    <View
      style={[styles.bar, { paddingBottom: insets.bottom + 8 }]}
      pointerEvents="box-none"
      onLayout={(e: LayoutChangeEvent) =>
        onHeight?.(e.nativeEvent.layout.height)
      }
    >
      <View
        testID="capsule"
        style={[styles.capsule, surface]}
        onLayout={(e: LayoutChangeEvent) =>
          setWidth(e.nativeEvent.layout.width)
        }
      >
        <Animated.View
          testID="capsule-lens"
          pointerEvents="none"
          style={[
            styles.lens,
            {
              width: Math.max(0, cell - LENS_GAP * 2),
              backgroundColor: colors.lens,
              opacity: cell > 0 ? 1 : 0,
              boxShadow: [{ offsetX: 0, offsetY: 1, blurRadius: 4, spreadDistance: -1, color: colors.glassShadow }],
            },
            lens,
          ]}
        />
        {tabs.map((tab, i) => {
          const on = i === index;
          const count = badge && badge.name === tab.name && badge.count > 0 ? badge.count : 0;
          return (
            <TabItem
              key={tab.name}
              tab={tab}
              on={on}
              count={count}
              hint={count > 0 ? badge?.label : undefined}
              reduceMotion={reduceMotion}
              onPress={() => {
                if (!on) haptics.select();
                onSelect(tab.name);
              }}
            />
          );
        })}
      </View>
    </View>
  );
}

/** Where the lens sits under the tab `index`: its whole cell but `LENS_GAP` on each side, the largest it can be without touching its neighbours. */
export function lensEdges(index: number, cell: number): { left: number; right: number } {
  return { left: index * cell + LENS_GAP, right: (index + 1) * cell - LENS_GAP };
}

/**
 * One tab. Its press is the app's own, not the system's ripple: the lens's
 * own pill — same box, same corners — fades in under the finger and the icon
 * and the name shrink a touch, so what you press is exactly what will be
 * marked (owner, 2026-12-01). With «Reducir movimiento», only the fade.
 */
function TabItem({
  tab,
  on,
  count,
  hint,
  reduceMotion,
  onPress,
}: {
  tab: CapsuleTab;
  on: boolean;
  count: number;
  hint?: string;
  reduceMotion: boolean;
  onPress: () => void;
}) {
  const { colors } = useTheme();
  const pressed = useSharedValue(0);
  const to = (v: number, ms: number) => {
    pressed.value = withTiming(v, { duration: ms, easing: Easing.out(Easing.quad), reduceMotion: ReduceMotion.Never });
  };
  const veil = useAnimatedStyle(() => ({ opacity: pressed.value }));
  const content = useAnimatedStyle(() => ({ transform: [{ scale: reduceMotion ? 1 : 1 - 0.06 * pressed.value }] }));
  return (
    <Pressable
      accessibilityRole="tab"
      accessibilityLabel={tab.label}
      accessibilityHint={hint}
      accessibilityState={{ selected: on }}
      onPress={onPress}
      // The 2 dp between two pills still belong to a tab: a tap on the seam is never lost.
      hitSlop={{ left: LENS_GAP, right: LENS_GAP, top: INNER, bottom: INNER }}
      onPressIn={() => to(1, PRESS_IN_MS)}
      onPressOut={() => to(0, PRESS_OUT_MS)}
      style={styles.item}
    >
      <Animated.View testID="capsule-press" pointerEvents="none" style={[StyleSheet.absoluteFill, styles.press, { backgroundColor: colors.ripple }, veil]} />
      <Animated.View style={[styles.content, content]}>
        <View>
          <Icon name={tab.icon} size={22} tone={on ? "primaryText" : "mutedForeground"} />
          {count > 0 ? (
            <View style={[styles.badge, { backgroundColor: colors.highlight, borderColor: colors.barFill }]}>
              <Text variant="caption" style={[styles.badgeText, { color: colors.onHighlight }]} importantForAccessibility="no">
                {count > 99 ? "99+" : String(count)}
              </Text>
            </View>
          ) : null}
        </View>
        <Text variant="caption" tone={on ? "primaryText" : "mutedForeground"} numberOfLines={1} style={on ? styles.labelOn : styles.label}>
          {tab.label}
        </Text>
      </Animated.View>
    </Pressable>
  );
}

/** The bar's material (R10.7): almost opaque, a light rim and a wide dark shadow outside the shape. */
function barSurface(colors: Palette): ViewStyle {
  return {
    backgroundColor: colors.barFill,
    borderColor: colors.barRim,
    borderWidth: RIM,
    boxShadow: [{ offsetX: 0, offsetY: 12, blurRadius: 32, spreadDistance: -6, color: colors.glassShadow }],
  };
}

/** The capsule: 60 high with its rim; the lens as large as it can be — 4 inside the capsule. */
const HEIGHT = 60;
const INNER = 4;
const RIM = 1.5;
/** The room between two tabs' pills: just enough that they never touch (owner, 2026-12-01). */
const LENS_GAP = 2;

const styles = StyleSheet.create({
  bar: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: 16,
    paddingTop: 8,
  },
  capsule: {
    flex: 1,
    flexDirection: "row",
    height: HEIGHT,
    borderRadius: HEIGHT / 2,
    padding: INNER,
  },
  lens: {
    position: "absolute",
    top: INNER,
    bottom: INNER,
    left: INNER,
    borderRadius: (HEIGHT - INNER * 2 - RIM * 2) / 2,
  },
  // The same box as the lens, so a press is drawn exactly where the current tab is marked (owner, 2026-12-01).
  item: { flex: 1, marginHorizontal: LENS_GAP },
  press: { borderRadius: 999 },
  content: { flex: 1, alignItems: "center", justifyContent: "center", gap: 2 },
  label: { fontSize: 11, lineHeight: 14 },
  labelOn: { fontSize: 11, lineHeight: 14, fontWeight: "600" },
  badge: {
    position: "absolute",
    top: -6,
    right: -10,
    minWidth: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 2,
    paddingHorizontal: 3,
    alignItems: "center",
    justifyContent: "center",
  },
  badgeText: { fontSize: 10, lineHeight: 12, fontWeight: "600" },
});

/**
 * The room a tab's scroll leaves at its end for the floating capsule (spec
 * 087, R5.7): the capsule's height inside the Android tabs, 0 elsewhere (iOS's
 * native bar insets the content by itself).
 */
export const TabBarSpace = createContext(0);

export function useTabBarSpace(): number {
  return useContext(TabBarSpace);
}

/** The end padding of a tab's scroll: its own `base`, plus the capsule's room when there is one. */
export function tabEndPadding(space: number, base: number) {
  return space > 0 ? { paddingBottom: space + base } : null;
}

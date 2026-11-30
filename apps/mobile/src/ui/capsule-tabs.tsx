import { createContext, useContext, useEffect, useState } from "react";
import {
  Pressable,
  StyleSheet,
  View,
  type LayoutChangeEvent,
} from "react-native";
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useSystemAppearance } from "@/theme/system-appearance";
import { useTheme } from "@/theme/theme";
import { glassSurface } from "@/ui/glass-surface";
import { Icon, icons, type IconName } from "@/ui/icon";
import { Text } from "@/ui/text";

/** How long the lens takes to reach the new tab (micro 1): the design's 240 ms, never bouncing. */
export const LENS_MS = 240;

export type CapsuleTab = { name: string; label: string; icon: IconName };

/**
 * The tabs on Android as the demo draws them (spec 087, Requisito 5): a
 * floating capsule over the screen's ground, each tab with its icon and its
 * name, the lens — a soft mint ground — sliding under the current one, and the
 * round search button beside it. See-through glass with an edge and a dark
 * shadow (R9.1), without blur on Android (spec 069, R4.3).
 */
export function CapsuleTabs({
  tabs,
  active,
  onSelect,
  badge,
  onSearch,
  searchLabel,
  onHeight,
}: {
  tabs: readonly CapsuleTab[];
  active: string;
  onSelect: (name: string) => void;
  badge?: { name: string; count: number; label: string };
  onSearch?: () => void;
  searchLabel: string;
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
  const cell = tabs.length > 0 ? (width - INNER * 2) / tabs.length : 0;
  const x = useSharedValue(0);

  useEffect(() => {
    const to = INNER + index * cell;
    x.value =
      reduceMotion || cell === 0
        ? to
        : withTiming(to, {
            duration: LENS_MS,
            easing: Easing.out(Easing.cubic),
            reduceMotion: ReduceMotion.Never,
          });
  }, [index, cell, reduceMotion, x]);
  const lens = useAnimatedStyle(() => ({
    transform: [{ translateX: x.value }],
  }));

  // Glass as in the demo (R9.1): see-through, with a dark shadow outside the shape — never a light halo (owner, 2026-11-30).
  const surface = glassSurface(colors);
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
        {cell > 0 ? (
          <Animated.View
            testID="capsule-lens"
            pointerEvents="none"
            style={[
              styles.lens,
              { width: cell, backgroundColor: colors.lens },
              lens,
            ]}
          />
        ) : (
          <View testID="capsule-lens" pointerEvents="none" />
        )}
        {tabs.map((tab) => {
          const on = tab.name === active;
          const count =
            badge && badge.name === tab.name && badge.count > 0
              ? badge.count
              : 0;
          return (
            <Pressable
              key={tab.name}
              accessibilityRole="tab"
              accessibilityLabel={tab.label}
              accessibilityHint={count > 0 ? badge?.label : undefined}
              accessibilityState={{ selected: on }}
              onPress={() => onSelect(tab.name)}
              style={styles.item}
            >
              <View>
                <Icon
                  name={tab.icon}
                  size={22}
                  tone={on ? "primaryText" : "mutedForeground"}
                />
                {count > 0 ? (
                  <View
                    style={[
                      styles.badge,
                      {
                        backgroundColor: colors.highlight,
                        borderColor: colors.card,
                      },
                    ]}
                  >
                    <Text
                      variant="caption"
                      style={[styles.badgeText, { color: colors.onHighlight }]}
                      importantForAccessibility="no"
                    >
                      {count > 99 ? "99+" : String(count)}
                    </Text>
                  </View>
                ) : null}
              </View>
              <Text
                variant="caption"
                tone={on ? "primaryText" : "mutedForeground"}
                numberOfLines={1}
                style={on ? styles.labelOn : styles.label}
              >
                {tab.label}
              </Text>
            </Pressable>
          );
        })}
      </View>
      {onSearch ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={searchLabel}
          onPress={onSearch}
          style={[styles.search, surface]}
        >
          <Icon name={icons.search} size={22} tone="foreground" />
        </Pressable>
      ) : null}
    </View>
  );
}

/** The demo's capsule: 56 high, each tab 48 inside it. */
const HEIGHT = 56;
const INNER = 4;

const styles = StyleSheet.create({
  bar: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingHorizontal: 16,
    paddingTop: 8,
  },
  capsule: {
    flex: 1,
    flexDirection: "row",
    height: HEIGHT,
    borderRadius: HEIGHT / 2,
    paddingHorizontal: INNER,
  },
  lens: {
    position: "absolute",
    top: INNER,
    bottom: INNER,
    left: 0,
    borderRadius: (HEIGHT - INNER * 2) / 2,
  },
  item: { flex: 1, alignItems: "center", justifyContent: "center", gap: 2 },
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
  search: {
    width: HEIGHT,
    height: HEIGHT,
    borderRadius: HEIGHT / 2,
    alignItems: "center",
    justifyContent: "center",
  },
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

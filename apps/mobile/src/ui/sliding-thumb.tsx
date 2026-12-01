import { useEffect, useRef, type ReactNode } from "react";
import { Pressable, StyleSheet, type PressableProps, type StyleProp, type ViewStyle } from "react-native";
import Animated, { Easing, ReduceMotion, useAnimatedStyle, useSharedValue, withSequence, withTiming } from "react-native-reanimated";

import { useSystemAppearance } from "@/theme/system-appearance";

/** The same motion as the tab bar's lens (owner, 2026-12-01: «me gusta el movimiento del tab bar»). */
export const THUMB_MS = 240;
const STRETCH_MS = 90;
const STRETCH = 1.1;

/**
 * Where a chosen thumb sits and how it moves: from one option to another in
 * 240 ms, easing in and out, stretching a touch on the way (to 1.1 and back,
 * never below 1 — no bounce), by transforms only. The first time it appears
 * where it belongs; with «Reducir movimiento» it jumps.
 */
export function useSlidingThumb(index: number, cell: number) {
  const { reduceMotion } = useSystemAppearance();
  const x = useSharedValue(0);
  const stretch = useSharedValue(1);
  const placed = useRef(false);
  useEffect(() => {
    if (cell <= 0) return;
    const to = index * cell;
    if (!placed.current || reduceMotion) {
      x.value = to;
      stretch.value = 1;
    } else {
      x.value = withTiming(to, { duration: THUMB_MS, easing: Easing.inOut(Easing.cubic), reduceMotion: ReduceMotion.Never });
      stretch.value = withSequence(
        withTiming(STRETCH, { duration: STRETCH_MS, easing: Easing.out(Easing.quad), reduceMotion: ReduceMotion.Never }),
        withTiming(1, { duration: THUMB_MS - STRETCH_MS, easing: Easing.inOut(Easing.cubic), reduceMotion: ReduceMotion.Never }),
      );
    }
    placed.current = true;
  }, [index, cell, reduceMotion, x, stretch]);
  return useAnimatedStyle(() => ({ transform: [{ translateX: x.value }, { scaleX: stretch.value }] }));
}

/**
 * An option that answers the finger as the tab bar does: its content shrinks
 * a touch while pressed and comes back as it lets go.
 */
export function PressableOption({ children, style, onPressIn, onPressOut, ...rest }: Omit<PressableProps, "children" | "style"> & { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const { reduceMotion } = useSystemAppearance();
  const pressed = useSharedValue(0);
  const to = (v: number, ms: number) => {
    pressed.value = withTiming(v, { duration: ms, easing: Easing.out(Easing.quad), reduceMotion: ReduceMotion.Never });
  };
  const content = useAnimatedStyle(() => ({ transform: [{ scale: reduceMotion ? 1 : 1 - 0.06 * pressed.value }] }));
  return (
    <Pressable
      {...rest}
      onPressIn={(e) => {
        to(1, 80);
        onPressIn?.(e);
      }}
      onPressOut={(e) => {
        to(0, 200);
        onPressOut?.(e);
      }}
      style={style}
    >
      <Animated.View style={[styles.content, content]}>{children}</Animated.View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  content: { flex: 1, flexDirection: "row", gap: 6, alignItems: "center", justifyContent: "center" },
});

import { useEffect } from "react";
import { Platform, Pressable, StyleSheet, Switch } from "react-native";
import Animated, { Easing, ReduceMotion, useAnimatedStyle, useSharedValue, withTiming } from "react-native-reanimated";

import { useSystemAppearance } from "@/theme/system-appearance";
import { useTheme } from "@/theme/theme";

import { switchColors } from "./switch-colors";

const W = 48;
const H = 28;
const KNOB = 22;
const TRAVEL = W - KNOB - 6;

/**
 * A switch. On Android it is the demo's (spec 087, R10.3): a 48 × 28 track,
 * green when on and `subtle` when off (3:1 on a card, WCAG 1.4.11), and a
 * white knob that slides in 200 ms — at once with «Reducir movimiento». A
 * real switch for screen readers, with the full touch target. iOS keeps the
 * system's own.
 */
export function Toggle({
  value,
  onValueChange,
  disabled = false,
  accessibilityLabel,
  testID,
}: {
  value: boolean;
  onValueChange: (v: boolean) => void;
  disabled?: boolean;
  accessibilityLabel: string;
  testID?: string;
}) {
  const { colors } = useTheme();
  const { reduceMotion } = useSystemAppearance();
  const x = useSharedValue(value ? TRAVEL : 0);
  useEffect(() => {
    const to = value ? TRAVEL : 0;
    x.value = reduceMotion ? to : withTiming(to, { duration: 200, easing: Easing.out(Easing.cubic), reduceMotion: ReduceMotion.Never });
  }, [value, reduceMotion, x]);
  const knob = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));

  if (Platform.OS === "ios") {
    return <Switch accessibilityLabel={accessibilityLabel} value={value} disabled={disabled} onValueChange={onValueChange} testID={testID} {...switchColors(colors)} />;
  }
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ checked: value, disabled }}
      disabled={disabled}
      onPress={() => onValueChange(!value)}
      android_ripple={{ color: colors.ripple, foreground: true }}
      hitSlop={{ top: 10, bottom: 10, left: 6, right: 6 }}
      testID={testID}
      style={[styles.track, { backgroundColor: disabled ? colors.muted : value ? colors.primary : colors.subtle }]}
    >
      <Animated.View
        style={[
          styles.knob,
          { backgroundColor: colors.toggleThumb, boxShadow: [{ offsetX: 0, offsetY: 1, blurRadius: 3, color: colors.glassShadow }] },
          knob,
        ]}
      />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  track: { width: W, height: H, borderRadius: H / 2, padding: 3, justifyContent: "center", overflow: "hidden" },
  knob: { width: KNOB, height: KNOB, borderRadius: KNOB / 2 },
});

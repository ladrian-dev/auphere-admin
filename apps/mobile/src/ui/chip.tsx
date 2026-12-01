import { Pressable, StyleSheet } from "react-native";

import { haptics } from "@/motion/haptics";
import { DrawCheck } from "@/motion/micro";
import { useTheme } from "@/theme/theme";

import { Icon, type IconName } from "./icon";
import { Text } from "./text";

/**
 * A choice chip (spec 031 R5.2; spec 042 R7.1): a capsule, one chosen at a
 * time in its row, a real target with its slop, and it says whether it is
 * chosen. With an icon it is a button that opens something, not a choice.
 * The press is a tint, never a drop in opacity (spec 042, R7.2).
 *
 * Spec 069 (R1.2, micro 2): what is chosen is ink with a check that draws
 * itself — tint and check, never colour alone — and the choice ticks the
 * selection haptic. A count (the Bandeja's «Todas 13») goes after the label.
 *
 * Spec 087, R10.6 (owner: «tal cual está en la demo»): the chosen one is the
 * demo's mint (`chipOn`) with its ✓, no border. A button chip (with an icon)
 * can be `on` too — the channel chip once a channel is chosen — and can end
 * in a `trailing` icon, the chevron of a choice that opens.
 */
export function Chip({
  label,
  on,
  onPress,
  icon,
  disabled = false,
  accessibilityLabel,
  testID,
  count,
  trailing,
}: {
  label: string;
  on: boolean;
  onPress: () => void;
  icon?: IconName;
  disabled?: boolean;
  accessibilityLabel?: string;
  testID?: string;
  count?: number;
  trailing?: IconName;
}) {
  const { colors, radius } = useTheme();
  const chosen = on;
  return (
    <Pressable
      accessibilityRole={icon ? "button" : "radio"}
      accessibilityState={icon ? (disabled ? { disabled } : undefined) : disabled ? { checked: on, disabled } : { checked: on }}
      accessibilityLabel={accessibilityLabel}
      onPress={() => {
        if (!icon && !on) haptics.select();
        onPress();
      }}
      // Only when it is: Pressable spells out the whole state otherwise.
      disabled={disabled || undefined}
      hitSlop={{ top: 6, bottom: 6 }}
      android_ripple={{ color: colors.ripple, foreground: true }}
      testID={testID}
      style={({ pressed }) => [
        styles.chip,
        chosen ? styles.chosen : null,
        {
          borderRadius: radius.full,
          backgroundColor: disabled ? colors.muted : chosen ? colors.chipOn : pressed ? colors.muted : colors.card,
          borderColor: disabled ? colors.muted : chosen ? colors.chipOn : colors.controlBorder,
          transform: [{ scale: pressed ? 0.96 : 1 }],
        },
      ]}
    >
      {icon ? <Icon name={icon} size={16} tone={chosen ? "onChipOn" : "foreground"} /> : null}
      {chosen && !icon ? <DrawCheck size={14} color={colors.onChipOn} /> : null}
      <Text variant="subhead" tone={disabled ? "mutedForeground" : chosen ? "onChipOn" : "foreground"} style={styles.label}>
        {label}
      </Text>
      {count !== undefined ? (
        <Text variant="subhead" tone={chosen ? "onChipOn" : "mutedForeground"} style={styles.count}>
          {count}
        </Text>
      ) : null}
      {trailing ? <Icon name={trailing} size={14} tone={chosen ? "onChipOn" : "mutedForeground"} /> : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  chip: { minHeight: 36, paddingHorizontal: 14, borderWidth: 1, flexDirection: "row", alignItems: "center", gap: 6, overflow: "hidden" },
  chosen: { paddingLeft: 10 },
  label: { fontWeight: "600" },
  count: { fontVariant: ["tabular-nums"] },
});

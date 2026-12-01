import { useRef, useState, type ComponentRef } from "react";
import { Modal, Pressable, StyleSheet, useWindowDimensions, View } from "react-native";
import Animated, { FadeIn, ReduceMotion } from "react-native-reanimated";

import { haptics } from "@/motion/haptics";
import { useSystemAppearance } from "@/theme/system-appearance";
import { useTheme } from "@/theme/theme";

import { IconButton } from "./button";
import { Icon, type IconName } from "./icon";
import { Text } from "./text";

export type DropdownItem = { label: string; icon: IconName; onPress: () => void };

const WIDTH = 248;
const GAP = 8;
/** Where the menu starts before the button is measured: about the header's bottom. */
const FALLBACK_TOP = 96;

/**
 * An icon button that drops a short menu down under itself (owner,
 * 2026-12-01: Reservas' filter button): each option with its icon and its
 * name, right-aligned with the button. A tap outside, the back button or a
 * choice closes it. A real menu for screen readers: the button says whether
 * it is open, and each option is a `menuitem`.
 */
export function DropdownButton({ icon, label, items, testID }: { icon: IconName; label: string; items: readonly DropdownItem[]; testID?: string }) {
  const { colors } = useTheme();
  const { reduceMotion } = useSystemAppearance();
  const { width: screenWidth } = useWindowDimensions();
  const anchor = useRef<ComponentRef<typeof View>>(null);
  const [at, setAt] = useState<{ top: number; right: number } | null>(null);

  const open = () => {
    haptics.select();
    // Open at once under the header's corner, then exactly under the button once it is measured.
    setAt({ top: FALLBACK_TOP, right: 8 });
    anchor.current?.measureInWindow?.((x: number, y: number, w: number, h: number) => {
      if (h > 0) setAt({ top: y + h + GAP, right: Math.max(8, screenWidth - (x + w)) });
    });
  };
  const close = () => setAt(null);

  return (
    <View ref={anchor} collapsable={false}>
      <IconButton icon={icon} label={label} onPress={open} accessibilityState={{ expanded: at !== null }} testID={testID} />
      <Modal visible={at !== null} transparent animationType="none" onRequestClose={close} statusBarTranslucent navigationBarTranslucent>
        <Pressable style={StyleSheet.absoluteFill} onPress={close} accessibilityLabel={label} importantForAccessibility="no" />
        {at ? (
          <Animated.View
            entering={FadeIn.duration(reduceMotion ? 0 : 140).reduceMotion(ReduceMotion.Never)}
            testID="dropdown"
            accessibilityRole="menu"
            accessibilityViewIsModal
            style={[
              styles.menu,
              {
                top: at.top,
                right: at.right,
                backgroundColor: colors.card,
                borderColor: colors.border,
                boxShadow: [{ offsetX: 0, offsetY: 12, blurRadius: 32, spreadDistance: -6, color: colors.glassShadow }],
              },
            ]}
          >
            {items.map((item, i) => (
              <Pressable
                key={item.label}
                accessibilityRole="menuitem"
                accessibilityLabel={item.label}
                onPress={() => {
                  haptics.select();
                  close();
                  item.onPress();
                }}
                android_ripple={{ color: colors.ripple, foreground: true }}
                style={({ pressed }) => [styles.item, i > 0 ? { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border } : null, pressed ? { backgroundColor: colors.muted } : null]}
              >
                <View testID="dropdown-icon" style={[styles.icon, { backgroundColor: colors.segTrack }]}>
                  <Icon name={item.icon} size={18} tone="primaryText" />
                </View>
                <Text variant="body" style={styles.label}>
                  {item.label}
                </Text>
              </Pressable>
            ))}
          </Animated.View>
        ) : null}
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  menu: { position: "absolute", width: WIDTH, borderRadius: 18, borderWidth: StyleSheet.hairlineWidth * 2, overflow: "hidden", paddingVertical: 4 },
  item: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 52, paddingHorizontal: 14 },
  icon: { width: 32, height: 32, borderRadius: 10, alignItems: "center", justifyContent: "center" },
  label: { flex: 1 },
});

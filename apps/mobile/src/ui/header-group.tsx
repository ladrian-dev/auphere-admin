import type { ReactNode } from "react";
import { StyleSheet, View } from "react-native";

import { useTheme } from "@/theme/theme";
import { glassSurface } from "@/ui/glass-surface";

/**
 * The header's buttons on Android as the demo draws them (spec 087,
 * Requisito 6): one button in a circle, several in a capsule, of the same
 * see-through glass as the tab capsule (R9.1). No blur on Android (spec 069,
 * R4.3).
 */
export function HeaderGroup({ children }: { children: ReactNode }) {
  const { colors } = useTheme();
  return (
    <View testID="header-group" style={[styles.group, glassSurface(colors, "button")]}>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  group: {
    flexDirection: "row",
    alignItems: "center",
    borderRadius: 999,
    padding: 2,
  },
});

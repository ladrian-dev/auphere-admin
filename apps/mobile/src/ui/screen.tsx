import type { ReactNode } from "react";
import { RefreshControl, ScrollView, StyleSheet, View } from "react-native";

import { tabEndPadding, useTabBarSpace } from "@/ui/capsule-tabs";
import { useTheme } from "@/theme/theme";
import { useScreenGround } from "@/ui/aurora";

/**
 * A scrolling screen under the native header: `automatic` insets let the iOS
 * large title collapse as it scrolls; pull to refresh re-reads (R14.1).
 */
export function ScrollScreen({
  children,
  refreshing = false,
  onRefresh,
  testID,
}: {
  children: ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  testID?: string;
}) {
  const { colors } = useTheme();
  const ground = useScreenGround(); // spec 087, R9.3: no ground of its own over the aurora
  const tabSpace = useTabBarSpace(); // spec 087, R5.7: room for the floating capsule
  return (
    <ScrollView
      testID={testID}
      style={{ backgroundColor: ground }}
      contentInsetAdjustmentBehavior="automatic"
      contentContainerStyle={[styles.content, tabEndPadding(tabSpace, 32)]}
      refreshControl={
        onRefresh ? (
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primaryText} colors={[colors.primaryDeep]} />
        ) : undefined
      }
    >
      {children}
    </ScrollView>
  );
}

/** A plain full-screen container with the theme's background. */
export function Plain({ children }: { children: ReactNode }) {
  const ground = useScreenGround(); // spec 087, R9.3: no ground of its own over the aurora
  return <View style={[styles.plain, { backgroundColor: ground }]}>{children}</View>;
}

const styles = StyleSheet.create({
  content: { padding: 16, gap: 16, paddingBottom: 32 },
  plain: { flex: 1 },
});

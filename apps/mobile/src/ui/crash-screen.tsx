import type { ErrorBoundaryProps } from "expo-router";
import { StyleSheet, View } from "react-native";

import { useT } from "@/i18n/t";
import { useTheme } from "@/theme/theme";

import { Button } from "./button";
import { Icon, icons } from "./icon";
import { Text } from "./text";

/**
 * What a screen shows when its code throws (spec 087, fiabilidad): instead of
 * the app closing, a calm sentence and «Reintentar», which draws the screen
 * again. It lives above every provider that could have failed, so it reads
 * the theme and the language without them (`useTheme`, `useT`).
 */
export function CrashScreen({ retry }: ErrorBoundaryProps) {
  const { colors } = useTheme(); // the phone's or the one chosen in Ajustes — no provider needed
  const t = useT(); // the language chosen in Ajustes, or the phone's — no provider needed
  return (
    <View style={[styles.fill, { backgroundColor: colors.background }]} accessibilityRole="alert">
      <View style={[styles.badge, { backgroundColor: colors.muted }]}>
        <Icon name={icons.warning} size={24} tone="mutedForeground" />
      </View>
      <Text variant="headline" style={[styles.center, { color: colors.foreground }]}>
        {t("demo.crash.title")}
      </Text>
      <Text variant="callout" style={[styles.center, { color: colors.mutedForeground }]}>
        {t("demo.crash.body")}
      </Text>
      <Button label={t("app.retry")} icon={icons.retry} onPress={() => void retry()} />
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1, alignItems: "center", justifyContent: "center", padding: 32, gap: 12 },
  badge: { width: 56, height: 56, borderRadius: 28, alignItems: "center", justifyContent: "center" },
  center: { textAlign: "center" },
});

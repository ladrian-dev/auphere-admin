import { createContext, use, useCallback, useState, type ReactNode } from "react";
import { ActionSheetIOS, Modal, Platform, Pressable, StyleSheet, View } from "react-native";
import Animated from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useT } from "@/i18n/t";
import { sheetIn } from "@/motion/sheet-in";
import { SHEET_RADIUS, TOUCH, useTheme } from "@/theme/theme";

import { Icon, icons } from "./icon";
import { Text } from "./text";

/**
 * A menu of actions in each platform's own shape (R14.8): the iOS action
 * sheet, and a bottom sheet on Android. Each action is a plain button — no
 * gesture is the only way to do anything (R14.5).
 */
/** `leading`: a mark before the label on Android, such as a channel's logo (spec 087, R10.6). */
export type Action = { label: string; onPress: () => void; destructive?: boolean; disabled?: boolean; checked?: boolean; leading?: ReactNode };
/** `message`: a sentence under the title that says what the choice is for (spec 087, R10.4). */
type Show = (title: string | undefined, actions: Action[], message?: string) => void;

const Ctx = createContext<Show | null>(null);

export function ActionsProvider({ children }: { children: ReactNode }) {
  const t = useT();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const [sheet, setSheet] = useState<{ title?: string; message?: string; actions: Action[] } | null>(null);

  const show = useCallback<Show>(
    (title, actions, message) => {
      const usable = actions.filter((a) => !a.disabled);
      if (Platform.OS === "ios") {
        const destructive = usable.map((a, i) => (a.destructive ? i : -1)).filter((i) => i >= 0);
        ActionSheetIOS.showActionSheetWithOptions(
          {
            title,
            message,
            // The system sheet draws no check: the chosen one says so in its word.
            options: [...usable.map((a) => (a.checked ? `${a.label} ✓` : a.label)), t("app.cancel")],
            cancelButtonIndex: usable.length,
            destructiveButtonIndex: destructive,
          },
          (i) => usable[i]?.onPress(),
        );
        return;
      }
      setSheet({ title, message, actions: usable });
    },
    [t],
  );

  const close = () => setSheet(null);
  return (
    <Ctx value={show}>
      {children}
      {Platform.OS !== "ios" ? (
        // The dark ground covers the whole screen, behind the sheet's rounded corners too, and fades in while the sheet rises.
        <Modal visible={sheet !== null} transparent animationType="fade" onRequestClose={close} statusBarTranslucent navigationBarTranslucent>
          <View style={styles.backdrop}>
          <Pressable accessibilityLabel={t("app.close")} style={[StyleSheet.absoluteFill, { backgroundColor: colors.scrim }]} onPress={close} />
          <Animated.View
            entering={sheetIn}
            accessibilityViewIsModal
            style={[styles.sheet, { backgroundColor: colors.card, borderTopLeftRadius: SHEET_RADIUS, borderTopRightRadius: SHEET_RADIUS, paddingBottom: insets.bottom + 8 }]}
          >
            {sheet?.title ? (
              <Text variant="subhead" tone="mutedForeground" style={styles.title} accessibilityRole="header">
                {sheet.title}
              </Text>
            ) : null}
            {sheet?.message ? (
              <Text variant="footnote" tone="mutedForeground" style={styles.message}>
                {sheet.message}
              </Text>
            ) : null}
            {sheet?.actions.map((a) => (
              <Pressable
                key={a.label}
                accessibilityRole={a.checked === undefined ? "button" : "radio"}
                accessibilityState={a.checked === undefined ? undefined : { checked: a.checked }}
                onPress={() => {
                  close();
                  a.onPress();
                }}
                android_ripple={{ color: colors.ripple, foreground: true }}
                style={({ pressed }) => [styles.item, pressed ? { backgroundColor: colors.muted } : null]}
              >
                {a.leading ?? null}
                <Text variant="body" tone={a.destructive ? "destructive" : "foreground"} style={styles.label}>
                  {a.label}
                </Text>
                {a.checked ? <Icon name={icons.check} size={20} tone="primaryText" /> : null}
              </Pressable>
            ))}
            <Pressable
              accessibilityRole="button"
              onPress={close}
              android_ripple={{ color: colors.ripple, foreground: true }}
              style={({ pressed }) => [styles.item, pressed ? { backgroundColor: colors.muted } : null]}
            >
              <Text variant="bodyStrong" tone="mutedForeground">
                {t("app.cancel")}
              </Text>
            </Pressable>
          </Animated.View>
          </View>
        </Modal>
      ) : null}
    </Ctx>
  );
}

export function useActions(): Show {
  const show = use(Ctx);
  if (!show) throw new Error("useActions outside ActionsProvider");
  return show;
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, justifyContent: "flex-end" },
  sheet: { paddingTop: 8, paddingHorizontal: 8 },
  title: { paddingHorizontal: 16, paddingVertical: 12 },
  message: { paddingHorizontal: 16, paddingBottom: 8 },
  item: { minHeight: TOUCH + 4, flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16 },
  label: { flex: 1 },
});

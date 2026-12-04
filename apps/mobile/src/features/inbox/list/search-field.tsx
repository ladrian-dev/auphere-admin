import { StyleSheet, TextInput, View } from "react-native";

import type { T } from "@/i18n/t";
import { TOUCH, useTheme } from "@/theme/theme";
import { type } from "@/theme/type";
import { IconButton } from "@/ui/button";
import { Icon, icons } from "@/ui/icon";

/**
 * The Bandeja's search on Android, as the demo draws it (spec 087, R10.6): no
 * magnifier in the header — the round button of the tab bar opens this field
 * at the top of the list, focused, with the way to close it beside it.
 * Closing clears what was typed.
 */
export function InboxSearchField({ value, onChange, onClose, t }: { value: string; onChange: (v: string) => void; onClose: () => void; t: T }) {
  const { colors } = useTheme();
  return (
    <View style={styles.row} testID="inbox-search">
      <View style={[styles.field, { backgroundColor: colors.card, borderColor: colors.border }]}>
        <Icon name={icons.search} size={18} tone="mutedForeground" />
        <TextInput
          value={value}
          onChangeText={onChange}
          autoFocus
          placeholder={t("v13.inbox.search.placeholder")}
          placeholderTextColor={colors.mutedForeground}
          accessibilityLabel={t("inbox.search.label")}
          returnKeyType="search"
          autoCorrect={false}
          style={[styles.input, { color: colors.foreground }]}
        />
      </View>
      <IconButton icon={icons.close} label={t("demo.search.close")} tone="foreground" onPress={onClose} />
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 16, paddingTop: 4 },
  field: { flex: 1, flexDirection: "row", alignItems: "center", gap: 8, minHeight: TOUCH, borderRadius: 999, borderWidth: 1, paddingHorizontal: 14 },
  input: { flex: 1, fontSize: type.body.fontSize, paddingVertical: 8 },
});

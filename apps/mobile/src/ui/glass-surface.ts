import { StyleSheet, type ViewStyle } from "react-native";

import type { Palette } from "@/theme/tokens.gen";

/**
 * What floats over the content on Android, as the demo draws it (spec 087,
 * R9.1): the capsule of tabs, its search button and the header's buttons.
 * Translucent (`glassFill`), so the rows show through — no blur on Android
 * (069 R4.3) — with a hairline edge and a soft dark shadow drawn only outside
 * the shape (`boxShadow`: an `elevation` shadow would show through the glass,
 * and a light one draws a halo in dark). The header's buttons go without
 * that shadow: the native header clips it to a grey square.
 */
export function glassSurface(colors: Palette, lift: "bar" | "button" = "bar"): ViewStyle {
  return {
    backgroundColor: colors.glassFill,
    borderColor: colors.borderSoft,
    borderWidth: StyleSheet.hairlineWidth,
    ...(lift === "bar"
      ? { boxShadow: [{ offsetX: 0, offsetY: 10, blurRadius: 26, spreadDistance: -10, color: colors.glassShadow }] }
      : null),
  };
}

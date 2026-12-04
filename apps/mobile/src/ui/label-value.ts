import { StyleSheet } from "react-native";

/**
 * A label beside a value in one row (spec 094, hotfix): the label keeps its
 * natural width and its words whole; the value wraps inside its share, at the
 * right. A label with `flex: 1` has a zero basis, so a long value (a business
 * name) squeezed it to one letter per line («N/e/g/o/c/i/o», owner 2026-12-04).
 *
 * With the value capped at 55 %, a long label still keeps at least 45 % of
 * the row (shrinking is weighted by width), so only a single word wider than
 * that could ever break.
 */
export const VALUE_SHARE = "55%";

export const labelValue = StyleSheet.create({
  label: { flexGrow: 1, flexShrink: 1, minWidth: 0 },
  value: { flexShrink: 1, maxWidth: VALUE_SHARE, textAlign: "right" },
});

import { useState } from "react";
import type { LayoutChangeEvent } from "react-native";

/**
 * A screen that scrolls only when its content does not fit (owner,
 * 2026-12-01, Entrar): at the usual text size nothing moves under the finger;
 * with the largest text, or a short phone, it still scrolls so nothing is out
 * of reach. The keyboard can still move it: that scroll is the app's, not a
 * gesture.
 */
export function useScrollWhenNeeded(): {
  scrollEnabled: boolean;
  onLayout: (e: LayoutChangeEvent) => void;
  onContentSizeChange: (w: number, h: number) => void;
} {
  const [box, setBox] = useState(0);
  const [content, setContent] = useState(0);
  return {
    // One point of slack: rounding must not turn a screen that fits into one that scrolls.
    scrollEnabled: box > 0 && content > box + 1,
    onLayout: (e) => setBox(e.nativeEvent.layout.height),
    onContentSizeChange: (_w, h) => setContent(h),
  };
}

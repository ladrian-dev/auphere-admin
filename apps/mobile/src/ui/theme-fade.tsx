import { useEffect, useState } from "react";
import { StyleSheet } from "react-native";
import Animated, { Easing, ReduceMotion, useAnimatedStyle, useSharedValue, withTiming } from "react-native-reanimated";

import { useTheme, type Scheme } from "@/theme/theme";
import { tokens } from "@/theme/tokens.gen";

/** How long the veil of the old ground takes to dissolve after the theme changed. */
export const THEME_FADE_MS = 240;
/** How much of the old ground the veil starts with: enough to soften the jump, never a blank screen. */
export const THEME_FADE_FROM = 0.55;

/**
 * The change of theme, softened (owner, 2026-12-01: «un parpadeo raro»). The
 * whole app repaints in one frame — the app's own theme, with Android's night
 * mode untouched, so nothing lags behind — and in that same frame a veil of
 * the old ground appears over the new screen and dissolves. It is drawn in the
 * render that changes the theme, so there is never a frame of the new theme
 * without it. It never takes a touch; it is a fade even with «Reducir
 * movimiento» (nothing moves).
 */
export function ThemeFade() {
  const { scheme } = useTheme();
  const [seen, setSeen] = useState<Scheme>(scheme);
  const [veil, setVeil] = useState<{ ground: string; n: number } | null>(null);
  if (scheme !== seen) {
    // Derived in render (not in an effect): the veil commits with the new theme.
    setSeen(scheme);
    setVeil({ ground: tokens[seen].background, n: (veil?.n ?? 0) + 1 });
  }
  if (!veil) return null;
  return <Veil key={veil.n} ground={veil.ground} onDone={() => setVeil(null)} />;
}

function Veil({ ground, onDone }: { ground: string; onDone: () => void }) {
  const opacity = useSharedValue(THEME_FADE_FROM);
  useEffect(() => {
    opacity.value = withTiming(0, { duration: THEME_FADE_MS, easing: Easing.out(Easing.cubic), reduceMotion: ReduceMotion.Never });
    const done = setTimeout(onDone, THEME_FADE_MS + 40);
    return () => clearTimeout(done);
  }, [opacity, onDone]);
  const style = useAnimatedStyle(() => ({ opacity: opacity.value }));
  return <Animated.View testID="theme-fade" pointerEvents="none" style={[StyleSheet.absoluteFill, { backgroundColor: ground }, style]} />;
}

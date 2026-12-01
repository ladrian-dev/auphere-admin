import { createContext, useContext, type ReactNode } from "react";
import { StyleSheet, useWindowDimensions, View } from "react-native";
import { Canvas, FractalNoise, Group, LinearGradient, Mask, RadialGradient, Rect, Skia, vec } from "@shopify/react-native-skia";
import { HeaderHeightContext } from "expo-router/react-navigation";

import { useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";

/** «#RRGGBBAA» → the same colour as Skia reads it, and that colour fully transparent (the gradient's end). */
function rgba(hex: string): { on: string; off: string } {
  const n = (i: number) => parseInt(hex.slice(i, i + 2), 16);
  const [r, g, b] = [n(1), n(3), n(5)];
  const a = hex.length === 9 ? n(7) / 255 : 1;
  return { on: `rgba(${r},${g},${b},${a})`, off: `rgba(${r},${g},${b},0)` };
}

/** The demo's three radial lights, laid out on the whole window. */
function lights(colors: Palette, w: number, h: number) {
  return [
    { id: "a", c: rgba(colors.auroraA), cx: w * 1.0, cy: -0.06 * h, rx: 1.1 * w, ry: 0.46 * h, end: 0.62 },
    { id: "b", c: rgba(colors.auroraB), cx: -0.1 * w, cy: 0, rx: 0.8 * w, ry: 0.4 * h, end: 0.6 },
    { id: "c", c: rgba(colors.auroraC), cx: 0.6 * w, cy: 0.22 * h, rx: 0.7 * w, ry: 0.3 * h, end: 0.7 },
  ];
}

/**
 * The lights drawn in a Skia canvas whose top sits `offset` below the
 * window's top, so pieces drawn apart (the header, the body, the fade) join
 * into one light. `ground` paints the screen's colour under them first.
 *
 * Skia, not SVG (spec 087, fluidez): react-native-svg paints on the CPU, and
 * three full-screen gradients behind every tab cost a 300 ms frame each time a
 * tab appeared (measured in production on the Honor). Skia draws them on the GPU.
 */
function Lights({
  offset,
  ground,
  width,
  height,
  top = 0,
  opacity = 1,
}: {
  offset: number;
  ground: boolean;
  width: number;
  height: number;
  /** Where in the canvas this band starts (the fade draws thin bands). */
  top?: number;
  /** The band's opacity, on each paint — no offscreen layer, which loses a tone on the dark ground. */
  opacity?: number;
}) {
  const { colors } = useTheme();
  const { width: w, height: h } = useWindowDimensions();
  return (
    <Group>
      {ground ? <Rect x={0} y={top} width={width} height={height} color={colors.background} opacity={opacity} /> : null}
      {lights(colors, w, h).map((l) => {
        const cy = l.cy - offset;
        // An ellipse: a circle of radius `rx` squashed to `ry` around its centre.
        const squash = Skia.Matrix().translate(l.cx, cy).scale(1, l.ry / l.rx).translate(-l.cx, -cy);
        return (
          // Dithered: a soft gradient on a dark ground otherwise shows its 8-bit steps as rings (owner, 2026-12-01).
          <Rect key={l.id} x={0} y={top} width={width} height={height} opacity={opacity} dither>
            <RadialGradient c={vec(l.cx, cy)} r={l.rx} colors={[l.c.on, l.c.off]} positions={[0, l.end]} matrix={squash} />
          </Rect>
        );
      })}
      {/* A grain too fine to see breaks the gradient's last steps into noise, so no ring shows on a dark ground. */}
      {/* In the window's coordinates, so the header, the fade and the body draw the very same grain where they meet:
          a grain that stopped or shifted at an edge showed as a line (owner, 2026-12-01). */}
      <Group transform={[{ translateY: -offset }]}>
        <Rect x={0} y={offset + top} width={width} height={height} opacity={GRAIN * opacity} blendMode="overlay">
          <FractalNoise freqX={0.9} freqY={0.9} octaves={1} seed={7} />
        </Rect>
      </Group>
    </Group>
  );
}

/** How strong the anti-banding grain is: enough to dissolve the steps, never seen as texture. */
const GRAIN = 0.04;

/**
 * The demo's soft green aurora at the top of the screens (spec 087, R9.3):
 * three radial lights over the ground, drawn behind everything and never in
 * the way of a touch. `offset` is how far below the top of the window this
 * view starts, so a header and the body under it draw one continuous light.
 * It paints the ground itself: the grain must blend with the same pixels in
 * the header, the body and the fade, or their edges show as lines.
 */
export function Aurora({ offset = 0 }: { offset?: number }) {
  const { width: w, height: h } = useWindowDimensions();
  // The whole window below `offset`: the grain covers it all, so it never stops half-way down (a line).
  const height = Math.max(0, Math.round(h - offset));
  return (
    <View testID="aurora" pointerEvents="none" style={StyleSheet.absoluteFill}>
      {height > 0 ? (
        <Canvas style={{ width: w, height }} pointerEvents="none">
          <Lights offset={offset} ground width={w} height={height} />
        </Canvas>
      ) : null}
    </View>
  );
}

/** The header's ground on Android (R9.5): the screen's colour and the top of the aurora, under a see-through bar. */
export function AuroraGround() {
  const { colors } = useTheme();
  return (
    <View testID="aurora-ground" pointerEvents="none" style={[StyleSheet.absoluteFill, { backgroundColor: colors.background }]}>
      <Aurora />
    </View>
  );
}

/** How far the content fades as it passes under the header (the demo's 18 px mask under `.appbar`). */
export const HEADER_FADE = 18;

/**
 * The fade under the header (R9.5): the ground and the aurora, fully there at
 * the header's edge and gone `HEADER_FADE` below it, so what scrolls up
 * dissolves into the header instead of being cut.
 */
function HeaderFade({ offset }: { offset: number }) {
  const { width: w } = useWindowDimensions();
  return (
    <View testID="header-fade" pointerEvents="none" style={[styles.fade, { height: HEADER_FADE }]}>
      <Canvas style={{ width: w, height: HEADER_FADE }} pointerEvents="none">
        {/* The same pixels as the body under it (ground, lights and grain in the window's coordinates), faded by a
            mask: where it blends identical pixels it cannot draw an edge, only fade what scrolls under the header. */}
        <Mask
          mode="alpha"
          mask={
            <Rect x={0} y={0} width={w} height={HEADER_FADE}>
              <LinearGradient start={vec(0, 0)} end={vec(0, HEADER_FADE)} colors={["rgba(0,0,0,1)", "rgba(0,0,0,0)"]} />
            </Rect>
          }
        >
          <Lights offset={offset} ground width={w} height={HEADER_FADE} />
        </Mask>
      </Canvas>
    </View>
  );
}

const OnAurora = createContext(false);

/**
 * A tab's screen on Android (R9.3, R9.5): the ground and the aurora behind
 * it, continuing the header's, and the fade under the header over it. The
 * screens inside paint no ground of their own (`useScreenGround`).
 */
export function AuroraScreen({ children }: { children: ReactNode }) {
  const { colors } = useTheme();
  const top = useContext(HeaderHeightContext) ?? 0;
  return (
    <OnAurora.Provider value>
      <View style={[styles.fill, { backgroundColor: colors.background }]}>
        <Aurora offset={top} />
        {children}
        {top > 0 ? <HeaderFade offset={top} /> : null}
      </View>
    </OnAurora.Provider>
  );
}

/** A screen's own ground: none over the aurora, the theme's background anywhere else. */
export function useScreenGround(): string {
  const { colors } = useTheme();
  return useContext(OnAurora) ? "transparent" : colors.background;
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  fade: { position: "absolute", top: 0, left: 0, right: 0 },
});

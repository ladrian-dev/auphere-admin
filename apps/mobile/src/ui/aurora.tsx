import { StyleSheet, useWindowDimensions, View } from "react-native";
import Svg, { Defs, RadialGradient, Rect, Stop } from "react-native-svg";

import { useTheme } from "@/theme/theme";

/** «#RRGGBBAA» → the colour and its opacity, as an SVG stop wants them. */
function stop(hex: string): { color: string; opacity: number } {
  return hex.length === 9 ? { color: hex.slice(0, 7), opacity: parseInt(hex.slice(7), 16) / 255 } : { color: hex, opacity: 1 };
}

/**
 * The demo's soft green aurora at the top of the screens (spec 087, R9.3):
 * three radial lights over the ground, drawn behind everything and never in
 * the way of a touch. `offset` is how far below the top of the window this
 * view starts, so a header and the body under it draw one continuous light.
 */
export function Aurora({ offset = 0 }: { offset?: number }) {
  const { colors } = useTheme();
  const { width: w, height: h } = useWindowDimensions();
  const lights = [
    { id: "a", c: stop(colors.auroraA), cx: w * 1.0, cy: -0.06 * h, rx: 1.1 * w, ry: 0.46 * h, end: 0.62 },
    { id: "b", c: stop(colors.auroraB), cx: -0.1 * w, cy: 0, rx: 0.8 * w, ry: 0.4 * h, end: 0.6 },
    { id: "c", c: stop(colors.auroraC), cx: 0.6 * w, cy: 0.22 * h, rx: 0.7 * w, ry: 0.3 * h, end: 0.7 },
  ];
  return (
    <View testID="aurora" pointerEvents="none" style={StyleSheet.absoluteFill}>
      <Svg width={w} height={h} style={{ transform: [{ translateY: -offset }] }}>
        <Defs>
          {lights.map((l) => (
            <RadialGradient key={l.id} id={`aurora-${l.id}`} cx={l.cx} cy={l.cy} rx={l.rx} ry={l.ry} fx={l.cx} fy={l.cy} gradientUnits="userSpaceOnUse">
              <Stop offset="0" stopColor={l.c.color} stopOpacity={l.c.opacity} />
              <Stop offset={l.end} stopColor={l.c.color} stopOpacity={0} />
            </RadialGradient>
          ))}
        </Defs>
        {lights.map((l) => (
          <Rect key={l.id} x={0} y={0} width={w} height={h} fill={`url(#aurora-${l.id})`} />
        ))}
      </Svg>
    </View>
  );
}

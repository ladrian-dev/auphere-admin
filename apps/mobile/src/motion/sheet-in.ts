import { SlideInDown } from "react-native-reanimated";

import { easeOut } from "./micro";

/**
 * How a sheet rises from the bottom (owner, 2026-12-01): it slides up in
 * 240 ms, without bouncing, while the dark ground behind it fades in (the
 * Modal's own fade). With «Reducir movimiento» the system skips the slide.
 */
export const sheetIn = SlideInDown.duration(240).easing(easeOut());

import { act, renderHook } from "@testing-library/react-native";
import type { LayoutChangeEvent } from "react-native";

import { useScrollWhenNeeded } from "@/lib/use-scroll-when-needed";

/** Owner, 2026-12-01: Entrar does not scroll unless its content does not fit. */
const layout = (height: number) => ({ nativeEvent: { layout: { x: 0, y: 0, width: 360, height } } }) as LayoutChangeEvent;

it("content that fits: no scroll", async () => {
  const { result } = await renderHook(() => useScrollWhenNeeded());
  await act(async () => {
    result.current.onLayout(layout(780));
    result.current.onContentSizeChange(360, 780.5);
  });
  expect(result.current.scrollEnabled).toBe(false);
});

it("content taller than the screen (the largest text): it scrolls", async () => {
  const { result } = await renderHook(() => useScrollWhenNeeded());
  await act(async () => {
    result.current.onLayout(layout(780));
    result.current.onContentSizeChange(360, 1100);
  });
  expect(result.current.scrollEnabled).toBe(true);
});

it("before anything is measured: no scroll", async () => {
  const { result } = await renderHook(() => useScrollWhenNeeded());
  expect(result.current.scrollEnabled).toBe(false);
});

import { fireEvent, render, screen } from "@testing-library/react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { icons } from "@/ui/icon";

/**
 * Spec 087, Requisito 5: on Android the tabs are the demo's floating capsule —
 * each tab with its icon and name, the lens on the current one, the
 * Bandeja's badge, and the round search button beside it.
 */
const { CapsuleTabs } = require("@/ui/capsule-tabs") as typeof import("@/ui/capsule-tabs");

const metrics = { frame: { x: 0, y: 0, width: 400, height: 800 }, insets: { top: 40, left: 0, right: 0, bottom: 24 } };
const tabs = [
  { name: "inicio", label: "Inicio", icon: icons.home },
  { name: "bandeja", label: "Bandeja", icon: icons.inbox },
  { name: "reservas", label: "Reservas", icon: icons.calendar },
  { name: "consumo", label: "Consumo", icon: icons.usage },
];

function draw(p: Partial<React.ComponentProps<typeof CapsuleTabs>> = {}) {
  return render(
    <SafeAreaProvider initialMetrics={metrics}>
      <CapsuleTabs tabs={tabs} active="reservas" onSelect={jest.fn()} {...p} />
    </SafeAreaProvider>,
  );
}

describe("the capsule of tabs (spec 087, R5)", () => {
  it("every tab has its name, and only the current one is selected (R5.1)", async () => {
    await draw();
    const all = screen.getAllByRole("tab");
    expect(all.map((t) => t.props.accessibilityLabel)).toEqual(["Inicio", "Bandeja", "Reservas", "Consumo"]);
    expect(all.map((t) => Boolean(t.props.accessibilityState?.selected))).toEqual([false, false, true, false]);
  });

  it("every tab keeps its name under the icon (owner, 2026-12-01: the name only on the current one did not read well)", async () => {
    await draw();
    for (const name of ["Inicio", "Bandeja", "Reservas", "Consumo"]) expect(screen.getByText(name)).toBeTruthy();
  });

  it("stands out from the ground and from what passes under it: almost opaque, a light rim and a wide shadow (R10.7)", async () => {
    const { tokens } = require("@/theme/tokens.gen") as typeof import("@/theme/tokens.gen");
    const { StyleSheet } = require("react-native") as typeof import("react-native");
    await draw();
    const capsule = StyleSheet.flatten(screen.getByTestId("capsule").props.style);
    expect(capsule.backgroundColor).toBe(tokens.light.barFill);
    expect(parseInt(tokens.light.barFill.slice(7), 16) / 255).toBeGreaterThanOrEqual(0.95);
    expect(capsule.borderColor).toBe(tokens.light.barRim);
    expect(capsule.borderWidth).toBeGreaterThanOrEqual(1);
    expect(JSON.stringify(capsule.boxShadow)).toContain(tokens.light.glassShadow);
    expect(StyleSheet.flatten(screen.getByTestId("capsule-lens").props.style).backgroundColor).toBe(tokens.light.lens);
  });

  it("the lens is drawn under the current tab (R5.2)", async () => {
    await draw();
    expect(screen.getByTestId("capsule-lens")).toBeTruthy();
  });

  it("a tap selects that tab", async () => {
    const onSelect = jest.fn();
    await draw({ onSelect });
    await fireEvent.press(screen.getByLabelText("Bandeja"));
    expect(onSelect).toHaveBeenCalledWith("bandeja");
  });

  it("the Bandeja shows what waits for a person (R5.4)", async () => {
    await draw({ badge: { name: "bandeja", count: 2, label: "2 esperan" } });
    expect(screen.getByText("2")).toBeTruthy();
    expect(screen.getByLabelText("Bandeja").props.accessibilityHint).toBe("2 esperan");
  });

  it("no search button in the bar: search lives in the Bandeja's header (owner, 2026-12-01)", async () => {
    await draw();
    expect(screen.queryByLabelText("Buscar")).toBeNull();
  });

  it("the lens is as large as it can be without touching the tabs beside it (owner, 2026-12-01)", async () => {
    const { StyleSheet } = require("react-native") as typeof import("react-native");
    await draw();
    const { lensEdges } = require("@/ui/capsule-tabs") as typeof import("@/ui/capsule-tabs");
    const cell = (328 - 4 * 2 - 1.5 * 2) / 4;
    // Under the third tab: its whole cell but 2 on each side — and its pressed pill is the same box (marginHorizontal 2).
    expect(lensEdges(2, cell)).toEqual({ left: 2 * cell + 2, right: 3 * cell - 2 });
    const lens = StyleSheet.flatten(screen.getByTestId("capsule-lens").props.style);
    expect(lens.top).toBe(4);
    expect(lens.bottom).toBe(4);
  });

  it("a press is the app's own: the lens's pill in the same box, never the system's ripple (owner, 2026-12-01)", async () => {
    const { StyleSheet } = require("react-native") as typeof import("react-native");
    await draw();
    const tab = screen.getByLabelText("Reservas");
    expect(tab.props.nativeForegroundAndroid ?? tab.props.nativeBackgroundAndroid).toBeUndefined();
    expect(StyleSheet.flatten(tab.props.style).marginHorizontal).toBe(2);
    // The seam between two pills answers to the tab beside it.
    expect(tab.props.hitSlop).toMatchObject({ left: 2, right: 2 });
    const presses = screen.getAllByTestId("capsule-press");
    expect(presses).toHaveLength(4);
    expect(StyleSheet.flatten(presses[0]!.props.style)).toMatchObject({ position: "absolute", borderRadius: 999 });
  });
});

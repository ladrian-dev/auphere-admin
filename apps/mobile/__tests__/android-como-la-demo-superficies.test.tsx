import { render, screen } from "@testing-library/react-native";
import { StyleSheet } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { tokens } from "@/theme/tokens.gen";
import { icons } from "@/ui/icon";

/**
 * Spec 087, Requisito 9: what every screen of Android shares with the demo —
 * the floating bar and the header's buttons are see-through, the segmented
 * control has a filled thumb, the screens carry the green aurora, and the
 * type is the demo's (body 15.5).
 */
const { CapsuleTabs } = require("@/ui/capsule-tabs") as typeof import("@/ui/capsule-tabs");
const { HeaderGroup } = require("@/ui/header-group") as typeof import("@/ui/header-group");
const { Segmented } = require("@/ui/bits") as typeof import("@/ui/bits");
const { Aurora, AuroraScreen } = require("@/ui/aurora") as typeof import("@/ui/aurora");
const { ScrollScreen } = require("@/ui/screen") as typeof import("@/ui/screen");
const { HeaderHeightContext } = require("expo-router/react-navigation") as typeof import("expo-router/react-navigation");

const light = tokens.light;
const alpha = (hex: string) => (hex.length === 9 ? parseInt(hex.slice(7), 16) / 255 : 1);
const metrics = { frame: { x: 0, y: 0, width: 400, height: 800 }, insets: { top: 40, left: 0, right: 0, bottom: 24 } };
const tabs = [
  { name: "inicio", label: "Inicio", icon: icons.home },
  { name: "bandeja", label: "Bandeja", icon: icons.inbox },
];
const noop = () => {};

describe("see-through floating surfaces (R9.1)", () => {
  it("the glass lets the content show through, but stays dense enough to read its labels", () => {
    for (const scheme of ["light", "dark"] as const) {
      const a = alpha(tokens[scheme].glassFill);
      expect(a).toBeLessThan(1);
      expect(a).toBeGreaterThanOrEqual(0.75);
    }
  });

  it("the capsule, with a dark shadow (never a light halo)", async () => {
    await render(
      <SafeAreaProvider initialMetrics={metrics}>
        <CapsuleTabs tabs={tabs} active="inicio" onSelect={noop} />
      </SafeAreaProvider>,
    );
    // R10.7 (owner, 2026-12-01): the tab bar became almost opaque with a light rim; see capsule-tabs.test.tsx.
    const capsule = StyleSheet.flatten(screen.getByTestId("capsule").props.style);
    expect(capsule.backgroundColor).toBe(light.barFill);
    expect(JSON.stringify(capsule.boxShadow)).toContain(light.glassShadow);
    expect(capsule.elevation ?? 0).toBe(0);
  });

  it("the header's buttons are glass too", async () => {
    await render(<HeaderGroup>{null}</HeaderGroup>);
    const group = StyleSheet.flatten(screen.getByTestId("header-group").props.style);
    expect(group.backgroundColor).toBe(light.glassFill);
    expect(group.elevation ?? 0).toBe(0);
  });
});

describe("the segmented control (R9.2)", () => {
  it("a rounded track with a filled thumb, no border, and the chosen word heavier", async () => {
    await render(<Segmented options={[{ value: "day", label: "Día" }, { value: "week", label: "Semana" }]} value="day" onChange={noop} label="Periodo" />);
    const track = StyleSheet.flatten(screen.getByLabelText("Periodo").props.style);
    expect(track.backgroundColor).toBe(light.segTrack);
    expect(track.borderRadius).toBe(999);
    const thumb = StyleSheet.flatten(screen.getByTestId("segmented-thumb").props.style);
    expect(thumb.backgroundColor).toBe(light.segThumb);
    expect(thumb.borderWidth ?? 0).toBe(0);
    const on = StyleSheet.flatten(screen.getByText("Día").props.style);
    const off = StyleSheet.flatten(screen.getByText("Semana").props.style);
    expect(Number(on.fontWeight)).toBeGreaterThan(Number(off.fontWeight));
  });

  it("moves as the tab bar does: one thumb the width of an option, sliding by transforms (owner, 2026-12-01)", async () => {
    const { fireEvent } = require("@testing-library/react-native") as typeof import("@testing-library/react-native");
    await render(<Segmented options={[{ value: "day", label: "Día" }, { value: "week", label: "Semana" }, { value: "month", label: "Mes" }]} value="week" onChange={noop} label="Periodo" />);
    await fireEvent(screen.getByLabelText("Periodo"), "layout", { nativeEvent: { layout: { x: 0, y: 0, width: 306, height: 42 } } });
    const thumb = StyleSheet.flatten(screen.getByTestId("segmented-thumb").props.style);
    expect(thumb.width).toBe(100);
    expect(thumb.position).toBe("absolute");
  });
});

describe("the aurora (R9.3)", () => {
  it("is drawn behind, never in the way of a touch", async () => {
    await render(<Aurora />);
    expect(screen.getByTestId("aurora").props.pointerEvents).toBe("none");
  });

  it("a tab's screen lets it show: the screens inside paint no ground of their own; elsewhere they keep it", async () => {
    await render(
      <SafeAreaProvider initialMetrics={metrics}>
        <AuroraScreen>
          <ScrollScreen testID="inside">{null}</ScrollScreen>
        </AuroraScreen>
      </SafeAreaProvider>,
    );
    expect(StyleSheet.flatten(screen.getByTestId("inside").props.style).backgroundColor).toBe("transparent");
    expect(screen.getByTestId("aurora")).toBeTruthy();
    await render(
      <SafeAreaProvider initialMetrics={metrics}>
        <ScrollScreen testID="alone">{null}</ScrollScreen>
      </SafeAreaProvider>,
    );
    expect(StyleSheet.flatten(screen.getByTestId("alone").props.style).backgroundColor).toBe(light.background);
  });
});

describe("the header (R9.5)", () => {
  it("what scrolls up fades out under the header instead of being cut, and the fade never takes a touch", async () => {
    await render(
      <HeaderHeightContext.Provider value={96}>
        <AuroraScreen>{null}</AuroraScreen>
      </HeaderHeightContext.Provider>,
    );
    const fade = screen.getByTestId("header-fade");
    expect(fade.props.pointerEvents).toBe("none");
    expect(StyleSheet.flatten(fade.props.style)).toMatchObject({ position: "absolute", top: 0, height: 18 });
  });
});

// R9.4, the demo's type on Android, is tested with the other scales in states.test.tsx.

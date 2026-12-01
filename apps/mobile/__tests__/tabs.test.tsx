import { render, renderHook, screen } from "@testing-library/react-native";
import { Platform } from "react-native";

import { firstRoute, knownModules, tabPlan } from "@/lib/modules";
import { tokens } from "@/theme/tokens.gen";
import { type } from "@/theme/type";

let mockGlass = false;
jest.mock("expo-glass-effect", () => ({ isLiquidGlassAvailable: () => mockGlass }));
jest.mock("expo-router", () => {
  const RN = jest.requireActual<typeof import("react-native")>("react-native");
  function Toolbar(p: { children?: React.ReactNode; placement?: string }) {
    return <RN.View testID={`toolbar-${p.placement}`}>{p.children}</RN.View>;
  }
  Toolbar.Button = function ToolbarButton(p: { accessibilityLabel?: string; icon?: string }) {
    return <RN.View testID="toolbar-button" accessibilityLabel={p.accessibilityLabel} accessibilityHint={p.icon} />;
  };
  Toolbar.Menu = function ToolbarMenu(p: { children?: React.ReactNode }) {
    return <RN.View testID="toolbar-menu">{p.children}</RN.View>;
  };
  Toolbar.MenuAction = function ToolbarMenuAction() {
    return null;
  };
  return { Stack: { Toolbar, Screen: () => null }, router: { push: jest.fn() } };
});

describe("the header on iOS 26 (spec 042, T060, T061, R1.1, R1.4, R3.1, R4.6)", () => {
  const { useHeaderOptions, useTabStackOptions, SettingsToolbar } = require("@/features/tab-stack") as typeof import("@/features/tab-stack");

  it("with glass available the header has no background of its own; without it, today's", async () => {
    mockGlass = true;
    const glass = (await renderHook(() => useHeaderOptions())).result.current as Record<string, unknown>;
    expect(glass.headerStyle).toBeUndefined();
    expect(glass.headerLargeStyle).toBeUndefined();
    expect(glass.contentStyle).toBeUndefined();
    expect(glass.headerTintColor).toBe(tokens.light.primaryText);
    mockGlass = false;
    const plain = (await renderHook(() => useHeaderOptions())).result.current as Record<string, { backgroundColor?: string }>;
    expect(plain.headerStyle?.backgroundColor).toBe(tokens.light.background);
    expect(plain.headerLargeStyle?.backgroundColor).toBe(tokens.light.background);
  });

  it("iOS: large titles on the tabs and the settings button as a native bar button", async () => {
    mockGlass = true;
    const opts = (await renderHook(() => useTabStackOptions())).result.current as Record<string, unknown>;
    expect(opts.headerLargeTitleEnabled).toBe(true);
    expect(opts.headerRight).toBeUndefined();
    await render(<SettingsToolbar />);
    expect(screen.getByTestId("toolbar-right")).toBeTruthy();
    expect(screen.getByTestId("toolbar-button").props.accessibilityLabel).toBe("Abrir ajustes");
  });

  it("Android: the title's size follows the type scale and the settings button stays in headerRight", async () => {
    const os = jest.replaceProperty(Platform, "OS", "android");
    const opts = (await renderHook(() => useTabStackOptions())).result.current as Record<string, unknown>;
    expect((opts.headerTitleStyle as { fontSize?: number }).fontSize).toBe(type.title.fontSize);
    expect(opts.headerRight).toBeDefined();
    // Spec 087, R6.1: the one button sits in a circle, as in the demo.
    await render(<>{(opts.headerRight as () => React.ReactNode)()}</>);
    expect(screen.getByTestId("header-group")).toBeTruthy();
    await render(<SettingsToolbar />);
    expect(screen.queryByTestId("toolbar-right")).toBeNull();
    // Spec 087, R9.3/R9.5: the bar has no ground of its own; the screen's ground and its aurora run under it.
    expect(opts.headerStyle).toBeUndefined();
    await render(<>{(opts.headerBackground as () => React.ReactNode)()}</>);
    expect(screen.getByTestId("aurora-ground")).toBeTruthy();
    expect(screen.getByTestId("aurora")).toBeTruthy();
    os.restore();
  });
});

/**
 * Spec 042, H22 and R1.5 as amended on 2026-10-22: a minimized bar shows only
 * the current tab, so the Bandeja's badge (what waits for a person) vanished
 * while scrolling, and with real drags it only came back at the very top.
 */
describe("the tab labels keep the system's size (spec 044, R16.3, D13; 042 H25)", () => {
  it("on iOS they are the bar's 10 pt, so the phone's text size never clips them", () => {
    const { tabLabelStyle } = require("@/lib/modules") as typeof import("@/lib/modules");
    expect(tabLabelStyle("ios")).toEqual({ fontSize: 10, fontWeight: "500" });
    expect(tabLabelStyle("android")).toBeUndefined();
    // Each time the tabs show again the style is sent anew (first iOS pass), by a hundredth of a point.
    expect(tabLabelStyle("ios", 1)?.fontSize).toBeCloseTo(10, 1);
    expect(tabLabelStyle("ios", 1)).not.toEqual(tabLabelStyle("ios", 2));
  });
});

describe("the tab bar never minimizes (spec 042, H22, R1.5)", () => {
  it("keeps the Bandeja's badge in view while scrolling", () => {
    const { TAB_BAR_MINIMIZE } = require("@/lib/modules") as typeof import("@/lib/modules");
    expect(TAB_BAR_MINIMIZE).toBe("never");
  });
});

/**
 * Spec 031 (T043, R3.1–R3.7): the tabs are the client's modules, in the API's
 * order, from `/me.nav` — never a fixed list in the app.
 */
describe("tabs from /me.nav", () => {
  it("follow the order of nav", () => {
    expect(tabPlan(["usage", "panel", "inbox"]).filter((t) => !t.hidden).map((t) => t.module)).toEqual(["usage", "panel", "inbox"]);
    expect(tabPlan(["inbox", "panel"]).filter((t) => !t.hidden).map((t) => t.module)).toEqual(["inbox", "panel"]);
  });

  it("declare the absent modules too, hidden and last (native tabs cannot be added later)", () => {
    expect(tabPlan(["panel"])).toEqual([
      { module: "panel", hidden: false },
      { module: "inbox", hidden: true },
      { module: "reservas", hidden: true },
      { module: "usage", hidden: true },
    ]);
  });

  it("know Reservas (spec 044, R1.1): its route, its label and the calendar of each platform", () => {
    expect(knownModules(["panel", "inbox", "reservas", "usage"])).toEqual(["panel", "inbox", "reservas", "usage"]);
    expect(firstRoute(["reservas"])).toBe("/reservas");
    const { MODULES } = require("@/lib/modules") as typeof import("@/lib/modules");
    expect(MODULES.reservas.icon).toMatchObject({ ios: "calendar", android: "event" }); // 069: plus its Lucide glyph
    expect(MODULES.reservas.label).toBe("app.tab.reservas");
  });

  it("without the module, Reservas is declared but hidden (R1.2)", () => {
    expect(tabPlan(["panel", "inbox", "usage"]).find((t) => t.module === "reservas")).toEqual({ module: "reservas", hidden: true });
  });

  it("with one module there is one visible tab — the layout hides the bar", () => {
    expect(tabPlan(["usage"]).filter((t) => !t.hidden)).toHaveLength(1);
  });

  it("ignore a module this version does not know, without an empty tab", () => {
    expect(knownModules(["bookings", "panel"])).toEqual(["panel"]);
    expect(tabPlan(["bookings", "panel"]).map((t) => t.module)).not.toContain("bookings");
  });

  it("land on the first module of nav", () => {
    expect(firstRoute(["inbox", "panel"])).toBe("/bandeja");
    expect(firstRoute(["usage"])).toBe("/consumo");
  });

  it("a different nav is a different key: the bar remounts on the first module (R3.3, R3.5)", () => {
    const key = (nav: string[]) => knownModules(nav).join(",");
    expect(key(["panel", "inbox", "usage"])).not.toBe(key(["panel", "usage"]));
    expect(firstRoute(["panel", "usage"])).toBe("/inicio");
  });

  it("no module the app can show is no access (R3.7)", () => {
    expect(firstRoute([])).toBeNull();
    expect(firstRoute(["bookings"])).toBeNull();
  });
});


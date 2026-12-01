import { fireEvent, render, screen } from "@testing-library/react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { icons } from "@/ui/icon";

/**
 * Spec 087, revisión de calidad del 2026-12-01: what the owner's checklist
 * asks of a premium app and the audit found missing — a screen that throws
 * says so and offers «Reintentar» instead of closing the app; a tab change, a
 * menu choice and a pull to refresh answer with a subtle vibration; offline
 * with nothing read yet the screen says so instead of a skeleton forever.
 */
const mockSelect = jest.fn();
const mockLight = jest.fn();
jest.mock("@/motion/haptics", () => ({ haptics: { select: () => mockSelect(), light: () => mockLight(), success: jest.fn(), warning: jest.fn() } }));

const metrics = { frame: { x: 0, y: 0, width: 400, height: 800 }, insets: { top: 40, left: 0, right: 0, bottom: 24 } };

describe("a screen that throws (fiabilidad)", () => {
  it("shows what happened in calm words and «Reintentar», which draws it again", async () => {
    const { CrashScreen } = require("@/ui/crash-screen") as typeof import("@/ui/crash-screen");
    const retry = jest.fn(async () => undefined);
    await render(<CrashScreen error={new Error("boom")} retry={retry} />);
    expect(screen.getByText("Algo falló en esta pantalla")).toBeTruthy();
    expect(screen.queryByText("boom")).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
    expect(retry).toHaveBeenCalled();
  });

  it("the root, the tabs and the conversation all catch it", () => {
    const fs = require("fs") as typeof import("fs");
    for (const f of ["src/app/_layout.tsx", "src/app/(app)/_layout.tsx", "src/app/conversacion/[id]/index.tsx"]) {
      expect(fs.readFileSync(f, "utf8")).toContain('export { CrashScreen as ErrorBoundary } from "@/ui/crash-screen";');
    }
  });
});

describe("subtle vibrations (microinteracciones)", () => {
  beforeEach(() => {
    mockSelect.mockClear();
    mockLight.mockClear();
  });

  it("changing tab ticks once; tapping the current one does not", async () => {
    const { CapsuleTabs } = require("@/ui/capsule-tabs") as typeof import("@/ui/capsule-tabs");
    const tabs = [
      { name: "inicio", label: "Inicio", icon: icons.home },
      { name: "bandeja", label: "Bandeja", icon: icons.inbox },
    ];
    await render(
      <SafeAreaProvider initialMetrics={metrics}>
        <CapsuleTabs tabs={tabs} active="inicio" onSelect={jest.fn()} />
      </SafeAreaProvider>,
    );
    await fireEvent.press(screen.getByLabelText("Inicio"));
    expect(mockSelect).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByLabelText("Bandeja"));
    expect(mockSelect).toHaveBeenCalledTimes(1);
  });

  it("choosing in a dropdown ticks", async () => {
    const { DropdownButton } = require("@/ui/dropdown") as typeof import("@/ui/dropdown");
    const go = jest.fn();
    await render(<DropdownButton icon={icons.filter} label="Más" items={[{ label: "Lista de espera", icon: icons.waitlist, onPress: go }]} />);
    await fireEvent.press(screen.getByLabelText("Más"));
    mockSelect.mockClear();
    await fireEvent.press(screen.getByRole("menuitem", { name: "Lista de espera" }));
    expect(mockSelect).toHaveBeenCalledTimes(1);
    expect(go).toHaveBeenCalled();
  });

  it("a pull to refresh answers as it takes", async () => {
    const { usePullRefresh } = require("@/lib/use-pull-refresh") as typeof import("@/lib/use-pull-refresh");
    const { renderHook, act } = require("@testing-library/react-native") as typeof import("@testing-library/react-native");
    const { result } = await renderHook(() => usePullRefresh(async () => undefined));
    await act(async () => result.current.onRefresh());
    expect(mockLight).toHaveBeenCalledTimes(1);
  });
});

describe("offline with nothing read yet (offline)", () => {
  it("says so, with the offline mark, instead of a skeleton that would wait forever", async () => {
    const { OfflineEmpty } = require("@/ui/states") as typeof import("@/ui/states");
    await render(<OfflineEmpty title="Sin conexión" body="Lo verás en cuanto vuelva la red." />);
    expect(screen.getByRole("header", { name: "Sin conexión" })).toBeTruthy();
    expect(screen.getByText("Lo verás en cuanto vuelva la red.")).toBeTruthy();
  });
});

describe("the change of theme (owner, 2026-12-01: «choque» between light and dark)", () => {
  it("in the same render as the new theme, a veil of the old ground appears and dissolves, never taking a touch", async () => {
    const { act } = require("@testing-library/react-native") as typeof import("@testing-library/react-native");
    const { ThemeFade, THEME_FADE_MS } = require("@/ui/theme-fade") as typeof import("@/ui/theme-fade");
    const prefs = require("@/lib/preferences") as typeof import("@/lib/preferences");
    const { tokens } = require("@/theme/tokens.gen") as typeof import("@/theme/tokens.gen");
    jest.useFakeTimers();
    await render(<ThemeFade />);
    expect(screen.queryByTestId("theme-fade")).toBeNull();
    await act(async () => prefs.setAppearance("dark"));
    const fade = screen.getByTestId("theme-fade");
    expect(fade.props.pointerEvents).toBe("none");
    expect(require("react-native").StyleSheet.flatten(fade.props.style)).toMatchObject({ position: "absolute", backgroundColor: tokens.light.background });
    await act(async () => jest.advanceTimersByTime(THEME_FADE_MS + 100));
    expect(screen.queryByTestId("theme-fade")).toBeNull();
    jest.useRealTimers();
    prefs.resetPreferences();
  });

  it("the app's theme follows the choice without touching Android's night mode", async () => {
    const { renderHook, act } = require("@testing-library/react-native") as typeof import("@testing-library/react-native");
    const RN = require("react-native") as typeof import("react-native");
    const prefs = require("@/lib/preferences") as typeof import("@/lib/preferences");
    const { useTheme } = require("@/theme/theme") as typeof import("@/theme/theme");
    const night = jest.spyOn(RN.Appearance, "setColorScheme");
    const { result } = await renderHook(() => useTheme());
    await act(async () => prefs.setAppearance("dark"));
    expect(result.current.scheme).toBe("dark");
    expect(night).not.toHaveBeenCalled();
    prefs.resetPreferences();
    night.mockRestore();
  });
});

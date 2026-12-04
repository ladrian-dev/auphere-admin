import { fireEvent, render, screen } from "@testing-library/react-native";
import { Platform } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { t as translate, type T } from "@/i18n/t";

/**
 * Spec 087, Requisito 2: on Android «Nueva reserva» lives in the header of
 * Reservas, before «⋯» and Ajustes, as on iOS — the floating button covered
 * the third booking of the day. The small walk-in button stays.
 */
jest.mock("expo-router", () => {
  const RN = jest.requireActual<typeof import("react-native")>("react-native");
  function Screen({ options }: { options?: { headerRight?: () => React.ReactNode } }) {
    return <RN.View testID="header-right">{options?.headerRight?.()}</RN.View>;
  }
  function Toolbar(p: { children?: React.ReactNode }) {
    return <RN.View testID="toolbar">{p.children}</RN.View>;
  }
  Toolbar.Button = function ToolbarButton() {
    return null;
  };
  Toolbar.Menu = function ToolbarMenu() {
    return null;
  };
  Toolbar.MenuAction = function ToolbarMenuAction() {
    return null;
  };
  return { Stack: { Screen, Toolbar }, router: { push: jest.fn() }, useLocalSearchParams: () => ({}) };
});
jest.mock("@/ui/actions", () => ({ useActions: () => jest.fn() }));

const t: T = (k, v) => translate("es", k, v);
const metrics = { frame: { x: 0, y: 0, width: 400, height: 800 }, insets: { top: 40, left: 0, right: 0, bottom: 24 } };
const inSafeArea = (node: React.ReactNode) => <SafeAreaProvider initialMetrics={metrics}>{node}</SafeAreaProvider>;
const { ReservasBar, Floating } = require("@/features/reservas/screen") as typeof import("@/features/reservas/screen");

describe("Reservas on Android (spec 087, R2)", () => {
  let os: jest.ReplaceProperty<typeof Platform.OS>;
  beforeEach(() => {
    os = jest.replaceProperty(Platform, "OS", "android");
  });
  afterEach(() => os.restore());

  it("the header offers «Nueva reserva», the menu and Ajustes, in that order (R2.1)", async () => {
    const onNew = jest.fn();
    await render(<ReservasBar capacity={false} online onNew={onNew} t={t} />);
    const labels = screen.getAllByRole("button").map((b) => b.props.accessibilityLabel as string);
    expect(labels).toEqual(["Nueva reserva", t("reservas.menu"), "Abrir ajustes"]);
    await fireEvent.press(screen.getByLabelText("Nueva reserva"));
    expect(onNew).toHaveBeenCalled();
  });

  it("the three buttons share one capsule, as in the demo (R6.1)", async () => {
    await render(<ReservasBar capacity={false} online onNew={jest.fn()} t={t} />);
    expect(screen.getByTestId("header-group")).toBeTruthy();
  });

  it("owner, 2026-12-01: the menu is a filter icon that drops its options down under it, each with its icon", async () => {
    const { router } = require("expo-router") as { router: { push: jest.Mock } };
    await render(<ReservasBar capacity={false} online onNew={jest.fn()} t={t} />);
    const button = screen.getByLabelText(t("reservas.menu"));
    expect(button.props.accessibilityState).toMatchObject({ expanded: false });
    expect(screen.queryByTestId("dropdown")).toBeNull();
    await fireEvent.press(button);
    const items = screen.getAllByRole("menuitem");
    expect(items.map((i) => i.props.accessibilityLabel)).toEqual([t("reservas.menu.waitlist"), t("reservas.menu.settings")]);
    expect(screen.getAllByTestId("dropdown-icon")).toHaveLength(2);
    await fireEvent.press(items[0]!);
    expect(router.push).toHaveBeenCalledWith("/reservas/espera");
    expect(screen.queryByTestId("dropdown")).toBeNull();
  });

  it("offline there is no «Nueva reserva» (R2.4)", async () => {
    await render(<ReservasBar capacity={false} online={false} onNew={jest.fn()} t={t} />);
    expect(screen.queryByLabelText("Nueva reserva")).toBeNull();
  });

  it("no floating «Nueva reserva»; the small walk-in button stays on a day with capacity (R2.2, R2.3)", async () => {
    await render(inSafeArea(<Floating capacityToday online onWalkIn={jest.fn()} t={t} />));
    expect(screen.queryByTestId("fab-new")).toBeNull();
    expect(screen.getByTestId("fab-walkin")).toBeTruthy();
  });

  it("without capacity there is no floating button at all (R2.2)", async () => {
    await render(inSafeArea(<Floating capacityToday={false} online onWalkIn={jest.fn()} t={t} />));
    expect(screen.queryByTestId("fab-new")).toBeNull();
    expect(screen.queryByTestId("fab-walkin")).toBeNull();
  });
});

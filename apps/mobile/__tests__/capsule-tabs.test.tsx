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
      <CapsuleTabs tabs={tabs} active="reservas" onSelect={jest.fn()} searchLabel="Buscar" {...p} />
    </SafeAreaProvider>,
  );
}

describe("the capsule of tabs (spec 087, R5)", () => {
  it("every tab has its name, and only the current one is selected (R5.1)", async () => {
    await draw();
    const all = screen.getAllByRole("tab");
    expect(all.map((t) => t.props.accessibilityLabel)).toEqual(["Inicio", "Bandeja", "Reservas", "Consumo"]);
    expect(all.map((t) => Boolean(t.props.accessibilityState?.selected))).toEqual([false, false, true, false]);
    for (const name of ["Inicio", "Bandeja", "Reservas", "Consumo"]) expect(screen.getByText(name)).toBeTruthy();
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

  it("the round search button sits beside the capsule, and only with a way to search (R5.3)", async () => {
    const onSearch = jest.fn();
    await draw({ onSearch });
    await fireEvent.press(screen.getByLabelText("Buscar"));
    expect(onSearch).toHaveBeenCalled();
    await draw({ onSearch: undefined });
    expect(screen.queryByLabelText("Buscar")).toBeNull();
  });
});

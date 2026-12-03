import { fireEvent, render, screen } from "@testing-library/react-native";

import { ApiError } from "@/api/errors";
import type { ConfigPatch, ResConfig } from "@/api/reservas";

import { servicesConfig } from "../test/reservas-fixtures";

/**
 * Spec 091 (T046, contracts/reservas-settings.md): on «Ajustes de reservas» a
 * change of the notices the API refuses (422 with `field`) is said under its
 * control, not in a toast; anything else stays a toast; the next answer
 * clears it.
 */
type Handlers = { onSuccess?: () => void; onError?: (e: unknown) => void };
const mockMutate = jest.fn<void, [{ patch: ConfigPatch; version: number }, Handlers]>();
const mockToast = jest.fn();
const mockConfig: { current: ResConfig } = { current: servicesConfig };

jest.mock("expo-router", () => ({ Stack: { Screen: () => null }, router: { push: jest.fn() } }));
jest.mock("expo-web-browser", () => ({ openBrowserAsync: jest.fn() }));
jest.mock("@/ui/capsule-tabs", () => ({ useTabBarSpace: () => 0, tabEndPadding: () => ({}) }));
jest.mock("@/ui/aurora", () => ({ useScreenGround: () => "transparent" }));
jest.mock("@/ui/online", () => ({ useOnline: () => true }));
jest.mock("@/ui/toast", () => ({ useToast: () => ({ show: mockToast }) }));
jest.mock("@/lib/use-pull-refresh", () => ({ usePullRefresh: () => ({ refreshing: false, onRefresh: jest.fn() }) }));
jest.mock("@/api/reservas-hooks", () => ({
  useReservasConfig: () => ({ data: mockConfig.current, isError: false, dataUpdatedAt: 0, refetch: jest.fn() }),
  usePatchReservasConfig: () => ({ mutate: mockMutate, isPending: false }),
  useUnblock: () => ({ mutate: jest.fn() }),
}));

const SettingsScreen = require("@/features/reservas/settings-screen").default as () => React.JSX.Element;

const NOTICES = {
  first: { enabled: true, hours: 24, min: 12, max: 72 },
  second: { enabled: true, hours: 12, min: 2, max: 12 },
  quiet: { from: 21, until: 8, fromMin: 18, fromMax: 23, untilMin: 5, untilMax: 11 },
};

beforeEach(() => {
  mockMutate.mockReset();
  mockToast.mockReset();
  mockConfig.current = { ...servicesConfig, clock: "12h", notices: NOTICES };
});

it("a refused notice is said under its control, as an alert, and not as a toast", async () => {
  mockMutate.mockImplementation((_v, h) => h.onError?.(new ApiError(422, "invalid", { code: "invalid", field: "notices.second.hours", message: "…" })));
  await render(<SettingsScreen />);
  await fireEvent.press(screen.getByRole("radio", { name: "Primer aviso: 12 h antes" }));
  expect(mockMutate).toHaveBeenCalledWith({ patch: { notices: { first: { hours: 12 } } }, version: 3 }, expect.anything());
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(screen.getByText("El segundo aviso tiene que salir más cerca de la cita que el primero.")).toBeTruthy();
  expect(mockToast).not.toHaveBeenCalled();
});

it("the next answer clears it", async () => {
  mockMutate.mockImplementationOnce((_v, h) => h.onError?.(new ApiError(422, "invalid", { code: "invalid", field: "notices.quiet.from", message: "…" })));
  await render(<SettingsScreen />);
  await fireEvent.press(screen.getByRole("radio", { name: "Desde: 6:00 p. m." }));
  expect(screen.getByText("La franja sin avisos empieza entre las 6:00 p. m. y las 11:00 p. m.")).toBeTruthy();
  mockMutate.mockImplementationOnce((_v, h) => h.onSuccess?.());
  await fireEvent.press(screen.getByRole("radio", { name: "Desde: 10:00 p. m." }));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("someone changed them first (412): the toast, as before", async () => {
  mockMutate.mockImplementation((_v, h) => h.onError?.(new ApiError(412, "stale")));
  await render(<SettingsScreen />);
  await fireEvent.press(screen.getByRole("radio", { name: "Segundo aviso: 6 h antes" }));
  expect(mockToast).toHaveBeenCalledWith({ text: expect.any(String) });
  expect(screen.queryByRole("alert")).toBeNull();
});

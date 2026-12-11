import { fireEvent, render, screen, waitFor, within } from "@testing-library/react-native";
import { Alert, Linking } from "react-native";

import type { AutocloseState } from "@/api/v13-ajustes-hooks";

/**
 * Spec 069, Historia 8, Requisito 19 (T040) and 17.2 (T038): Ajustes — the
 * account and the business, the connected channels with their state, this
 * phone's notices (turning the urgent one off asks first), the quiet hours,
 * the Bandeja's inactivity close, privacy and support, the web console,
 * signing out with what it means, the deletion request and the version.
 */
let mockNav = ["panel", "inbox"];
let mockOnline = true;
let mockAgents = [{ id: "a1", name: "Recepción" }];
let mockChannels: { kind: string; connected: boolean }[] = [];
let mockNotices: Record<string, unknown> = { kinds: ["inbox.waiting", "inbox.message_for_you", "client.balance"] };
let mockAutoclose: AutocloseState = { state: "off" };
const mockSetNotices = jest.fn(async (kinds: string[], quiet?: boolean) => ({ kinds, ...(quiet === undefined ? {} : { quiet_outside_hours: quiet }) }));
const mockSignOut = jest.fn();
const mockOpen = jest.fn();
type MockSheet = { title?: string; message?: string; actions: { label: string; onPress: () => void; checked?: boolean; leading?: unknown }[] };
let mockSheet: MockSheet | null = null;
jest.mock("@/ui/actions", () => ({
  useActions: () => (title: string | undefined, actions: MockSheet["actions"], message?: string) => {
    mockSheet = { title, message, actions };
  },
}));
jest.mock("@/push/provider", () => ({ usePush: () => ({ permission: "granted", enable: jest.fn() }) }));
jest.mock("@/auth/session", () => ({ useSession: () => ({ signOut: mockSignOut }) }));
jest.mock("@/api/hooks", () => ({
  useMe: () => ({
    data: {
      user: { name: "Valeria Ríos", email: "valeria@flor.test" },
      client: { name: "Flor y Encanto" },
      nav: mockNav,
      agents: mockAgents,
      channels: mockChannels,
      business: { timezone: "America/Santiago", hours: null, hours_label: "lunes a viernes 9:00–19:00" },
    },
  }),
  useNotices: () => ({ data: mockNotices }),
}));
jest.mock("@/api/v13-ajustes-hooks", () => ({ useInboxAutoclose: () => mockAutoclose }));
jest.mock("@/api/endpoints", () => ({
  endpoints: { setNotices: (k: string[], q?: boolean) => mockSetNotices(k, q), requestDeletion: jest.fn(async () => undefined) },
}));
jest.mock("@/api/reservas", () => ({ demo: null }));
jest.mock("@/ui/online", () => ({ useOnline: () => mockOnline }));
jest.mock("@tanstack/react-query", () => ({ useQueryClient: () => ({ setQueryData: jest.fn() }) }));
jest.mock("expo-web-browser", () => ({ openBrowserAsync: (url: string) => mockOpen(url) }));

const Ajustes = require("@/app/ajustes").default;

beforeEach(() => {
  mockNav = ["panel", "inbox"];
  mockOnline = true;
  mockAgents = [{ id: "a1", name: "Recepción" }];
  mockChannels = [];
  mockNotices = { kinds: ["inbox.waiting", "inbox.message_for_you", "client.balance"] };
  mockAutoclose = { state: "off" };
  mockSetNotices.mockClear();
  mockOpen.mockClear();
});

describe("connected channels (R19.1)", () => {
  it("each channel the app knows, with its own mark and its state in words; other kinds are not drawn", async () => {
    mockChannels = [
      { kind: "whatsapp", connected: true },
      { kind: "whatsapp", connected: false },
      { kind: "instagram", connected: true },
      { kind: "messenger", connected: false },
      { kind: "telegram", connected: true },
    ];
    await render(<Ajustes />);
    const section = screen.getByTestId("settings-channels");
    expect(within(section).getByLabelText("WhatsApp: 1 de 2 conectados")).toBeTruthy();
    expect(within(section).getByLabelText("Instagram: Conectado")).toBeTruthy();
    expect(within(section).getByLabelText("Messenger: Sin conectar")).toBeTruthy();
    expect(within(section).queryByText(/telegram/i)).toBeNull();
    // Not every one is connected: «{agent} atiende en todos» would not be true.
    expect(within(section).queryByText(/atiende en todos/)).toBeNull();
  });

  it("all connected and one agent: «{agent} atiende en todos», the name from `/me`", async () => {
    mockChannels = [
      { kind: "whatsapp", connected: true },
      { kind: "instagram", connected: true },
    ];
    await render(<Ajustes />);
    expect(screen.getByText("Recepción atiende en todos")).toBeTruthy();
  });

  it("none yet: it says so and where they are connected", async () => {
    await render(<Ajustes />);
    expect(screen.getByText("Todavía no hay canales conectados. Se conectan desde la consola web.")).toBeTruthy();
  });
});

describe("the urgent notice asks before going off (R19.2, Historia 8 escenario 1)", () => {
  it("off: «¿Apagar el aviso urgente?» first, and nothing is saved until «Apagar»", async () => {
    const alert = jest.spyOn(Alert, "alert");
    await render(<Ajustes />);
    await fireEvent(screen.getByRole("switch", { name: "Una conversación espera a una persona" }), "valueChange", false);
    const [title, body, buttons] = alert.mock.calls.at(-1)!;
    expect(title).toBe("¿Apagar el aviso urgente?");
    expect(body).toBe("No sabrás en este teléfono cuándo alguien espera a una persona.");
    const [keep, off] = buttons as { text: string; style?: string; onPress?: () => void }[];
    expect(keep!.text).toBe("Mantenerlo");
    expect(off!.text).toBe("Apagar");
    // «Apagar» is the dialog's main action, not a destructive one (design §10.1).
    expect(off!.style).not.toBe("destructive");
    expect(mockSetNotices).not.toHaveBeenCalled();
    keep!.onPress?.();
    expect(mockSetNotices).not.toHaveBeenCalled();
    off!.onPress?.();
    expect(mockSetNotices).toHaveBeenCalledWith(["inbox.message_for_you", "client.balance"], undefined);
  });

  it("on again: no question", async () => {
    mockNotices = { kinds: ["client.balance"] };
    const alert = jest.spyOn(Alert, "alert");
    alert.mockClear();
    await render(<Ajustes />);
    await fireEvent(screen.getByRole("switch", { name: "Una conversación espera a una persona" }), "valueChange", true);
    expect(alert).not.toHaveBeenCalled();
    expect(mockSetNotices).toHaveBeenCalledWith(["inbox.waiting", "client.balance"], undefined);
  });

  it("any other kind goes off without asking", async () => {
    const alert = jest.spyOn(Alert, "alert");
    alert.mockClear();
    await render(<Ajustes />);
    await fireEvent(screen.getByRole("switch", { name: "Mensaje nuevo donde respondes tú" }), "valueChange", false);
    expect(alert).not.toHaveBeenCalled();
    expect(mockSetNotices).toHaveBeenCalledWith(["inbox.waiting", "client.balance"], undefined);
  });
});

describe("the Bandeja's inactivity close (R17.2; spec 087, R10.4)", () => {
  it("one row with what is chosen; it opens the web's choices, the stored one ticked, under what it is for — choosing one saves it", async () => {
    const save = jest.fn(async () => undefined);
    mockAutoclose = { state: "ready", hours: 72, status: "idle", save };
    mockSheet = null;
    await render(<Ajustes />);
    const section = screen.getByTestId("settings-inbox");
    expect(within(section).getByRole("header", { name: "Bandeja" })).toBeTruthy();
    await fireEvent.press(within(section).getByRole("button", { name: "Cerrar chats inactivos: Tras 3 días" }));
    expect(mockSheet!.title).toBe("Cerrar chats inactivos");
    expect(mockSheet!.message).toMatch(/^Para que la Bandeja no se llene de chats viejos/);
    expect(mockSheet!.actions.map((a) => a.label)).toEqual(["Nunca", "Tras 24 horas", "Tras 3 días", "Tras 7 días", "Tras 30 días"]);
    expect(mockSheet!.actions.map((a) => Boolean(a.checked))).toEqual([false, false, true, false, false]);
    mockSheet!.actions[3]!.onPress();
    expect(save).toHaveBeenCalledWith(168);
    mockSheet!.actions[0]!.onPress();
    expect(save).toHaveBeenCalledWith(null);
  });

  it("a failed save says so (what is stored is back, by the hook)", async () => {
    mockAutoclose = { state: "ready", hours: null, status: "failed", save: jest.fn() };
    await render(<Ajustes />);
    expect(screen.getByText("No se pudo guardar. Inténtalo de nuevo.")).toBeTruthy();
  });

  it("loading and failing to read are said in place, with «Reintentar»", async () => {
    mockAutoclose = { state: "loading" };
    await render(<Ajustes />);
    expect(screen.getByRole("progressbar", { name: "Cargando los ajustes" })).toBeTruthy();
    const retry = jest.fn();
    mockAutoclose = { state: "error", retry };
    await render(<Ajustes />);
    expect(screen.getByText("No pudimos cargar los ajustes.")).toBeTruthy();
    await fireEvent.press(within(screen.getByTestId("settings-inbox")).getByRole("button", { name: "Reintentar" }));
    expect(retry).toHaveBeenCalled();
  });

  it("offline it cannot be opened", async () => {
    mockOnline = false;
    mockSheet = null;
    mockAutoclose = { state: "ready", hours: 24, status: "idle", save: jest.fn() };
    await render(<Ajustes />);
    const row = within(screen.getByTestId("settings-inbox")).getByRole("button", { name: "Cerrar chats inactivos: Tras 24 horas" });
    expect(row.props.accessibilityState).toMatchObject({ disabled: true });
    await fireEvent.press(row);
    expect(mockSheet).toBeNull();
  });

  it("without the Bandeja there is no such section", async () => {
    mockNav = ["panel", "usage"];
    await render(<Ajustes />);
    expect(screen.queryByTestId("settings-inbox")).toBeNull();
  });
});

describe("appearance and language (spec 087, R10.3)", () => {
  const prefs = require("@/lib/preferences") as typeof import("@/lib/preferences");
  afterEach(() => prefs.resetPreferences());

  it("Sistema, Claro and Oscuro: the choice shows at once, the theme follows under a cover, and Sistema is explained", async () => {
    const { renderHook } = require("@testing-library/react-native") as typeof import("@testing-library/react-native");
    await render(<Ajustes />);
    const group = screen.getByTestId("settings-appearance");
    expect(within(group).getByRole("radio", { name: "Sistema" }).props.accessibilityState).toMatchObject({ checked: true });
    expect(within(group).getByText("Sistema sigue a tu teléfono, también cuando cambia de noche.")).toBeTruthy();
    await fireEvent.press(within(group).getByRole("radio", { name: "Oscuro" }));
    expect(within(screen.getByTestId("settings-appearance")).getByRole("radio", { name: "Oscuro" }).props.accessibilityState).toMatchObject({ checked: true });
    const watch = await renderHook(() => prefs.usePreferences());
    // Owner, 2026-12-01: the theme follows a beat later, never touching Android's night mode.
    await waitFor(() => expect(watch.result.current.appearance).toBe("dark"));
  });

  it("Idioma opens Español and English; choosing English turns the app to English", async () => {
    mockSheet = null;
    await render(<Ajustes />);
    await fireEvent.press(screen.getByRole("button", { name: "Idioma: 🇪🇸 Español" }));
    expect(mockSheet!.actions.map((a) => [a.label, Boolean(a.checked)])).toEqual([
      ["Español", true],
      ["English", false],
    ]);
    // Each with its flag (owner, 2026-12-01): Spain and the United States.
    expect(mockSheet!.actions.every((a) => (a as { leading?: unknown }).leading)).toBe(true);
    const { act } = require("@testing-library/react-native") as typeof import("@testing-library/react-native");
    await act(async () => mockSheet!.actions[1]!.onPress());
    expect(screen.getByRole("button", { name: "Language: 🇺🇸 English" })).toBeTruthy();
  });
});

describe("the account (spec 087, R10.3)", () => {
  it("the person on a card of their own; the business and the role as compact rows", async () => {
    await render(<Ajustes />);
    expect(within(screen.getByTestId("settings-account")).queryByText("Flor y Encanto")).toBeNull();
    expect(within(screen.getByTestId("settings-account-rows")).getByLabelText("Negocio: Flor y Encanto")).toBeTruthy();
  });
});

describe("privacy and support (R19.1, Historia 8 escenario 2)", () => {
  it("«Política de privacidad» opens the published policy", async () => {
    await render(<Ajustes />);
    await fireEvent.press(screen.getByRole("button", { name: /^Política de privacidad/ }));
    expect(mockOpen).toHaveBeenCalledWith("https://www.auphere.com/es/privacidad");
  });

  it("«Soporte» writes to contacto@auphere.com, and the address is on screen", async () => {
    const open = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);
    await render(<Ajustes />);
    expect(screen.getByText("contacto@auphere.com")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: /^Soporte/ }));
    expect(open).toHaveBeenCalledWith("mailto:contacto@auphere.com");
  });
});

describe("signing out says what it means (R19.3)", () => {
  it("one agent: it names it, says the notices stop here and the agent keeps answering", async () => {
    const alert = jest.spyOn(Alert, "alert");
    await render(<Ajustes />);
    await fireEvent.press(screen.getByRole("button", { name: "Cerrar sesión en este teléfono" }));
    const [title, body, buttons] = alert.mock.calls.at(-1)!;
    expect(title).toBe("¿Cerrar sesión?");
    expect(body).toBe("Recepción sigue atendiendo. Dejas de recibir avisos en este teléfono. Tus otros teléfonos siguen como están.");
    expect((buttons as { text: string }[]).map((b) => b.text)).toEqual(["Cancelar", "Cerrar sesión"]);
  });

  it("several agents: «Tus agentes siguen atendiendo», never a made-up name", async () => {
    mockAgents = [
      { id: "a1", name: "Recepción" },
      { id: "a2", name: "Ventas" },
    ];
    const alert = jest.spyOn(Alert, "alert");
    await render(<Ajustes />);
    await fireEvent.press(screen.getByRole("button", { name: "Cerrar sesión en este teléfono" }));
    expect(alert.mock.calls.at(-1)![1]).toBe("Tus agentes siguen atendiendo. Dejas de recibir avisos en este teléfono. Tus otros teléfonos siguen como están.");
  });
});

it("the version, as the design names the app", async () => {
  await render(<Ajustes />);
  expect(screen.getByText(/^Auphere Customers \d+\.\d+\.\d+/)).toBeTruthy();
});

it("offline: it says so, with what is on screen still readable", async () => {
  mockOnline = false;
  await render(<Ajustes />);
  expect(screen.getByText("Sin conexión. Ves lo último que se cargó.")).toBeTruthy();
  expect(screen.getByText("Valeria Ríos")).toBeTruthy();
});

describe("a long business name never splits «Negocio» (spec 094, hotfix)", () => {
  it("the label keeps its own width and the name wraps in its share, at the right", async () => {
    const { StyleSheet } = require("react-native") as typeof import("react-native");
    await render(<Ajustes />);
    const label = StyleSheet.flatten(screen.getByText("Negocio").props.style);
    // `flex: 1` gives the label a zero basis: a long value then squeezed it to one letter per line (owner, 2026-12-04).
    expect(label.flex).toBeUndefined();
    expect(label.flexBasis ?? "auto").toBe("auto");
    const value = StyleSheet.flatten(screen.getByText("Flor y Encanto").props.style);
    expect(value).toMatchObject({ flexShrink: 1, maxWidth: "55%", textAlign: "right" });
    expect(screen.getByText("Flor y Encanto").props.numberOfLines).toBeUndefined();
  });
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";

const jar = vi.hoisted(() => ({ token: "" }));
const api = vi.hoisted(() => ({ channelSignupInfo: vi.fn() }));
const link = vi.hoisted(() => ({
  calendarStartAction: vi.fn(),
  calendarRefreshAction: vi.fn(),
  calendarChooseAction: vi.fn(),
}));
const nav = vi.hoisted(() => ({ goTo: vi.fn() }));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "nx_owner_link_calendar" && jar.token ? { name, value: jar.token } : undefined),
  }),
}));
vi.mock("@/i18n/server", async () => {
  const { t } = await vi.importActual<typeof import("@/i18n/messages")>("@/i18n/messages");
  return {
    getT: async () => ({
      locale: "es",
      t: (key: Parameters<typeof t>[1], vars?: Record<string, string | number>) => t("es", key, vars),
    }),
  };
});
vi.mock("@/lib/backend", () => ({ consoleService: api }));
vi.mock("../actions", () => link);
vi.mock("../go-to", () => nav);

const CalendarLinkPage = (await import("../page")).default;

/**
 * Spec 097, historia 3 (T030; requisitos 8.1 a 8.5): la página a la que llega
 * el profesional con su enlace. Cada estado de la tabla de
 * contracts/calendar-link.md, con la página entera: lo que decide el servidor
 * (la cookie y `GET /{token}`) y lo que hace el navegador (las acciones).
 */
const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";

const VALID = {
  state: "valid",
  channel: "calendar",
  business_name: "Barbería Cultor",
  staff_name: "Marta Ríos",
  mode: "google_calendar",
  expires_at: "2026-12-16T15:00:00Z",
  calendar: { status: "none", account: null, calendar_name: null },
  meta_app_id: null,
  meta_config_id: null,
  meta_graph_version: null,
};

function valid(status: string) {
  return { ...VALID, calendar: { status, account: null, calendar_name: null } };
}

function connected(calendarName = "Trabajo") {
  return { ok: true as const, data: { status: "connected", account: "marta@gmail.com", calendar_name: calendarName, calendars: null } };
}

function failure(status: number, code: string | null, info?: Record<string, unknown>) {
  return { ok: false as const, status, message: "x", code, info };
}

const CALENDARS = [
  { id: "marta@gmail.com", name: "marta@gmail.com", primary: true, used_by: null },
  { id: "c-trabajo", name: "Trabajo", primary: false, used_by: null },
  { id: "c-familia", name: "Familia", primary: false, used_by: "Pedro Gil" },
];

function toChoose(calendars = CALENDARS) {
  return { ok: true as const, data: { status: "needs_calendar", account: null, calendar_name: null, calendars } };
}

async function open(vuelta?: string) {
  const ui = await CalendarLinkPage({ searchParams: Promise.resolve(vuelta ? { vuelta } : {}) });
  return render(<LocaleProvider locale="es">{ui}</LocaleProvider>);
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

beforeEach(() => {
  vi.clearAllMocks();
  jar.token = TOKEN;
  api.channelSignupInfo.mockResolvedValue(VALID);
});

describe("vigente, sin conectar", () => {
  it("dice para quién es, de qué negocio, que use su cuenta personal y cuándo caduca", async () => {
    const { container } = await open();
    expect(api.channelSignupInfo).toHaveBeenCalledWith(TOKEN);
    expect(screen.getByRole("heading", { level: 1, name: "Conecta tu calendario de Google" })).toBeVisible();
    expect(screen.getByText("Este enlace es para Marta Ríos, del equipo de Barbería Cultor.")).toBeVisible();
    expect(screen.getByText(/Entra con tu cuenta personal de Google/)).toBeVisible();
    expect(screen.getByText(/no con la del negocio/)).toBeVisible();
    const expiry = screen.getByText(/El enlace caduca el/);
    expect(expiry).toBeVisible();
    expect(expiry.querySelector("time")?.getAttribute("datetime")).toBe("2026-12-16T15:00:00Z");
    expect(link.calendarRefreshAction).not.toHaveBeenCalled();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("«Conectar con Google» crea la autorización y lleva a Google, sin dejar pulsar dos veces", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValue({ ok: true, data: { redirect_url: "https://accounts.google.com/o/oauth2/auth?x=1" } });
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(link.calendarStartAction).toHaveBeenCalledTimes(1);
    expect(nav.goTo).toHaveBeenCalledWith("https://accounts.google.com/o/oauth2/auth?x=1");
    expect(screen.getByRole("button", { name: /Abriendo Google/ })).toBeDisabled();
  });

  it("una conexión a medias (pendiente o por reautorizar) vuelve a ofrecer conectar", async () => {
    api.channelSignupInfo.mockResolvedValue(valid("needs_reauth"));
    await open();
    expect(screen.getByRole("button", { name: "Conectar con Google" })).toBeEnabled();
    expect(link.calendarRefreshAction).not.toHaveBeenCalled();
  });
});

describe("?vuelta=1", () => {
  it("dice «Comprobando…» mientras mira la cuenta y después «Listo» con la cuenta y el calendario", async () => {
    const pending = deferred<ReturnType<typeof connected>>();
    link.calendarRefreshAction.mockReturnValue(pending.promise);
    api.channelSignupInfo.mockResolvedValue(valid("pending"));
    await open("1");
    expect(await screen.findByRole("heading", { level: 1, name: "Comprobando…" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Conectar con Google" })).toBeNull();
    pending.resolve(connected("Marta"));
    expect(await screen.findByRole("heading", { level: 1, name: "¡Listo! Tu calendario está conectado" })).toBeVisible();
    expect(screen.getByText("marta@gmail.com")).toBeVisible();
    expect(screen.getByText("Marta")).toBeVisible();
    expect(link.calendarRefreshAction).toHaveBeenCalledTimes(1);
  });

  it("comprueba una sola vez aunque el efecto corra dos veces (StrictMode): cada llamada gasta del tope del enlace", async () => {
    link.calendarRefreshAction.mockResolvedValue(connected());
    const ui = await CalendarLinkPage({ searchParams: Promise.resolve({ vuelta: "1" }) });
    render(
      <StrictMode>
        <LocaleProvider locale="es">{ui}</LocaleProvider>
      </StrictMode>,
    );
    expect(await screen.findByRole("heading", { level: 1, name: "¡Listo! Tu calendario está conectado" })).toBeVisible();
    expect(link.calendarRefreshAction).toHaveBeenCalledTimes(1);
  });

  it("si Google no terminó, vuelve a ofrecer conectar y dice que no se completó", async () => {
    link.calendarRefreshAction.mockResolvedValue({ ok: true, data: { status: "pending", account: null, calendar_name: null, calendars: null } });
    api.channelSignupInfo.mockResolvedValue(valid("pending"));
    await open("1");
    expect(await screen.findByText("La conexión con Google no se completó. Vuelve a intentarlo.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Conectar con Google" })).toBeEnabled();
  });

  it("si no pudo comprobar, lo dice y deja reintentar", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValueOnce(failure(500, "unexpected"));
    link.calendarRefreshAction.mockResolvedValueOnce(connected());
    await open("1");
    expect(await screen.findByText("No pudimos comprobar tu cuenta")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Volver a intentarlo" }));
    expect(await screen.findByRole("heading", { level: 1, name: "¡Listo! Tu calendario está conectado" })).toBeVisible();
    expect(link.calendarRefreshAction).toHaveBeenCalledTimes(2);
  });
});

describe("elegir", () => {
  it("enseña los calendarios de esa cuenta, y «Usar este» guarda el elegido y termina", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValue(toChoose());
    link.calendarChooseAction.mockResolvedValue(connected("Trabajo"));
    const { container } = await open("1");
    expect(await screen.findByRole("heading", { level: 1, name: "Elige tu calendario" })).toBeVisible();
    expect(screen.getByText("Principal")).toBeVisible();
    expect(screen.getByText("Lo usa Pedro Gil")).toBeVisible();
    // Uno que ya usa otra persona del equipo no se ofrece (043, 12.4).
    expect(screen.queryByRole("button", { name: "Usar este calendario: Familia" })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Usar este calendario: Trabajo" }));
    expect(link.calendarChooseAction).toHaveBeenCalledWith({ calendar_id: "c-trabajo" });
    expect(await screen.findByRole("heading", { level: 1, name: "¡Listo! Tu calendario está conectado" })).toBeVisible();
    expect(screen.getByText("Trabajo")).toBeVisible();
  });

  it("si al abrir ya falta elegir, va directa a elegir sin pasar por Google", async () => {
    api.channelSignupInfo.mockResolvedValue(valid("needs_calendar"));
    link.calendarRefreshAction.mockResolvedValue(toChoose());
    await open();
    expect(await screen.findByRole("heading", { level: 1, name: "Elige tu calendario" })).toBeVisible();
    expect(link.calendarRefreshAction).toHaveBeenCalledTimes(1);
    expect(link.calendarStartAction).not.toHaveBeenCalled();
  });

  it("una cuenta sin calendarios en los que escribir pide conectar otra", async () => {
    link.calendarRefreshAction.mockResolvedValue(toChoose([]));
    await open("1");
    expect(
      await screen.findByText("Esa cuenta no tiene calendarios en los que se pueda escribir. Conecta otra."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Conectar con Google" })).toBeEnabled();
  });

  it("un calendario que ya usa otro profesional (409) lo dice con su nombre y deja elegir otro", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValue(toChoose());
    link.calendarChooseAction.mockResolvedValue(failure(409, "calendar_in_use", { used_by: "Pedro Gil" }));
    await open("1");
    await user.click(await screen.findByRole("button", { name: "Usar este calendario: Trabajo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese calendario ya lo usa Pedro Gil. Elige otro.");
    expect(screen.getByRole("button", { name: "Usar este calendario: Trabajo" })).toBeEnabled();
  });

  it("un calendario que no es de esa cuenta (422) lo dice", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValue(toChoose());
    link.calendarChooseAction.mockResolvedValue(failure(422, "unknown_calendar"));
    await open("1");
    await user.click(await screen.findByRole("button", { name: "Usar este calendario: marta@gmail.com" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese calendario ya no está en tu cuenta. Elige otro de la lista.");
  });
});

describe("listo", () => {
  it("un enlace usado con el calendario conectado dice que ya está, con la cuenta y el calendario", async () => {
    api.channelSignupInfo.mockResolvedValue({
      state: "used",
      channel: "calendar",
      calendar: { status: "connected", account: "marta@gmail.com", calendar_name: "Trabajo" },
    });
    const { container } = await open();
    expect(screen.getByRole("heading", { level: 1, name: "¡Listo! Tu calendario está conectado" })).toBeVisible();
    expect(screen.getByText("marta@gmail.com")).toBeVisible();
    expect(screen.getByText("Trabajo")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    expect(link.calendarRefreshAction).not.toHaveBeenCalled();
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("ya conectado", () => {
  it("al pulsar (409): ese profesional ya tiene calendario y que hable con quien le mandó el enlace", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValue(failure(409, "calendar_already_connected"));
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Marta Ríos ya tiene un calendario conectado" })).toBeVisible();
    expect(screen.getByText("Si hay que cambiarlo, habla con quien te envió el enlace.")).toBeVisible();
    expect(nav.goTo).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Conectar con Google" })).toBeNull();
  });

  it("al abrir, si ya está conectado, lo dice sin ofrecer Google", async () => {
    api.channelSignupInfo.mockResolvedValue(valid("connected"));
    await open();
    expect(screen.getByRole("heading", { level: 1, name: "Marta Ríos ya tiene un calendario conectado" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Conectar con Google" })).toBeNull();
    expect(link.calendarRefreshAction).not.toHaveBeenCalled();
  });
});

describe("usado, anulado o caducado", () => {
  it.each([
    [{ state: "used", channel: "calendar", calendar: { status: "none", account: null, calendar_name: null } }, "Este enlace ya se usó"],
    [{ state: "revoked" }, "Este enlace ya no es válido"],
    [{ state: "expired" }, "Este enlace caducó"],
  ])("%o dice cuál y que pida otro, sin llevar a Google", async (info, title) => {
    api.channelSignupInfo.mockResolvedValue(info);
    await open();
    expect(screen.getByText(title)).toBeVisible();
    expect(screen.getByText("Pide uno nuevo a quien te lo envió.")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    expect(link.calendarRefreshAction).not.toHaveBeenCalled();
  });

  it("si deja de valer con la página abierta, lo dice igual", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValue(failure(410, "link_expired"));
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByText("Este enlace caducó")).toBeVisible();
    expect(screen.getByText("Pide uno nuevo a quien te lo envió.")).toBeVisible();
    expect(nav.goTo).not.toHaveBeenCalled();
  });

  it("al volver de Google con un enlace que ya no vale, no se queda comprobando", async () => {
    api.channelSignupInfo.mockResolvedValue({ state: "revoked" });
    await open("1");
    expect(screen.getByText("Este enlace ya no es válido")).toBeVisible();
    expect(link.calendarRefreshAction).not.toHaveBeenCalled();
  });
});

describe("no disponible", () => {
  it("al pulsar (409): conectar Google no está disponible ahora y el enlace sigue valiendo", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValueOnce(failure(409, "calendar_unavailable"));
    link.calendarStartAction.mockResolvedValueOnce({ ok: true, data: { redirect_url: "https://accounts.google.com/o" } });
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Conectar Google no está disponible ahora" })).toBeVisible();
    expect(screen.getByText(/El enlace sigue valiendo/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Volver a intentarlo" }));
    expect(nav.goTo).toHaveBeenCalledWith("https://accounts.google.com/o");
  });

  it("al comprobar (409), lo mismo, y reintentar vuelve a comprobar", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValueOnce(failure(409, "calendar_unavailable"));
    link.calendarRefreshAction.mockResolvedValueOnce(connected());
    await open("1");
    expect(await screen.findByRole("heading", { level: 1, name: "Conectar Google no está disponible ahora" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Volver a intentarlo" }));
    expect(await screen.findByRole("heading", { level: 1, name: "¡Listo! Tu calendario está conectado" })).toBeVisible();
  });

  it("con el calendario anterior desconectándose (409), lo dice y deja reintentar", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValue(failure(409, "calendar_disconnecting"));
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Se está desconectando el calendario anterior" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Volver a intentarlo" })).toBeEnabled();
  });
});

describe("sin cookie o token desconocido", () => {
  it("sin cookie enseña la página de enlace desconocido, sin preguntar a la API", async () => {
    jar.token = "";
    await open();
    expect(screen.getByText("Este enlace no existe")).toBeVisible();
    expect(api.channelSignupInfo).not.toHaveBeenCalled();
  });

  it("una cookie mal formada, igual", async () => {
    jar.token = "corto";
    await open();
    expect(screen.getByText("Este enlace no existe")).toBeVisible();
    expect(api.channelSignupInfo).not.toHaveBeenCalled();
  });

  it.each([
    ["un token que no existe", { state: "unknown" }],
    ["un enlace vivo de WhatsApp", { ...VALID, channel: "whatsapp", staff_name: null, calendar: null, mode: "coexistence" }],
  ])("%s es un enlace desconocido, sin datos del negocio", async (_label, info) => {
    api.channelSignupInfo.mockResolvedValue(info);
    await open();
    expect(screen.getByText("Este enlace no existe")).toBeVisible();
    expect(screen.queryByText(/Barbería Cultor/)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("si la API no contesta, lo dice sin datos", async () => {
    api.channelSignupInfo.mockRejectedValue(new Error("down"));
    await open();
    expect(screen.getByText(/No se pudo terminar la conexión/)).toBeVisible();
  });
});

describe("errores al conectar", () => {
  it("demasiados intentos (429) lo dice y deja volver a pulsar", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValue(failure(429, null));
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos seguidos. Espera un minuto y vuelve a intentarlo.");
    expect(screen.getByRole("button", { name: "Conectar con Google" })).toBeEnabled();
  });

  it("un fallo cualquiera (o la llamada que no llega) lo dice y deja volver a pulsar", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockRejectedValue(new TypeError("Failed to fetch"));
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/No se pudo terminar la conexión/);
    expect(screen.getByRole("button", { name: "Conectar con Google" })).toBeEnabled();
    expect(nav.goTo).not.toHaveBeenCalled();
  });
});

/**
 * Spec 100 (T027, T037; requisitos 5.1 a 5.5 y 6.1): el mismo enlace, con
 * destino el calendario del centro. Lo abre el dueño: la página le pide la
 * cuenta del negocio, le dice que ahí se verán todas las reservas con el nombre
 * de cada cliente, y al elegir no trae ninguno marcado, recomienda uno solo
 * para reservas y no deja elegir el de un profesional.
 */
describe("el calendario del centro", () => {
  const CENTER = {
    state: "valid",
    channel: "calendar_center",
    business_name: "Barbería Cultor",
    mode: "google_calendar",
    expires_at: "2026-12-16T15:00:00Z",
    calendar: { status: "none", account: null, calendar_name: null },
    meta_app_id: null,
    meta_config_id: null,
    meta_graph_version: null,
  };
  const OWNER_CALENDARS = [
    { id: "negocio@gmail.com", name: "negocio@gmail.com", primary: true, used_by: null },
    { id: "c-reservas", name: "Reservas Cultor", primary: false, used_by: null },
    { id: "c-marta", name: "Agenda de Marta", primary: false, used_by: "Marta Ríos" },
  ];

  beforeEach(() => {
    api.channelSignupInfo.mockResolvedValue(CENTER);
  });

  it("dice el negocio, que es el calendario del centro, que ahí se verán todas las reservas con su cliente, la cuenta del negocio y cuándo caduca", async () => {
    const { container } = await open();
    expect(screen.getByRole("heading", { level: 1, name: "Conecta el calendario del centro" })).toBeVisible();
    expect(screen.getByText("Este enlace es para conectar el calendario del centro de Barbería Cultor.")).toBeVisible();
    expect(screen.getByText(/todas las reservas/)).toBeVisible();
    expect(screen.getByText(/el nombre de cada cliente/)).toBeVisible();
    expect(screen.getByText(/Entra con la cuenta de Google del negocio/)).toBeVisible();
    // No son las palabras del profesional: ni su cuenta personal ni «Ocupado».
    expect(screen.queryByText(/cuenta personal de Google/)).toBeNull();
    expect(screen.queryByText(/Ocupado/)).toBeNull();
    expect(screen.getByText(/El enlace caduca el/).querySelector("time")?.getAttribute("datetime")).toBe("2026-12-16T15:00:00Z");
    expect(screen.getByRole("button", { name: "Conectar con Google" })).toBeEnabled();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("al volver de Google: ninguno marcado, el aviso de uno solo para reservas, y el de un profesional sin poder elegirse", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValue(toChoose(OWNER_CALENDARS));
    link.calendarChooseAction.mockResolvedValue({
      ok: true,
      data: { status: "connected", account: "negocio@gmail.com", calendar_name: "Reservas Cultor", calendars: null },
    });
    const { container } = await open("1");
    expect(await screen.findByRole("heading", { level: 1, name: "Elige el calendario del centro" })).toBeVisible();
    expect(screen.getByText(/uno solo para las reservas/)).toBeVisible();
    // Nada elegido de antemano: ni el principal (5.3). Cada uno se elige con su propio botón.
    expect(screen.queryAllByRole("radio")).toEqual([]);
    expect(screen.queryByRole("button", { pressed: true })).toBeNull();
    expect(link.calendarChooseAction).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Usar este calendario: negocio@gmail.com" })).toBeEnabled();
    expect(screen.getByText("Lo usa Marta Ríos")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Usar este calendario: Agenda de Marta" })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Usar este calendario: Reservas Cultor" }));
    expect(link.calendarChooseAction).toHaveBeenCalledWith({ calendar_id: "c-reservas" });
    expect(await screen.findByRole("heading", { level: 1, name: "¡Listo! El calendario del centro está conectado" })).toBeVisible();
    expect(screen.getByText("negocio@gmail.com")).toBeVisible();
    expect(screen.getByText("Reservas Cultor")).toBeVisible();
  });

  it("un calendario que un profesional se quedó mientras tanto (409) lo dice con su nombre", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValue(toChoose(OWNER_CALENDARS));
    link.calendarChooseAction.mockResolvedValue(failure(409, "calendar_in_use", { used_by: "Pedro Gil" }));
    await open("1");
    await user.click(await screen.findByRole("button", { name: "Usar este calendario: Reservas Cultor" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese calendario ya lo usa Pedro Gil. Elige otro.");
  });

  it("un enlace usado con el centro conectado dice que ya está, con la cuenta y el calendario", async () => {
    api.channelSignupInfo.mockResolvedValue({
      state: "used",
      channel: "calendar_center",
      calendar: { status: "connected", account: "negocio@gmail.com", calendar_name: "Reservas Cultor" },
    });
    await open();
    expect(screen.getByRole("heading", { level: 1, name: "¡Listo! El calendario del centro está conectado" })).toBeVisible();
    expect(screen.getByText("Reservas Cultor")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("ya conectado (409 al pulsar): lo dice sin nombre de profesional y sin llevar a Google", async () => {
    const user = userEvent.setup();
    link.calendarStartAction.mockResolvedValue(failure(409, "calendar_already_connected"));
    await open();
    await user.click(screen.getByRole("button", { name: "Conectar con Google" }));
    expect(await screen.findByRole("heading", { level: 1, name: "El calendario del centro ya está conectado" })).toBeVisible();
    expect(nav.goTo).not.toHaveBeenCalled();
  });

  it.each([
    [{ state: "revoked" }, "Este enlace ya no es válido"],
    [{ state: "expired" }, "Este enlace caducó"],
    [{ state: "used", channel: "calendar_center", calendar: { status: "none", account: null, calendar_name: null } }, "Este enlace ya se usó"],
  ])("%o dice cuál y que pida otro, sin datos del negocio ni Google", async (info, title) => {
    api.channelSignupInfo.mockResolvedValue(info);
    await open();
    expect(screen.getByText(title)).toBeVisible();
    expect(screen.queryByText(/Barbería Cultor/)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

/** Spec 100 (6.1): en la página de un profesional, el calendario del centro se dice así, no «center». */
describe("un profesional y el calendario del centro", () => {
  it("el del centro sale sin poder elegirse, y su 409 lo dice igual", async () => {
    const user = userEvent.setup();
    link.calendarRefreshAction.mockResolvedValue(
      toChoose([
        { id: "negocio@gmail.com", name: "negocio@gmail.com", primary: true, used_by: "center" },
        { id: "c-trabajo", name: "Trabajo", primary: false, used_by: null },
      ]),
    );
    link.calendarChooseAction.mockResolvedValue(failure(409, "calendar_in_use", { used_by: "center" }));
    await open("1");
    expect(await screen.findByText("Lo usa el calendario del centro")).toBeVisible();
    expect(screen.queryByText(/center/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Usar este calendario: negocio@gmail.com" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Usar este calendario: Trabajo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese calendario lo usa el calendario del centro. Elige otro.");
  });
});

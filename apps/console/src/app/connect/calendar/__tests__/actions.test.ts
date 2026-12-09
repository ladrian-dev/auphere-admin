import { beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => {
  class FakeBackendError extends Error {
    constructor(
      public readonly status: number,
      public readonly body: unknown,
    ) {
      super(`backend ${status}`);
    }
    get detail(): string {
      const d = (this.body as { detail?: unknown } | null)?.detail;
      return typeof d === "string" ? d : this.message;
    }
    get code(): string | null {
      const d = (this.body as { detail?: unknown } | null)?.detail;
      return d && typeof d === "object" && typeof (d as { code?: unknown }).code === "string" ? (d as { code: string }).code : null;
    }
    get info(): Record<string, unknown> {
      const d = (this.body as { detail?: unknown } | null)?.detail;
      if (!d || typeof d !== "object") return {};
      const rest = { ...(d as Record<string, unknown>) };
      delete rest.code;
      return rest;
    }
    readonly requestId = null;
  }
  return {
    FakeBackendError,
    token: "",
    api: {
      channelSignupInfo: vi.fn(),
      channelSignupCalendarStart: vi.fn(),
      channelSignupCalendarRefresh: vi.fn(),
      channelSignupCalendarChoose: vi.fn(),
    },
  };
});

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "nx_owner_link_calendar" && h.token ? { name, value: h.token } : undefined),
    delete: vi.fn(),
  }),
}));
vi.mock("@/lib/backend", () => ({ consoleService: h.api, BackendError: h.FakeBackendError }));

const { calendarChooseAction, calendarRefreshAction, calendarStartAction } = await import("../actions");

/**
 * Spec 097 (T036): las acciones de la página del profesional. Sin sesión: el
 * token es la autorización, sale de la cookie del calendario y nunca de la
 * página; la consola llama con su credencial de servicio.
 */
const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";

beforeEach(() => {
  vi.clearAllMocks();
  h.token = TOKEN;
});

describe("las acciones del enlace del calendario", () => {
  it("sin cookie no llaman a la API: el enlace no existe", async () => {
    h.token = "";
    for (const res of [await calendarStartAction(), await calendarRefreshAction(), await calendarChooseAction({ calendar_id: "x" })]) {
      expect(res).toMatchObject({ ok: false, status: 404, code: "link_unknown" });
    }
    expect(h.api.channelSignupCalendarStart).not.toHaveBeenCalled();
    expect(h.api.channelSignupCalendarRefresh).not.toHaveBeenCalled();
    expect(h.api.channelSignupCalendarChoose).not.toHaveBeenCalled();
  });

  it("«Conectar con Google» devuelve la dirección del proveedor", async () => {
    h.api.channelSignupCalendarStart.mockResolvedValue({ redirect_url: "https://accounts.google.com/o?x=1" });
    expect(await calendarStartAction()).toEqual({ ok: true, data: { redirect_url: "https://accounts.google.com/o?x=1" } });
    expect(h.api.channelSignupCalendarStart).toHaveBeenCalledWith(TOKEN);
  });

  it("no manda al navegador a una dirección que no es http(s)", async () => {
    h.api.channelSignupCalendarStart.mockResolvedValue({ redirect_url: "javascript:alert(1)" });
    expect(await calendarStartAction()).toMatchObject({ ok: false });
  });

  it("los códigos de la API llegan a la página tal cual, también el nombre de quien usa el calendario", async () => {
    h.api.channelSignupCalendarChoose.mockRejectedValue(
      new h.FakeBackendError(409, { detail: { code: "calendar_in_use", used_by: "Pedro Gil" } }),
    );
    expect(await calendarChooseAction({ calendar_id: "c-trabajo" })).toMatchObject({
      ok: false,
      status: 409,
      code: "calendar_in_use",
      info: { used_by: "Pedro Gil" },
    });
    expect(h.api.channelSignupCalendarChoose).toHaveBeenCalledWith(TOKEN, "c-trabajo");
  });

  it("el tope de intentos (429, con el detalle en texto) queda como 429", async () => {
    h.api.channelSignupCalendarStart.mockRejectedValue(new h.FakeBackendError(429, { detail: "slow_down" }));
    expect(await calendarStartAction()).toMatchObject({ ok: false, status: 429 });
  });

  it("elegir sin calendario no llega a la API", async () => {
    expect(await calendarChooseAction({ calendar_id: "" })).toMatchObject({ ok: false, status: 422 });
    expect(await calendarChooseAction({ calendar_id: null })).toMatchObject({ ok: false, status: 422 });
    expect(h.api.channelSignupCalendarChoose).not.toHaveBeenCalled();
  });

  it("comprobar devuelve el estado y los calendarios", async () => {
    h.api.channelSignupCalendarRefresh.mockResolvedValue({
      status: "needs_calendar",
      account: null,
      calendar_name: null,
      calendars: [{ id: "a", name: "A", primary: true, used_by: null }],
    });
    expect(await calendarRefreshAction()).toMatchObject({ ok: true, data: { status: "needs_calendar", calendars: [{ id: "a" }] } });
  });

  it("si la pasada ya usó el enlace (410 link_used), vuelve a leerlo y dice que ya está", async () => {
    h.api.channelSignupCalendarRefresh.mockRejectedValue(new h.FakeBackendError(410, { detail: { code: "link_used" } }));
    h.api.channelSignupInfo.mockResolvedValue({
      state: "used",
      channel: "calendar",
      calendar: { status: "connected", account: "marta@gmail.com", calendar_name: "Trabajo" },
    });
    expect(await calendarRefreshAction()).toEqual({
      ok: true,
      data: { status: "connected", account: "marta@gmail.com", calendar_name: "Trabajo", calendars: null },
    });
    expect(h.api.channelSignupInfo).toHaveBeenCalledWith(TOKEN);
  });

  // Spec 100 (5.4): lo mismo con el enlace del calendario del centro.
  it("el enlace del centro que la pasada ya usó también dice que ya está, con su cuenta", async () => {
    h.api.channelSignupCalendarRefresh.mockRejectedValue(new h.FakeBackendError(410, { detail: { code: "link_used" } }));
    h.api.channelSignupInfo.mockResolvedValue({
      state: "used",
      channel: "calendar_center",
      calendar: { status: "connected", account: "negocio@gmail.com", calendar_name: "Reservas" },
    });
    expect(await calendarRefreshAction()).toEqual({
      ok: true,
      data: { status: "connected", account: "negocio@gmail.com", calendar_name: "Reservas", calendars: null },
    });
  });

  it("un enlace usado sin calendario conectado sigue siendo «ya se usó»", async () => {
    h.api.channelSignupCalendarChoose.mockRejectedValue(new h.FakeBackendError(410, { detail: { code: "link_used" } }));
    h.api.channelSignupInfo.mockResolvedValue({ state: "used", channel: "calendar", calendar: { status: "none", account: null, calendar_name: null } });
    expect(await calendarChooseAction({ calendar_id: "c" })).toMatchObject({ ok: false, status: 410, code: "link_used" });
  });

  it("elegir devuelve el calendario conectado con la forma de comprobar", async () => {
    h.api.channelSignupCalendarChoose.mockResolvedValue({ status: "connected", account: "marta@gmail.com", calendar_name: "Trabajo" });
    expect(await calendarChooseAction({ calendar_id: "c-trabajo" })).toEqual({
      ok: true,
      data: { status: "connected", account: "marta@gmail.com", calendar_name: "Trabajo", calendars: null },
    });
  });
});

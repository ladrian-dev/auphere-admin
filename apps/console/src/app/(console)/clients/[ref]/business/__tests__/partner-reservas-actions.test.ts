import { beforeEach, describe, expect, it, vi } from "vitest";

import { capacitySettings, servicesSettings, staff } from "@/components/reservas/model/__tests__/fixtures";

const h = await vi.hoisted(async () => (await import("@/test/actions")).actionHarness());
const api = vi.hoisted(() => ({
  partnerSettings: vi.fn(),
  partnerPatchSettings: vi.fn(),
  partnerStaff: vi.fn(),
  partnerBlocks: vi.fn(),
  partnerCreateBlock: vi.fn(),
  partnerRemoveBlock: vi.fn(),
  partnerTemplates: vi.fn(),
  partnerStaffCalendarLink: vi.fn(),
  partnerRevokeStaffCalendarLink: vi.fn(),
  partnerDisconnectStaffCalendar: vi.fn(),
  partnerRefreshStaffCalendar: vi.fn(),
  partnerCenterCalendarLink: vi.fn(),
  partnerRevokeCenterCalendarLink: vi.fn(),
  partnerDisconnectCenterCalendar: vi.fn(),
  partnerRefreshCenterCalendar: vi.fn(),
}));
vi.mock("@/lib/principal", () => h.principalModule);
vi.mock("@/lib/backend", () => ({ ...h.backendModule, callFor: () => ({}) }));
vi.mock("next/cache", () => h.cacheModule);
vi.mock("@/lib/backend/reservas-partner", async (actual) => ({
  ...(await actual<typeof import("@/lib/backend/reservas-partner")>()),
  reservasPartnerApi: () => api,
}));

const actions = await import("../reservas-actions");
const { reservasPartnerApi: realApi } = await vi.importActual<typeof import("@/lib/backend/reservas-partner")>("@/lib/backend/reservas-partner");

const BLOCK = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const STAFF = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const KEY = "c0c0c0c0-c0c0-4c0c-8c0c-c0c0c0c0c0c0";
const refused = (status: number, code: string, info?: Record<string, unknown>) =>
  Promise.reject(new h.backendModule.BackendError(status, "", code, info));

beforeEach(() => {
  vi.clearAllMocks();
  h.setRole("builder");
});

/**
 * Spec 097 (T025; contrato `partner-reservas.md`): las llamadas del partner bajo
 * `/console/clients/{ref}/reservas`. El PATCH lleva la versión leída en
 * `If-Match` (sin ella, la API responde 428).
 */
describe("reservasPartnerApi: lo que sale hacia la API", () => {
  const call = vi.fn(async () => null);
  const partner = realApi(call as never);

  it("ajustes: leer, y guardar con la versión leída en If-Match", async () => {
    await partner.partnerSettings("demo");
    expect(call).toHaveBeenLastCalledWith("/console/clients/demo/reservas/settings");
    await partner.partnerPatchSettings("demo", { waitlist: { enabled: false } }, 7);
    expect(call).toHaveBeenLastCalledWith("/console/clients/demo/reservas/settings", {
      method: "PATCH",
      body: { waitlist: { enabled: false } },
      headers: { "If-Match": "7" },
    });
  });

  it("bloqueos: el rango, crear con su clave y quitar; y las plantillas", async () => {
    await partner.partnerBlocks("demo", "2026-12-09", "2027-02-08");
    expect(call).toHaveBeenLastCalledWith("/console/clients/demo/reservas/blocks?from=2026-12-09&to=2027-02-08");
    const body = { date: "2026-12-24", from: "20:00", until: "22:00", label: "Cena de empresa" };
    await partner.partnerCreateBlock("demo", body, KEY);
    expect(call).toHaveBeenLastCalledWith("/console/clients/demo/reservas/blocks", { method: "POST", body, headers: { "Idempotency-Key": KEY } });
    await partner.partnerRemoveBlock("demo", BLOCK);
    expect(call).toHaveBeenLastCalledWith(`/console/clients/demo/reservas/blocks/${BLOCK}/remove`, { method: "POST" });
    await partner.partnerTemplates("demo");
    expect(call).toHaveBeenLastCalledWith("/console/clients/demo/reservas/templates");
  });

  // Spec 097 (T035, decisión 4): enlace, anular, desconectar y comprobar; nada de calendarios ni de Google.
  it("el calendario de un profesional: enlace, anularlo, desconectar y comprobar", async () => {
    const at = `/console/clients/demo/reservas/staff/${STAFF}`;
    await partner.partnerStaffCalendarLink("demo", STAFF);
    expect(call).toHaveBeenLastCalledWith(`${at}/calendar/link`, { method: "POST" });
    await partner.partnerRevokeStaffCalendarLink("demo", STAFF);
    expect(call).toHaveBeenLastCalledWith(`${at}/calendar/link`, { method: "DELETE" });
    await partner.partnerDisconnectStaffCalendar("demo", STAFF);
    expect(call).toHaveBeenLastCalledWith(`${at}/calendar`, { method: "DELETE" });
    await partner.partnerRefreshStaffCalendar("demo", STAFF);
    expect(call).toHaveBeenLastCalledWith(`${at}/calendar/refresh`, { method: "POST" });
    expect(Object.keys(partner).filter((k) => /Calendars|SetStaffCalendar|Connect/.test(k))).toEqual([]);
  });
});

// Spec 100 (contrato center-calendar.md, 6.4): las cuatro del centro; nada de listar ni elegir, ni de Google.
describe("reservasPartnerApi: el calendario del centro", () => {
  const call = vi.fn(async () => null);
  const partner = realApi(call as never);

  it("enlace, anularlo, desconectar y comprobar, bajo …/reservas/center-calendar", async () => {
    const at = "/console/clients/demo/reservas/center-calendar";
    await partner.partnerCenterCalendarLink("demo");
    expect(call).toHaveBeenLastCalledWith(`${at}/link`, { method: "POST" });
    await partner.partnerRevokeCenterCalendarLink("demo");
    expect(call).toHaveBeenLastCalledWith(`${at}/link`, { method: "DELETE" });
    await partner.partnerDisconnectCenterCalendar("demo");
    expect(call).toHaveBeenLastCalledWith(at, { method: "DELETE" });
    await partner.partnerRefreshCenterCalendar("demo");
    expect(call).toHaveBeenLastCalledWith(`${at}/refresh`, { method: "POST" });
    expect(Object.keys(partner).filter((k) => /Calendars|SetCenterCalendar|ChooseCenter|Connect/.test(k))).toEqual([]);
  });
});

describe("Acciones del calendario del centro, en Negocio", () => {
  const input = { ref: "demo" };
  const all = () => [
    actions.partnerCenterCalendarLinkAction,
    actions.revokePartnerCenterCalendarLinkAction,
    actions.disconnectPartnerCenterCalendarAction,
    actions.refreshPartnerCenterCalendarAction,
  ];

  it("llegan con el cliente, y Negocio se relee", async () => {
    api.partnerCenterCalendarLink.mockResolvedValue({ url: "https://console.test/connect/calendar/c", expires_at: "2026-12-16T10:00:00Z" });
    expect(await actions.partnerCenterCalendarLinkAction(input)).toMatchObject({ ok: true, data: { url: "https://console.test/connect/calendar/c" } });
    expect(api.partnerCenterCalendarLink).toHaveBeenCalledWith("demo");
    api.partnerRevokeCenterCalendarLink.mockResolvedValue(null);
    await actions.revokePartnerCenterCalendarLinkAction(input);
    expect(api.partnerRevokeCenterCalendarLink).toHaveBeenCalledWith("demo");
    api.partnerDisconnectCenterCalendar.mockResolvedValue(null);
    await actions.disconnectPartnerCenterCalendarAction(input);
    expect(api.partnerDisconnectCenterCalendar).toHaveBeenCalledWith("demo");
    api.partnerRefreshCenterCalendar.mockResolvedValue({ status: "pending" });
    expect(await actions.refreshPartnerCenterCalendarAction(input)).toMatchObject({ ok: true, data: { status: "pending" } });
    expect(api.partnerRefreshCenterCalendar).toHaveBeenCalledWith("demo");
    expect(h.cacheModule.revalidatePath).toHaveBeenCalledWith("/clients/demo/business");
  });

  it("los 409 llegan con su código", async () => {
    api.partnerCenterCalendarLink.mockImplementation(() => refused(409, "calendar_already_connected"));
    expect(await actions.partnerCenterCalendarLinkAction(input)).toMatchObject({ ok: false, status: 409, code: "calendar_already_connected" });
  });

  it("una referencia que no es de un cliente no sale hacia la API", async () => {
    for (const act of all()) await expect(act({ ref: "no vale/../x" })).rejects.toThrow();
    expect(api.partnerCenterCalendarLink).not.toHaveBeenCalled();
  });

  it("el analista no tiene ninguna de las cuatro", async () => {
    h.setRole("analyst");
    for (const act of all()) expect(await act(input)).toMatchObject({ ok: false, status: 403 });
    expect(api.partnerCenterCalendarLink).not.toHaveBeenCalled();
    expect(api.partnerRevokeCenterCalendarLink).not.toHaveBeenCalled();
    expect(api.partnerDisconnectCenterCalendar).not.toHaveBeenCalled();
    expect(api.partnerRefreshCenterCalendar).not.toHaveBeenCalled();
  });
});

describe("Acciones del calendario de cada profesional, en Negocio", () => {
  const input = { ref: "demo", id: STAFF };

  it("enlace, anular, desconectar y comprobar llegan con el cliente y el profesional, y Negocio se relee", async () => {
    api.partnerStaffCalendarLink.mockResolvedValue({ url: "https://console.test/connect/calendar/t", expires_at: "2026-12-16T10:00:00Z" });
    expect(await actions.partnerStaffCalendarLinkAction(input)).toMatchObject({ ok: true, data: { expires_at: "2026-12-16T10:00:00Z" } });
    expect(api.partnerStaffCalendarLink).toHaveBeenCalledWith("demo", STAFF);
    api.partnerRevokeStaffCalendarLink.mockResolvedValue(null);
    await actions.revokePartnerStaffCalendarLinkAction(input);
    expect(api.partnerRevokeStaffCalendarLink).toHaveBeenCalledWith("demo", STAFF);
    api.partnerDisconnectStaffCalendar.mockResolvedValue(null);
    await actions.disconnectPartnerStaffCalendarAction(input);
    expect(api.partnerDisconnectStaffCalendar).toHaveBeenCalledWith("demo", STAFF);
    api.partnerRefreshStaffCalendar.mockResolvedValue(staff());
    await actions.refreshPartnerStaffCalendarAction(input);
    expect(api.partnerRefreshStaffCalendar).toHaveBeenCalledWith("demo", STAFF);
    expect(h.cacheModule.revalidatePath).toHaveBeenCalledWith("/clients/demo/business");
  });

  it("los 409 del enlace llegan con su código", async () => {
    api.partnerStaffCalendarLink.mockImplementation(() => refused(409, "calendar_unavailable"));
    expect(await actions.partnerStaffCalendarLinkAction(input)).toMatchObject({ ok: false, status: 409, code: "calendar_unavailable" });
  });

  it("un id que no es de un profesional no sale hacia la API", async () => {
    for (const act of [
      actions.partnerStaffCalendarLinkAction,
      actions.revokePartnerStaffCalendarLinkAction,
      actions.disconnectPartnerStaffCalendarAction,
      actions.refreshPartnerStaffCalendarAction,
    ]) {
      await expect(act({ ref: "demo", id: "nope" })).rejects.toThrow();
    }
    expect(api.partnerStaffCalendarLink).not.toHaveBeenCalled();
    expect(api.partnerDisconnectStaffCalendar).not.toHaveBeenCalled();
  });

  it("el analista no tiene ninguna de las cuatro", async () => {
    h.setRole("analyst");
    for (const act of [
      actions.partnerStaffCalendarLinkAction,
      actions.revokePartnerStaffCalendarLinkAction,
      actions.disconnectPartnerStaffCalendarAction,
      actions.refreshPartnerStaffCalendarAction,
    ]) {
      expect(await act(input)).toMatchObject({ ok: false, status: 403 });
    }
    expect(api.partnerStaffCalendarLink).not.toHaveBeenCalled();
    expect(api.partnerRevokeStaffCalendarLink).not.toHaveBeenCalled();
    expect(api.partnerDisconnectStaffCalendar).not.toHaveBeenCalled();
    expect(api.partnerRefreshStaffCalendar).not.toHaveBeenCalled();
  });
});

describe("Acciones de ajustes, bloqueos y plantillas del partner", () => {
  it("guardar ajustes: la versión y el cambio llegan tal cual, y Negocio se relee", async () => {
    api.partnerPatchSettings.mockResolvedValue(servicesSettings({ version: 5 }));
    const res = await actions.patchPartnerSettingsAction({ ref: "demo", version: 4, patch: { agent: { min_notice_minutes: 120 } } });
    expect(res).toMatchObject({ ok: true, data: { version: 5 } });
    expect(api.partnerPatchSettings).toHaveBeenCalledWith("demo", { agent: { min_notice_minutes: 120 } }, 4);
    expect(h.cacheModule.revalidatePath).toHaveBeenCalledWith("/clients/demo/business");
  });

  it("412: devuelve el código y la versión, y no relee nada", async () => {
    api.partnerPatchSettings.mockImplementation(() => refused(412, "stale", { version: 9 }));
    const res = await actions.patchPartnerSettingsAction({ ref: "demo", version: 4, patch: { reminder_enabled: false } });
    expect(res).toMatchObject({ ok: false, status: 412, code: "stale", info: { version: 9 } });
    expect(h.cacheModule.revalidatePath).not.toHaveBeenCalled();
  });

  it("el modo y el tipo de aforo no se cambian desde Negocio: no salen hacia la API", async () => {
    await expect(actions.patchPartnerSettingsAction({ ref: "demo", version: 4, patch: { mode: "capacity" } })).rejects.toThrow();
    await expect(actions.patchPartnerSettingsAction({ ref: "demo", version: 4, patch: { capacity_kind: "venue" } })).rejects.toThrow();
    expect(api.partnerPatchSettings).not.toHaveBeenCalled();
  });

  it("bloqueos: crea con su clave de reintento y quita; «desde» después de «hasta» no sale", async () => {
    api.partnerCreateBlock.mockResolvedValue({ block: { id: BLOCK }, overlapping_bookings: 0 });
    await actions.createPartnerBlockAction({ ref: "demo", date: "2026-12-24", from: "20:00", until: "22:00", label: "Cena", idempotencyKey: KEY });
    expect(api.partnerCreateBlock).toHaveBeenCalledWith("demo", { date: "2026-12-24", from: "20:00", until: "22:00", label: "Cena" }, KEY);
    api.partnerRemoveBlock.mockResolvedValue(null);
    await actions.removePartnerBlockAction({ ref: "demo", id: BLOCK });
    expect(api.partnerRemoveBlock).toHaveBeenCalledWith("demo", BLOCK);
    await expect(
      actions.createPartnerBlockAction({ ref: "demo", date: "2026-12-24", from: "22:00", until: "20:00", label: "Cena", idempotencyKey: KEY }),
    ).rejects.toThrow();
  });

  it("el analista lee las plantillas, y no escribe ni ajustes ni bloqueos", async () => {
    h.setRole("analyst");
    api.partnerTemplates.mockResolvedValue({ whatsapp: true, approved: 6, items: [] });
    expect(await actions.partnerTemplatesAction({ ref: "demo" })).toMatchObject({ ok: true, data: { approved: 6 } });
    expect(await actions.patchPartnerSettingsAction({ ref: "demo", version: 4, patch: { reminder_enabled: false } })).toMatchObject({ ok: false, status: 403 });
    expect(await actions.createPartnerBlockAction({ ref: "demo", date: "2026-12-24", from: "20:00", until: "22:00", label: "Cena", idempotencyKey: KEY })).toMatchObject({
      ok: false,
      status: 403,
    });
    expect(await actions.removePartnerBlockAction({ ref: "demo", id: BLOCK })).toMatchObject({ ok: false, status: 403 });
    expect(api.partnerPatchSettings).not.toHaveBeenCalled();
    expect(api.partnerCreateBlock).not.toHaveBeenCalled();
    expect(api.partnerRemoveBlock).not.toHaveBeenCalled();
  });
});

/**
 * Spec 097 (requisitos 1.1, 1.2 y 5.3): cómo está Reservas sale de `GET /settings`
 * — 409 `not_configured` es apagado, y si no, su modo —; el equipo solo en modo
 * servicios, y los bloqueos solo en mesas, de hoy (del negocio) a 61 días.
 */
describe("partnerReservasAction: lo que Negocio enseña de Reservas", () => {
  it("apagado", async () => {
    api.partnerSettings.mockImplementation(() => refused(409, "not_configured"));
    api.partnerStaff.mockImplementation(() => refused(409, "not_configured"));
    expect(await actions.partnerReservasAction({ ref: "demo" })).toEqual({ ok: true, data: { state: "off" } });
    expect(api.partnerBlocks).not.toHaveBeenCalled();
  });

  it("modo servicios: sus ajustes y su equipo; sin bloqueos", async () => {
    const settings = servicesSettings();
    api.partnerSettings.mockResolvedValue(settings);
    api.partnerStaff.mockResolvedValue({ items: [staff()] });
    expect(await actions.partnerReservasAction({ ref: "demo" })).toEqual({ ok: true, data: { state: "services", settings, staff: [staff()] } });
    expect(api.partnerBlocks).not.toHaveBeenCalled();
  });

  it("modo servicios con el equipo sin leer: los ajustes sí, y el equipo dice que falló", async () => {
    const settings = servicesSettings();
    api.partnerSettings.mockResolvedValue(settings);
    api.partnerStaff.mockImplementation(() => refused(503, "down"));
    expect(await actions.partnerReservasAction({ ref: "demo" })).toEqual({ ok: true, data: { state: "services", settings, staff: null } });
  });

  it("modo mesas: sus ajustes y los bloqueos de los próximos 62 días, desde el hoy del negocio", async () => {
    vi.useFakeTimers({ now: new Date("2026-12-10T02:00:00Z"), toFake: ["Date"] });
    try {
      const settings = capacitySettings({ timezone: "America/Santiago" });
      api.partnerSettings.mockResolvedValue(settings);
      api.partnerStaff.mockImplementation(() => refused(409, "wrong_mode"));
      api.partnerBlocks.mockResolvedValue({ items: [] });
      expect(await actions.partnerReservasAction({ ref: "demo" })).toEqual({ ok: true, data: { state: "capacity", settings, blocks: [] } });
      // 02:00 UTC is still the 9th in Santiago.
      expect(api.partnerBlocks).toHaveBeenCalledWith("demo", "2026-12-09", "2027-02-08");
    } finally {
      vi.useRealTimers();
    }
  });

  it("si los ajustes no se pudieron leer, lo dice; y el analista también lee", async () => {
    h.setRole("analyst");
    api.partnerSettings.mockImplementation(() => refused(503, "down"));
    api.partnerStaff.mockResolvedValue({ items: [] });
    expect(await actions.partnerReservasAction({ ref: "demo" })).toEqual({ ok: true, data: { state: "error" } });
  });
});

import { fireEvent, render, screen, within } from "@testing-library/react-native";

import { ApiError } from "@/api/errors";
import type { NoticeSettings, ResConfig, ResEvent } from "@/api/reservas";
import { t as translate, type T } from "@/i18n/t";

import { capacityConfig, servicesConfig } from "../test/reservas-fixtures";

/**
 * Spec 091 (T046, R5.1, R5.2, R5.6, R5.10; contracts/reservas-settings.md): in
 * Servicios the app sets when each of the two notices goes out and the hours
 * without notices, between the margins the API gives; a refusal (422) is said
 * at its field; and a booking's history says which notice went out, or why it
 * did not. The switches of today stay, without «24 horas antes».
 */
const mockCalls: { url: string; init: RequestInit | undefined }[] = [];
let mockReplies: { status: number; body: unknown }[] = [];

jest.mock("@/api/client", () => ({
  authedFetch: jest.fn(async (url: string, init?: RequestInit) => {
    mockCalls.push({ url, init });
    const r = mockReplies.shift() ?? { status: 200, body: {} };
    return new Response(r.status === 204 ? null : JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } });
  }),
}));

const { httpSource, toConfig } = require("@/api/reservas") as typeof import("@/api/reservas");
const { ReservasSettings, noticeErrorOf } = require("@/features/reservas/settings") as typeof import("@/features/reservas/settings");
const { eventText } = require("@/features/reservas/sheet") as typeof import("@/features/reservas/sheet");

beforeEach(() => {
  mockCalls.length = 0;
  mockReplies = [];
});

const es: T = (k, v) => translate("es", k, v);
const en: T = (k, v) => translate("en", k, v);
const noop = () => undefined;

const NOTICES: NoticeSettings = {
  first: { enabled: true, hours: 24, min: 12, max: 72 },
  second: { enabled: true, hours: 6, min: 2, max: 12 },
  quiet: { from: 21, until: 8, fromMin: 18, fromMax: 23, untilMin: 5, untilMax: 11 },
};
const services: ResConfig = { ...servicesConfig, notices: NOTICES, reminders: true };

/** `SettingsOut` of the contract, in Servicios. */
const wire = {
  mode: "services",
  timezone: "America/Caracas",
  clock: "12h",
  currency: "USD",
  business_hours: { monday: [{ from: "09:00", to: "19:00" }] },
  confirmation: { enabled: true, when: "24h" },
  reminder_enabled: true,
  version: 3,
  notices: {
    first: { enabled: true, hours: 24, min: 12, max: 72 },
    second: { enabled: false, hours: 6, min: 2, max: 12 },
    quiet: { from: 21, until: 8, from_min: 18, from_max: 23, until_min: 5, until_max: 11 },
  },
};

function settings(config: ResConfig, over: Partial<Parameters<typeof ReservasSettings>[0]> = {}) {
  return render(<ReservasSettings config={config} online saving={false} onPatch={noop} onUnblock={noop} onBlock={noop} t={es} locale="es" {...over} />);
}

describe("the notices, from the API (R5.1)", () => {
  it("Servicios reads both notices and the hours without notices, with their margins", () => {
    expect(toConfig(wire, [], [], null).notices).toEqual({
      first: { enabled: true, hours: 24, min: 12, max: 72 },
      second: { enabled: false, hours: 6, min: 2, max: 12 },
      quiet: { from: 21, until: 8, fromMin: 18, fromMax: 23, untilMin: 5, untilMax: 11 },
    });
  });

  it("Aforo has none, and an answer missing a part is read as none (no margins made up)", () => {
    const { notices: _n, ...aforo } = wire;
    expect(toConfig({ ...aforo, mode: "capacity" }, null, null, []).notices).toBeUndefined();
    expect(toConfig({ ...wire, notices: { first: wire.notices.first, second: wire.notices.second } }, [], [], null).notices).toBeUndefined();
  });

  it("a change sends only what changes, under the API's names, with the version", async () => {
    mockReplies = [
      { status: 200, body: {} },
      { status: 200, body: { ...wire, notices: { ...wire.notices, second: { enabled: true, hours: 4, min: 2, max: 12 } }, version: 4 } },
      { status: 200, body: { items: [] } },
      { status: 200, body: { items: [] } },
    ];
    const after = await httpSource().patchConfig({ notices: { second: { enabled: true, hours: 4 }, quiet: { until: 7 } } }, 3);
    expect(mockCalls[0]?.init?.method).toBe("PATCH");
    expect(JSON.parse(String(mockCalls[0]?.init?.body))).toEqual({ notices: { second: { enabled: true, hours: 4 }, quiet: { until: 7 } } });
    expect((mockCalls[0]?.init?.headers as Record<string, string>)["If-Match"]).toBe("3");
    expect(after.notices?.second).toEqual({ enabled: true, hours: 4, min: 2, max: 12 });
  });

  it("a refusal keeps its field", async () => {
    mockReplies = [{ status: 422, body: { detail: { code: "invalid", field: "notices.second.hours", message: "El segundo aviso tiene que salir más cerca de la cita que el primero." } } }];
    const e = await httpSource()
      .patchConfig({ notices: { second: { hours: 12 } } }, 3)
      .catch((x: unknown) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(422);
    expect((e as ApiError).info.field).toBe("notices.second.hours");
  });
});

describe("«Recordatorios» in Servicios (R5.1, R5.2)", () => {
  it("the reminder switch stays, without «24 horas antes»", async () => {
    const onPatch = jest.fn();
    await settings(services, { onPatch });
    await fireEvent(screen.getByLabelText("Recordatorio por WhatsApp"), "valueChange", false);
    expect(onPatch).toHaveBeenCalledWith({ reminders: false });
    expect(screen.queryByText(/24 horas antes/)).toBeNull();
    expect(screen.getByText("Los avisos se la piden a las reservas sin confirmar. Si no responden, queda «sin confirmar».")).toBeTruthy();
  });

  it("each notice has its switch and its hours, between the server's margins", async () => {
    const onPatch = jest.fn();
    await settings(services, { onPatch });
    const first = (h: number) => screen.getByRole("radio", { name: `Primer aviso: ${h} h antes` });
    const second = (h: number) => screen.getByRole("radio", { name: `Segundo aviso: ${h} h antes` });
    expect(first(24).props.accessibilityState).toMatchObject({ checked: true });
    for (const h of [12, 18, 36, 48, 72]) expect(first(h).props.accessibilityState).toMatchObject({ checked: false });
    expect(second(6).props.accessibilityState).toMatchObject({ checked: true });
    // The second's range is short: every hour of it.
    const seconds = screen.getAllByRole("radio").map((r) => String(r.props.accessibilityLabel)).filter((l) => l.startsWith("Segundo aviso"));
    expect(seconds).toEqual([2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((h) => `Segundo aviso: ${h} h antes`));

    await fireEvent.press(second(4));
    expect(onPatch).toHaveBeenLastCalledWith({ notices: { second: { hours: 4 } } });
    await fireEvent.press(first(48));
    expect(onPatch).toHaveBeenLastCalledWith({ notices: { first: { hours: 48 } } });
    await fireEvent(screen.getByLabelText("Primer aviso"), "valueChange", false);
    expect(onPatch).toHaveBeenLastCalledWith({ notices: { first: { enabled: false } } });
  });

  it("only hours the server allows, and the one stored even if it is not a preset", async () => {
    await settings({ ...services, notices: { ...NOTICES, first: { enabled: true, hours: 30, min: 24, max: 48 } } });
    const shown = screen.getAllByRole("radio").map((r) => String(r.props.accessibilityLabel)).filter((l) => l.startsWith("Primer aviso"));
    expect(shown).toEqual(["Primer aviso: 24 h antes", "Primer aviso: 30 h antes", "Primer aviso: 36 h antes", "Primer aviso: 48 h antes"]);
  });

  it("a notice turned off hides its hours (partial)", async () => {
    const onPatch = jest.fn();
    await settings({ ...services, notices: { ...NOTICES, second: { ...NOTICES.second, enabled: false } } }, { onPatch });
    expect(screen.queryByRole("radio", { name: "Segundo aviso: 6 h antes" })).toBeNull();
    expect(screen.getByRole("radio", { name: "Primer aviso: 24 h antes" })).toBeTruthy();
    await fireEvent(screen.getByLabelText("Segundo aviso"), "valueChange", true);
    expect(onPatch).toHaveBeenCalledWith({ notices: { second: { enabled: true } } });
  });

  it("with «Pedir confirmación» and the reminder both off, it says no notice goes out", async () => {
    await settings({ ...services, reminders: false, confirmation: { ...services.confirmation, enabled: false } });
    expect(screen.getByText("Con «Pedir confirmación» y «Recordatorio por WhatsApp» apagados no sale ningún aviso.")).toBeTruthy();
  });

  it("while saving, the hours are shown but not pressable", async () => {
    await settings(services, { saving: true });
    expect(screen.getByRole("radio", { name: "Primer aviso: 24 h antes" }).props.accessibilityState).toMatchObject({ disabled: true });
  });
});

describe("the hours without notices (R5.1, R5.6)", () => {
  it("«Desde» and «Hasta» between their margins, in 24 h, with no switch", async () => {
    const onPatch = jest.fn();
    await settings(services, { onPatch });
    const from = screen.getAllByRole("radio").map((r) => String(r.props.accessibilityLabel)).filter((l) => l.startsWith("Desde"));
    expect(from).toEqual(["Desde: 18:00", "Desde: 19:00", "Desde: 20:00", "Desde: 21:00", "Desde: 22:00", "Desde: 23:00"]);
    expect(screen.getByRole("radio", { name: "Desde: 21:00" }).props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByRole("radio", { name: "Hasta: 08:00" }).props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getAllByRole("radio").filter((r) => String(r.props.accessibilityLabel).startsWith("Hasta"))).toHaveLength(7);
    expect(screen.queryByLabelText("Sin avisos de noche")).toBeNull();
    await fireEvent.press(screen.getByRole("radio", { name: "Hasta: 07:00" }));
    expect(onPatch).toHaveBeenCalledWith({ notices: { quiet: { until: 7 } } });
  });

  it("in 12 h, in the app's language", async () => {
    await settings({ ...services, clock: "12h" });
    expect(screen.getByRole("radio", { name: "Desde: 9:00 p. m." }).props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByRole("radio", { name: "Hasta: 8:00 a. m." }).props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByText("Un aviso que cae dentro sale al final de la franja, si aún falta 1 hora o más para la cita.")).toBeTruthy();
  });

  it("in English, AM and PM", async () => {
    await settings({ ...services, clock: "12h" }, { t: en, locale: "en" });
    expect(screen.getByRole("radio", { name: "From: 9:00 PM" })).toBeTruthy();
    expect(screen.getByRole("radio", { name: "Until: 8:00 AM" })).toBeTruthy();
    expect(screen.getByLabelText("First notice")).toBeTruthy();
    expect(screen.getByLabelText("WhatsApp reminder")).toBeTruthy();
  });
});

describe("what the screen cannot change, and Aforo (R5.13)", () => {
  it("offline, each is read, not offered", async () => {
    await settings({ ...services, clock: "12h", notices: { ...NOTICES, second: { ...NOTICES.second, enabled: false } } }, { online: false });
    expect(screen.queryByRole("radio", { name: /aviso/ })).toBeNull();
    expect(screen.getByText("24 h antes")).toBeTruthy();
    expect(screen.getByText("Apagado")).toBeTruthy();
    expect(screen.getByText("De 9:00 p. m. a 8:00 a. m.")).toBeTruthy();
  });

  it("Aforo has no notices to set: the reminder and its confirmation as today", async () => {
    await settings({ ...capacityConfig, reminders: true });
    expect(screen.getByLabelText("Recordatorio por WhatsApp")).toBeTruthy();
    expect(screen.queryByLabelText("Primer aviso")).toBeNull();
    expect(screen.queryByText("Sin avisos de noche")).toBeNull();
    expect(screen.getByText("24 horas antes. Si no responden, queda «sin confirmar».")).toBeTruthy();
  });

  it("Aforo's «same day» says its hour in the business's format", async () => {
    await settings({ ...capacityConfig, clock: "12h", confirmation: { enabled: true, when: "same_day_12", editable: false } });
    expect(screen.getByText("El mismo día a las 12:00 p. m. Si no responden, queda «sin confirmar».")).toBeTruthy();
  });
});

describe("a refusal, at its field (contracts/reservas-settings.md)", () => {
  const refused = (field: string) => new ApiError(422, "invalid", { code: "invalid", field, message: "…" });
  const h24 = { clock: "24h", language: "es" } as const;
  const h12 = { clock: "12h", language: "es" } as const;

  it("each field in the app's words, with the server's margins", () => {
    expect(noticeErrorOf(refused("notices.first.hours"), { notices: { first: { hours: 80 } } }, services, es, h24)).toEqual({
      field: "notices.first.hours",
      text: "El primer aviso va entre 12 y 72 horas antes.",
    });
    expect(noticeErrorOf(refused("notices.second.hours"), { notices: { second: { hours: 20 } } }, services, es, h24)?.text).toBe("El segundo aviso va entre 2 y 12 horas antes.");
    expect(noticeErrorOf(refused("notices.quiet.from"), { notices: { quiet: { from: 17 } } }, services, es, h12)?.text).toBe(
      "La franja sin avisos empieza entre las 6:00 p. m. y las 11:00 p. m.",
    );
    expect(noticeErrorOf(refused("notices.quiet.until"), { notices: { quiet: { until: 4 } } }, services, es, h24)?.text).toBe("La franja sin avisos termina entre las 05:00 y las 11:00.");
    expect(noticeErrorOf(refused("notices"), { notices: {} }, capacityConfig, es, h24)?.text).toBe("En Aforo los avisos se eligen con la confirmación.");
  });

  it("the second not nearer than the first: the order, at the second", () => {
    const close = { ...services, notices: { ...NOTICES, second: { ...NOTICES.second, hours: 12 } } };
    expect(noticeErrorOf(refused("notices.second.hours"), { notices: { first: { hours: 12 } } }, close, es, h24)).toEqual({
      field: "notices.second.hours",
      text: "El segundo aviso tiene que salir más cerca de la cita que el primero.",
    });
  });

  it("what is not a notice's refusal stays a toast", () => {
    expect(noticeErrorOf(new ApiError(412, "stale"), { notices: { first: { hours: 12 } } }, services, es, h24)).toBeNull();
    expect(noticeErrorOf(refused("agent.min_notice_minutes"), { agent: { minNoticeMin: 5 } }, services, es, h24)).toBeNull();
    expect(noticeErrorOf(new ApiError(0, null), { notices: { first: { hours: 12 } } }, services, es, h24)).toBeNull();
    expect(noticeErrorOf(new Error("boom"), { notices: { first: { hours: 12 } } }, services, es, h24)).toBeNull();
  });

  it("is shown under its control, as an alert", async () => {
    await settings(services, { fieldError: { field: "notices.second.hours", text: "El segundo aviso tiene que salir más cerca de la cita que el primero." } });
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("El segundo aviso tiene que salir más cerca de la cita que el primero.")).toBeTruthy();
    const quiet = await settings(services, { fieldError: { field: "notices.quiet.from", text: "La franja sin avisos empieza entre las 18:00 y las 23:00." } });
    expect(within(quiet.getByRole("alert")).getByText("La franja sin avisos empieza entre las 18:00 y las 23:00.")).toBeTruthy();
  });
});

describe("a booking's history (R5.10)", () => {
  const ev = (kind: string, data: Record<string, unknown> = {}): ResEvent => ({ kind, at: "2026-12-03T13:00:00Z", actor: null, data });

  it("says which notice went out", () => {
    expect(eventText(ev("confirmation_requested", { notice: 1 }), "services", es)).toBe("Primer aviso: se le pidió confirmación por WhatsApp");
    expect(eventText(ev("reminder_sent", { kind: "reminder", via: "whatsapp", notice: 2 }), "services", es)).toBe("Segundo aviso: recordatorio por WhatsApp");
    expect(eventText(ev("notified", { kind: "reminder", via: "whatsapp", notice: 2 }), "services", es)).toBe("Segundo aviso: se le avisó por WhatsApp");
    expect(eventText(ev("confirmation_requested", { notice: 2 }), "services", en)).toBe("Second notice: asked to confirm on WhatsApp");
  });

  it("an event without `notice` (before the deploy) reads as today", () => {
    expect(eventText(ev("confirmation_requested"), "services", es)).toBe("Se le pidió confirmación por WhatsApp");
    expect(eventText(ev("reminder_sent", { kind: "reminder" }), "services", es)).toBe("Recordatorio por WhatsApp");
    expect(eventText(ev("notified", { kind: "offer" }), "services", es)).toBe("Se le avisó por WhatsApp");
    expect(eventText(ev("reminder_sent", { notice: 3 }), "services", es)).toBe("Recordatorio por WhatsApp");
  });

  it("says why a notice did not go out", () => {
    const why = (w: string, notice = 1) => eventText(ev("notice_skipped", { notice, why: w }), "services", es);
    expect(why("booked_after")).toBe("Primer aviso no enviado: la reserva se hizo o se movió después");
    expect(why("under_one_hour", 2)).toBe("Segundo aviso no enviado: faltaba menos de 1 hora");
    expect(why("night")).toBe("Primer aviso no enviado: caía en la franja sin avisos y a su final ya no daba tiempo");
    expect(why("next_to_second")).toBe("Primer aviso no enviado: habría salido pegado al segundo");
    expect(why("asked_by_hand")).toBe("Primer aviso no enviado: el equipo ya lo había pedido a mano");
    expect(why("late")).toBe(
      "Primer aviso no enviado: su hora ya había pasado (aviso encendido o cambiado después, o envío retrasado) o llegó a la franja sin avisos",
    );
    expect(why("something_new")).toBe("Primer aviso no enviado");
    expect(eventText(ev("notice_skipped", { notice: 1, why: "under_one_hour" }), "services", en)).toBe("First notice not sent: less than 1 hour was left");
  });

  it("Aforo has one notice: no number", () => {
    expect(eventText(ev("confirmation_requested", { notice: 1 }), "capacity", es)).toBe("Se le pidió confirmación por WhatsApp");
    expect(eventText(ev("notice_skipped", { notice: 1, why: "late" }), "capacity", es)).toMatch(/^Aviso no enviado: su hora ya había pasado/);
    expect(eventText(ev("notice_skipped", { why: "under_one_hour" }), "services", es)).toBe("Aviso no enviado: faltaba menos de 1 hora");
  });
});

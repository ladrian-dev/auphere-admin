import { render, screen } from "@testing-library/react-native";

import type { Business } from "@/api/endpoints";
import { t as translate, type T } from "@/i18n/t";
import { bizClockOf, clockOf, oneFullStop } from "@/lib/biz-clock";
import { hhmm, timeOf } from "@/lib/reservas-model";

import { marcos, peinado, res, servicesConfig, TODAY } from "../test/reservas-fixtures";

/**
 * Spec 091 (T031, R1.4): la app dice las horas de Reservas en el formato del
 * negocio, que manda la API (`clock`), con las palabras del idioma de la app.
 * «HH:MM» sigue siendo el formato del cable; solo cambia lo que se lee.
 */
const { toConfig } = require("@/api/reservas") as typeof import("@/api/reservas");
const { when, spoken } = require("@/features/reservas/format") as typeof import("@/features/reservas/format");
const { ReservaSheet } = require("@/features/reservas/sheet") as typeof import("@/features/reservas/sheet");

const es: T = (k, v) => translate("es", k, v);
const en: T = (k, v) => translate("en", k, v);
const noop = () => undefined;

const settings = {
  mode: "services",
  timezone: "America/Caracas",
  currency: "USD",
  business_hours: { monday: [{ from: "09:00", to: "19:00" }] },
  version: 3,
};

describe("the business's clock, from the API (R1.4, D7)", () => {
  it("Reservas reads `clock` from its settings; absent or unknown, 24 h", () => {
    expect(toConfig({ ...settings, clock: "12h" }, [], [], null).clock).toBe("12h");
    expect(toConfig({ ...settings, clock: "24h" }, [], [], null).clock).toBe("24h");
    expect(toConfig(settings, [], [], null).clock).toBe("24h");
    expect(toConfig({ ...settings, clock: "13h" }, [], [], null).clock).toBe("24h");
  });

  it("`/console/lite/me` carries it beside the zone, and the app reads it the same way", () => {
    const business: Business = { timezone: "America/Caracas", clock: "12h", hours: null, hours_label: null };
    expect(bizClockOf(business)).toEqual({ timeZone: "America/Caracas", clock: "12h", known: true });
    expect(bizClockOf({ timezone: "Europe/Madrid", hours: null, hours_label: null }).clock).toBe("24h");
    expect(clockOf(undefined)).toBe("24h");
    expect(clockOf("12h")).toBe("12h");
  });
});

describe("a time of the business's day, for the screen (R1.2, R1.3)", () => {
  const h24 = { clock: "24h", language: "es" } as const;
  const h12 = { clock: "12h", language: "es" } as const;

  it("in 24 h, byte for byte what the screens said before", () => {
    for (const m of [0, 545, 12 * 60, 15 * 60, 23 * 60 + 59, 1440, 545.4]) expect(timeOf(m, h24)).toBe(hhmm(m));
    expect(timeOf(15 * 60, { clock: "24h", language: "en" })).toBe("15:00");
  });

  it("in 12 h, «a. m.» and «p. m.» in Spanish, AM and PM in English", () => {
    expect(timeOf(545, h12)).toBe("9:05 a. m.");
    expect(timeOf(15 * 60, h12)).toBe("3:00 p. m.");
    expect(timeOf(12 * 60, h12)).toBe("12:00 p. m.");
    expect(timeOf(0, h12)).toBe("12:00 a. m.");
    expect(timeOf(15 * 60, { clock: "12h", language: "en" })).toBe("3:00 PM");
  });

  it("never throws on what the screens add up: midnight, past it, or a fraction", () => {
    expect(timeOf(1440, h12)).toBe("12:00 a. m.");
    // A walk-in's stay that ends after midnight (`walk-in.tsx`: slot + stay).
    expect(timeOf(23 * 60 + 30 + 90, h12)).toBe("1:00 a. m.");
    expect(timeOf(545.4, h12)).toBe("9:05 a. m.");
  });

  it("a sentence that ends on «a. m.» or «p. m.» keeps that stop as its own", () => {
    const es12 = (m: number) => timeOf(m, h12);
    expect(oneFullStop(translate("es", "reservas.grid.free.a11y", { from: es12(540), to: es12(600) }))).toBe("Libre de 9:00 a. m. a 10:00 a. m. Reservar");
    expect(oneFullStop(translate("es", "reservas.day.empty.slot", { time: es12(15 * 60) }))).toBe("No hay reservas a las 3:00 p. m.");
    expect(oneFullStop(translate("es", "reservas.day.empty.slot", { time: timeOf(15 * 60, h24) }))).toBe("No hay reservas a las 15:00.");
    expect(oneFullStop(translate("en", "reservas.day.empty.slot", { time: timeOf(15 * 60, { clock: "12h", language: "en" }) }))).toMatch(/3:00 PM\.$/);
  });

  it("the wire stays «HH:MM» in 24 h", () => {
    expect(hhmm(15 * 60)).toBe("15:00");
  });
});

describe("when and the spoken line (R1.4)", () => {
  const r = res({ date: TODAY, start: 15 * 60, end: 16 * 60, service: peinado, pro: marcos, customer: { name: "Lucía Fernández", phone: null } });

  it("«Hoy · 3:00 p. m. – 4:00 p. m.» in 12 h; as before in 24 h", () => {
    expect(when(r, TODAY, "es", es, { clock: "12h", language: "es" })).toBe("Hoy · 3:00 p. m. – 4:00 p. m.");
    expect(when(r, TODAY, "en", en, { clock: "12h", language: "en" })).toBe("Today · 3:00 PM – 4:00 PM");
    expect(when(r, TODAY, "es", es, { clock: "24h", language: "es" })).toBe("Hoy · 15:00 – 16:00");
  });

  it("the screen reader hears the time as it reads", () => {
    expect(spoken(r, "Sin confirmar", es, "", { clock: "12h", language: "es" })).toMatch(/^3:00 p\. m\., Lucía Fernández/);
  });

  it("the sheet says when in the business's format", async () => {
    await render(<ReservaSheet r={r} config={{ ...servicesConfig, clock: "12h" }} today={TODAY} online onAct={noop} onCancel={noop} t={es} locale="es" />);
    expect(screen.getByLabelText("Cuándo: Hoy · 3:00 p. m. – 4:00 p. m.")).toBeTruthy();
  });

  it("without `clock`, as today", async () => {
    await render(<ReservaSheet r={r} config={servicesConfig} today={TODAY} online onAct={noop} onCancel={noop} t={es} locale="es" />);
    expect(screen.getByLabelText("Cuándo: Hoy · 15:00 – 16:00")).toBeTruthy();
  });
});

import { render, screen } from "@testing-library/react-native";

import { t as translate, type T } from "@/i18n/t";

import { servicesConfig } from "../test/reservas-fixtures";

const { calendarText } = require("@/features/reservas/format") as typeof import("@/features/reservas/format");
const { toConfig } = require("@/api/reservas") as typeof import("@/api/reservas");
const { ReservasSettings } = require("@/features/reservas/settings") as typeof import("@/features/reservas/settings");

/**
 * Spec 097, requisito 10.3: the professional's row says which Google account is
 * connected, as both consoles do. The owner looks at the app above all, and an
 * account that is not of the team is how a wrong connection shows.
 */
const t: T = (k, v) => translate("es", k, v);
const en: T = (k, v) => translate("en", k, v);
const noop = () => undefined;

describe("the connected account in the professional's row", () => {
  const settings = {
    mode: "services",
    capacity_kind: null,
    slot_step_minutes: 30,
    reminder_enabled: true,
    release_unconfirmed: false,
    agent: { min_notice_minutes: 60, max_days_ahead: 60 },
    waitlist: { enabled: true, lead_minutes: 120 },
    confirmation: { enabled: true, when: "24h" },
    version: 4,
  };

  it("keeps the account the API sends, only when connected", () => {
    const c = toConfig(
      settings,
      [
        { id: "a", name: "A", calendar: { status: "connected", account: "lucia@gmail.com" } },
        { id: "b", name: "B", calendar: { status: "needs_reauth", account: "old@gmail.com" } },
        { id: "c", name: "C", calendar: { status: "connected", account: null } },
      ],
      [],
      null,
    );
    expect(c.services?.team.map((p) => p.account)).toEqual(["lucia@gmail.com", undefined, undefined]);
  });

  it("says the account after the state, in Spanish and in English", () => {
    const p = { id: "x", name: "X", calendar: "google" as const, account: "lucia@gmail.com" };
    expect(calendarText(p, t)).toBe("Google Calendar conectado · lucia@gmail.com");
    expect(calendarText(p, en)).toBe("Google Calendar connected · lucia@gmail.com");
    expect(calendarText({ id: "x", name: "X", calendar: "google" }, t)).toBe("Google Calendar conectado");
  });

  it("Ajustes de reservas reads it out for each member", async () => {
    const team = [{ id: "p-javiera", name: "Javiera Muñoz", calendar: "google" as const, account: "javiera@gmail.com" }];
    const config = { ...servicesConfig, services: { ...servicesConfig.services!, team } };
    await render(<ReservasSettings config={config} online saving={false} onPatch={noop} onUnblock={noop} onBlock={noop} t={t} locale="es" />);
    expect(screen.getByLabelText("Javiera Muñoz. Google Calendar conectado · javiera@gmail.com")).toBeTruthy();
  });
});

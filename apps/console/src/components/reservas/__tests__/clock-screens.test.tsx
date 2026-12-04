import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ClockFormat } from "@nexus/ui/lib/clock";

import type { BookingEvent, Occupancy, OccupancyDay } from "@/lib/backend/reservas";

import type { ReservasData } from "../context";
import {
  BARBA,
  CORTE,
  TODAY,
  booking,
  capacityBooking,
  capacitySettings,
  detail,
  occupancyDay,
  offer,
  service,
  servicesSettings,
  staff,
  waitlistEntry,
} from "../model/__tests__/fixtures";
import { ViewRef, a, renderView, resetMocks } from "./harness";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("./harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("./harness")).a);
vi.mock("next/navigation", async () => (await import("./harness")).navigation);
vi.mock("sonner", async () => (await import("./toasts")).sonner);
ViewRef.current = (await import("../reservas-view")).ReservasView;

/**
 * Spec 091 (requisitos 1.4 and 6.2): the Reservas screens that still said 24 h
 * read every hour in the business's format — and only read it: values, keys and
 * what goes to the API stay `HH:MM` (research D3). 13:00 is the case that
 * tells: «a la 1:00 p. m.» in 12 h, «a las 13:00» in 24 h (contracts/clock.md).
 */

beforeEach(() => resetMocks());

// ── Aforo ──────────────────────────────────────────────────────────────

function day(date: string, mutate: (d: OccupancyDay) => void = () => {}): OccupancyDay {
  const d = occupancyDay(date);
  mutate(d);
  return d;
}

const occupancy = (days: OccupancyDay[]): Occupancy => ({ seats: 64, walkin_hold: 6, stay_minutes: 90, days });

const today = day(TODAY, (d) => {
  d.slots[0]!.present = 10; // 13:00
  d.slots[0]!.arriving = 4;
  d.slots[6]!.present = 40; // 20:30
});

function capacity(clock: ClockFormat, o: Partial<ReservasData> = {}): ReservasData {
  return {
    settings: capacitySettings({ clock }),
    staff: null,
    services: null,
    bookings: {
      items: [
        capacityBooking({ local: { date: TODAY, start: "13:00", end: "14:30" }, contact: { name: "Familia Rojas", phone: "+56911112222", conversation_id: null } }),
        capacityBooking({ contact: { name: "Grupo Pérez", phone: null, conversation_id: null }, party_size: 7 }),
      ],
      closed_days: [],
      truncated: false,
    },
    occupancy: occupancy([today]),
    blocks: [{ id: "00000000-0000-4000-8000-00000000bb01", date: TODAY, from: "21:30", until: "22:00", label: "Cena de empresa", created_by_name: "Valeria Ríos" }],
    waitlist: { enabled: true, items: [waitlistEntry({ desired: { date: TODAY, time: "13:00", until: null } })] },
    offers: null,
    ...o,
  };
}

describe("Aforo · the map and the hour panel", () => {
  it("12 h: the column heads, each cell's name and the panel say «1:00 p. m.», «a la» with the 1", async () => {
    renderView(capacity("12h"));
    const table = screen.getByRole("table", { name: /Ocupación de/ });
    expect(within(table).getByRole("columnheader", { name: "1:00 p. m." })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "8:30 p. m." })).toBeInTheDocument();
    expect(within(table).queryByRole("columnheader", { name: "13:00" })).toBeNull();
    expect(within(table).getByRole("button", { name: "jueves, 22 de octubre a las 8:30 p. m.: 40 de 64 comensales" })).toBeInTheDocument();

    await userEvent.click(within(table).getByRole("button", { name: "jueves, 22 de octubre a la 1:00 p. m.: 10 de 64 comensales" }));
    const panel = await screen.findByRole("dialog", { name: "1:00 p. m. · 10 de 64 comensales" });
    expect(within(panel).getByText("Llegan a la 1:00 p. m. · 1 reserva")).toBeInTheDocument();
    expect(within(panel).getByRole("progressbar", { name: "Ocupación a la 1:00 p. m." })).toBeInTheDocument();
    // The panel still finds who arrives and who waits by the `HH:MM` they carry.
    expect(within(panel).getByText("Familia Rojas")).toBeInTheDocument();
    expect(within(panel).getByText("Lista de espera · 1")).toBeInTheDocument();
  });

  it("24 h: «13:00» and «a las 13:00», as it always read", async () => {
    renderView(capacity("24h"));
    const table = screen.getByRole("table", { name: /Ocupación de/ });
    expect(within(table).getByRole("columnheader", { name: "13:00" })).toBeInTheDocument();
    await userEvent.click(within(table).getByRole("button", { name: "jueves, 22 de octubre a las 13:00: 10 de 64 comensales" }));
    const panel = await screen.findByRole("dialog", { name: "13:00 · 10 de 64 comensales" });
    expect(within(panel).getByText("Llegan a las 13:00 · 1 reserva")).toBeInTheDocument();
    expect(within(panel).getByRole("progressbar", { name: "Ocupación a las 13:00" })).toBeInTheDocument();
  });

  it("12 h: «Bloquear» lists its hours in the business's format; the value stays `HH:MM`", async () => {
    renderView(capacity("12h"), { url: { view: "list" } });
    await userEvent.click(screen.getByRole("button", { name: "Bloquear horas" }));
    const dialog = await screen.findByRole("dialog", { name: "Bloquear horas" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Turno de cena" }));
    const from = within(dialog).getByRole("combobox", { name: "Desde" }) as HTMLSelectElement;
    expect(from).toHaveValue("20:00");
    expect(from.selectedOptions[0]?.textContent).toBe("8:00 p. m.");
    expect(Array.from(from.options).map((o) => o.textContent)).toContain("1:00 p. m.");
  });

  it("24 h: «Bloquear» lists «20:00» and «13:00», as it always read", async () => {
    renderView(capacity("24h"), { url: { view: "list" } });
    await userEvent.click(screen.getByRole("button", { name: "Bloquear horas" }));
    const dialog = await screen.findByRole("dialog", { name: "Bloquear horas" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Turno de cena" }));
    const from = within(dialog).getByRole("combobox", { name: "Desde" }) as HTMLSelectElement;
    expect(from).toHaveValue("20:00");
    expect(from.selectedOptions[0]?.textContent).toBe("20:00");
    expect(Array.from(from.options).map((o) => o.textContent)).toContain("13:00");
  });
});

describe("Aforo · the list, its strip and its rail", () => {
  it("12 h: the strip, its narrowing, the groups, the peak, who waits and the blocks", async () => {
    renderView(capacity("12h"), { url: { view: "list" } });
    const strip = screen.getByRole("button", { name: "1:00 p. m.: 10 de 64. Ver solo esta hora" });
    expect(strip).toHaveTextContent("1:00 p. m.");
    expect(screen.getByRole("region", { name: "8:30 p. m." })).toBeInTheDocument();
    await userEvent.click(strip);
    expect(screen.getByText("Solo la 1:00 p. m.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "1:00 p. m." })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "8:30 p. m." })).toBeNull();

    const rail = screen.getByRole("complementary", { name: "Lo del día" });
    expect(within(rail).getByText("Hoy · 1:00 p. m.")).toBeInTheDocument();
    expect(within(rail).getByText("9:30 p. m. – 10:00 p. m. · Cena de empresa")).toBeInTheDocument();
  });

  it("24 h: the same, in «13:00»", () => {
    renderView(capacity("24h"), { url: { view: "list" } });
    expect(screen.getByRole("button", { name: "13:00: 10 de 64. Ver solo esta hora" })).toHaveTextContent("13:00");
    expect(screen.getByRole("region", { name: "20:30" })).toBeInTheDocument();
    const rail = screen.getByRole("complementary", { name: "Lo del día" });
    expect(within(rail).getByText("Hoy · 13:00")).toBeInTheDocument();
    expect(within(rail).getByText("21:30 – 22:00 · Cena de empresa")).toBeInTheDocument();
  });

  it("another day's peak: the hour is the figure, in the business's format", () => {
    const other = day("2026-10-24", (d) => {
      d.slots[0]!.present = 60; // 13:00
    });
    renderView(capacity("12h", { occupancy: occupancy([other]) }), { url: { view: "list", period: "day", date: "2026-10-24" } });
    const figures = screen.getByRole("region", { name: "Cifras del periodo" });
    expect(within(figures).getByText("1:00 p. m.")).toBeInTheDocument();
  });

  function twoSlots() {
    a.capacitySlotsAction.mockResolvedValue({
      ok: true,
      data: {
        date: TODAY,
        closed: false,
        first_fit: "13:00",
        slots: [
          { time: "13:00", shift: "Comida", fits: true, left: 30, why: null },
          { time: "20:30", shift: "Cena", fits: true, left: 12, why: null },
        ],
      },
    });
  }

  it("24 h: the booking dialog's chips and their names say «13:00» and «20:30»", async () => {
    twoSlots();
    renderView(capacity("24h"));
    await userEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    const chip = await within(dialog).findByRole("button", { name: /^13:00, / });
    expect(chip).toHaveTextContent("13:00");
    expect(within(dialog).getByRole("button", { name: /^20:30, / })).toBeInTheDocument();
  });

  it("24 h: the waitlist tab of Aforo says «Hoy · 13:00»", () => {
    renderView(capacity("24h"), { url: { tab: "waitlist" } });
    expect(within(screen.getByRole("table")).getByText("Hoy · 13:00")).toBeInTheDocument();
  });

  it("12 h: the booking dialog's chips and their names say «1:00 p. m.» and «8:30 p. m.»", async () => {
    twoSlots();
    renderView(capacity("12h"));
    await userEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    const chip = await within(dialog).findByRole("button", { name: /^1:00 p\. m\., / });
    expect(chip).toHaveTextContent("1:00 p. m.");
    expect(within(dialog).getByRole("button", { name: /^8:30 p\. m\., / })).toBeInTheDocument();
  });

  it("12 h: the waitlist tab of Aforo says the hour wanted in the business's format", () => {
    renderView(capacity("12h"), { url: { tab: "waitlist" } });
    expect(within(screen.getByRole("table")).getByText("Hoy · 1:00 p. m.")).toBeInTheDocument();
  });
});

// ── Servicios ──────────────────────────────────────────────────────────

function services(clock: ClockFormat, o: Partial<ReservasData> = {}): ReservasData {
  return {
    settings: servicesSettings({ clock }),
    staff: [staff()],
    services: [service(), service({ id: BARBA, name: "Barba", duration_minutes: 30 })],
    bookings: {
      items: [booking({ local: { date: TODAY, start: "13:00", end: "13:45" }, starts_at: "2026-10-22T16:00:00Z", ends_at: "2026-10-22T16:45:00Z" })],
      closed_days: [],
      truncated: false,
    },
    occupancy: null,
    blocks: null,
    waitlist: {
      enabled: true,
      items: [
        waitlistEntry({
          contact: { name: "Inés Rubio", phone: "+56944445555" },
          service: { id: CORTE, name: "Corte y barba", duration_minutes: 45 },
          booking_id: "00000000-0000-4000-8000-0000000000c2",
          booking_local: { date: "2026-10-23", start: "13:00", end: "13:45" },
          desired: { date: null, time: null, until: null },
        }),
        waitlistEntry({
          contact: { name: "Luis Mena", phone: "+56955556666" },
          service: { id: CORTE, name: "Corte y barba", duration_minutes: 45 },
          booking_id: "00000000-0000-4000-8000-0000000000c3",
          booking_local: { date: "2026-10-29", start: "12:00", end: "12:45" },
          desired: { date: null, time: null, until: null },
        }),
      ],
    },
    offers: { running: [offer()], recent: [] },
    ...o,
  };
}

const ev = (kind: BookingEvent["kind"], data: Record<string, unknown>, at = "2026-10-22T12:00:00Z"): BookingEvent => ({
  kind,
  at,
  actor: { kind: "system", name: null },
  data,
});

async function openDetail(d: ReservasData, events: BookingEvent[]) {
  a.bookingDetailAction.mockResolvedValue({
    ok: true,
    data: detail({ ...d.bookings!.items[0]!, allowed: [], clash: { source: "google", local: { start: "13:30", end: "14:30" } }, events }),
  });
  renderView(d, { url: { view: "list" } });
  const listed = screen.getByRole("button", { name: /Ana Pérez/ });
  await userEvent.click(listed);
  return { listed, sheet: await screen.findByRole("dialog", { name: "Reserva de Ana Pérez" }) };
}

describe("Servicios · the list and a booking's panel", () => {
  it("12 h: the list's hour, the panel's when and the Google clash, and the history with the two notices", async () => {
    const { listed, sheet } = await openDetail(services("12h"), [
      ev("moved", { from: { date: TODAY, start: "11:00" }, to: { date: TODAY, start: "13:00" } }, "2026-10-22T10:00:00Z"),
      ev("notice_skipped", { notice: 1, why: "booked_after" }, "2026-10-22T11:00:00Z"),
      ev("reminder_sent", { kind: "reminder", via: "template", notice: 2 }, "2026-10-22T12:00:00Z"),
    ]);
    expect(listed).toHaveTextContent("1:00 p. m.");
    expect(await within(sheet).findByText("Hoy · 1:00 p. m. – 1:45 p. m.")).toBeInTheDocument();
    expect(within(sheet).getByRole("note")).toHaveTextContent("(1:30 p. m. – 2:30 p. m.)");
    // «a la» with the 1, and the hour's period ends the sentence: never «p. m..».
    expect(within(sheet).getByText("Movida por Auphere: de hoy a las 11:00 a. m. a hoy a la 1:00 p. m.")).toBeInTheDocument();
    const skipped = within(sheet).getByText("Primer aviso no enviado: la reserva se hizo o se movió después");
    // A decision, not a failure: not painted as one.
    expect(skipped.closest("li")).not.toHaveClass("text-destructive");
    expect(within(sheet).getByText("Segundo aviso enviado")).toBeInTheDocument();
  });

  it("24 h: «13:00 – 13:45», «(13:30 – 14:30)» and «a las 13:00»", async () => {
    const { sheet } = await openDetail(services("24h"), [ev("moved", { from: { date: TODAY, start: "11:00" }, to: { date: TODAY, start: "13:00" } })]);
    expect(await within(sheet).findByText("Hoy · 13:00 – 13:45")).toBeInTheDocument();
    expect(within(sheet).getByRole("note")).toHaveTextContent("(13:30 – 14:30)");
    expect(within(sheet).getByText("Movida por Auphere: de hoy a las 11:00 a hoy a las 13:00.")).toBeInTheDocument();
  });

  it("24 h: the list says «13:00»", () => {
    renderView(services("24h"), { url: { view: "list" } });
    expect(screen.getByRole("button", { name: /Ana Pérez/ })).toHaveTextContent("13:00");
  });
});

describe("Servicios · the waitlist", () => {
  it("12 h: which booking each one wants to move up, «a la» with the 1, and the offered slot", () => {
    renderView(services("12h"), { url: { tab: "waitlist" } });
    const people = screen.getByRole("region", { name: "Personas en la lista" });
    expect(within(people).getByText("Adelantar su reserva de mañana a la 1:00 p. m.")).toBeInTheDocument();
    expect(within(people).getByText("Adelantar su reserva del jueves 29 a las 12:00 p. m.")).toBeInTheDocument();
    const offers = screen.getByRole("region", { name: "Huecos ofrecidos" });
    expect(within(offers).getByText("Hoy · 5:30 p. m. – 6:15 p. m.")).toBeInTheDocument();
  });

  it("24 h: «a las 13:00», «17:30 – 18:15»", () => {
    renderView(services("24h"), { url: { tab: "waitlist" } });
    const people = screen.getByRole("region", { name: "Personas en la lista" });
    expect(within(people).getByText("Adelantar su reserva de mañana a las 13:00")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Huecos ofrecidos" })).getByText("Hoy · 17:30 – 18:15")).toBeInTheDocument();
  });
});

describe("Servicios · the grid's free cells say «a la» with the 1", () => {
  it("12 h: «Reservar a la 1:30 p. m. con Lucía»", async () => {
    // Tomorrow: today's 1:30 p. m. has already gone by (it is 4:40 p. m. in Santiago).
    renderView(services("12h", { bookings: { items: [], closed_days: [], truncated: false } }), { url: { date: "2026-10-23" } });
    const lucia = within(screen.getByRole("region", { name: /Agenda del viernes/ })).getByRole("group", { name: "Lucía" });
    expect(within(lucia).getByRole("button", { name: "Reservar a la 1:30 p. m. con Lucía" })).toBeInTheDocument();
    expect(within(lucia).getByRole("button", { name: "Reservar a las 5:00 p. m. con Lucía" })).toBeInTheDocument();
  });

  it("24 h: «Reservar a las 13:30 con Lucía»", () => {
    renderView(services("24h", { bookings: { items: [], closed_days: [], truncated: false } }), { url: { date: "2026-10-23" } });
    const lucia = within(screen.getByRole("region", { name: /Agenda del viernes/ })).getByRole("group", { name: "Lucía" });
    expect(within(lucia).getByRole("button", { name: "Reservar a las 13:30 con Lucía" })).toBeInTheDocument();
  });
});

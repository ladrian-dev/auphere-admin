import { fireEvent, render, screen } from "@testing-library/react-native";
import { StyleSheet } from "react-native";

import { t as translate, type T } from "@/i18n/t";

import { capacityConfig, corte, marcos, res, servicesConfig } from "../test/reservas-fixtures";

const { WeekServices, WeekHeat } = require("@/features/reservas/week") as typeof import("@/features/reservas/week");
const { MonthGrid } = require("@/features/reservas/month") as typeof import("@/features/reservas/month");

/**
 * Spec 044, Requisito 3: the week and the month in each mode.
 */
const t: T = (k, v) => translate("es", k, v);
const noop = () => undefined;

describe("Servicios · week (R3.1)", () => {
  const items = [
    res({ id: "a", date: "2026-10-20", start: 600, end: 630, service: corte, pro: marcos }),
    res({ id: "b", date: "2026-10-20", start: 660, end: 690, service: corte, pro: marcos, state: "cancelled" }),
    res({ id: "c", date: "2026-10-22", start: 600, end: 630, service: corte, pro: marcos }),
  ];

  // Spec 069 (R13.5, design §4.6) amends 044 R3.1: a row per day with its count and how full it is; the row leads to the day.
  it("a row per day with its count and its occupancy, «Cerrado» on Sunday, and it takes you to that day", async () => {
    const onDay = jest.fn();
    const days = [{ date: "2026-10-20", pct: 25, closed: false }];
    await render(<WeekServices config={servicesConfig} items={items} days={days} from="2026-10-19" today="2026-10-22" onDay={onDay} t={t} locale="es" />);
    expect(screen.getByLabelText("Martes, 20 de octubre: 1 reserva, 25 % ocupado")).toBeTruthy();
    expect(screen.getByLabelText("Domingo, 25 de octubre: cerrado")).toBeTruthy();
    await fireEvent.press(screen.getByLabelText("Jueves, 22 de octubre: 1 reserva, 0 % ocupado"));
    expect(onDay).toHaveBeenCalledWith("2026-10-22");
  });
});

describe("Aforo · week (R3.2)", () => {
  const slots = ["2026-10-19", "2026-10-20"].flatMap((date) =>
    [780, 810].map((time) => ({ date, time, inside: time === 810 ? 60 : 10, capacity: 64, blocked: date === "2026-10-20" && time === 780 ? "Evento" : null, closed: false })),
  );

  it("is a heat map: each cell says its people, blocked ones say so, and a cell takes you to its day and slot", async () => {
    const onCell = jest.fn();
    await render(<WeekHeat config={capacityConfig} slots={slots} from="2026-10-19" onCell={onCell} t={t} locale="es" />);
    expect(screen.getByText("Comensales dentro a cada hora. Toca una celda para ver sus reservas. Rayado: bloqueado.")).toBeTruthy();
    expect(screen.getByLabelText("Martes, 20 de octubre a las 13:00: bloqueado")).toBeTruthy();
    await fireEvent.press(screen.getByLabelText("Lunes, 19 de octubre a las 13:30: 60 de 64 dentro"));
    expect(onCell).toHaveBeenCalledWith("2026-10-19", 810);
  });

  it("a full slot is light on accentDeep, 5:1 — on primaryDeep it was 4.2 (gate review)", async () => {
    const lightPalette = (require("@/theme/tokens.gen") as typeof import("@/theme/tokens.gen")).tokens.light;
    const full = [{ date: "2026-10-19", time: 780, inside: 64, capacity: 64, blocked: null, closed: false }];
    await render(<WeekHeat config={capacityConfig} slots={full} from="2026-10-19" onCell={noop} t={t} locale="es" />);
    const cell = screen.getByLabelText("Lunes, 19 de octubre a las 13:00: 64 de 64 dentro");
    expect(StyleSheet.flatten(cell.props.style).backgroundColor).toBe(lightPalette.accentDeep);
  });

  it("a closed day of the month is not in the faint ink (gate review)", async () => {
    const lightPalette = (require("@/theme/tokens.gen") as typeof import("@/theme/tokens.gen")).tokens.light;
    await render(<MonthGrid month="2026-10-15" days={[{ date: "2026-10-04", pct: null, closed: true }]} today="2026-10-22" onDay={noop} t={t} locale="es" />);
    expect(StyleSheet.flatten(screen.getByText("4").props.style).color).not.toBe(lightPalette.subtle);
  });

  it("with large text, an hour of the header shrinks to fit its column instead of breaking «13:0 / 0» (first iOS pass)", async () => {
    await render(<WeekHeat config={capacityConfig} slots={slots} from="2026-10-19" onCell={noop} t={t} locale="es" />);
    expect(screen.getByText("13:00").props).toMatchObject({ numberOfLines: 1, adjustsFontSizeToFit: true });
  });
});

describe("the period switch (first iOS pass)", () => {
  it("with large text, a period shrinks to fit instead of breaking «Seman / a»", async () => {
    const { Segmented } = require("@/ui/bits") as typeof import("@/ui/bits");
    await render(<Segmented label="Periodo" value="week" onChange={noop} options={[{ value: "day", label: "Día" }, { value: "week", label: "Semana" }, { value: "month", label: "Mes" }]} />);
    expect(screen.getByText("Semana").props).toMatchObject({ numberOfLines: 1, adjustsFontSizeToFit: true });
  });
});

describe("the month (R3.3)", () => {
  const days = [
    { date: "2026-10-01", pct: 40, closed: false },
    { date: "2026-10-04", pct: null, closed: true },
    { date: "2026-10-22", pct: 72, closed: false },
  ];

  // Spec 069 (R13.5, design §4.7) amends 044 R3.3: a dot per booking, not a %; «Cerrado» stays.
  it("starts on Monday, says each day's bookings or «Cerrado», and a day takes you to it", async () => {
    const onDay = jest.fn();
    await render(<MonthGrid month="2026-10-15" days={days} counts={{ "2026-10-22": 2, "2026-10-01": 1 }} today="2026-10-22" onDay={onDay} t={t} locale="es" />);
    // The weekday letters are for the eye; each day says its whole name to the screen reader.
    expect(screen.getAllByText("L", { includeHiddenElements: true })).toHaveLength(1);
    expect(screen.getByLabelText("Domingo, 4 de octubre: cerrado")).toBeTruthy();
    expect(screen.getByLabelText("Jueves, 1 de octubre, 1 reserva")).toBeTruthy();
    expect(screen.getByLabelText("Viernes, 2 de octubre, sin reservas")).toBeTruthy();
    expect(screen.getByText("Cada punto es una reserva. Toca un día para verlo.")).toBeTruthy();
    await fireEvent.press(screen.getByLabelText("Jueves, 22 de octubre, 2 reservas"));
    expect(onDay).toHaveBeenCalledWith("2026-10-22");
  });

  it("only today is in ink — never the same day number of another month (owner, 2026-12-01)", async () => {
    const { tokens } = require("@/theme/tokens.gen") as typeof import("@/theme/tokens.gen");
    // Looking at November with today on 1 December: no day of November is marked.
    await render(<MonthGrid month="2026-11-01" days={[]} today="2026-12-01" onDay={jest.fn()} t={t} locale="es" />);
    const one = screen.getByLabelText("Domingo, 1 de noviembre, sin reservas");
    expect(StyleSheet.flatten(one.props.style).backgroundColor).not.toBe(tokens.light.selection);
    expect(one.props.accessibilityState).toMatchObject({ selected: false });
    // In December, 1 December is the one in ink.
    await render(<MonthGrid month="2026-12-01" days={[]} today="2026-12-01" onDay={jest.fn()} t={t} locale="es" />);
    const today = screen.getByLabelText("Martes, 1 de diciembre, sin reservas");
    expect(StyleSheet.flatten(today.props.style).backgroundColor).toBe(tokens.light.selection);
  });

  it("«Cerrado» shrinks to fit a seventh of the phone instead of becoming «Cerra…» (first iOS pass)", async () => {
    await render(<MonthGrid month="2026-10-15" days={days} today="2026-10-22" onDay={jest.fn()} t={t} locale="es" />);
    const closed = screen.getByText("Cerrado", { includeHiddenElements: true });
    expect(closed.props).toMatchObject({ numberOfLines: 1, adjustsFontSizeToFit: true });
  });
});

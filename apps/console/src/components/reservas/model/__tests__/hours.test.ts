import { describe, expect, it } from "vitest";

import { draftFromHours } from "@/components/business/sections/hours-model";

import { changedDays, dayValid, emptyWeek, hoursPatch, rangesLabel, reviewDays, sameWeek, scheduleValid, timeChoices, timeOptions, weekInvalidDays } from "../hours";
import { fichaHours, weekHours } from "./fixtures";

/** Spec 043 (T025): the hours editors validate as the API does, before saving. */
describe("hours", () => {
  it("offers the half hours of the day", () => {
    const opts = timeOptions();
    expect(opts[0]).toBe("05:00");
    expect(opts[opts.length - 1]).toBe("23:30");
    expect(opts).toContain("13:30");
  });

  it("a day has up to two ranges, in order, each closing after it opens", () => {
    expect(dayValid([])).toBe(true);
    expect(dayValid([{ from: "09:00", to: "14:00" }, { from: "15:00", to: "19:00" }])).toBe(true);
    expect(dayValid([{ from: "14:00", to: "09:00" }])).toBe(false);
    expect(dayValid([{ from: "09:00", to: "14:00" }, { from: "13:00", to: "19:00" }])).toBe(false);
    expect(weekInvalidDays({ ...emptyWeek(), friday: [{ from: "10:00", to: "10:00" }] })).toEqual(["friday"]);
  });

  it("reads the ranges and compares weeks", () => {
    expect(rangesLabel([{ from: "09:00", to: "14:00" }, { from: "15:00", to: "19:00" }])).toBe("09:00 – 14:00 · 15:00 – 19:00");
    expect(rangesLabel([])).toBeNull();
    expect(sameWeek(weekHours(), weekHours())).toBe(true);
    expect(sameWeek(weekHours(), weekHours({ sunday: [{ from: "10:00", to: "12:00" }] }))).toBe(false);
  });

  it("booking hours of Aforo: shifts apart, a step that divides them", () => {
    const ok = { model: "shifts" as const, step_minutes: 30, shifts: [{ name: "Comida", from: "13:00", to: "15:00" }, { name: "Cena", from: "20:00", to: "22:00" }] };
    expect(scheduleValid(ok)).toBe(true);
    expect(scheduleValid({ ...ok, step_minutes: 45 })).toBe(false);
    expect(scheduleValid({ ...ok, step_minutes: 90 })).toBe(false);
    expect(scheduleValid({ ...ok, shifts: [{ name: "A", from: "13:00", to: "15:00" }, { name: "B", from: "14:00", to: "16:00" }] })).toBe(false);
    expect(scheduleValid({ ...ok, shifts: [] })).toBe(false);
    expect(scheduleValid({ ...ok, shifts: [{ name: " ", from: "13:00", to: "15:00" }] })).toBe(false);
    expect(scheduleValid({ model: "slots", step_minutes: 60, from: "12:00", to: "23:00" })).toBe(true);
    expect(scheduleValid({ model: "slots", step_minutes: 120, from: "12:00", to: "23:00" })).toBe(false);
  });
});

/**
 * Spec 056 (5.1, 5.3, 5.5): Reservas edits the ficha's week. Only the days that
 * changed travel, and a stored time off the 5-minute step is shown as it is,
 * marked «Revísalo».
 */
describe("the ficha's week from Reservas", () => {
  const shift = (open: string, close: string) => ({ open, close, overnight: false });

  it("changedDays: the days whose shifts differ, by opening and closing", () => {
    const original = fichaHours();
    const draft = draftFromHours(original);
    expect(changedDays(original, draft)).toEqual([]);
    draft.days.tue = [{ key: "x", open: "10:00", close: "18:00" }];
    draft.days.sun = [{ key: "y", open: "10:00", close: "14:00" }];
    expect(changedDays(original, draft)).toEqual(["tue", "sun"]);
    // The same shifts written again (new keys) are not a change.
    draft.days.tue = original.days.tue.map((s, i) => ({ key: `k${i}`, open: s.open, close: s.close }));
    expect(changedDays(original, draft)).toEqual(["sun"]);
  });

  it("hoursPatch: only the changed days, with the revision that was read", () => {
    const original = fichaHours({ revision: 7 });
    const draft = draftFromHours(original);
    draft.days.wed = [];
    expect(hoursPatch(original, draft)).toEqual({ revision: 7, days: { wed: [] } });
  });

  it("«Revísalo»: a day with a time that is not on the 5-minute step", () => {
    const days = { ...fichaHours().days, mon: [shift("09:07", "14:00")], thu: [shift("22:00", "02:03")] };
    expect(reviewDays({ days })).toEqual(["mon", "thu"]);
    expect(reviewDays(fichaHours())).toEqual([]);
    expect(reviewDays({ days: { ...fichaHours().days, fri: [shift("00:00", "24:00")] } })).toEqual([]);
  });
});

/** Spec 091 (T029): the from–to dropdowns keep `HH:MM` as their value and say it in the business's format. */
describe("the choices of a from–to", () => {
  it("in 12 h, the label is «3:00 p. m.» and the value «15:00»", () => {
    const choices = timeChoices({ clock: "12h", language: "es" });
    expect(choices.map((c) => c.value)).toEqual(timeOptions());
    expect(choices.find((c) => c.value === "15:00")?.label).toBe("3:00 p. m.");
    expect(choices[0]).toEqual({ value: "05:00", label: "5:00 a. m." });
    expect(timeChoices({ clock: "12h", language: "en" }, 60, 12 * 60, 13 * 60)).toEqual([
      { value: "12:00", label: "12:00 PM" },
      { value: "13:00", label: "1:00 PM" },
    ]);
  });

  it("in 24 h, label and value are the same", () => {
    const choices = timeChoices({ clock: "24h", language: "es" }, 15, 0, 23 * 60 + 45);
    expect(choices.every((c) => c.label === c.value)).toBe(true);
    expect(choices[0]).toEqual({ value: "00:00", label: "00:00" });
  });

  it("a saved value off the list is kept in its place, also with its label", () => {
    const choices = timeChoices({ clock: "12h", language: "es" }, 30, 9 * 60, 10 * 60, "09:10");
    expect(choices).toEqual([
      { value: "09:00", label: "9:00 a. m." },
      { value: "09:10", label: "9:10 a. m." },
      { value: "09:30", label: "9:30 a. m." },
      { value: "10:00", label: "10:00 a. m." },
    ]);
  });
});

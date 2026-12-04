import { afterAll, beforeAll, describe, expect, it } from "vitest";

import {
  daySaid,
  parseTimeSaid,
  rangeSaid,
  timeSaid,
  wallTime,
  whenSaid,
  type ClockFormat,
  type ClockLanguage,
} from "../clock";
import vectors from "../clock-vectors.json";

/**
 * Spec 091, T004 — cómo se dice una hora (contracts/clock.md). Los mismos
 * vectores que pytest (`apps/api/tests/unit/test_091_clock.py`) y la app: si
 * Python y TS se separan, uno de los tres se pone en rojo.
 */
type Vector = {
  fn: "time_said" | "range_said" | "day_said" | "when_said" | "parse_time_said";
  clock: ClockFormat | null;
  language: ClockLanguage | null;
  zone?: string;
  args: (string | number)[];
  now?: string;
  out: string | null;
};

const VECTORS = vectors as unknown as Vector[];

function run(v: Vector): string | null {
  const clock = v.clock ?? "24h";
  const language = v.language ?? "es";
  const timeZone = v.zone ?? "UTC";
  switch (v.fn) {
    case "time_said":
      return timeSaid(Number(v.args[0]), Number(v.args[1]), { clock, language });
    case "range_said":
      return rangeSaid(String(v.args[0]), String(v.args[1]), { clock, language });
    case "day_said":
      return daySaid(String(v.args[0]), String(v.now), { language, timeZone });
    case "when_said":
      return whenSaid(String(v.args[0]), String(v.now), { clock, language, timeZone });
    case "parse_time_said":
      return parseTimeSaid(String(v.args[0]));
  }
}

const label = (v: Vector) => `${v.fn} ${v.clock ?? "-"} ${v.language ?? "-"} ${JSON.stringify(v.args)} ${v.now ?? ""}`;

describe("los vectores compartidos", () => {
  it("cubren todas las funciones del contrato", () => {
    expect(new Set(VECTORS.map((v) => v.fn))).toEqual(new Set(["time_said", "range_said", "day_said", "when_said", "parse_time_said"]));
  });

  it.each(VECTORS.map((v) => [label(v), v] as const))("%s", (_name, v) => {
    expect(run(v)).toBe(v.out);
  });

  it("ninguna salida lleva espacios estrechos ni de no separación", () => {
    const outs = VECTORS.filter((v) => v.fn !== "parse_time_said" && typeof v.out === "string").map((v) => v.out as string);
    expect(outs.length).toBeGreaterThan(0);
    for (const out of outs) {
      expect(out).not.toMatch(/[\u00a0\u202f]/);
      expect(out).toMatch(/^\S+( \S+)*$/);
    }
  });
});

describe("lo que se escribe se vuelve a leer", () => {
  it.each([
    ["12h", "es"],
    ["12h", "en"],
    ["24h", "es"],
  ] as const)("%s %s", (clock, language) => {
    for (let hh = 0; hh < 24; hh += 1) {
      for (let mm = 0; mm < 60; mm += 1) {
        const said = timeSaid(hh, mm, { clock, language });
        expect(parseTimeSaid(said)).toBe(`${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`);
      }
    }
  });
});

describe("lo que no es una hora", () => {
  it("rechaza horas fuera de rango y rangos mal escritos", () => {
    for (const [hh, mm] of [
      [25, 0],
      [24, 1],
      [-1, 0],
      [12, 60],
      [3.5, 0],
    ] as const) {
      expect(() => timeSaid(hh, mm, { clock: "24h", language: "es" })).toThrow(RangeError);
    }
    for (const [a, b] of [
      ["9:00", "17:30"],
      ["09:00", "25:00"],
      ["0900", "17:30"],
    ] as const) {
      expect(() => rangeSaid(a, b, { clock: "24h", language: "es" })).toThrow(RangeError);
    }
  });

  it("rechaza un instante que no se puede leer o que no dice su desfase", () => {
    const style = { clock: "24h", language: "es", timeZone: "UTC" } as const;
    for (const at of ["no es una fecha", "2026-12-04T15:00:00", "2026-12-04"]) {
      expect(() => whenSaid(at, "2026-12-04T08:00:00Z", style), at).toThrow(RangeError);
    }
    expect(whenSaid("2026-12-04T15:00:00-04:00", "2026-12-04T08:00:00Z", style)).toBe("hoy a las 19:00");
    expect(whenSaid(Date.parse("2026-12-04T15:00:00Z"), new Date("2026-12-04T08:00:00Z"), style)).toBe("hoy a las 15:00");
  });
});

// La zona del proceso no cuenta: con TZ=UTC (el servidor) y con TZ=Europe/Madrid
// (un navegador en España) salen los mismos bytes, porque todo se pasa a la
// zona del negocio con Intl y nunca con los métodos locales de Date.
describe.each(["UTC", "Europe/Madrid"])("con TZ=%s", (tz) => {
  const before = process.env.TZ;
  beforeAll(() => {
    process.env.TZ = tz;
  });
  afterAll(() => {
    if (before === undefined) delete process.env.TZ;
    else process.env.TZ = before;
  });

  it("el proceso está de verdad en esa zona", () => {
    expect(new Date("2026-12-04T15:00:00Z").getHours()).toBe(tz === "UTC" ? 15 : 16);
  });

  it("wallTime da la hora local del negocio", () => {
    expect(wallTime(new Date("2026-12-04T15:00:00Z"), "America/Caracas")).toEqual({
      year: 2026,
      month: 12,
      day: 4,
      hour: 11,
      minute: 0,
      weekday: 4,
    });
    expect(wallTime("2026-12-04T00:05:00Z", "America/Caracas")).toEqual({
      year: 2026,
      month: 12,
      day: 3,
      hour: 20,
      minute: 5,
      weekday: 3,
    });
    // El salto de hora de Madrid: a las 01:00 UTC del 29 de marzo pasan a ser las 03:00.
    expect(wallTime("2026-03-29T01:30:00Z", "Europe/Madrid")).toEqual({
      year: 2026,
      month: 3,
      day: 29,
      hour: 3,
      minute: 30,
      weekday: 6,
    });
    expect(wallTime("2026-12-04T23:00:00Z", "Europe/Madrid")).toMatchObject({ day: 5, hour: 0, minute: 0 });
  });

  it("una zona inválida cae en UTC", () => {
    expect(wallTime("2026-12-04T15:00:00Z", "Mars/Olympus_Mons")).toMatchObject({ day: 4, hour: 15, minute: 0 });
  });

  it("los vectores dan lo mismo", () => {
    for (const v of VECTORS) expect(run(v), label(v)).toBe(v.out);
  });
});

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { daySaid, parseTimeSaid, rangeSaid, timeSaid, whenSaid, type ClockFormat, type ClockLanguage } from "../src/lib/clock.gen";

/**
 * Spec 091 (T008, R1.4): la app dice las horas con el mismo código que la
 * consola (`clock.gen.ts`, copiado de `@nexus/ui` por `pnpm gen`) y lo
 * comprueba contra los mismos vectores que pytest y vitest. El JSON se lee del
 * paquete compartido, no se copia: es la única fuente de casos.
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

const VECTORS: Vector[] = JSON.parse(
  readFileSync(join(__dirname, "../../../packages/ui/src/lib/clock-vectors.json"), "utf8"),
) as Vector[];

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

describe("clock.gen: los vectores compartidos", () => {
  it("cubren todas las funciones del contrato", () => {
    expect(new Set(VECTORS.map((v) => v.fn))).toEqual(new Set(["time_said", "range_said", "day_said", "when_said", "parse_time_said"]));
  });

  it.each(VECTORS.map((v) => [label(v), v] as const))("%s", (_name, v) => {
    expect(run(v)).toBe(v.out);
  });

  it.each([
    ["12h", "es"],
    ["12h", "en"],
    ["24h", "es"],
  ] as const)("lo que dice en %s %s se vuelve a leer", (clock, language) => {
    for (let hh = 0; hh < 24; hh += 1) {
      for (let mm = 0; mm < 60; mm += 1) {
        const said = timeSaid(hh, mm, { clock, language });
        expect(parseTimeSaid(said)).toBe(`${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`);
      }
    }
  });
});

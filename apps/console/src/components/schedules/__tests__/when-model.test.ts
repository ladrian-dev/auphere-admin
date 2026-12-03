import { describe, expect, it } from "vitest";

import { atTheBusiness, hhmm, hhmmLabel } from "../when-model";

/**
 * Spec 091 (T029; requisito 1.4): una rutina corre a la hora del negocio, y
 * esa hora se lee en su formato (`clock`, de la API), no en el del navegador
 * ni en el que `Intl` elija por idioma.
 */
describe("el cuándo de una rutina en el formato del negocio", () => {
  // Las 21:00 del 3 de diciembre en Caracas son ya el 4 en UTC.
  const AT = "2026-12-04T01:00:00Z";

  it("en 12 h, «9:00 p. m.» en el día de Caracas", () => {
    const es = atTheBusiness(AT, "America/Caracas", "es", "12h");
    expect(es).toMatch(/^3 dic\.? 2026, 9:00 p\. m\.$/);
    expect(atTheBusiness(AT, "America/Caracas", "en", "12h")).toBe("Dec 3, 2026, 9:00 PM");
  });

  it("en 24 h, «21:00», también en inglés", () => {
    expect(atTheBusiness(AT, "America/Caracas", "es", "24h")).toMatch(/^3 dic\.? 2026, 21:00$/);
    expect(atTheBusiness(AT, "America/Caracas", "en", "24h")).toBe("Dec 3, 2026, 21:00");
    // Una mañana en 24 h lleva su cero, como el resto de la plataforma.
    expect(atTheBusiness("2026-12-03T13:05:00Z", "America/Caracas", "es", "24h")).toMatch(/, 09:05$/);
  });

  it("una zona que no existe no tumba la pantalla: UTC", () => {
    expect(atTheBusiness(AT, "Not/AZone", "es", "24h")).toMatch(/^4 dic\.? 2026, 01:00$/);
  });

  it("la hora guardada (`09:00:00`) se lee en el formato del negocio; el valor sigue siendo `09:00`", () => {
    expect(hhmm("09:00:00")).toBe("09:00");
    expect(hhmmLabel("21:30:00", "es", "12h")).toBe("9:30 p. m.");
    expect(hhmmLabel("21:30:00", "en", "12h")).toBe("9:30 PM");
    expect(hhmmLabel("09:00:00", "es", "24h")).toBe("09:00");
  });

  it("sin `clock` (una API de antes de la 091), 24 h, como se leía", () => {
    expect(hhmmLabel("21:30:00", "es", undefined as never)).toBe("21:30");
    expect(atTheBusiness(AT, "America/Caracas", "es", undefined as never)).toMatch(/, 21:00$/);
  });
});

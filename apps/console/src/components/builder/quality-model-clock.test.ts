import { describe, expect, it } from "vitest";

import { simTimeLabel, simTimeShort, wallTime } from "./quality-model";

/**
 * Spec 091 (T029; requisito 1.4): la hora simulada del Playground se lee en el
 * formato del negocio (`session.clock`), no con un `hourCycle: "h23"` fijo ni
 * con el que `Intl` elija por idioma. Vive junto al modelo porque
 * `builder/__tests__/` es de otra tarea de la 091.
 */
const NOW = "2026-10-27T15:20:00+01:00";

describe("la hora simulada en el formato del negocio", () => {
  it("en 12 h", () => {
    expect(simTimeLabel(NOW, "Europe/Madrid", "es", "12h")).toMatch(/^mar,? 27 oct\.?, 3:20 p\. m\.$/);
    expect(simTimeLabel(NOW, "Europe/Madrid", "en", "12h")).toBe("Tue, Oct 27, 3:20 PM");
    expect(simTimeShort(NOW, "Europe/Madrid", "es", "12h")).toBe("Mar 3:20 p. m.");
    expect(simTimeShort(NOW, "Europe/Madrid", "en", "12h")).toBe("Tue 3:20 PM");
  });

  it("en 24 h, también en inglés", () => {
    expect(simTimeLabel(NOW, "Europe/Madrid", "es", "24h")).toMatch(/^mar,? 27 oct\.?, 15:20$/);
    expect(simTimeLabel(NOW, "Europe/Madrid", "en", "24h")).toBe("Tue, Oct 27, 15:20");
    expect(simTimeShort(NOW, "Europe/Madrid", "en", "24h")).toBe("Tue 15:20");
    expect(simTimeShort("2026-10-27T09:05:00+01:00", "Europe/Madrid", "es", "24h")).toBe("Mar 09:05");
  });

  it("en la zona del negocio, aunque la hora llegue en UTC", () => {
    expect(simTimeShort("2026-10-27T14:20:00Z", "Europe/Madrid", "es", "12h")).toBe("Mar 3:20 p. m.");
  });

  it("el campo de la hora sigue en su hora de pared de 24 h, sea cual sea el formato", () => {
    expect(wallTime(NOW, "Europe/Madrid")).toBe("2026-10-27T15:20");
  });

  it("una hora ilegible se enseña tal cual", () => {
    expect(simTimeShort("ayer", "Europe/Madrid", "es", "12h")).toBe("ayer");
    expect(simTimeLabel("ayer", "Europe/Madrid", "es", "12h")).toBe("ayer");
  });

  it("sin `clock` de la sesión (también `null`), 24 h, como se leía", () => {
    expect(simTimeShort("2026-10-27T14:20:00Z", "Europe/Madrid", "es", null as never)).toBe("Mar 15:20");
  });
});

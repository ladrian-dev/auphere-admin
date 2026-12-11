import { describe, expect, it } from "vitest";

import { metaRefusal } from "../meta-refusal";

// Bug mensaje-del-servidor-en-pantalla (2026-12-09): the API words Meta's
// refusal of a template for the partner, and that reason is shown; nothing
// else in `message` is.
describe("metaRefusal", () => {
  it.each([
    "Meta rechazó la creación de la plantilla: nombre en uso. (code 100)",
    "Meta rechazó el borrado de la plantilla: la plantilla no existe.",
  ])("shows Meta's reason as the API words it: %s", (message) => {
    expect(metaRefusal({ code: null, message })).toBe(message);
  });

  it("is not a way round for anything else", () => {
    expect(metaRefusal({ code: null, message: "Unknown agent" })).toBeNull();
    expect(metaRefusal({ code: "system_variables", message: "Meta rechazó algo" })).toBeNull();
  });
});

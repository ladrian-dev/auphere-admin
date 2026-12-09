import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Checkbox } from "../checkbox";
import { Input } from "../input";
import { NativeSelect } from "../native-select";
import { Switch } from "../switch";
import { Textarea } from "../textarea";
import { TimeField } from "../time-field";

/**
 * The system's focus ring (tokens.css: 2 px of `--ring`, 2 px out, ≥ 3:1) is
 * never removed by a component. `Input` had `outline-none`, so every field kept
 * only a 30 % halo and `TimeField` had to put the ring back (spec 091).
 */
describe("Input keeps the focus ring", () => {
  it("does not remove the outline, and draws the system's", () => {
    render(<Input aria-label="Nombre" />);
    const cls = screen.getByLabelText("Nombre").className;
    expect(cls).not.toMatch(/(^|\s)outline-none(\s|$)/);
    expect(cls).toContain("focus-visible:outline-2");
    expect(cls).toContain("focus-visible:outline-ring");
  });

  it("TimeField gets it from Input, without a ring of its own", () => {
    render(<TimeField step={30} label="Abre" value="09:00" onValueChange={() => {}} clock="24h" language="es" />);
    const cls = screen.getByLabelText("Abre").className;
    expect(cls).toContain("focus-visible:outline-2");
    expect(cls).not.toContain("outline-solid");
  });
});

describe("Textarea and NativeSelect keep it too", () => {
  it.each([
    ["Textarea", () => <Textarea aria-label="Nota" />, "Nota"],
    [
      "NativeSelect",
      () => (
        <NativeSelect aria-label="Hora">
          <option value="9">9</option>
        </NativeSelect>
      ),
      "Hora",
    ],
  ])("%s does not remove the outline", (_name, ui, label) => {
    render(ui());
    const cls = screen.getByLabelText(label).className;
    expect(cls).not.toMatch(/(^|\s)outline-none(\s|$)/);
    expect(cls).toContain("focus-visible:outline-2");
    expect(cls).toContain("focus-visible:outline-ring");
  });
});

describe("Switch and Checkbox keep it too", () => {
  // `outline-none` sets Tailwind's `--tw-outline-style` to `none`, and
  // `focus-visible:outline-2` draws with that variable: together they drew
  // nothing, and the switches of Reservas (Ajustes, «Editar a …») took the
  // focus without a ring (bug `puertas-ui-lite-y-panel`).
  it("does not remove the outline, and draws the system's", () => {
    render(<Switch aria-label="Acepta reservas" />);
    const cls = screen.getByRole("switch", { name: "Acepta reservas" }).className;
    expect(cls).not.toMatch(/(^|\s)outline-none(\s|$)/);
    expect(cls).toContain("focus-visible:outline-2");
    expect(cls).toContain("focus-visible:outline-ring");
  });

  // The checkbox only turned its 1 px border to `--ring`: the business hours of
  // the panel's «Nuevo cliente» took the focus with no ring.
  it("Checkbox draws the system's ring, not only a border", () => {
    render(<Checkbox aria-label="Lunes abierto" />);
    const cls = screen.getByRole("checkbox", { name: "Lunes abierto" }).className;
    expect(cls).not.toMatch(/(^|\s)outline-none(\s|$)/);
    expect(cls).toContain("focus-visible:outline-2");
    expect(cls).toContain("focus-visible:outline-ring");
  });
});

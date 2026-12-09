import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Input } from "../input";
import { NativeSelect } from "../native-select";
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

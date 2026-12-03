import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { LocaleProvider } from "@/i18n/client";

import { ShiftEditor } from "../shift-editor";

/**
 * Recorrido UI de la 047: la clave de cada turno sale de un contador del
 * módulo (`newKey`), que el servidor y el navegador no comparten. Si el `id` de
 * los campos la lleva, la hidratación no casa («A tree hydrated but some
 * attributes… didn't match») y React no lo arregla. El `id` sale de la
 * posición del turno.
 */
function html(keys: string[]) {
  const shifts = keys.map((key) => ({ key, open: "09:00", close: "14:00" }));
  return renderToString(
    <LocaleProvider locale="es">
      <ShiftEditor legend="Sábado" shifts={shifts} onChange={() => {}} canWrite clock="24h" />
    </LocaleProvider>,
  );
}

describe("ShiftEditor", () => {
  it("pinta los mismos ids sea cual sea la clave interna del turno", () => {
    expect(html(["s1", "s2"])).toBe(html(["s67", "s68"]));
  });
});

/**
 * Spec 091 (T030; 2.2): en un negocio de 12 h, los turnos se leen «9:00 a. m.» y
 * se escriben a mano; el cierre acepta «medianoche», que guarda «24:00».
 */
describe("ShiftEditor · en 12 h", () => {
  it("lee el formato del negocio y el cierre a medianoche guarda «24:00»", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <LocaleProvider locale="es">
        <ShiftEditor legend="Viernes" shifts={[{ key: "s1", open: "09:00", close: "24:00" }]} onChange={onChange} canWrite clock="12h" />
      </LocaleProvider>,
    );
    const open = screen.getByLabelText("Abre (turno 1)");
    const close = screen.getByLabelText("Cierra (turno 1)");
    expect(open).toHaveValue("9:00 a. m.");
    expect(close).toHaveValue("12:00 a. m.");
    await user.clear(open);
    await user.type(open, "10 de la mañana");
    await user.tab();
    expect(onChange).toHaveBeenLastCalledWith([{ key: "s1", open: "10:00", close: "24:00" }]);
  });
});

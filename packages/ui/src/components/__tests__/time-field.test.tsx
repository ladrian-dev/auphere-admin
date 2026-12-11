import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import type { ClockFormat, ClockLanguage } from "../../lib/clock";
import { axeViolations } from "../../test/axe";
import { suggestionMatches, TimeField, timeSuggestions } from "../time-field";

/**
 * Spec 091 (T030; requisitos 2.2 y 1.4; contracts/clock.md): la hora escrita a
 * mano. Acepta lo que acepta `parseTimeSaid` («3pm», «3 de la tarde», «15:00»,
 * «3:00 p. m.»), guarda «HH:MM» y, al salir, la enseña en el formato del
 * negocio. Lo que no dice mañana o tarde («3», y en 12 h también «3:00») se
 * pregunta y no se guarda.
 */

type Props = { clock?: ClockFormat; language?: ClockLanguage; initial?: string; allowEndOfDay?: boolean; onValueChange?: (v: string) => void };

function Controlled({ clock = "12h", language = "es", initial = "09:00", allowEndOfDay, onValueChange }: Props) {
  const [value, setValue] = React.useState(initial);
  return (
    <>
      <TimeField step={30}
        label="Abre"
        value={value}
        clock={clock}
        language={language}
        allowEndOfDay={allowEndOfDay}
        onValueChange={(v) => {
          setValue(v);
          onValueChange?.(v);
        }}
      />
      <output data-testid="saved">{value}</output>
    </>
  );
}

async function typeAndLeave(text: string) {
  const user = userEvent.setup();
  const input = screen.getByLabelText("Abre");
  await user.clear(input);
  await user.type(input, text);
  await user.tab();
  return { user, input };
}

describe("TimeField · lo que acepta", () => {
  it.each([
    ["3pm", "15:00"],
    ["3 de la tarde", "15:00"],
    ["15:00", "15:00"],
    ["3:00 p. m.", "15:00"],
    ["9 de la mañana", "09:00"],
    ["12 p. m.", "12:00"],
  ])("«%s» guarda %s y, al salir, se lee «3:00 p. m.» o su equivalente", async (text, saved) => {
    const onValueChange = vi.fn();
    render(<Controlled initial="08:00" onValueChange={onValueChange} />);
    const { input } = await typeAndLeave(text);
    expect(onValueChange).toHaveBeenLastCalledWith(saved);
    expect(screen.getByTestId("saved")).toHaveTextContent(saved);
    const [h, m] = saved.split(":").map(Number);
    const shown = `${h! % 12 || 12}:${String(m).padStart(2, "0")} ${h! < 12 ? "a. m." : "p. m."}`;
    expect(input).toHaveValue(shown);
    expect(input).not.toHaveAttribute("aria-invalid", "true");
  });

  it("en 24 h enseña «15:00» y acepta «3:00» tal cual (las 03:00)", async () => {
    const onValueChange = vi.fn();
    render(<Controlled clock="24h" onValueChange={onValueChange} />);
    const { input } = await typeAndLeave("3pm");
    expect(input).toHaveValue("15:00");
    await typeAndLeave("3:00");
    expect(onValueChange).toHaveBeenLastCalledWith("03:00");
    expect(input).toHaveValue("03:00");
  });

  it("en inglés, «3:00 PM»", async () => {
    render(<Controlled language="en" />);
    const { input } = await typeAndLeave("3 pm");
    expect(input).toHaveValue("3:00 PM");
  });

  it("pinta el valor que llega en el formato del negocio", () => {
    const { rerender } = render(<TimeField step={30} label="Abre" value="15:00" clock="12h" language="es" onValueChange={() => {}} />);
    expect(screen.getByLabelText("Abre")).toHaveValue("3:00 p. m.");
    rerender(<TimeField step={30} label="Abre" value="09:30" clock="24h" language="es" onValueChange={() => {}} />);
    expect(screen.getByLabelText("Abre")).toHaveValue("09:30");
  });

  it("sin `clock` (una API de antes de la 091), 24 h, como se leía", () => {
    render(<TimeField step={30} label="Abre" value="15:00" clock={undefined as never} language="es" onValueChange={() => {}} />);
    expect(screen.getByLabelText("Abre")).toHaveValue("15:00");
    expect(screen.getByLabelText("Abre")).toHaveAttribute("placeholder", "15:00");
  });

  it("salir sin escribir no guarda nada", async () => {
    const onValueChange = vi.fn();
    const user = userEvent.setup();
    render(<Controlled onValueChange={onValueChange} />);
    await user.click(screen.getByLabelText("Abre"));
    await user.tab();
    expect(onValueChange).not.toHaveBeenCalled();
  });
});

describe("TimeField · ¿mañana o tarde?", () => {
  it("«3» pregunta, no guarda, y la respuesta guarda", async () => {
    const onValueChange = vi.fn();
    render(<Controlled onValueChange={onValueChange} />);
    const { user, input } = await typeAndLeave("3");
    expect(onValueChange).not.toHaveBeenCalled();
    expect(screen.getByTestId("saved")).toHaveTextContent("09:00");
    const question = screen.getByText("¿Mañana o tarde?");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(question.id);
    await user.click(screen.getByRole("button", { name: "3:00 p. m." }));
    expect(onValueChange).toHaveBeenLastCalledWith("15:00");
    expect(input).toHaveValue("3:00 p. m.");
    expect(input).toHaveFocus();
    expect(screen.queryByText("¿Mañana o tarde?")).toBeNull();
  });

  it("en 12 h, «3:00» también pregunta; «12» ofrece la medianoche y el mediodía", async () => {
    const onValueChange = vi.fn();
    render(<Controlled onValueChange={onValueChange} />);
    const { user } = await typeAndLeave("3:00");
    expect(onValueChange).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "3:00 a. m." })).toBeInTheDocument();
    await typeAndLeave("12");
    await user.click(screen.getByRole("button", { name: "12:00 a. m." }));
    expect(onValueChange).toHaveBeenLastCalledWith("00:00");
  });

  it("en 24 h, «3» también pregunta, con las dos horas en 24 h", async () => {
    render(<Controlled clock="24h" />);
    await typeAndLeave("3");
    expect(screen.getByRole("button", { name: "03:00" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "15:00" })).toBeInTheDocument();
  });

  it("Intro con una hora sin resolver no envía el formulario", async () => {
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault());
    const user = userEvent.setup();
    render(
      <form onSubmit={onSubmit}>
        <TimeField step={30} label="Abre" value="09:00" clock="12h" language="es" onValueChange={() => {}} />
        <button type="submit">Guardar</button>
      </form>,
    );
    const input = screen.getByLabelText("Abre");
    await user.clear(input);
    await user.type(input, "3{Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText("¿Mañana o tarde?")).toBeInTheDocument();
  });

  it("solo con teclado: la pregunta se anuncia, Mayús+Tab llega a una respuesta e Intro la elige", async () => {
    const onValueChange = vi.fn();
    const user = userEvent.setup();
    render(
      <>
        <Controlled onValueChange={onValueChange} />
        <button type="button">Siguiente</button>
      </>,
    );
    const input = screen.getByLabelText("Abre");
    await user.click(input);
    await user.clear(input);
    await user.keyboard("3");
    await user.tab();
    // La pregunta llega a quien no la ve: es una región viva.
    expect(screen.getByText("¿Mañana o tarde?")).toHaveAttribute("role", "status");
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "3:00 p. m." })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onValueChange).toHaveBeenLastCalledWith("15:00");
    expect(input).toHaveFocus();
    expect(input).toHaveValue("3:00 p. m.");
  });

  it("en inglés, «Morning or afternoon?»", async () => {
    render(<Controlled language="en" />);
    await typeAndLeave("3");
    expect(screen.getByText("Morning or afternoon?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "3:00 PM" })).toBeInTheDocument();
  });
});

describe("TimeField · lo que no es una hora", () => {
  it.each(["25:00", "3:75", "abc"])("«%s» da un error ligado al campo y no guarda", async (text) => {
    const onValueChange = vi.fn();
    render(<Controlled onValueChange={onValueChange} />);
    const { input } = await typeAndLeave(text);
    expect(onValueChange).not.toHaveBeenCalled();
    const error = screen.getByRole("alert");
    expect(error).toHaveTextContent("3:00 p. m.");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(error.id);
  });

  it("sin `allowEndOfDay`, «24:00» no vale", async () => {
    const onValueChange = vi.fn();
    render(<Controlled onValueChange={onValueChange} />);
    await typeAndLeave("24:00");
    expect(onValueChange).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});

describe("TimeField · el cierre a medianoche (`allowEndOfDay`)", () => {
  it.each(["24:00", "12:00 a. m.", "medianoche"])("«%s» guarda «24:00» y se lee «12:00 a. m.» en 12 h", async (text) => {
    const onValueChange = vi.fn();
    render(<Controlled allowEndOfDay initial="20:00" onValueChange={onValueChange} />);
    const { input } = await typeAndLeave(text);
    expect(onValueChange).toHaveBeenLastCalledWith("24:00");
    expect(input).toHaveValue("12:00 a. m.");
  });

  it("«24:00» se lee «24:00» en 24 h", () => {
    render(<TimeField step={30} label="Cierra" value="24:00" clock="24h" language="es" allowEndOfDay onValueChange={() => {}} />);
    expect(screen.getByLabelText("Cierra")).toHaveValue("24:00");
  });

  it("un cierre «00:00» sin tocar no se convierte en «24:00»", async () => {
    const onValueChange = vi.fn();
    const user = userEvent.setup();
    render(<Controlled allowEndOfDay initial="00:00" onValueChange={onValueChange} />);
    await user.click(screen.getByLabelText("Abre"));
    await user.tab();
    expect(onValueChange).not.toHaveBeenCalled();
  });
});

describe("TimeField · accesible", () => {
  it("tiene su <label>, foco visible de 2 px y pasa axe, también con la pregunta abierta", async () => {
    render(<Controlled />);
    const input = screen.getByLabelText("Abre");
    expect(input.tagName).toBe("INPUT");
    expect(document.querySelector(`label[for="${input.id}"]`)).not.toBeNull();
    expect(input.className).toMatch(/focus-visible:outline-2/);
    expect(input.className).toMatch(/focus-visible:outline-ring/);
    expect(await axeViolations()).toEqual([]);
    await typeAndLeave("3");
    // The answers, not the list's hidden dismiss buttons (jsdom keeps the list open after Tab).
    for (const button of within(screen.getByRole("group")).getAllByRole("button")) expect(button.className).toMatch(/\bh-8\b/);
    expect(await axeViolations()).toEqual([]);
  });

  it("sin `label`, lleva lo que le da quien lo etiqueta y suma su error", async () => {
    render(
      <>
        <span id="outside">Cierra</span>
        <TimeField step={30} aria-labelledby="outside" aria-describedby="hint" id="close" value="10:00" clock="12h" language="es" onValueChange={() => {}} />
        <p id="hint">Pista</p>
      </>,
    );
    const input = screen.getByLabelText("Cierra");
    expect(input.id).toBe("close");
    expect(document.querySelectorAll("label")).toHaveLength(0);
    fireEvent.change(input, { target: { value: "abc" } });
    fireEvent.blur(input);
    const ids = input.getAttribute("aria-describedby")?.split(" ") ?? [];
    expect(ids).toContain("hint");
    expect(ids).toContain(screen.getByRole("alert").id);
  });

  it("los ids no dependen de nada más que de la posición (hidratación)", () => {
    const html = () => renderToString(<TimeField step={30} label="Abre" value="09:00" clock="12h" language="es" onValueChange={() => {}} />);
    expect(html()).toBe(html());
  });
});

/**
 * AU-4 (2026-12-07): one way to pick a time. The same field is also a list of
 * the times of the day, every `step` minutes, that narrows to what is typed.
 */
describe("TimeField · la lista de horas", () => {
  it("ofrece una hora cada `step` minutos, con la etiqueta del negocio y el valor en 24 h", () => {
    const list = timeSuggestions(30, { clock: "12h", language: "es" });
    expect(list).toHaveLength(48);
    expect(list[0]).toEqual({ value: "00:00", label: "12:00 a. m." });
    expect(list.find((s) => s.value === "15:00")?.label).toBe("3:00 p. m.");
    expect(list.at(-1)?.value).toBe("23:30");
    expect(timeSuggestions(15, { clock: "24h", language: "es" }).every((s) => s.label === s.value)).toBe(true);
  });

  it("un cierre va hasta «24:00» y no repite la medianoche del principio", () => {
    const list = timeSuggestions(30, { clock: "12h", language: "es", allowEndOfDay: true });
    expect(list[0]?.value).toBe("00:30");
    expect(list.at(-1)).toEqual({ value: "24:00", label: "12:00 a. m." });
    expect(list.filter((s) => s.label === "12:00 a. m.")).toHaveLength(1);
  });

  it("una hora guardada fuera del paso conserva su sitio", () => {
    const values = timeSuggestions(30, { clock: "24h", language: "es", current: "09:10" }).map((s) => s.value);
    expect(values.slice(values.indexOf("09:00"), values.indexOf("09:00") + 3)).toEqual(["09:00", "09:10", "09:30"]);
  });

  it("un paso que no es un número entero de minutos es un error de quien lo usa", () => {
    expect(() => timeSuggestions(0, { clock: "24h", language: "es" })).toThrow(RangeError);
    expect(() => timeSuggestions(7.5, { clock: "24h", language: "es" })).toThrow(RangeError);
  });

  it("lo escrito deja la hora que dice, y lo que está a medias casa por sus cifras", () => {
    const list = timeSuggestions(30, { clock: "12h", language: "es" });
    const shown = (typed: string) => list.filter((s) => suggestionMatches(s, typed, { clock: "12h" })).map((s) => s.value);
    expect(shown("3pm")).toEqual(["15:00", "15:30"]);
    expect(shown("4")).toEqual(["04:00", "04:30", "16:00", "16:30"]);
    expect(shown("10:3")).toEqual(["10:30", "22:30"]);
    expect(shown("")).toHaveLength(48);
    expect(shown("zz")).toEqual([]);
  });

  it("al hacer clic se abre la lista y elegir una hora la guarda", async () => {
    const onValueChange = vi.fn();
    render(<Controlled onValueChange={onValueChange} />);
    const user = userEvent.setup();
    const input = screen.getByRole("combobox", { name: "Abre" });
    await user.click(input);
    const current = await screen.findByRole("option", { name: "9:00 a. m." });
    expect(current.hasAttribute("data-current")).toBe(true);
    await user.click(screen.getByRole("option", { name: "9:30 a. m." }));
    expect(onValueChange).toHaveBeenCalledWith("09:30");
    expect(screen.getByTestId("saved").textContent).toBe("09:30");
    expect((input as HTMLInputElement).value).toBe("9:30 a. m.");
  });

  it("escribir filtra; ↓ e Intro eligen sin preguntar mañana o tarde", async () => {
    render(<Controlled />);
    const user = userEvent.setup();
    const input = screen.getByRole("combobox", { name: "Abre" });
    await user.clear(input);
    await user.type(input, "4");
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["4:00 a. m.", "4:30 a. m.", "4:00 p. m.", "4:30 p. m."]);
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{Enter}");
    expect(screen.getByTestId("saved").textContent).toBe("16:00");
    expect(screen.queryByText("¿Mañana o tarde?")).toBeNull();
  });
});

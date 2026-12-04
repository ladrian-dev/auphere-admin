import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { Basics } from "@/lib/backend/business-sections";

vi.mock("@/app/(console)/clients/[ref]/business/actions", () => ({
  saveBasicsAction: vi.fn(),
  reloadSectionAction: vi.fn(),
}));
vi.mock("@/app/(console)/clients/[ref]/client-v2-actions", () => ({
  decideSuggestionAction: vi.fn(),
  confirmSectionAction: vi.fn(),
}));
const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const { BasicsSection } = await import("../basics-section");

/**
 * Spec 091 (T077; requisitos 1.5 y 1.6; contracts/api-fields.md §La ficha):
 * «Formato de hora» en Datos básicos, junto al país y la zona. «Según el país»
 * lleva entre paréntesis el formato que da el país hoy (`country_clock`), cada
 * opción enseña su ejemplo, y lo elegido viaja en el `PUT` de siempre como
 * `time_format`. Los cinco estados: cargando (guardando), sin país, error 422,
 * parcial (sin `country_clock`, o una API sin el campo) e ideal.
 */

const REF = "spa-jemma";
const VE: Basics = {
  allowed: ["edit"],
  revision: 3,
  state: "complete",
  name: "Spa Jemma",
  niche: "Spa y masajes",
  info: null,
  website: null,
  country: "VE",
  timezone: "America/Caracas",
  price_currency: "USD",
  eu_only: false,
  clock: "12h",
  clock_example: "3:00 p. m.",
  time_format: "country",
  country_clock: "12h",
};

type Save = NonNullable<React.ComponentProps<typeof BasicsSection>["save"]>;

function section(basics: Basics = VE, save: Save = vi.fn(), onSaved = vi.fn()) {
  const view = render(
    <LocaleProvider locale="es">
      <BasicsSection refId={REF} basics={basics} canWrite save={save} onSaved={onSaved} />
    </LocaleProvider>,
  );
  return { ...view, save, onSaved };
}

async function edit() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Editar Datos básicos" }));
  return { user, select: screen.queryByLabelText("Formato de hora") as HTMLSelectElement };
}

const optionTexts = (select: HTMLSelectElement) => Array.from(select.options).map((o) => o.textContent);

beforeEach(() => {
  vi.clearAllMocks();
});

describe("Datos básicos · Formato de hora", () => {
  it("ideal: se lee con su ejemplo, se elige entre tres y cada una enseña el suyo", async () => {
    const { container } = section();
    expect(screen.getByText("Formato de hora")).toBeVisible();
    expect(screen.getByText("Según el país (12 h): 3:00 p. m.")).toBeVisible();

    const { user, select } = await edit();
    expect(optionTexts(select)).toEqual(["Según el país (12 h)", "12 h", "24 h"]);
    expect(select.value).toBe("country");
    const hint = screen.getByText("Así se dirán las horas: 3:00 p. m.");
    expect(select.getAttribute("aria-describedby")?.split(" ")).toContain(hint.id);

    await user.selectOptions(select, "24h");
    expect(screen.getByText("Así se dirán las horas: 15:00")).toBeVisible();
    await user.selectOptions(select, "12h");
    expect(screen.getByText("Así se dirán las horas: 3:00 p. m.")).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("va junto al país y la zona", async () => {
    section();
    await edit();
    const labels = screen.getAllByText(/^(País|Zona horaria|Formato de hora)/).map((el) => el.textContent);
    const at = (label: RegExp) => labels.findIndex((l) => label.test(l ?? ""));
    expect(at(/^Formato de hora/)).toBe(at(/^Zona horaria/) + 1);
  });

  it("guardar «12 h» manda `time_format: \"12h\"`, solo eso, y enseña el formato que devuelve la API", async () => {
    const saved: Basics = { ...VE, revision: 4, clock: "12h", clock_example: "3:00 p. m.", time_format: "12h" };
    const save = vi.fn<Save>().mockResolvedValue({ ok: true, data: saved });
    const { onSaved } = section({ ...VE, country: "ES", timezone: "Europe/Madrid", clock: "24h", clock_example: "15:00", country_clock: "24h" }, save);
    const { user, select } = await edit();
    await user.selectOptions(select, "12h");
    await user.click(screen.getByRole("button", { name: "Guardar datos básicos" }));
    expect(save).toHaveBeenCalledWith({ ref: REF, revision: 3, body: { time_format: "12h" } });
    expect(onSaved).toHaveBeenCalledWith(saved);
    expect(await screen.findByText("12 h: 3:00 p. m.")).toBeVisible();
  });

  it("sin tocarlo, no viaja", async () => {
    const save = vi.fn<Save>().mockResolvedValue({ ok: true, data: { ...VE, name: "Spa Jemma Centro", revision: 4 } });
    section(VE, save);
    const { user } = await edit();
    const name = screen.getByLabelText(/^Nombre/);
    await user.clear(name);
    await user.type(name, "Spa Jemma Centro");
    await user.click(screen.getByRole("button", { name: "Guardar datos básicos" }));
    expect(save).toHaveBeenCalledWith({ ref: REF, revision: 3, body: { name: "Spa Jemma Centro" } });
  });

  it("cargando: mientras guarda, el botón espera y el selector no cambia", async () => {
    let resolve: (v: Awaited<ReturnType<Save>>) => void = () => {};
    const save = vi.fn<Save>(() => new Promise((r) => (resolve = r)));
    section(VE, save);
    const { user, select } = await edit();
    await user.selectOptions(select, "24h");
    await user.click(screen.getByRole("button", { name: "Guardar datos básicos" }));
    expect(screen.getByRole("button", { name: "Guardar datos básicos" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByLabelText("Formato de hora")).toBeDisabled();
    resolve({ ok: true, data: { ...VE, revision: 4, time_format: "24h", clock: "24h", clock_example: "15:00" } });
    expect(await screen.findByText("24 h: 15:00")).toBeVisible();
  });

  it("sin país: «Según el país (24 h)»", async () => {
    section({ ...VE, country: null, timezone: "UTC", clock: "24h", clock_example: "15:00", country_clock: "24h" });
    expect(screen.getByText("Según el país (24 h): 15:00")).toBeVisible();
    const { select } = await edit();
    expect(optionTexts(select)[0]).toBe("Según el país (24 h)");
    expect(screen.getByText("Así se dirán las horas: 15:00")).toBeVisible();
  });

  it("error 422: se dice junto al campo, ligado a él", async () => {
    const save = vi.fn<Save>().mockResolvedValue({ ok: false, status: 422, message: "", code: "invalid", info: { field: "time_format" } });
    section(VE, save);
    const { user, select } = await edit();
    await user.selectOptions(select, "24h");
    await user.click(screen.getByRole("button", { name: "Guardar datos básicos" }));
    const field = screen.getByLabelText("Formato de hora");
    const error = await screen.findByText("No se pudo guardar ese formato. Elige otra vez entre «Según el país», «12 h» y «24 h».");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field.getAttribute("aria-describedby")?.split(" ")).toContain(error.id);
    // No es el error genérico de la sección.
    expect(screen.queryByText(/No se pudo guardar\. Inténtalo/)).toBeNull();
  });

  it("parcial sin `country_clock`: «Según el país» sin paréntesis, con el ejemplo que manda la API", async () => {
    section({ ...VE, country_clock: undefined });
    expect(screen.getByText("Según el país: 3:00 p. m.")).toBeVisible();
    const { user, select } = await edit();
    expect(optionTexts(select)).toEqual(["Según el país", "12 h", "24 h"]);
    expect(screen.getByText("Así se dirán las horas: 3:00 p. m.")).toBeVisible();
    await user.selectOptions(select, "24h");
    await user.selectOptions(select, "country");
    expect(screen.getByText("Así se dirán las horas: 3:00 p. m.")).toBeVisible();
  });

  it("parcial, una API sin `time_format`: se lee el formato, pero no se ofrece elegirlo", async () => {
    section({ ...VE, time_format: undefined, country_clock: undefined });
    expect(screen.getByText("12 h: 3:00 p. m.")).toBeVisible();
    await edit();
    expect(screen.queryByLabelText("Formato de hora")).toBeNull();
    expect(within(screen.getByRole("region", { name: "Datos básicos" })).getByLabelText(/^Zona horaria/)).toBeVisible();
  });
});

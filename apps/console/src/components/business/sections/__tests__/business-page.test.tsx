import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { Basics, Hours, Locations, Services, SpecialDates } from "@/lib/backend/business-sections";

vi.mock("@/app/(console)/clients/[ref]/business/actions", () => ({
  saveHoursAction: vi.fn(),
  loadHoursAction: vi.fn(),
  saveBasicsAction: vi.fn(),
  savePoliciesAction: vi.fn(),
  createLocationAction: vi.fn(),
  updateLocationAction: vi.fn(),
  archiveLocationAction: vi.fn(),
  createSpecialDateAction: vi.fn(),
  archiveSpecialDateAction: vi.fn(),
  createServiceAction: vi.fn(),
  updateServiceAction: vi.fn(),
  archiveServiceAction: vi.fn(),
  duplicateServiceAction: vi.fn(),
  setServiceAgentsAction: vi.fn(),
  // «Reintentar» de una sección que no cargó: vuelve a leer solo esa.
  reloadSectionAction: vi.fn(async () => ({ ok: false })),
}));
const confirmSection = vi.hoisted(() => vi.fn(async () => ({ ok: true, data: { confirmed: 1 } })));
vi.mock("@/app/(console)/clients/[ref]/client-v2-actions", () => ({
  confirmSectionAction: confirmSection,
  putLinksAction: vi.fn(),
  listSourcesAction: vi.fn(async () => ({ ok: true, data: { items: [], removed: [], max_bytes: 10_000_000, allowed: ["add"] } })),
  uploadSourceAction: vi.fn(),
  addSourceUrlAction: vi.fn(),
  rereadSourceAction: vi.fn(),
  removeSourceAction: vi.fn(),
  restoreSourceAction: vi.fn(),
}));

const { BusinessSectionsView } = await import("../business-sections");

/**
 * Spec 047 (T060, requisito 8.5) — la página Negocio, como el prototipo aprobado
 * («Consola de partners v2»): el índice con un círculo por sección, cada sección
 * en lectura con su «Editar», solo dos marcas («Leído de la web · revísalo»,
 * con «Es correcto», y «Falta»), una sola edición a la vez, y los cinco estados:
 * vacío, error, parcial, ideal (el de carga es `loading.tsx`).
 */

const meta = { allowed: ["edit" as const] };
const BASICS: Basics = {
  ...meta,
  revision: 1,
  state: "complete",
  name: "Barbería Cultor",
  niche: "Barbería de barrio",
  info: null,
  website: "https://cultorbarber.com",
  country: "ES",
  timezone: "Europe/Madrid",
  clock: "24h",
  clock_example: "15:00",
  price_currency: "EUR",
  eu_only: true,
};
const EMPTY_DAYS = { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] };
const HOURS: Hours = { ...meta, revision: 0, state: "pending", location_id: null, inherits: false, layout: null, days: EMPTY_DAYS, label: null };
const LOCATIONS: Locations = { ...meta, revision: 0, state: "pending", items: [], created_id: null };
const SPECIAL: SpecialDates = { ...meta, revision: 0, state: "optional", items: [], created_id: null };
const SERVICES: Services = { ...meta, revision: 0, state: "read_pending", currency: "EUR", exponent: 2, items: [], agents: [], created_id: null };

const ok = <T,>(data: T) => ({ ok: true as const, data });
const failed = { ok: false as const, status: 503, message: "down" };

function page(over: Partial<React.ComponentProps<typeof BusinessSectionsView>["data"]> = {}, canWrite = true) {
  return render(
    <LocaleProvider locale="es">
      <BusinessSectionsView
        refId="barberia-cultor"
        canWrite={canWrite}
        data={{
          basics: ok(BASICS),
          locations: ok(LOCATIONS),
          hours: ok(HOURS),
          specialDates: ok(SPECIAL),
          services: ok(SERVICES),
          ...over,
        }}
      />
    </LocaleProvider>,
  );
}

describe("BusinessSectionsView", () => {
  it("shows every section with its mark, and an index to jump to each", async () => {
    const { container } = page();
    const index = screen.getByRole("navigation", { name: "Secciones de Negocio" });
    for (const name of ["Datos básicos", "Sedes", "Horarios", "Servicios"]) {
      expect(within(index).getByRole("link", { name: new RegExp(name) })).toBeVisible();
      expect(screen.getByRole("region", { name })).toBeVisible();
    }
    // El índice dice el estado con un círculo (y su nombre para los lectores de pantalla).
    expect(within(index).getByRole("link", { name: /Datos básicos.*Completa/ })).toBeVisible();
    expect(within(index).getByRole("link", { name: /Servicios.*Leída · revísala/ })).toBeVisible();
    // En la tarjeta, solo lo que pide algo: «Falta» y «Leído de la web · revísalo».
    expect(within(screen.getByRole("region", { name: "Datos básicos" })).queryByText("Completa")).toBeNull();
    expect(within(screen.getByRole("region", { name: "Horarios" })).getByText("Falta")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Servicios" })).getByText("Leído de la web · revísalo")).toBeVisible();
    // Las fechas especiales viven dentro de Horarios.
    expect(screen.getByRole("region", { name: "Fechas especiales" }).closest("#business-hours")).not.toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("each section is read first, «Editar» opens it, and only one is open at a time", async () => {
    const user = userEvent.setup();
    page();
    const basics = screen.getByRole("region", { name: "Datos básicos" });
    expect(within(basics).getByText("Barbería Cultor")).toBeVisible();
    expect(within(basics).queryByRole("textbox")).toBeNull();
    await user.click(within(basics).getByRole("button", { name: "Editar Datos básicos" }));
    expect(within(basics).getByRole("textbox", { name: /Nombre/ })).toHaveValue("Barbería Cultor");
    const hours = screen.getByRole("region", { name: "Horarios" });
    await user.click(within(hours).getByRole("button", { name: "Editar Horarios" }));
    // Abrir otra cierra la anterior sin guardar.
    expect(within(basics).queryByRole("textbox")).toBeNull();
    expect(within(hours).getByRole("button", { name: "Guardar horario" })).toBeVisible();
    await user.click(within(hours).getByRole("button", { name: "Cancelar" }));
    expect(within(hours).queryByRole("button", { name: "Guardar horario" })).toBeNull();
  });

  it("«Es correcto» confirms what was read from the web", async () => {
    const user = userEvent.setup();
    page();
    const services = screen.getByRole("region", { name: "Servicios" });
    await user.click(within(services).getByRole("button", { name: "Es correcto" }));
    expect(confirmSection).toHaveBeenCalledWith({ ref: "barberia-cultor", section: "services" });
    expect(within(services).queryByText("Leído de la web · revísalo")).toBeNull();
  });

  it("with the record and the sources, «Documentos y webs» and «Redes sociales» are the last two sections", () => {
    page({
      sources: ok({ items: [], removed: [], max_bytes: 10_000_000, allowed: ["add"] }),
      record: ok({
        spec: { links: [{ network: "instagram", handle: "cultorbarber" }] },
        valid: true,
        problems: [],
        sections: [{ section: "links", state: "complete", revision: 3, updated_at: null, updated_by: null, origin: null, pending_suggestions: 0 }],
        provenance: {},
        suggestions: [],
        allowed: ["edit"],
      }),
    });
    const index = screen.getByRole("navigation", { name: "Secciones de Negocio" });
    expect(within(index).getAllByRole("link").map((a) => a.textContent?.replace(/(Completa|Pendiente|Opcional|Leída · revísala)$/, ""))).toEqual([
      "Datos básicos",
      "Sedes",
      "Horarios",
      "Servicios",
      "Documentos y webs",
      "Redes sociales",
    ]);
    expect(screen.getByRole("region", { name: "Documentos y webs" })).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Redes sociales" })).getByDisplayValue("cultorbarber")).toBeVisible();
  });

  it("shows the saved networks as the API sends them: no id, and only their url or their handle", () => {
    page({
      record: ok({
        spec: {
          links: [
            { network: "web", url: "https://cultorbarber.com" },
            { network: "instagram", handle: "cultorbarber" },
            { network: "linkedin", url: "https://www.linkedin.com/company/cultor" },
          ],
        },
        valid: true,
        problems: [],
        sections: [{ section: "links", state: "complete", revision: 3, updated_at: null, updated_by: null, origin: null, pending_suggestions: 0 }],
        provenance: {},
        suggestions: [],
        allowed: ["edit"],
      }),
    });
    const links = within(screen.getByRole("region", { name: "Redes sociales" }));
    expect(links.getByLabelText("Usuario en Instagram")).toHaveValue("cultorbarber");
    expect(links.getByDisplayValue("https://cultorbarber.com")).toBeVisible();
    expect(links.getByDisplayValue("cultor")).toBeVisible();
  });

  it("saving the networks takes the «Falta» off at once", async () => {
    const { putLinksAction } = await import("@/app/(console)/clients/[ref]/client-v2-actions");
    vi.mocked(putLinksAction).mockResolvedValueOnce({
      ok: true,
      data: { revision: 1, links: [{ id: "l1", network: "instagram", url: null, handle: "cultorbarber" }] },
    });
    page({
      record: ok({
        spec: { links: [] },
        valid: true,
        problems: [],
        sections: [{ section: "links", state: "pending", revision: 0, updated_at: null, updated_by: null, origin: null, pending_suggestions: 0 }],
        provenance: {},
        suggestions: [],
        allowed: ["edit"],
      }),
    });
    const links = within(screen.getByRole("region", { name: "Redes sociales" }));
    expect(links.getByText("Falta")).toBeVisible();
    await userEvent.type(links.getByLabelText("Usuario en Instagram"), "cultorbarber");
    await userEvent.click(links.getByRole("button", { name: "Guardar redes" }));
    expect(putLinksAction).toHaveBeenCalledWith({ ref: "barberia-cultor", revision: 0, links: [{ network: "instagram", handle: "cultorbarber" }] });
    await vi.waitFor(() => expect(links.queryByText("Falta")).toBeNull());
  });

  describe("spec 055: the price currency", () => {
    it("Datos básicos offers country and currency as lists, and asks before moving prices", async () => {
      const { saveBasicsAction } = await import("@/app/(console)/clients/[ref]/business/actions");
      const save = vi.mocked(saveBasicsAction);
      save.mockReset();
      save.mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "prices_would_change", info: { count: 3, rounds: false } });
      save.mockResolvedValueOnce(ok({ ...BASICS, revision: 2, price_currency: "USD" }));
      const user = userEvent.setup();
      page();
      const basics = within(screen.getByRole("region", { name: "Datos básicos" }));
      await user.click(basics.getByRole("button", { name: "Editar Datos básicos" }));
      expect(basics.getByRole("combobox", { name: /País/ })).toHaveValue("ES");
      await user.selectOptions(basics.getByRole("combobox", { name: /Moneda de los precios/ }), "USD");
      await user.click(basics.getByRole("button", { name: "Guardar datos básicos" }));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText(/3 servicios con precio pasarán a USD con el mismo número/)).toBeVisible();
      expect(save).toHaveBeenCalledTimes(1);
      expect(save.mock.calls[0]?.[0]).toMatchObject({ body: { price_currency: "USD" } });
      await user.click(within(dialog).getByRole("button", { name: "Cambiar la moneda" }));
      await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(2));
      expect(save.mock.calls[1]?.[0]).toMatchObject({ body: { price_currency: "USD", confirm_price_change: true } });
    });

    it("cancelling the warning saves nothing", async () => {
      const { saveBasicsAction } = await import("@/app/(console)/clients/[ref]/business/actions");
      const save = vi.mocked(saveBasicsAction);
      save.mockReset();
      save.mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "prices_would_change", info: { count: 1, rounds: true } });
      const user = userEvent.setup();
      page();
      const basics = within(screen.getByRole("region", { name: "Datos básicos" }));
      await user.click(basics.getByRole("button", { name: "Editar Datos básicos" }));
      await user.selectOptions(basics.getByRole("combobox", { name: /Moneda de los precios/ }), "CLP");
      await user.click(basics.getByRole("button", { name: "Guardar datos básicos" }));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText(/CLP no usa decimales/)).toBeVisible();
      await user.click(within(dialog).getByRole("button", { name: "Cancelar" }));
      expect(save).toHaveBeenCalledTimes(1);
    });
  });

  describe("spec 055: the index mark changes when a section saves", () => {
    const index = () => within(screen.getByRole("navigation", { name: "Secciones de Negocio" }));

    it("saving Horarios marks it complete without reloading", async () => {
      const { saveHoursAction } = await import("@/app/(console)/clients/[ref]/business/actions");
      vi.mocked(saveHoursAction).mockResolvedValueOnce(ok({ ...HOURS, revision: 1, state: "complete" as const }));
      const user = userEvent.setup();
      page();
      expect(index().getByRole("link", { name: /Horarios.*Pendiente/ })).toBeVisible();
      const hours = within(screen.getByRole("region", { name: "Horarios" }));
      await user.click(hours.getByRole("button", { name: "Editar Horarios" }));
      await user.click(hours.getByRole("button", { name: "Guardar horario" }));
      await vi.waitFor(() => expect(index().getByRole("link", { name: /Horarios.*Completa/ })).toBeVisible());
    });

    it("saving Datos básicos marks it complete, and a failed save leaves the mark alone", async () => {
      const { saveBasicsAction } = await import("@/app/(console)/clients/[ref]/business/actions");
      const user = userEvent.setup();
      page({ basics: ok({ ...BASICS, state: "pending" as const }) });
      const basics = within(screen.getByRole("region", { name: "Datos básicos" }));
      await user.click(basics.getByRole("button", { name: "Editar Datos básicos" }));
      vi.mocked(saveBasicsAction).mockResolvedValueOnce({ ok: false, status: 503, message: "down" });
      await user.click(basics.getByRole("button", { name: "Guardar datos básicos" }));
      await vi.waitFor(() => expect(basics.getByRole("alert")).toBeVisible());
      expect(index().getByRole("link", { name: /Datos básicos.*Pendiente/ })).toBeVisible();
      vi.mocked(saveBasicsAction).mockResolvedValueOnce(ok({ ...BASICS, revision: 2, state: "complete" as const }));
      await user.click(basics.getByRole("button", { name: "Guardar datos básicos" }));
      await vi.waitFor(() => expect(index().getByRole("link", { name: /Datos básicos.*Completa/ })).toBeVisible());
    });

    it("saving Políticas marks it complete", async () => {
      const { savePoliciesAction } = await import("@/app/(console)/clients/[ref]/business/actions");
      const policies = { ...meta, revision: 0, state: "pending" as const, cancellation: null, payments: null, deposit: null, no_show: null };
      vi.mocked(savePoliciesAction).mockResolvedValueOnce(ok({ ...policies, revision: 1, state: "complete" as const, cancellation: "24 h" }));
      const user = userEvent.setup();
      page({ policies: ok(policies) });
      const section = within(screen.getByRole("region", { name: "Políticas" }));
      await user.click(section.getByRole("button", { name: "Editar Políticas" }));
      await user.click(section.getByRole("button", { name: "Guardar políticas" }));
      await vi.waitFor(() => expect(index().getByRole("link", { name: /Políticas.*Completa/ })).toBeVisible());
    });

    it("«Es correcto» marks the section complete in the index too", async () => {
      const user = userEvent.setup();
      page();
      await user.click(within(screen.getByRole("region", { name: "Servicios" })).getByRole("button", { name: "Es correcto" }));
      await vi.waitFor(() => expect(index().getByRole("link", { name: /Servicios.*Completa/ })).toBeVisible());
    });
  });

  it("the index scrolls sideways on a phone without widening the page", () => {
    // Recorrido UI de la 047: a 375 px, el estado de cada sección es `sr-only`
    // (absoluto). Si la tira que se desliza no lo contiene, sale por la derecha
    // y la página entera se desliza en horizontal (435 px).
    page();
    const index = screen.getByRole("navigation", { name: "Secciones de Negocio" });
    const strip = index.querySelector("[data-scroll-x]");
    expect(strip?.className).toMatch(/(^|\s)relative(\s|$)/);
  });

  it("empty: each section says what is missing and what the agent will do", () => {
    page();
    expect(screen.getByText("Sin sedes. Si atiende solo online, déjalo vacío.")).toBeVisible();
    expect(screen.getByText(/el agente dirá que no lo sabe/)).toBeVisible();
    expect(screen.getByText(/Todavía no hay servicios/)).toBeVisible();
  });

  it("partial: a section that did not load says so; the rest still work", async () => {
    const user = userEvent.setup();
    page({ services: failed });
    const services = screen.getByRole("region", { name: "Servicios" });
    expect(within(services).getByText("No se pudo cargar esta sección.")).toBeVisible();
    expect(within(services).getByRole("button", { name: "Reintentar" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Horarios" })).toBeVisible();
    await user.click(within(services).getByRole("button", { name: "Reintentar" }));
  });

  it("error: nothing loaded", () => {
    page({ basics: failed, locations: failed, hours: failed, specialDates: failed, services: failed });
    expect(screen.getAllByText("No se pudo cargar esta sección.")).toHaveLength(4);
  });

  it("long texts wrap instead of overflowing", () => {
    const long = "Peluquería y barbería de barrio con dos sedes y cafetería ".repeat(3);
    page({ basics: ok({ ...BASICS, name: long, niche: long.slice(0, 80) }) });
    const region = screen.getByRole("region", { name: "Datos básicos" });
    expect(region.className).toMatch(/min-w-0/);
  });

  it("read-only without permission", () => {
    page({}, false);
    expect(screen.queryByRole("button", { name: /^Guardar/ })).toBeNull();
    expect(screen.getAllByText("Solo lectura").length).toBeGreaterThan(0);
  });

  // ── Spec 073 (§4): Negocio que se lee ────────────────────────────────────
  const web = (review: "pending" | "confirmed", translated: string | null = null) => ({
    source: "web" as const,
    by: null,
    origin: "system" as const,
    at: "2026-11-20T10:00:00Z",
    source_url: "https://cultorbarber.com",
    translated_from: translated,
    review,
  });
  const readRecord = () =>
    ok({
      spec: {},
      valid: true,
      problems: [],
      sections: [],
      provenance: { "/services/0": web("pending", "en"), "/services/1": web("pending", "en"), "/locations/0": web("confirmed") },
      suggestions: [],
      allowed: ["edit" as const],
    });
  const withServices = (names: string[]) =>
    ok({
      ...SERVICES,
      items: names.map((name, i) => ({
        id: `s${i}`,
        name,
        description: null,
        category: null,
        bookable: false,
        duration_min: null,
        price: { kind: "amount" as const, amount_minor: 1000 + i },
        currency: "EUR",
        staff: "all" as const,
        agents: { mode: "all_agents" as const, agent_ids: [] },
        used_by: [],
        archived: false,
      })),
    });

  it("spec 073 (4.1): el buscador filtra Servicios y dice cuántos encuentra", async () => {
    const user = userEvent.setup();
    page({ services: withServices(["Corte clásico", "Afeitado", "Corte niño"]) });
    await user.type(screen.getByRole("searchbox", { name: "Buscar en Negocio" }), "corte");
    expect(screen.getByRole("status", { name: "Resultados de la búsqueda" })).toHaveTextContent("2 servicios");
    const services = screen.getByRole("region", { name: "Servicios" });
    expect(within(services).getByText("Corte clásico")).toBeVisible();
    expect(within(services).queryByText("Afeitado")).toBeNull();
  });

  it("spec 073 (4.5): la barra dice cuánto falta por revisar y el índice, cuántos en cada sección", () => {
    page({ record: readRecord() });
    expect(screen.getByRole("status", { name: "Revisión de lo leído" })).toHaveTextContent("1 de 3 datos revisados");
    const index = screen.getByRole("navigation", { name: "Secciones de Negocio" });
    expect(within(index).getByRole("link", { name: /Servicios.*2 por revisar/ })).toBeVisible();
  });

  it("spec 073 (4.5): «Marcar todo como correcto» pregunta y confirma cada sección leída", async () => {
    const user = userEvent.setup();
    page({ record: readRecord() });
    await user.click(screen.getByRole("button", { name: "Marcar todo como correcto" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("1 sección");
    await user.click(within(dialog).getByRole("button", { name: "Marcar como correcto" }));
    expect(confirmSection).toHaveBeenCalledWith({ ref: "barberia-cultor", section: "services" });
    expect(await screen.findByText("Revisado: ya es tuyo.")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Servicios" })).queryByText("Leído de la web · revísalo")).toBeNull();
  });

  it("spec 073 (4.6): la zona horaria y la moneda, cada una con su etiqueta; lo leído en inglés lo dice", () => {
    page({ record: readRecord() });
    const basics = screen.getByRole("region", { name: "Datos básicos" });
    expect(within(basics).getByText("Europe/Madrid")).toBeVisible();
    expect(within(basics).getByText("Moneda de los precios")).toBeVisible();
    expect(within(basics).getByText("EUR")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Servicios" })).getByText("Leído en inglés")).toBeVisible();
  });

  it("lo leído en una sección que ya está completa cuenta como revisado: la barra puede llegar al final (revisión de staging)", () => {
    page({
      record: ok({
        spec: {},
        valid: true,
        problems: [],
        sections: [],
        // Sedes está «Pendiente», no «Leída»: su dato leído no se puede marcar.
        provenance: { "/services/0": web("pending"), "/services/1": web("pending"), "/locations/0": web("pending") },
        suggestions: [],
        allowed: ["edit" as const],
      }),
    });
    expect(screen.getByRole("status", { name: "Revisión de lo leído" })).toHaveTextContent("1 de 3 datos revisados");
  });
});

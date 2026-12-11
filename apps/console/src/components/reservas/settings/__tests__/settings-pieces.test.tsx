import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { ReservasBlock, ReservasSettings } from "@/lib/backend/reservas";
import type { ReservasTemplates } from "@/lib/backend/reservas-templates";

import { capacitySettings, servicesSettings } from "../../model/__tests__/fixtures";
import type { ReservasSettingsActions } from "../actions-context";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("next/navigation", async () => (await import("../../__tests__/harness")).navigation);
vi.mock("sonner", async () => (await import("../../__tests__/toasts")).sonner);

const { a, resetMocks, toasts } = await import("../../__tests__/harness");
const { ReservasSettingsActionsProvider } = await import("../actions-context");
const { ReservasPiecesProvider } = await import("../data-provider");
const { AgentNoticeSettings, BusinessHoursSection, WaitlistSettings } = await import("../shared-sections");
const { Reminders } = await import("../services-settings");
const { BlocksSection, CapacityNumbers, ConfirmationSection, ScheduleSection } = await import("../capacity-settings");
const { ReservasTemplatesSection } = await import("../reservas-templates");

/** Far enough ahead to be «próximo» whatever day the test runs. */
const BLOCK: ReservasBlock = { id: "00000000-0000-4000-8000-00000000bb01", date: "2099-01-05", from: "21:30", until: "22:00", label: "Cena de empresa", created_by_name: "Valeria Ríos" };
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function pieces(actions: ReservasSettingsActions, children: React.ReactNode, o: { settings?: ReservasSettings; blocks?: ReservasBlock[] | null } = {}) {
  const refresh = vi.fn();
  const view = render(
    <LocaleProvider locale="es">
      <ReservasSettingsActionsProvider value={actions}>
        <ReservasPiecesProvider settings={o.settings ?? servicesSettings()} staff={[]} blocks={o.blocks ?? null} refresh={refresh}>
          {children}
        </ReservasPiecesProvider>
      </ReservasSettingsActionsProvider>
    </LocaleProvider>,
  );
  return { ...view, refresh };
}

const region = (name: string) => screen.getByRole("region", { name });
const saved = (settings: ReservasSettings) => vi.fn(async () => ({ ok: true as const, data: settings }));
const stale = () => vi.fn(async () => ({ ok: false as const, status: 412, message: "", code: "stale", info: { version: 9 } }));
const STALE = "No se guardó: alguien cambió estos ajustes mientras tanto. Recarga para ver lo último. Lo que no esté guardado se perderá al recargar.";

/** The reload the stale toast offers: `[text, {action}]` of its last call. */
function reloadOffer() {
  const call = toasts.error.mock.calls.at(-1) as [string, { action?: { label: string; onClick: () => void } }?];
  return { text: call[0], action: call[1]?.action };
}

beforeEach(() => resetMocks());

/**
 * Spec 097 (T021; requisitos 1.4, 4.1, 4.3, 5.1, 5.2 y 6.1): las piezas de
 * Ajustes de Reservas guardan con la acción que les inyectan, no con la de la
 * lite. Sin acción, enseñan los valores sin controles para cambiarlos.
 */
describe("Ajustes compartidos con acciones inyectadas (modo servicios)", () => {
  it("ideal: lista de espera, antelación y recordatorios guardan con la acción inyectada y la versión leída", async () => {
    const patchSettings = saved(servicesSettings({ version: 5 }));
    const { refresh, container } = pieces(
      { patchSettings },
      <>
        <AgentNoticeSettings />
        <WaitlistSettings />
        <Reminders />
      </>,
    );
    await userEvent.click(within(region("Lista de espera")).getByRole("switch", { name: "Lista de espera activa" }));
    await waitFor(() => expect(patchSettings).toHaveBeenCalledWith({ version: 4, patch: { waitlist: { enabled: false } } }));
    expect(toasts.success).toHaveBeenCalledWith("Guardado.");
    expect(refresh).toHaveBeenCalled();

    // Each section keeps the version it read until the settings are read again (here `refresh` is a double).
    await userEvent.selectOptions(within(region("Citas que da el agente")).getByRole("combobox", { name: "Antelación mínima del agente" }), "120");
    await waitFor(() => expect(patchSettings).toHaveBeenLastCalledWith({ version: 4, patch: { agent: { min_notice_minutes: 120 } } }));

    await userEvent.click(within(region("Recordatorios")).getByRole("switch", { name: "Recordatorio por WhatsApp" }));
    await waitFor(() => expect(patchSettings).toHaveBeenLastCalledWith({ version: 4, patch: { reminder_enabled: false } }));
    expect(a.patchSettingsAction).not.toHaveBeenCalled();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("solo lectura: sin la acción de guardar, los valores se ven y no hay ningún control", async () => {
    const { container } = pieces(
      {},
      <>
        <AgentNoticeSettings />
        <WaitlistSettings />
        <Reminders />
      </>,
    );
    for (const name of ["Citas que da el agente", "Lista de espera", "Recordatorios"]) {
      const section = region(name);
      for (const role of ["switch", "combobox", "button", "spinbutton", "textbox"] as const) expect(within(section).queryByRole(role)).toBeNull();
    }
    expect(within(region("Lista de espera")).getByText("Lista de espera activa")).toBeInTheDocument();
    expect(within(region("Lista de espera")).getByText("Sí")).toBeInTheDocument();
    expect(within(region("Lista de espera")).getByText("2 h antes")).toBeInTheDocument();
    expect(within(region("Recordatorios")).getByText("Recordatorio por WhatsApp")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("412: dice que alguien lo cambió y ofrece recargar; no relee solo", async () => {
    const patchSettings = stale();
    const { refresh } = pieces({ patchSettings }, <WaitlistSettings />);
    await userEvent.click(within(region("Lista de espera")).getByRole("switch", { name: "Lista de espera activa" }));
    await waitFor(() => expect(toasts.error).toHaveBeenCalled());
    const offer = reloadOffer();
    expect(offer.text).toBe(STALE);
    expect(offer.action?.label).toBe("Recargar");
    expect(refresh).not.toHaveBeenCalled();
    offer.action!.onClick();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("el horario del negocio: «Editar» solo con la acción del horario", () => {
    pieces({ patchSettings: vi.fn() }, <BusinessHoursSection />);
    expect(within(region("Horario del negocio")).queryByRole("button", { name: /Editar/ })).toBeNull();
  });
});

describe("Ajustes de aforo con acciones inyectadas (modo mesas)", () => {
  const capacity = () => capacitySettings({ version: 4 });

  it("412 en Aforo: lo escrito sigue en pantalla, dice que alguien lo cambió y ofrece recargar", async () => {
    const patchSettings = stale();
    const { refresh } = pieces({ patchSettings }, <CapacityNumbers />, { settings: capacity() });
    const aforo = region("Aforo");
    await userEvent.click(within(aforo).getByRole("button", { name: "Subir Aforo máximo" }));
    await userEvent.click(within(aforo).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(patchSettings).toHaveBeenCalledTimes(1));
    const sent = (patchSettings.mock.calls[0] as unknown as [{ version: number; patch: { capacity: { seats: number } } }])[0];
    expect(sent.version).toBe(4);
    expect(sent.patch.capacity.seats).toBeGreaterThan(64);
    await waitFor(() => expect(reloadOffer().text).toBe(STALE));
    // Lo escrito no se pierde: el aforo sigue en lo nuevo y se puede volver a guardar.
    expect(within(within(aforo).getByRole("group", { name: "Aforo máximo" })).getByText(String(sent.patch.capacity.seats))).toBeInTheDocument();
    expect(within(aforo).getByRole("button", { name: "Guardar" })).toBeEnabled();
    expect(refresh).not.toHaveBeenCalled();
    expect(a.patchSettingsAction).not.toHaveBeenCalled();
  });

  it("ideal: horario de reservas y confirmación guardan con la acción inyectada", async () => {
    const patchSettings = saved(capacitySettings({ version: 5 }));
    pieces(
      { patchSettings },
      <>
        <ScheduleSection />
        <ConfirmationSection />
      </>,
      { settings: capacity() },
    );
    await userEvent.click(within(region("Confirmación por WhatsApp")).getByRole("switch", { name: "Liberar si no confirman" }));
    await waitFor(() => expect(patchSettings).toHaveBeenCalledWith({ version: 4, patch: { release_unconfirmed: false } }));
    const schedule = region("Horario de reservas");
    await userEvent.click(within(schedule).getByRole("button", { name: "Quitar el turno Cena" }));
    await userEvent.click(within(schedule).getByRole("button", { name: "Guardar" }));
    await waitFor(() =>
      expect(patchSettings).toHaveBeenLastCalledWith({
        version: 4,
        patch: { capacity: { schedule: { model: "shifts", step_minutes: 30, shifts: [{ name: "Comida", from: "13:00", to: "15:00" }] } } },
      }),
    );
  });

  it("solo lectura: aforo, horario y confirmación se ven sin controles", async () => {
    const { container } = pieces(
      {},
      <>
        <CapacityNumbers />
        <ScheduleSection />
        <ConfirmationSection />
      </>,
      { settings: capacity() },
    );
    for (const name of ["Aforo", "Horario de reservas", "Confirmación por WhatsApp"]) {
      const section = region(name);
      for (const role of ["switch", "combobox", "button", "spinbutton", "textbox", "radio"] as const) expect(within(section).queryByRole(role)).toBeNull();
    }
    expect(within(region("Aforo")).getByText("64")).toBeInTheDocument();
    expect(within(region("Horario de reservas")).getByText(/Comida/)).toBeInTheDocument();
    expect(within(region("Horario de reservas")).getByText(/Cena/)).toBeInTheDocument();
    expect(within(region("Confirmación por WhatsApp")).getByText("Pedir que confirmen")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("bloqueos: crea con la acción inyectada y su clave de reintento, y quita con la suya", async () => {
    const createBlock = vi.fn(async () => ({ ok: true as const, data: { block: BLOCK, overlapping_bookings: 2 } }));
    const removeBlock = vi.fn(async () => ({ ok: true as const, data: null }));
    const { refresh } = pieces({ createBlock, removeBlock }, <BlocksSection />, { settings: capacity(), blocks: [BLOCK] });
    const blocks = region("Bloqueos y eventos privados");
    expect(within(blocks).getByText(/Cena de empresa/)).toBeInTheDocument();

    await userEvent.click(within(blocks).getByRole("button", { name: "Bloquear horas" }));
    const dialog = await screen.findByRole("dialog", { name: "Bloquear horas" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Bloquear" }));
    await waitFor(() =>
      expect(createBlock).toHaveBeenCalledWith(
        expect.objectContaining({ label: "Evento privado", from: expect.any(String), until: expect.any(String), date: expect.any(String), idempotencyKey: expect.stringMatching(UUID) }),
      ),
    );
    expect(a.createBlockAction).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Bloquear horas" })).toBeNull());
    expect(refresh).toHaveBeenCalled();

    await userEvent.click(within(blocks).getByRole("button", { name: "Quitar el bloqueo Cena de empresa" }));
    await waitFor(() => expect(removeBlock).toHaveBeenCalledWith({ id: BLOCK.id }));
    expect(a.removeBlockAction).not.toHaveBeenCalled();
  });

  it("bloqueos en solo lectura: la lista, sin «Bloquear horas» ni «Quitar»", () => {
    pieces({}, <BlocksSection />, { settings: capacity(), blocks: [BLOCK] });
    const blocks = region("Bloqueos y eventos privados");
    expect(within(blocks).getByText(/Cena de empresa/)).toBeInTheDocument();
    expect(within(blocks).queryByRole("button")).toBeNull();
  });
});

describe("Plantillas con la lectura inyectada", () => {
  const TEMPLATES: ReservasTemplates = { whatsapp: false, approved: 0, items: [] };

  it("lee con la acción inyectada, no con la de la lite; sin número de WhatsApp lo dice", async () => {
    const templates = vi.fn(async () => ({ ok: true as const, data: TEMPLATES }));
    pieces({ templates }, <ReservasTemplatesSection />);
    expect(await within(region("Plantillas de WhatsApp")).findByText(/no tiene un número de WhatsApp conectado/)).toBeInTheDocument();
    expect(templates).toHaveBeenCalledTimes(1);
    expect(a.reservasTemplatesAction).not.toHaveBeenCalled();
  });

  it("error: lo dice y deja reintentar con la misma acción", async () => {
    const templates = vi
      .fn<NonNullable<ReservasSettingsActions["templates"]>>()
      .mockResolvedValueOnce({ ok: false, status: 503, message: "down" })
      .mockResolvedValueOnce({ ok: true, data: TEMPLATES });
    pieces({ templates }, <ReservasTemplatesSection />);
    await userEvent.click(await within(region("Plantillas de WhatsApp")).findByRole("button", { name: "Reintentar" }));
    expect(await within(region("Plantillas de WhatsApp")).findByText(/no tiene un número de WhatsApp conectado/)).toBeInTheDocument();
    expect(templates).toHaveBeenCalledTimes(2);
  });
});

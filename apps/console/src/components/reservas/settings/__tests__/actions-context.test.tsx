import { readFileSync } from "node:fs";
import path from "node:path";

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { StaffMember } from "@/lib/backend/reservas";

import { LUCIA, servicesSettings, staff } from "../../model/__tests__/fixtures";
import type { ReservasSettingsActions } from "../actions-context";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("next/navigation", async () => (await import("../../__tests__/harness")).navigation);
vi.mock("sonner", async () => (await import("../../__tests__/toasts")).sonner);

const { a, resetMocks, toasts } = await import("../../__tests__/harness");
const { ReservasSettingsActionsProvider } = await import("../actions-context");
const { ReservasPiecesProvider } = await import("../data-provider");
const { TeamSection } = await import("../services-settings");
const { StaffCalendarsSection } = await import("../staff-calendars");

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function pieces(actions: ReservasSettingsActions, members: StaffMember[] = [staff()], refresh = vi.fn()) {
  const view = render(
    <LocaleProvider locale="es">
      <ReservasSettingsActionsProvider value={actions}>
        <ReservasPiecesProvider settings={servicesSettings()} staff={members} refresh={refresh}>
          <TeamSection />
          <StaffCalendarsSection />
        </ReservasPiecesProvider>
      </ReservasSettingsActionsProvider>
    </LocaleProvider>,
  );
  return { ...view, refresh };
}

const team = () => screen.getByRole("region", { name: "Equipo y horarios" });
const calendars = () => screen.getByRole("region", { name: "Calendarios de Google" });

beforeEach(() => resetMocks());

/**
 * Spec 097 (T011; requisitos 1.3 y 1.4): las piezas de Ajustes son las mismas en
 * la consola del cliente y en Negocio del partner. Lo que cambia son las acciones,
 * que llegan por contexto: cada consola inyecta las suyas, y lo que no se inyecta
 * no se ofrece.
 */
describe("Equipo con acciones inyectadas", () => {
  it("ideal: crea con la acción que recibe, con su clave de reintento, y nunca con la de la lite", async () => {
    const createStaff = vi.fn(async () => ({ ok: true as const, data: staff({ id: "00000000-0000-4000-8000-0000000000aa", name: "Marta" }) }));
    const { refresh } = pieces({ createStaff, updateStaff: vi.fn(), archiveStaff: vi.fn() });
    await userEvent.click(within(team()).getByRole("button", { name: "Añadir persona" }));
    const dialog = await screen.findByRole("dialog", { name: "Añadir persona" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Nombre/ }), "Marta");
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(createStaff).toHaveBeenCalledWith({ name: "Marta", email: null, hours: null, idempotencyKey: expect.stringMatching(UUID) }));
    expect(a.createStaffAction).not.toHaveBeenCalled();
    expect(toasts.success).toHaveBeenCalledWith("Guardado.");
    expect(refresh).toHaveBeenCalled();
  });

  it("ideal: edita y archiva con las acciones que recibe; un 409 dice cuántas reservas tiene", async () => {
    const updateStaff = vi.fn(async () => ({ ok: true as const, data: staff({ name: "Lucía Pérez" }) }));
    const archiveStaff = vi.fn(async () => ({ ok: false as const, status: 409, message: "", code: "live_reservations", info: { count: 2 } }));
    pieces({ createStaff: vi.fn(), updateStaff, archiveStaff });

    await userEvent.click(within(team()).getByRole("button", { name: "Editar a Lucía" }));
    const dialog = await screen.findByRole("dialog", { name: "Editar persona" });
    const name = within(dialog).getByRole("textbox", { name: /Nombre/ });
    await userEvent.clear(name);
    await userEvent.type(name, "Lucía Pérez");
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(updateStaff).toHaveBeenCalledWith({ id: LUCIA, name: "Lucía Pérez", email: null, hours: null }));
    expect(a.updateStaffAction).not.toHaveBeenCalled();

    await userEvent.click(within(team()).getByRole("button", { name: "Archivar a Lucía" }));
    const confirm = await screen.findByRole("dialog", { name: "¿Archivar a Lucía?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Archivar" }));
    expect(await within(confirm).findByText("Tiene 2 reservas próximas. Muévelas o cancélalas antes de archivar.")).toBeInTheDocument();
    expect(archiveStaff).toHaveBeenCalledWith({ id: LUCIA });
    expect(a.archiveStaffAction).not.toHaveBeenCalled();
  });

  it("error: una llamada inyectada que no llega al servidor se dice y suelta el botón", async () => {
    const createStaff = vi.fn(() => Promise.reject(new Error("Failed to fetch")));
    pieces({ createStaff, updateStaff: vi.fn(), archiveStaff: vi.fn() });
    await userEvent.click(within(team()).getByRole("button", { name: "Añadir persona" }));
    const dialog = await screen.findByRole("dialog", { name: "Añadir persona" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Nombre/ }), "Marta");
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("No se pudo hablar con el servidor.");
    expect(within(dialog).getByRole("button", { name: "Guardar" })).not.toHaveAttribute("aria-busy", "true");
  });

  it("solo lectura: sin las acciones de escribir no ofrece ningún botón, y enseña el equipo entero", async () => {
    const { container } = pieces({}, [staff(), staff({ id: "00000000-0000-4000-8000-0000000000bb", name: "Tomás", hours: servicesSettings().business_hours })]);
    expect(within(team()).getByText("Lucía")).toBeInTheDocument();
    expect(within(team()).getByText("Tomás")).toBeInTheDocument();
    expect(within(team()).queryByRole("button")).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("solo lectura: la fila del calendario dice el estado y la cuenta, sin conectar, elegir ni desconectar", async () => {
    pieces({ createStaff: vi.fn(), updateStaff: vi.fn(), archiveStaff: vi.fn() }, [
      staff(),
      staff({
        id: "00000000-0000-4000-8000-0000000000cc",
        name: "Andrea",
        calendar: { status: "connected", account: "andrea@gmail.com", calendar_name: "andrea@gmail.com", last_sync_at: null },
      }),
      staff({ id: "00000000-0000-4000-8000-0000000000dd", name: "Pablo", calendar: { status: "needs_reauth", account: "pablo@gmail.com" } }),
    ]);
    const rows = within(calendars()).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).getByText("Sin conectar")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("andrea@gmail.com")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("pablo@gmail.com")).toBeInTheDocument();
    // Decisión 4: el partner no elige calendario ni va a Google. Sin las acciones del enlace, ni eso.
    expect(within(calendars()).queryByRole("button")).toBeNull();
    // Sin la acción de comprobar, volver de Google no pregunta nada.
    expect(a.refreshStaffCalendarAction).not.toHaveBeenCalled();
  });

  it("las piezas no importan las acciones de la lite: las reciben", () => {
    for (const file of ["services-settings.tsx", "staff-calendars.tsx", "center-calendar.tsx", "capacity-settings.tsx"]) {
      const source = readFileSync(path.join(__dirname, "..", file), "utf8");
      expect(source, file).not.toMatch(/@\/app\/\(console\)\/reservas\/actions/);
    }
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { ViewRef, a, renderView, resetMocks, toasts } from "../../__tests__/harness";
import type { ReservasData } from "../../context";
import { capacitySettings, notices, service, servicesSettings, staff } from "../../model/__tests__/fixtures";
import type { ReservasSettings } from "@/lib/backend/reservas";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("next/navigation", async () => (await import("../../__tests__/harness")).navigation);
vi.mock("sonner", async () => (await import("../../__tests__/toasts")).sonner);
ViewRef.current = (await import("../../reservas-view")).ReservasView;

function data(settings: ReservasSettings): ReservasData {
  return {
    settings,
    staff: [staff()],
    services: [service()],
    bookings: null,
    occupancy: null,
    blocks: null,
    waitlist: null,
    offers: null,
  };
}

function open(settings: Partial<ReservasSettings> = {}, locale: "es" | "en" = "es") {
  return renderView(data(servicesSettings({ notices: notices(), ...settings })), { url: { tab: "settings" }, locale });
}

const reminders = (name = "Recordatorios") => screen.getByRole("region", { name });
const when = (name = "Cuándo avisar") => within(reminders()).getByRole("group", { name });
const quiet = (name = "Sin avisos de noche") => within(when()).getByRole("group", { name });
const select = (scope: HTMLElement, name: string) => within(scope).getByRole("combobox", { name }) as HTMLSelectElement;
const shown = (s: HTMLSelectElement) => s.selectedOptions[0]?.textContent;
const labels = (s: HTMLSelectElement) => Array.from(s.options).map((o) => o.textContent);

beforeEach(() => resetMocks());

/**
 * Spec 091 (T045; requisitos 5.1, 5.2, 5.6): «Cuándo avisar» in the Ajustes of
 * Servicios — two notices, each with its switch and its hours between the
 * server's `min` and `max`, and the quiet window in the business's format.
 */
describe("Ajustes · Servicios · Cuándo avisar", () => {
  it("ideal: the two switches of today, without «24 horas antes», then the two notices and the quiet window", async () => {
    open();
    const section = reminders();
    // 5.2: today's switches stay and decide *what* a notice says.
    expect(within(section).getByRole("switch", { name: "Recordatorio por WhatsApp" })).toBeChecked();
    expect(within(section).getByRole("switch", { name: "Pedir que confirmen la asistencia" })).toBeChecked();
    expect(within(section).queryByText(/24 horas antes/)).toBeNull();

    const group = when();
    expect(within(group).getByRole("switch", { name: "Primer aviso" })).toBeChecked();
    expect(within(group).getByRole("switch", { name: "Segundo aviso" })).toBeChecked();
    const first = select(group, "Primer aviso");
    const second = select(group, "Segundo aviso");
    expect(shown(first)).toBe("24 h antes");
    expect(shown(second)).toBe("6 h antes");
    // The margins are the server's: 12–72 and 2–12, one option per hour.
    expect(first.options).toHaveLength(61);
    expect(labels(first)[0]).toBe("12 h antes");
    expect(labels(first).at(-1)).toBe("72 h antes");
    expect(labels(second)).toEqual(["2 h antes", "3 h antes", "4 h antes", "5 h antes", "6 h antes", "7 h antes", "8 h antes", "9 h antes", "10 h antes", "11 h antes", "12 h antes"]);
    expect(within(group).getByText("Entre 12 y 72 horas antes de la cita.")).toBeInTheDocument();
    expect(within(group).getByText("Entre 2 y 12 horas antes de la cita.")).toBeInTheDocument();

    // The window: no switch (it cannot be turned off), and one line on what happens inside.
    const night = quiet();
    expect(within(night).queryByRole("switch")).toBeNull();
    expect(shown(select(night, "Desde"))).toBe("21:00");
    expect(shown(select(night, "Hasta"))).toBe("08:00");
    expect(within(night).getByText("Un aviso que caiga dentro de esta franja sale al final de ella, si aún falta 1 hora o más para la cita.")).toBeInTheDocument();
    expect(await axeViolations(section)).toEqual([]);
  });

  it("ideal: each change saves at once, with the version it read and only what changed", async () => {
    a.patchSettingsAction.mockResolvedValue({ ok: true, data: servicesSettings({ notices: notices(), version: 5 }) });
    open();
    const first = select(when(), "Primer aviso");
    await userEvent.selectOptions(first, "48");
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenCalledWith({ version: 4, patch: { notices: { first: { hours: 48 } } } }));
    // What was chosen shows at once, until the new read arrives.
    expect(shown(first)).toBe("48 h antes");
    expect(toasts.success).toHaveBeenCalledWith("Guardado.");

    await userEvent.click(within(when()).getByRole("switch", { name: "Segundo aviso" }));
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenLastCalledWith({ version: 5, patch: { notices: { second: { enabled: false } } } }));
    await userEvent.selectOptions(select(quiet(), "Hasta"), "7");
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenLastCalledWith({ version: 5, patch: { notices: { quiet: { until: 7 } } } }));
    await userEvent.selectOptions(select(quiet(), "Desde"), "22");
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenLastCalledWith({ version: 5, patch: { notices: { quiet: { from: 22 } } } }));
  });

  it("partial: a notice that is off keeps its hours, which can still be set", async () => {
    a.patchSettingsAction.mockResolvedValue({ ok: true, data: servicesSettings({ version: 5 }) });
    open({ notices: notices({ second: { enabled: false, hours: 4 } }) });
    const group = when();
    expect(within(group).getByRole("switch", { name: "Primer aviso" })).toBeChecked();
    expect(within(group).getByRole("switch", { name: "Segundo aviso" })).not.toBeChecked();
    const second = select(group, "Segundo aviso");
    expect(shown(second)).toBe("4 h antes");
    expect(second).not.toHaveAttribute("aria-disabled");
    await userEvent.selectOptions(second, "3");
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenCalledWith({ version: 4, patch: { notices: { second: { hours: 3 } } } }));
  });

  it("loading: while a change is saving the controls are busy, and a second change sends nothing", async () => {
    a.patchSettingsAction.mockImplementation(() => new Promise(() => undefined));
    open();
    await userEvent.selectOptions(select(when(), "Primer aviso"), "36");
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenCalledTimes(1));
    const group = when();
    expect(within(group).getByRole("switch", { name: "Primer aviso" })).toHaveAttribute("aria-disabled", "true");
    expect(within(group).getByRole("switch", { name: "Segundo aviso" })).toHaveAttribute("aria-disabled", "true");
    // Not `disabled`: that would drop the focus of the select the person is on.
    expect(select(group, "Primer aviso")).toHaveAttribute("aria-disabled", "true");
    expect(select(quiet(), "Desde")).toHaveAttribute("aria-disabled", "true");
    await userEvent.selectOptions(select(group, "Segundo aviso"), "3");
    await userEvent.selectOptions(select(quiet(), "Hasta"), "9");
    await userEvent.click(within(group).getByRole("switch", { name: "Segundo aviso" }));
    expect(a.patchSettingsAction).toHaveBeenCalledTimes(1);
  });

  it("empty: Aforo shows no «Cuándo avisar» — it picks its notices with the confirmation", () => {
    renderView(
      { ...data(capacitySettings()), staff: null, services: null, blocks: [] },
      { url: { tab: "settings" } },
    );
    expect(screen.queryByRole("group", { name: "Cuándo avisar" })).toBeNull();
    expect(screen.queryByRole("switch", { name: "Primer aviso" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Sin avisos de noche" })).toBeNull();
  });

  it("empty: Servicios from an API without `notices` keeps the two switches and nothing else", () => {
    renderView(data(servicesSettings()), { url: { tab: "settings" } });
    expect(within(reminders()).getByRole("switch", { name: "Recordatorio por WhatsApp" })).toBeInTheDocument();
    expect(within(reminders()).getByRole("switch", { name: "Pedir que confirmen la asistencia" })).toBeInTheDocument();
    expect(within(reminders()).queryByRole("group", { name: "Cuándo avisar" })).toBeNull();
  });

  it("error 422: said next to the field the API names, in words — never the API's text, never a toast", async () => {
    // The only 422 the dropdowns can reach: the first down to 12 with the second at 12.
    a.patchSettingsAction.mockResolvedValueOnce({
      ok: false,
      status: 422,
      message: "invalid",
      code: "invalid",
      info: { field: "notices.second.hours", message: "El segundo aviso tiene que salir más cerca de la cita que el primero." },
    });
    open({ notices: notices({ second: { hours: 12 } }) });
    const first = select(when(), "Primer aviso");
    await userEvent.selectOptions(first, "12");
    await waitFor(() => expect(a.patchSettingsAction).toHaveBeenCalledWith({ version: 4, patch: { notices: { first: { hours: 12 } } } }));
    const second = select(when(), "Segundo aviso");
    await waitFor(() => expect(second).toHaveAttribute("aria-invalid", "true"));
    expect(second).toHaveAccessibleDescription(/El segundo aviso tiene que salir más cerca de la cita que el primero\./);
    expect(within(when()).getByRole("alert")).toHaveTextContent("El segundo aviso tiene que salir más cerca de la cita que el primero.");
    expect(first).not.toHaveAttribute("aria-invalid");
    // What is stored comes back; nothing went to a toast.
    expect(shown(first)).toBe("24 h antes");
    expect(toasts.error).not.toHaveBeenCalled();

    // The next save that goes through clears it.
    a.patchSettingsAction.mockResolvedValueOnce({ ok: true, data: servicesSettings({ notices: notices(), version: 5 }) });
    await userEvent.selectOptions(first, "36");
    await waitFor(() => expect(select(when(), "Segundo aviso")).not.toHaveAttribute("aria-invalid"));
    expect(within(when()).queryByRole("alert")).toBeNull();
  });

  it("error 422: each field of the contract has its sentence, with the server's margins in the business's format", async () => {
    open({ clock: "12h" });
    const refuse = (field: string) =>
      a.patchSettingsAction.mockResolvedValueOnce({ ok: false, status: 422, message: "invalid", code: "invalid", info: { field, message: "…" } });

    refuse("notices.first.hours");
    await userEvent.selectOptions(select(when(), "Primer aviso"), "30");
    expect(await within(when()).findByRole("alert")).toHaveTextContent("El primer aviso va entre 12 y 72 horas antes.");
    expect(select(when(), "Primer aviso")).toHaveAttribute("aria-invalid", "true");

    refuse("notices.second.hours");
    await userEvent.selectOptions(select(when(), "Segundo aviso"), "5");
    await waitFor(() => expect(within(when()).getByRole("alert")).toHaveTextContent("El segundo aviso va entre 2 y 12 horas antes."));

    refuse("notices.quiet.from");
    await userEvent.selectOptions(select(quiet(), "Desde"), "20");
    await waitFor(() => expect(within(quiet()).getByRole("alert")).toHaveTextContent("La franja sin avisos empieza entre las 6:00 p. m. y las 11:00 p. m."));
    expect(select(quiet(), "Desde")).toHaveAttribute("aria-invalid", "true");

    refuse("notices.quiet.until");
    await userEvent.selectOptions(select(quiet(), "Hasta"), "6");
    await waitFor(() => expect(within(quiet()).getByRole("alert")).toHaveTextContent("La franja sin avisos termina entre las 5:00 a. m. y las 11:00 a. m."));
    expect(toasts.error).not.toHaveBeenCalled();
  });

  // Spec 097 (4.3): a 412 offers to reload instead of reading again by itself.
  it("error 412: someone changed it meanwhile — said, what is stored comes back, and reloading is offered, not done", async () => {
    a.patchSettingsAction.mockResolvedValueOnce({ ok: false, status: 412, message: "", code: "stale" });
    open();
    const until = select(quiet(), "Hasta");
    a.reservasScreenAction.mockClear();
    await userEvent.selectOptions(until, "10");
    await waitFor(() =>
      expect(toasts.error).toHaveBeenCalledWith(
        "No se guardó: alguien cambió estos ajustes mientras tanto. Recarga para ver lo último. Lo que no esté guardado se perderá al recargar.",
        expect.objectContaining({ action: expect.objectContaining({ label: "Recargar" }) }),
      ),
    );
    expect(a.reservasScreenAction).not.toHaveBeenCalled();
    expect(shown(select(quiet(), "Hasta"))).toBe("08:00");
    expect(within(when()).queryByRole("alert")).toBeNull();
  });

  describe("the quiet window in the business's format (spec 091, 1.4)", () => {
    it("12 h: «9:00 p. m.» to «8:00 a. m.», the value stays the hour", async () => {
      a.patchSettingsAction.mockResolvedValue({ ok: true, data: servicesSettings({ version: 5 }) });
      open({ clock: "12h" });
      const from = select(quiet(), "Desde");
      const until = select(quiet(), "Hasta");
      expect(shown(from)).toBe("9:00 p. m.");
      expect(shown(until)).toBe("8:00 a. m.");
      expect(labels(from)).toEqual(["6:00 p. m.", "7:00 p. m.", "8:00 p. m.", "9:00 p. m.", "10:00 p. m.", "11:00 p. m."]);
      expect(labels(until)).toEqual(["5:00 a. m.", "6:00 a. m.", "7:00 a. m.", "8:00 a. m.", "9:00 a. m.", "10:00 a. m.", "11:00 a. m."]);
      expect(from).toHaveValue("21");
      await userEvent.selectOptions(from, "23");
      await waitFor(() => expect(a.patchSettingsAction).toHaveBeenCalledWith({ version: 4, patch: { notices: { quiet: { from: 23 } } } }));
    });

    it("12 h in English: «9:00 PM»", () => {
      open({ clock: "12h" }, "en");
      const night = within(screen.getByRole("group", { name: "When to notify" })).getByRole("group", { name: "No notices at night" });
      expect(shown(select(night, "From"))).toBe("9:00 PM");
      expect(shown(select(night, "Until"))).toBe("8:00 AM");
    });

    it("24 h: «21:00» to «08:00», as the business has always read it", () => {
      open({ clock: "24h" });
      const from = select(quiet(), "Desde");
      expect(labels(from)).toEqual(["18:00", "19:00", "20:00", "21:00", "22:00", "23:00"]);
      expect(labels(select(quiet(), "Hasta"))).toEqual(["05:00", "06:00", "07:00", "08:00", "09:00", "10:00", "11:00"]);
    });
  });
});

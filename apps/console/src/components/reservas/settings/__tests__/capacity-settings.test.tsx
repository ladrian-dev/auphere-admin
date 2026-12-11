import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import type { StaffCalendar } from "@/lib/backend/reservas";

import { ViewRef, a, renderView, resetMocks, router, toasts } from "../../__tests__/harness";
import type { ReservasData } from "../../context";
import { capacitySettings } from "../../model/__tests__/fixtures";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("next/navigation", async () => (await import("../../__tests__/harness")).navigation);
vi.mock("sonner", async () => (await import("../../__tests__/toasts")).sonner);
ViewRef.current = (await import("../../reservas-view")).ReservasView;

/**
 * Spec 100 (T041; requisitos 1.5 y 9.1): en aforo no hay profesionales, así
 * que Ajustes de la consola del cliente enseña el calendario del centro en su
 * propio bloque, con lo mismo que en servicios: ir a Google, copiar el enlace,
 * elegir el calendario y desconectar.
 */
const assign = vi.fn();

function data(center: StaffCalendar | undefined): ReservasData {
  return {
    settings: capacitySettings(center ? { center_calendar: center } : {}),
    staff: null,
    services: null,
    bookings: null,
    occupancy: null,
    blocks: [],
    waitlist: null,
    offers: null,
  };
}

const open = (center: StaffCalendar | undefined) => renderView(data(center), { url: { tab: "settings" } });
const block = () => screen.getByRole("region", { name: "Calendarios de Google" });

beforeEach(() => {
  resetMocks();
  assign.mockReset();
  vi.stubGlobal("location", Object.assign(new URL("https://console.test/reservas?tab=settings"), { assign }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Ajustes · Aforo · calendario del centro", () => {
  it("enseña la fila del centro en su propio bloque, sin profesionales, con la cuenta y el calendario", async () => {
    open({ status: "connected", account: "reservas@trattoria.it", calendar_name: "Mesas", last_sync_at: null });
    const rows = within(block()).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveAccessibleName("Calendario del centro");
    expect(within(rows[0]!).getByText("reservas@trattoria.it · Mesas")).toBeInTheDocument();
    expect(within(block()).queryByText(/equipo/)).toBeNull();
    expect(await axeViolations(block())).toEqual([]);
  });

  it("sin conectar: «Ir a Google» con la acción del centro", async () => {
    a.connectCenterCalendarAction.mockResolvedValue({ ok: true, data: { redirect_url: "https://google.test/auth/c" } });
    open({ status: "none" });
    await userEvent.click(within(block()).getByRole("button", { name: "Conectar el calendario del centro" }));
    const dialog = await screen.findByRole("dialog", { name: "Conectar el calendario del centro" });
    // En aforo, lo que se apunta son personas, no servicios ni profesionales.
    expect(within(dialog).getByText(/número de personas/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Ir a Google" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://google.test/auth/c"));
  });

  it("vuelve de Google aquí también: calendar_return=center comprueba y limpia la dirección", async () => {
    vi.stubGlobal("location", Object.assign(new URL("https://console.test/reservas?tab=settings&calendar_return=center&status=success"), { assign }));
    a.refreshCenterCalendarAction.mockResolvedValue({ ok: true, data: { status: "connected", account: "reservas@trattoria.it", calendar_name: "Mesas" } });
    open({ status: "pending" });
    await waitFor(() => expect(a.refreshCenterCalendarAction).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Calendario del centro conectado."));
    expect(String(router.replace.mock.calls[0]?.[0])).not.toContain("calendar_return");
  });

  it("una API sin el calendario del centro no pinta el bloque", () => {
    open(undefined);
    expect(screen.queryByRole("region", { name: "Calendarios de Google" })).toBeNull();
  });
});

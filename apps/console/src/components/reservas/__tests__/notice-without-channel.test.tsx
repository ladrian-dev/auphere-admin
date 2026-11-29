import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { t } from "@/i18n/messages";

import type { ReservasData } from "../context";
import { BARBA, MARCOS, TODAY, booking, detail, service, servicesSettings, staff, weekHours } from "../model/__tests__/fixtures";
import { ViewRef, a, renderView, resetMocks } from "./harness";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("./harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("./harness")).a);
vi.mock("next/navigation", async () => (await import("./harness")).navigation);
vi.mock("sonner", async () => (await import("./toasts")).sonner);
ViewRef.current = (await import("../reservas-view")).ReservasView;

const GALI = booking({
  local: { date: TODAY, start: "17:30", end: "18:15" },
  contact: { name: "Gali", phone: null, conversation_id: null },
});

function data(): ReservasData {
  return {
    settings: servicesSettings(),
    staff: [staff(), staff({ id: MARCOS, name: "Marcos Ibáñez", position: 2, effective_hours: weekHours({ thursday: [] }) })],
    services: [service(), service({ id: BARBA, name: "Barba", duration_minutes: 30, price: { kind: "none" } })],
    bookings: { items: [GALI], closed_days: [], truncated: false },
    occupancy: null,
    blocks: null,
    waitlist: { enabled: true, items: [] },
    offers: null,
  };
}

beforeEach(() => resetMocks());

/**
 * Spec 086 (T030, requisito 4.2): a reminder that did not go out because the
 * contact has nowhere to be written to (an Instagram or Messenger contact
 * without a phone) is skipped with `no_channel`, and the booking says so in its
 * history, with its own reason — not as «the send failed».
 */
describe("a notice without a channel", () => {
  it("the booking's history says it was not sent and why", async () => {
    a.bookingDetailAction.mockResolvedValue({
      ok: true,
      data: detail({
        ...GALI,
        events: [
          { kind: "created", at: "2026-10-21T13:00:00Z", actor: { kind: "agent", name: null }, data: { channel: "whatsapp" } },
          { kind: "notify_failed", at: "2026-10-21T13:01:00Z", actor: { kind: "system", name: null }, data: { kind: "reminder", why: "no_channel" } },
        ],
      }),
    });
    renderView(data());
    await userEvent.click(screen.getByRole("button", { name: /Gali · Corte y barba · Confirmada/ }));
    const sheet = await screen.findByRole("dialog", { name: "Reserva de Gali" });
    // Revisión de la fase 3: an Instagram or Messenger contact without a phone is not «no
    // WhatsApp connected» — the business has one; the contact has no number to write to.
    const line = await within(sheet).findByText(t("es", "reservas.event.notifyFailed.noChannel"));
    expect(line).toHaveTextContent("No se avisó: el contacto no tiene un teléfono al que escribir.");
    expect(line.closest("li")).toHaveClass("text-destructive");
    expect(within(sheet).queryByText(/el envío falló/)).toBeNull();
    expect(within(sheet).queryByText(/WhatsApp conectado/)).toBeNull();
  });
});

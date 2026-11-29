import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import type { ContactSummary } from "@/lib/backend/contacts";

import type { ReservasData } from "../context";
import { TODAY, service, servicesSettings, staff } from "../model/__tests__/fixtures";
import { newBookingHref, parseNewParam } from "../model/url-state";
import { ViewRef, a, renderView, resetMocks, router } from "./harness";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("./harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("./harness")).a);
vi.mock("next/navigation", async () => (await import("./harness")).navigation);
vi.mock("sonner", async () => (await import("./toasts")).sonner);
ViewRef.current = (await import("../reservas-view")).ReservasView;

const GALI_ID = "00000000-0000-4000-8000-0000000000c1";
const GALI: ContactSummary = {
  id: GALI_ID,
  name: "Gali",
  phone: null,
  username: "gali.ok",
  channels: ["instagram"],
  last_activity_at: "2026-11-28T18:02:00Z",
  has_avatar: true,
};

function data(): ReservasData {
  return {
    settings: servicesSettings(),
    staff: [staff()],
    services: [service()],
    bookings: { items: [], closed_days: [], truncated: false },
    occupancy: null,
    blocks: null,
    waitlist: { enabled: true, items: [] },
    offers: null,
  };
}

beforeEach(() => {
  resetMocks();
  a.serviceSlotsAction.mockResolvedValue({ ok: true, data: { date: TODAY, closed: false, slots: [] } });
});

/** Spec 086 (T040, requisito 3): «Crear reserva» from a conversation opens «Nueva reserva» with that contact. */
describe("Reservas · a new booking for a contact of the Inbox", () => {
  it("the link and what Reservas reads of it", () => {
    expect(newBookingHref(GALI_ID)).toBe(`/reservas?new=1&contact=${GALI_ID}`);
    expect(parseNewParam({ new: "1", contact: GALI_ID })).toEqual({ contact: GALI_ID, missing: false });
    expect(parseNewParam({ new: "1", contact: "nope" })).toEqual({ contact: null, missing: true });
    expect(parseNewParam({ new: "1" })).toEqual({ contact: null, missing: false });
    expect(parseNewParam({ new: "yes", contact: GALI_ID })).toBeNull();
    expect(parseNewParam({})).toBeNull();
  });

  it("asks for the contact, opens «Nueva reserva» with it picked, and takes the link off the address", async () => {
    a.getContactAction.mockResolvedValue({ ok: true, data: GALI });
    renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    expect(a.getContactAction).toHaveBeenCalledWith({ id: GALI_ID });
    expect(await within(dialog).findByRole("group", { name: "Contacto elegido" })).toHaveTextContent("Gali");
    expect(within(dialog).getByRole("combobox", { name: /Cliente/ })).toHaveValue("Gali");
    expect(within(dialog).getByRole("textbox", { name: /Teléfono/ })).toHaveAccessibleDescription(/Gali no tiene teléfono guardado/);
    expect(router.replace).toHaveBeenCalledWith("/reservas", { scroll: false });
    // Nothing typed yet: closing does not ask.
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Nueva reserva" })).toBeNull());
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("an id that is no contact (any more) opens it empty, and says so", async () => {
    a.getContactAction.mockResolvedValue({ ok: false, status: 404, message: "", code: null });
    renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    expect(await within(dialog).findByText("No encontramos ese contacto. Búscalo o escribe sus datos.")).toBeInTheDocument();
    expect(within(dialog).getByRole("combobox", { name: /Cliente/ })).toHaveValue("");
    expect(within(dialog).queryByRole("group", { name: "Contacto elegido" })).toBeNull();
    expect(router.replace).toHaveBeenCalledWith("/reservas", { scroll: false });
  });

  // ── the UI review of 2026-11-29 ──

  /** A `getContactAction` that answers when the test says. */
  function slowContact() {
    let answer: (res: unknown) => void = () => undefined;
    a.getContactAction.mockImplementation(() => new Promise((r) => (answer = r)));
    return (res: unknown) => act(async () => answer(res));
  }

  it("opens «Nueva reserva» at once, with a placeholder where the contact goes, and the contact lands in that same dialog", async () => {
    const answer = slowContact();
    renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    expect(within(dialog).getByRole("status", { name: "Cargando el contacto" })).toBeInTheDocument();
    expect(await axeViolations()).toEqual([]);

    await answer({ ok: true, data: GALI });
    expect(await within(dialog).findByRole("group", { name: "Contacto elegido" })).toHaveTextContent("Gali");
    expect(within(dialog).queryByRole("status", { name: "Cargando el contacto" })).toBeNull();
    expect(screen.getByRole("dialog", { name: "Nueva reserva" })).toBe(dialog);
    expect(within(dialog).getByText("Contacto elegido: Gali")).toHaveAttribute("role", "status");
    // A contact that came with the link is not something typed: closing does not ask.
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Nueva reserva" })).toBeNull());
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("what is typed while the contact loads stays: the late contact does not overwrite it", async () => {
    const answer = slowContact();
    renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    await userEvent.type(within(dialog).getByRole("combobox", { name: /Cliente/ }), "Vera");
    expect(within(dialog).queryByRole("status", { name: "Cargando el contacto" })).toBeNull();
    await answer({ ok: true, data: GALI });
    expect(within(dialog).getByRole("combobox", { name: /Cliente/ })).toHaveValue("Vera");
    expect(within(dialog).queryByRole("group", { name: "Contacto elegido" })).toBeNull();
  });

  it("closed before the contact arrived, it does not open again", async () => {
    const answer = slowContact();
    renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
    await screen.findByRole("dialog", { name: "Nueva reserva" });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Nueva reserva" })).toBeNull());
    await answer({ ok: true, data: GALI });
    expect(screen.queryByRole("dialog")).toBeNull();
    // The link was read all the same: off the address.
    expect(router.replace).toHaveBeenCalledWith("/reservas", { scroll: false });
  });

  it("another «Nueva reserva» opened meanwhile is the person's: the late contact does not replace it", async () => {
    const answer = slowContact();
    renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
    await screen.findByRole("dialog", { name: "Nueva reserva" });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Nueva reserva" })).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
    const mine = await screen.findByRole("dialog", { name: "Nueva reserva" });
    await answer({ ok: true, data: GALI });
    expect(within(mine).queryByRole("group", { name: "Contacto elegido" })).toBeNull();
    expect(within(mine).getByRole("combobox", { name: /Cliente/ })).toHaveValue("");
  });

  describe("a session that expired while the contact was asked for", () => {
    const link = `/reservas?new=1&contact=${GALI_ID}`;
    const signIn = `/login?from=${encodeURIComponent(link)}`;
    beforeEach(() => window.history.replaceState(null, "", link));
    afterEach(() => window.history.replaceState(null, "", "/"));

    it("says so with the link to sign in and come back to this contact, not «No encontramos»; closing goes there", async () => {
      a.getContactAction.mockResolvedValue({ ok: false, status: 401, message: "unauthenticated", code: "session_expired" });
      renderView(data(), { newBooking: { contact: GALI_ID, missing: false } });
      const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
      const alert = await within(dialog).findByRole("alert");
      expect(alert).toHaveTextContent("Tu sesión caducó. Vuelve a iniciar sesión.");
      expect(within(alert).getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", signIn);
      expect(within(dialog).queryByText(/No encontramos/)).toBeNull();
      expect(within(dialog).queryByRole("status", { name: "Cargando el contacto" })).toBeNull();
      // The address keeps the link, so signing in comes back to it.
      expect(router.replace).not.toHaveBeenCalledWith("/reservas", { scroll: false });
      await userEvent.keyboard("{Escape}");
      await waitFor(() => expect(router.replace).toHaveBeenCalledWith(signIn));
    });
  });

  it("a contact that is not an id is not asked for: empty, with the notice", async () => {
    renderView(data(), { newBooking: { contact: null, missing: true } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    expect(a.getContactAction).not.toHaveBeenCalled();
    expect(within(dialog).getByText("No encontramos ese contacto. Búscalo o escribe sus datos.")).toBeInTheDocument();
  });

  it("without the Inbox the contact is not asked for: «Nueva reserva» as today, nothing said", async () => {
    renderView(data(), { hasInbox: false, newBooking: { contact: GALI_ID, missing: false } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    expect(a.getContactAction).not.toHaveBeenCalled();
    expect(within(dialog).getByRole("textbox", { name: /Cliente/ })).toHaveValue("");
    expect(within(dialog).queryByText(/No encontramos/)).toBeNull();
  });

  it("?new=1 alone opens it empty, without a notice", async () => {
    renderView(data(), { newBooking: { contact: null, missing: false } });
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    expect(a.getContactAction).not.toHaveBeenCalled();
    expect(within(dialog).queryByText(/No encontramos/)).toBeNull();
  });
});

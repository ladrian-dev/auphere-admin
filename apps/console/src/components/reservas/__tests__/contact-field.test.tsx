import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { ContactSummary } from "@/lib/backend/contacts";

import type { ReservasData } from "../context";
import {
  BARBA,
  CORTE,
  LUCIA,
  TODAY,
  booking,
  capacityBooking,
  capacitySettings,
  occupancyDay,
  service,
  servicesSettings,
  staff,
  waitlistEntry,
} from "../model/__tests__/fixtures";
import { ViewRef, a, renderView, resetMocks, toasts } from "./harness";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("./harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("./harness")).a);
vi.mock("next/navigation", async () => (await import("./harness")).navigation);
vi.mock("sonner", async () => (await import("./toasts")).sonner);
ViewRef.current = (await import("../reservas-view")).ReservasView;
const { ContactField, useContactChoice } = await import("../contact-field");

const GALI_ID = "00000000-0000-4000-8000-0000000000c1";
const GALA_ID = "00000000-0000-4000-8000-0000000000c2";
/** Contract §1: an Instagram contact without a phone, and one with both channels and a phone without its `+`. */
const GALI: ContactSummary = {
  id: GALI_ID,
  name: "Gali",
  phone: null,
  username: "gali.ok",
  channels: ["instagram"],
  last_activity_at: "2026-11-28T18:02:00Z",
  has_avatar: true,
};
const GALA: ContactSummary = {
  id: GALA_ID,
  name: "Gala Ruiz",
  phone: "34600111222",
  username: null,
  channels: ["whatsapp", "instagram"],
  last_activity_at: "2026-11-27T10:00:00Z",
  has_avatar: false,
};
const found = (...items: ContactSummary[]) => ({ ok: true as const, data: { items } });

function Probe({ enabled = true, onSubmit = vi.fn() }: { enabled?: boolean; onSubmit?: () => void }) {
  const choice = useContactChoice(null);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <ContactField choice={choice} enabled={enabled} label="Cliente" required requiredLabel="Obligatorio" />
      <label htmlFor="probe-phone">Teléfono</label>
      <input id="probe-phone" value={choice.phone} onChange={(e) => choice.setPhone(e.target.value)} />
      <span data-testid="customer">{choice.customerId ?? "none"}</span>
      <span data-testid="needs-phone">{String(choice.needsPhone)}</span>
    </form>
  );
}

function probe(o: { enabled?: boolean; onSubmit?: () => void } = {}) {
  return render(
    <LocaleProvider locale="es">
      <Probe {...o} />
    </LocaleProvider>,
  );
}

const field = () => screen.getByRole("combobox", { name: /Cliente/ });

beforeEach(() => resetMocks());

/** Spec 086 (T038, requisitos 2.1, 2.4, 2.8, 5.3): the client field offers the contacts that already exist. */
describe("ContactField", () => {
  it("offers suggestions while typing, after a pause and from two letters, with the channel and the phone or @username", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    probe();
    await userEvent.type(field(), "g");
    await new Promise((r) => setTimeout(r, 350));
    expect(a.searchContactsAction).not.toHaveBeenCalled();
    expect(field()).toHaveAttribute("aria-expanded", "false");

    await userEvent.type(field(), "al");
    const list = await screen.findByRole("listbox", { name: "Contactos que coinciden" });
    // Typed in one go: one search, for what was there when the typing paused.
    expect(a.searchContactsAction).toHaveBeenCalledTimes(1);
    expect(a.searchContactsAction).toHaveBeenCalledWith({ q: "gal" });
    expect(field()).toHaveAttribute("aria-expanded", "true");
    expect(field()).toHaveAttribute("aria-controls", list.id);

    const [gali, gala] = within(list).getAllByRole("option");
    expect(gali).toHaveAccessibleName(/Gali/);
    expect(gali).toHaveAccessibleName(/Instagram/);
    expect(gali).toHaveTextContent("@gali.ok");
    expect(gali!.querySelector('[data-slot="brand-logo"]')).not.toBeNull();
    expect(gala).toHaveAccessibleName(/WhatsApp/);
    expect(gala).toHaveAccessibleName(/Instagram/);
    expect(gala).toHaveTextContent("+34600111222");
  });

  it("keyboard: the arrows move, Escape closes, Enter picks without sending the form", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    const onSubmit = vi.fn();
    probe({ onSubmit });
    await userEvent.type(field(), "ga");
    const list = await screen.findByRole("listbox");
    const [gali, gala] = within(list).getAllByRole("option");
    expect(field()).not.toHaveAttribute("aria-activedescendant");

    await userEvent.keyboard("{ArrowDown}");
    expect(field()).toHaveAttribute("aria-activedescendant", gali!.id);
    expect(gali).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{ArrowDown}");
    expect(field()).toHaveAttribute("aria-activedescendant", gala!.id);
    await userEvent.keyboard("{ArrowUp}");
    expect(field()).toHaveAttribute("aria-activedescendant", gali!.id);

    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).toHaveAttribute("aria-expanded", "false");
    expect(field()).toHaveValue("ga");

    await userEvent.keyboard("{ArrowDown}");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByTestId("customer")).toHaveTextContent(GALA_ID);
    expect(field()).toHaveValue("Gala Ruiz");
    // The phone comes with the contact, with its country prefix, so the form takes it.
    expect(screen.getByLabelText("Teléfono")).toHaveValue("+34600111222");
    expect(screen.getByTestId("needs-phone")).toHaveTextContent("false");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("the picked contact shows as a chip; clearing it or typing again lets it go, with the phone it brought", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    probe();
    await userEvent.type(field(), "ga");
    await userEvent.click(await screen.findByRole("option", { name: /Gala Ruiz/ }));
    const chip = screen.getByRole("group", { name: "Contacto elegido" });
    expect(chip).toHaveTextContent("Gala Ruiz");
    await userEvent.click(within(chip).getByRole("button", { name: "Quitar el contacto Gala Ruiz" }));
    expect(screen.queryByRole("group", { name: "Contacto elegido" })).toBeNull();
    expect(screen.getByTestId("customer")).toHaveTextContent("none");
    expect(screen.getByLabelText("Teléfono")).toHaveValue("");
    expect(field()).toHaveFocus();

    // Typing after a pick: the name is no longer that contact's, so the contact goes.
    await userEvent.clear(field());
    await userEvent.type(field(), "ga");
    await userEvent.click(await screen.findByRole("option", { name: /Gali/ }));
    expect(screen.getByTestId("customer")).toHaveTextContent(GALI_ID);
    // A contact without a phone: the form has to ask for one.
    expect(screen.getByTestId("needs-phone")).toHaveTextContent("true");
    await userEvent.type(field(), "x");
    expect(screen.getByTestId("customer")).toHaveTextContent("none");
    expect(screen.getByTestId("needs-phone")).toHaveTextContent("false");
  });

  it("a WhatsApp contact without a visible phone (known by its BSUID) is not asked for one: the API reaches it there", async () => {
    const BSUID: ContactSummary = { ...GALI, id: "00000000-0000-4000-8000-0000000000c9", name: "Bea", phone: null, username: null, channels: ["whatsapp"] };
    a.searchContactsAction.mockResolvedValue(found(BSUID));
    probe();
    await userEvent.type(field(), "be");
    await userEvent.click(await screen.findByRole("option", { name: /Bea/ }));
    expect(screen.getByTestId("needs-phone")).toHaveTextContent("false");
  });

  it("loading shows skeleton rows; nothing found says so and the typing goes on as a new name", async () => {
    a.searchContactsAction.mockImplementation(() => new Promise(() => undefined));
    probe();
    await userEvent.type(field(), "zo");
    expect(await screen.findByRole("status", { name: "Buscando contactos" })).toBeInTheDocument();
    expect(await axeViolations()).toEqual([]);

    a.searchContactsAction.mockResolvedValue(found());
    await userEvent.type(field(), "e");
    expect(await screen.findByText("Ningún contacto coincide. Se guardará con este nombre.")).toBeInTheDocument();
    expect(screen.queryAllByRole("option")).toEqual([]);
    expect(await axeViolations()).toEqual([]);
    await userEvent.type(field(), " Vera{Enter}");
    expect(field()).toHaveValue("zoe Vera");
    expect(screen.getByTestId("customer")).toHaveTextContent("none");
  });

  it("an error says so where the list was, with «Reintentar», which keyboard users reach with Tab", async () => {
    a.searchContactsAction.mockResolvedValueOnce({ ok: false, status: 500, message: "boom" });
    probe();
    await userEvent.type(field(), "ga");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("No pudimos buscar contactos.");
    expect(await axeViolations()).toEqual([]);
    a.searchContactsAction.mockResolvedValue(found(GALI));
    await userEvent.tab();
    const retry = within(alert).getByRole("button", { name: "Reintentar" });
    expect(retry).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("option", { name: /Gali/ })).toBeInTheDocument();
    expect(a.searchContactsAction).toHaveBeenCalledTimes(2);
  });

  it("partial: a full page says there are more; a query the API refuses (422) is «nothing found», not an error", async () => {
    const eight = Array.from({ length: 8 }, (_, i) => ({ ...GALA, id: `00000000-0000-4000-8000-00000000d00${i}`, name: `Gala ${i + 1}` }));
    a.searchContactsAction.mockResolvedValue(found(...eight));
    probe();
    await userEvent.type(field(), "gala");
    expect(await screen.findAllByRole("option")).toHaveLength(8);
    expect(screen.getByText("Hay más: sigue escribiendo para afinar.")).toBeInTheDocument();
    expect(await axeViolations()).toEqual([]);

    a.searchContactsAction.mockResolvedValue({ ok: false, status: 422, message: "q", code: null });
    await userEvent.type(field(), "!");
    expect(await screen.findByText("Ningún contacto coincide. Se guardará con este nombre.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a phone waits for three digits before searching (R6)", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALA));
    probe();
    await userEvent.type(field(), "+34");
    await new Promise((r) => setTimeout(r, 350));
    expect(a.searchContactsAction).not.toHaveBeenCalled();
    await userEvent.type(field(), "6");
    await screen.findByRole("option", { name: /Gala Ruiz/ });
    expect(a.searchContactsAction).toHaveBeenCalledWith({ q: "+346" });
  });

  it("without the Inbox it is the field of today: a name, no suggestions, nothing said about it", async () => {
    probe({ enabled: false });
    expect(screen.queryByRole("combobox")).toBeNull();
    await userEvent.type(screen.getByRole("textbox", { name: /Cliente/ }), "Gali");
    await new Promise((r) => setTimeout(r, 350));
    expect(a.searchContactsAction).not.toHaveBeenCalled();
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("textbox", { name: /Cliente/ })).toHaveValue("Gali");
  });

  // ── the UI review of 2026-11-29 ──

  it("the list hangs from the input itself, never taller than a phone with its keyboard allows", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    probe();
    await userEvent.type(field(), "ga");
    await screen.findByRole("listbox");
    const box = document.querySelector('[data-slot="contact-suggestions"]')!;
    expect(box).toHaveClass("top-full", "mt-1", "max-h-[min(18rem,40dvh)]", "overflow-y-auto");
    expect(box).not.toHaveClass("top-10");
    // Its own positioned box holds the input and the list only: a chip or a placeholder below does not move it.
    expect(box.parentElement).toHaveClass("relative");
    expect([...box.parentElement!.children]).toEqual([field(), box]);
  });

  it("the active option is marked by more than its colour: an inset ring in the focus colour (WCAG 2.4.7, 1.4.11)", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    probe();
    await userEvent.type(field(), "ga");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{ArrowDown}");
    const [gali] = screen.getAllByRole("option");
    expect(gali).toHaveAttribute("aria-selected", "true");
    expect(gali).toHaveClass("aria-selected:ring-2", "aria-selected:ring-inset", "aria-selected:ring-ring");
  });

  it("a session that expired says so with the link to sign in, not a «Reintentar» that keeps failing", async () => {
    a.searchContactsAction.mockResolvedValue({ ok: false, status: 401, message: "unauthenticated", code: "session_expired" });
    probe();
    await userEvent.type(field(), "ga");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Tu sesión caducó. Vuelve a iniciar sesión.");
    expect(within(alert).getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", expect.stringMatching(/^\/login\?from=/));
    expect(within(alert).queryByRole("button", { name: "Reintentar" })).toBeNull();
    expect(await axeViolations()).toEqual([]);
  });

  it("a 403 says the access does not allow it, plainly, without a retry; the name goes on as a new client", async () => {
    a.searchContactsAction.mockResolvedValue({ ok: false, status: 403, message: "forbidden" });
    probe();
    await userEvent.type(field(), "ga");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Tu acceso no permite buscar contactos: escribe el nombre a mano.");
    expect(within(alert).queryByRole("button")).toBeNull();
    expect(within(alert).queryByRole("link")).toBeNull();
    expect(await axeViolations()).toEqual([]);
    await userEvent.type(field(), "l{Enter}");
    expect(field()).toHaveValue("gal");
    expect(screen.getByTestId("customer")).toHaveTextContent("none");
  });

  it("picking a contact is said where a screen reader hears it, and letting it go stops saying it (WCAG 4.1.3)", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    probe();
    await userEvent.type(field(), "ga");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    expect(screen.getByText("Contacto elegido: Gala Ruiz")).toHaveAttribute("role", "status");
    await userEvent.click(screen.getByRole("button", { name: "Quitar el contacto Gala Ruiz" }));
    expect(screen.queryByText(/Contacto elegido:/)).toBeNull();
  });

  it("picking a contact keeps a phone already typed, and letting it go keeps it too (it was typed, not brought)", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALA));
    probe();
    // The very phone the contact has, typed by hand: it is the person's, not the contact's.
    await userEvent.type(screen.getByLabelText("Teléfono"), "+34600111222");
    await userEvent.type(field(), "ga");
    await userEvent.click(await screen.findByRole("option", { name: /Gala Ruiz/ }));
    expect(screen.getByTestId("customer")).toHaveTextContent(GALA_ID);
    expect(screen.getByLabelText("Teléfono")).toHaveValue("+34600111222");
    await userEvent.click(screen.getByRole("button", { name: "Quitar el contacto Gala Ruiz" }));
    expect(screen.getByLabelText("Teléfono")).toHaveValue("+34600111222");

    // Another phone typed: the contact's does not overwrite it.
    await userEvent.clear(screen.getByLabelText("Teléfono"));
    await userEvent.type(screen.getByLabelText("Teléfono"), "+34 611 000 000");
    await userEvent.click(field());
    await userEvent.keyboard("{ArrowDown}");
    await userEvent.click(await screen.findByRole("option", { name: /Gala Ruiz/ }));
    expect(screen.getByTestId("customer")).toHaveTextContent(GALA_ID);
    expect(screen.getByLabelText("Teléfono")).toHaveValue("+34 611 000 000");
  });

  it("the channel marks are ringed in the colour of what is behind them: the list's, or the chip's", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    probe();
    await userEvent.type(field(), "ga");
    const option = await screen.findByRole("option", { name: /Gali/ });
    expect(option.querySelector('[data-slot="brand-logo"]')).toHaveClass("ring-popover");
    await userEvent.click(option);
    const logo = screen.getByRole("group", { name: "Contacto elegido" }).querySelector('[data-slot="brand-logo"]');
    expect(logo).toHaveClass("ring-muted");
    expect(logo).not.toHaveClass("ring-popover");
  });

  it("axe: the open list with the active option, and the chip", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    probe();
    await userEvent.type(field(), "ga");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{ArrowDown}");
    expect(await axeViolations()).toEqual([]);
    await userEvent.keyboard("{Enter}");
    expect(screen.getByRole("group", { name: "Contacto elegido" })).toBeInTheDocument();
    expect(await axeViolations()).toEqual([]);
  });
});

// ── the dialogs ──────────────────────────────────────────────────────────

function servicesData(o: Partial<ReservasData> = {}): ReservasData {
  return {
    settings: servicesSettings(),
    staff: [staff()],
    services: [service(), service({ id: BARBA, name: "Barba", duration_minutes: 30, price: { kind: "none" } })],
    bookings: { items: [], closed_days: [], truncated: false },
    occupancy: null,
    blocks: null,
    waitlist: { enabled: true, items: [] },
    offers: null,
    ...o,
  };
}

function capacityData(): ReservasData {
  return {
    settings: capacitySettings(),
    staff: null,
    services: null,
    bookings: { items: [], closed_days: [], truncated: false },
    occupancy: { seats: 64, walkin_hold: 6, stay_minutes: 90, days: [occupancyDay(TODAY)] },
    blocks: [],
    waitlist: { enabled: true, items: [] },
    offers: null,
  };
}

async function openNewServices(o: { hasInbox?: boolean } = {}) {
  a.serviceSlotsAction.mockResolvedValue({ ok: true, data: { date: TODAY, closed: false, slots: [{ time: "18:30", staff_ids: [LUCIA] }] } });
  renderView(servicesData(), o);
  await userEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
  return screen.findByRole("dialog", { name: "Nueva reserva" });
}

async function pickIn(dialog: HTMLElement, query: string, name: RegExp) {
  await userEvent.type(within(dialog).getByRole("combobox", { name: /Cliente|Nombre/ }), query);
  await userEvent.click(await within(dialog).findByRole("option", { name }));
}

async function chooseServiceAndTime(dialog: HTMLElement) {
  await userEvent.click(within(dialog).getByRole("button", { name: "Corte y barba · 45 min" }));
  await userEvent.click(await within(dialog).findByRole("button", { name: "18:30" }));
}

/** Spec 086 (T038, historia 1): «Nueva reserva», the waitlist and a walk-in, with the contact picked. */
describe("the contact in the dialogs", () => {
  it("Servicios: a contact without a phone asks for it next to the field; with it, the booking goes to that contact", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    a.createBookingAction.mockResolvedValue({ ok: true, data: booking() });
    const dialog = await openNewServices();
    await pickIn(dialog, "gal", /Gali/);
    const phone = within(dialog).getByRole("textbox", { name: /Teléfono/ });
    expect(phone).toBeRequired();
    expect(phone).toHaveAccessibleDescription(/Gali no tiene teléfono guardado\. Escríbelo y lo guardaremos en su contacto\./);
    await chooseServiceAndTime(dialog);
    const save = within(dialog).getByRole("button", { name: "Guardar reserva" });
    expect(save).toBeDisabled();
    await userEvent.click(phone);
    await userEvent.tab();
    expect(within(dialog).getByText("Escribe el teléfono de quien reserva.")).toBeInTheDocument();
    await userEvent.type(phone, "+34 600 111 222");
    await userEvent.click(save);
    await waitFor(() =>
      expect(a.createBookingAction).toHaveBeenCalledWith(
        expect.objectContaining({ service_id: CORTE, contact: { name: "Gali", phone: "+34 600 111 222", customer_id: GALI_ID } }),
      ),
    );
    expect(toasts.message).not.toHaveBeenCalled();
  });

  it("Servicios: a contact with a phone brings it; a phone that is someone else's is kept on the booking and said so", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    a.createBookingAction.mockResolvedValue({ ok: true, data: { ...booking(), phone_kept_on_booking: true } });
    const dialog = await openNewServices();
    await pickIn(dialog, "gal", /Gala Ruiz/);
    const phone = within(dialog).getByRole("textbox", { name: /Teléfono/ });
    expect(phone).toHaveValue("+34600111222");
    await userEvent.clear(phone);
    await userEvent.type(phone, "+34 611 000 000");
    await chooseServiceAndTime(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar reserva" }));
    await waitFor(() =>
      expect(a.createBookingAction).toHaveBeenCalledWith(
        expect.objectContaining({ contact: { name: "Gala Ruiz", phone: "+34 611 000 000", customer_id: GALA_ID } }),
      ),
    );
    await waitFor(() => expect(toasts.message).toHaveBeenCalledWith("Ese teléfono es de otro contacto: lo guardamos solo en la reserva."));
  });

  it("a contact deleted in between says so, and is let go so the booking can go with the name and the phone", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALA));
    a.createBookingAction.mockResolvedValueOnce({ ok: false, status: 404, message: "", code: "contact_not_found" });
    const dialog = await openNewServices();
    await pickIn(dialog, "gal", /Gala Ruiz/);
    await chooseServiceAndTime(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar reserva" }));
    expect(await within(dialog).findByText("Ese contacto ya no existe. Lo quitamos: guarda con el nombre y el teléfono, o busca otro.")).toBeInTheDocument();
    expect(within(dialog).queryByRole("group", { name: "Contacto elegido" })).toBeNull();
    expect(within(dialog).getByRole("combobox", { name: /Cliente/ })).toHaveValue("Gala Ruiz");
  });

  it("the API's phone_required is said in words", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALA));
    a.createBookingAction.mockResolvedValueOnce({ ok: false, status: 422, message: "", code: "phone_required" });
    const dialog = await openNewServices();
    await pickIn(dialog, "gal", /Gala Ruiz/);
    await chooseServiceAndTime(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar reserva" }));
    expect(await within(dialog).findByText("Este contacto no tiene teléfono: escríbelo para guardar.")).toBeInTheDocument();
  });

  it("Escape with the list open closes the list and leaves the dialog where it was", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    const dialog = await openNewServices();
    await userEvent.type(within(dialog).getByRole("combobox", { name: /Cliente/ }), "gal");
    await within(dialog).findByRole("listbox");
    await userEvent.keyboard("{Escape}");
    expect(within(dialog).queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Nueva reserva" })).toBe(dialog);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("without the Inbox: the name and the phone of today, no suggestions, nothing said", async () => {
    const dialog = await openNewServices({ hasInbox: false });
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Cliente/ }), "Gali");
    await new Promise((r) => setTimeout(r, 350));
    expect(a.searchContactsAction).not.toHaveBeenCalled();
    expect(within(dialog).queryByText(/Bandeja/)).toBeNull();
  });

  it("the waitlist of Servicios: the entry goes to the contact picked, and a phone kept on it is said so", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    a.addWaitlistAction.mockResolvedValue({ ok: true, data: { ...waitlistEntry(), phone_kept_on_booking: true } });
    renderView(servicesData(), { url: { tab: "waitlist" } });
    await userEvent.click(screen.getByRole("button", { name: "Apuntar a alguien" }));
    const dialog = await screen.findByRole("dialog", { name: "Apuntar en la lista de espera" });
    await pickIn(dialog, "gal", /Gali/);
    const phone = within(dialog).getByRole("textbox", { name: /Teléfono/ });
    expect(phone).toHaveAccessibleDescription(/Gali no tiene teléfono guardado/);
    await userEvent.type(phone, "+34 600 111 222");
    await userEvent.click(within(dialog).getByRole("button", { name: "Corte y barba · 45 min" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Apuntar" }));
    await waitFor(() =>
      expect(a.addWaitlistAction).toHaveBeenCalledWith(
        expect.objectContaining({ name: "Gali", phone: "+34 600 111 222", service_id: CORTE, customer_id: GALI_ID }),
      ),
    );
    await waitFor(() =>
      expect(toasts.message).toHaveBeenCalledWith("Ese teléfono es de otro contacto: lo guardamos solo en la lista de espera."),
    );
  });

  it("Aforo «Nueva reserva»: the booking goes to the contact picked", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALA));
    a.capacitySlotsAction.mockResolvedValue({
      ok: true,
      data: { date: TODAY, closed: false, first_fit: "20:00", slots: [{ time: "20:00", shift: "Cena", fits: true, left: 22, why: null }] },
    });
    a.createBookingAction.mockResolvedValue({ ok: true, data: capacityBooking() });
    renderView(capacityData());
    await userEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    await pickIn(dialog, "gal", /Gala Ruiz/);
    await userEvent.click(await within(dialog).findByRole("button", { name: "20:00, quedan 22" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar reserva" }));
    await waitFor(() =>
      expect(a.createBookingAction).toHaveBeenCalledWith(
        expect.objectContaining({ party_size: 2, contact: { name: "Gala Ruiz", phone: "+34600111222", customer_id: GALA_ID } }),
      ),
    );
  });

  it("a walk-in: the contact and, when it has none, an optional phone travel with the arrival", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    a.capacitySlotsAction.mockResolvedValue({
      ok: true,
      data: {
        date: TODAY,
        closed: false,
        first_fit: "16:30",
        slots: [
          { time: "16:30", shift: "Tarde", fits: true, left: 24, why: null },
          { time: "17:00", shift: "Tarde", fits: true, left: 30, why: null },
        ],
      },
    });
    a.walkinAction.mockResolvedValue({ ok: true, data: capacityBooking() });
    renderView(capacityData());
    await userEvent.click(screen.getByRole("button", { name: "Llegada sin reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Llega alguien sin reserva" });
    expect(within(dialog).queryByRole("textbox", { name: /Teléfono/ })).toBeNull();
    await pickIn(dialog, "gal", /Gali/);
    const phone = within(dialog).getByRole("textbox", { name: /Teléfono/ });
    expect(phone).not.toBeRequired();
    expect(phone).toHaveAccessibleDescription(/Gali no tiene teléfono guardado\. Si lo escribes, lo guardaremos en su contacto\./);
    await within(dialog).findByText("Cabe. Después quedarán 22 libres hasta las 18:00.");
    await userEvent.type(phone, "+34 600");
    await userEvent.tab();
    expect(within(dialog).getByText("El teléfono tiene que tener entre 8 y 15 cifras, contando el prefijo.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Registrar llegada" })).toBeDisabled();
    await userEvent.type(phone, " 111 222");
    await userEvent.click(within(dialog).getByRole("button", { name: "Registrar llegada" }));
    await waitFor(() =>
      expect(a.walkinAction).toHaveBeenCalledWith(
        expect.objectContaining({ party_size: 2, name: "Gali", customer_id: GALI_ID, phone: "+34 600 111 222" }),
      ),
    );
  });

  it("a walk-in's dialog stays within the screen and scrolls; there the list takes its place in the flow, so it neither spills out nor is cut at the dialog's edge (UI review)", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    renderView(capacityData());
    await userEvent.click(screen.getByRole("button", { name: "Llegada sin reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Llega alguien sin reserva" });
    expect(dialog).toHaveClass("max-h-[90svh]", "overflow-y-auto");
    // Little goes under the field there: a list laid over it would be cut where the dialog ends. In the flow,
    // it pushes the rest down and the dialog grows, then scrolls.
    await userEvent.type(within(dialog).getByRole("combobox", { name: /Cliente|Nombre/ }), "gal");
    await within(dialog).findByRole("listbox");
    const box = dialog.querySelector('[data-slot="contact-suggestions"]')!;
    expect(box).not.toHaveClass("absolute");
    expect(box).toHaveClass("max-h-[min(18rem,40dvh)]", "overflow-y-auto");
  });

  it("a walk-in without a phone written goes without one", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    a.capacitySlotsAction.mockResolvedValue({
      ok: true,
      data: { date: TODAY, closed: false, first_fit: "16:30", slots: [{ time: "16:30", shift: "Tarde", fits: true, left: 24, why: null }] },
    });
    a.walkinAction.mockResolvedValue({ ok: true, data: capacityBooking() });
    renderView(capacityData());
    await userEvent.click(screen.getByRole("button", { name: "Llegada sin reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Llega alguien sin reserva" });
    await pickIn(dialog, "gal", /Gali/);
    await within(dialog).findByText("Cabe. Después quedarán 22 libres hasta las 18:00.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Registrar llegada" }));
    await waitFor(() => expect(a.walkinAction).toHaveBeenCalled());
    const sent = a.walkinAction.mock.calls[0]![0] as Record<string, unknown>;
    expect(sent).toMatchObject({ party_size: 2, name: "Gali", customer_id: GALI_ID });
    expect(sent.phone ?? null).toBeNull();
  });

  it("a walk-in whose phone is another contact's says it stayed on the booking only", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    a.capacitySlotsAction.mockResolvedValue({
      ok: true,
      data: { date: TODAY, closed: false, first_fit: "16:30", slots: [{ time: "16:30", shift: "Tarde", fits: true, left: 24, why: null }] },
    });
    a.walkinAction.mockResolvedValue({ ok: true, data: { ...capacityBooking(), phone_kept_on_booking: true } });
    renderView(capacityData());
    await userEvent.click(screen.getByRole("button", { name: "Llegada sin reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Llega alguien sin reserva" });
    await pickIn(dialog, "gal", /Gali/);
    await within(dialog).findByText("Cabe. Después quedarán 22 libres hasta las 18:00.");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Teléfono/ }), "+34 600 111 222");
    await userEvent.click(within(dialog).getByRole("button", { name: "Registrar llegada" }));
    await waitFor(() => expect(toasts.message).toHaveBeenCalledWith("Ese teléfono es de otro contacto: lo guardamos solo en la reserva."));
  });

  it("a walk-in that does not fit goes on the waitlist: there the phone of a contact without one is required (2.4)", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI));
    a.capacitySlotsAction.mockResolvedValue({
      ok: true,
      data: {
        date: TODAY,
        closed: false,
        first_fit: "17:00",
        slots: [
          { time: "16:30", shift: "Tarde", fits: false, left: 1, why: "full" },
          { time: "17:00", shift: "Tarde", fits: true, left: 30, why: null },
        ],
      },
    });
    a.addWaitlistAction.mockResolvedValue({ ok: true, data: { ...waitlistEntry(), phone_kept_on_booking: true } });
    renderView(capacityData());
    await userEvent.click(screen.getByRole("button", { name: "Llegada sin reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Llega alguien sin reserva" });
    await pickIn(dialog, "gal", /Gali/);
    await within(dialog).findByText("No cabe ahora. Primer hueco para 2 comensales: 17:00.");
    const phone = within(dialog).getByRole("textbox", { name: /Teléfono/ });
    expect(phone).toBeRequired();
    expect(phone).toHaveAccessibleDescription(/Gali no tiene teléfono guardado\. Escríbelo y lo guardaremos en su contacto\./);
    await userEvent.click(within(dialog).getByRole("button", { name: "Apuntar en lista de espera" }));
    expect(await within(dialog).findByText("Escribe el teléfono de quien se apunta.")).toBeInTheDocument();
    expect(a.addWaitlistAction).not.toHaveBeenCalled();
    await userEvent.type(phone, "+34 600 111 222");
    await userEvent.click(within(dialog).getByRole("button", { name: "Apuntar en lista de espera" }));
    await waitFor(() =>
      expect(a.addWaitlistAction).toHaveBeenCalledWith(
        expect.objectContaining({ name: "Gali", phone: "+34 600 111 222", in_person: true, time: "17:00", customer_id: GALI_ID }),
      ),
    );
    await waitFor(() =>
      expect(toasts.message).toHaveBeenCalledWith("Ese teléfono es de otro contacto: lo guardamos solo en la lista de espera."),
    );
  });

  it("axe: «Nueva reserva» with the list open and with the contact picked", async () => {
    a.searchContactsAction.mockResolvedValue(found(GALI, GALA));
    const dialog = await openNewServices();
    await userEvent.type(within(dialog).getByRole("combobox", { name: /Cliente/ }), "gal");
    await within(dialog).findByRole("listbox");
    expect(await axeViolations()).toEqual([]);
    await userEvent.click(within(dialog).getByRole("option", { name: /Gali/ }));
    expect(await axeViolations()).toEqual([]);
  });
});

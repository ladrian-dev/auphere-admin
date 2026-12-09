import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { StaffMember } from "@/lib/backend/reservas";

import { ViewRef, a, renderView, resetMocks, router, toasts } from "../../__tests__/harness";
import type { ReservasData } from "../../context";
import { LUCIA, MARCOS, service, servicesSettings, staff } from "../../model/__tests__/fixtures";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("next/navigation", async () => (await import("../../__tests__/harness")).navigation);
vi.mock("sonner", async () => (await import("../../__tests__/toasts")).sonner);
ViewRef.current = (await import("../../reservas-view")).ReservasView;
const { ReservasSettingsActionsProvider } = await import("../actions-context");
const { ReservasPiecesProvider } = await import("../data-provider");
const { StaffCalendarsSection } = await import("../staff-calendars");
type Actions = import("../actions-context").ReservasSettingsActions;

const SECRET = "token=abc123 Reunión con Ana";
const LINK = "https://google.test/auth/ca_1";
/** Spec 097 (7.1): the link to send, of 7 days and with its own page. */
const SHARE = "https://console.test/connect/calendar/tok_7d";
const DAY = 24 * 60 * 60 * 1000;
/** A link that expires in `n` days, a minute short so «N días» is what is left. */
const inDays = (n: number) => new Date(Date.now() + n * DAY - 60_000).toISOString();

type Calendar = NonNullable<Parameters<typeof staff>[0]>["calendar"];

function data(lucia: Calendar, o: Partial<ReservasData> = {}): ReservasData {
  return {
    settings: servicesSettings(),
    staff: [staff({ calendar: lucia }), staff({ id: MARCOS, name: "Marcos Ibáñez" })],
    services: [service()],
    bookings: null,
    occupancy: null,
    blocks: null,
    waitlist: null,
    offers: null,
    ...o,
  };
}

function open(lucia: Calendar = { status: "none" }, o: Partial<ReservasData> = {}, locale: "es" | "en" = "es") {
  return renderView(data(lucia, o), { url: { tab: "settings" }, locale });
}

const section = (name: string | RegExp = "Calendarios de Google") => screen.getByRole("region", { name });
const row = (name = "Lucía") => within(section()).getByRole("listitem", { name });

async function menu(name = "Lucía") {
  await userEvent.click(within(row(name)).getByRole("button", { name: `Más opciones del calendario de ${name}` }));
  return screen.findByRole("menu");
}

const assign = vi.fn();
const writeText = vi.fn();

beforeEach(() => {
  resetMocks();
  assign.mockReset();
  writeText.mockReset();
  writeText.mockResolvedValue(undefined);
  vi.stubGlobal("location", Object.assign(new URL("https://console.test/reservas?tab=settings"), { assign }));
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  a.connectStaffCalendarAction.mockResolvedValue({ ok: true, data: { redirect_url: LINK } });
  a.staffCalendarLinkAction.mockResolvedValue({ ok: true, data: { url: SHARE, expires_at: inDays(7) } });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Calendarios de Google, profesional por profesional", () => {
  it("ideal: cada uno con su estado y una sola acción principal, y pasa axe", async () => {
    open({ status: "connected", calendar_name: "lucia@gmail.com", account: "lucia@gmail.com", last_sync_at: "2026-10-22T13:00:00Z", last_error: null });
    const lucia = row();
    expect(within(lucia).getByText("lucia@gmail.com")).toBeInTheDocument();
    expect(within(lucia).getByText(/Sincronizado/)).toBeInTheDocument();
    expect(within(lucia).queryByRole("button", { name: /^Conectar/ })).toBeNull();
    const marcos = row("Marcos Ibáñez");
    expect(within(marcos).getByText("Sin conectar")).toBeInTheDocument();
    expect(within(marcos).getByRole("button", { name: "Conectar el calendario de Marcos Ibáñez" })).toBeInTheDocument();
    expect(await axeViolations(section())).toEqual([]);
  });

  it("dice qué calendario de la cuenta usa cuando no es el principal", () => {
    open({ status: "connected", calendar_name: "Sala de arriba", account: "lucia@gmail.com", last_sync_at: null, last_error: null });
    expect(within(row()).getByText("lucia@gmail.com · Sala de arriba")).toBeInTheDocument();
    expect(within(row()).getByText(/Primera sincronización/)).toBeInTheDocument();
  });

  it("conectar explica qué se va a hacer y lleva a Google con su propio enlace", async () => {
    open();
    await userEvent.click(within(row()).getByRole("button", { name: "Conectar el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog", { name: "Conectar el calendario de Lucía" });
    expect(within(dialog).getByText(/sin títulos ni invitados/)).toBeInTheDocument();
    expect(within(dialog).getByText(/como «Ocupado»/)).toBeInTheDocument();
    expect(within(dialog).getByText(/con la cuenta de Lucía/)).toBeInTheDocument();
    expect(await axeViolations(dialog)).toEqual([]);

    await userEvent.click(within(dialog).getByRole("button", { name: "Ir a Google" }));

    // «Ir a Google» sigue igual: el enlace de una hora del proveedor, para quien está delante.
    await waitFor(() => expect(a.connectStaffCalendarAction).toHaveBeenCalledWith({ id: LUCIA }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(LINK));
  });

  // Spec 097 (7.5): «Copiar enlace» da el enlace de 7 días con su página, no el del proveedor.
  it("copiar el enlace da el de 7 días con su caducidad, y la fila lo relee", async () => {
    open();
    await userEvent.click(within(row()).getByRole("button", { name: "Conectar el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/caduca en 7 días/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Copiar enlace" }));
    await waitFor(() => expect(a.staffCalendarLinkAction).toHaveBeenCalledWith({ id: LUCIA }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SHARE));
    expect(toasts.success).toHaveBeenCalledWith("Enlace para Lucía copiado. Caduca en 7 días.");
    expect(a.connectStaffCalendarAction).not.toHaveBeenCalled();
    expect(a.reservasScreenAction).toHaveBeenCalled();
    expect(assign).not.toHaveBeenCalled();
  });

  it("con un enlace vivo: dice cuándo caduca, «Copiar de nuevo» crea otro y «Anular» lo deja sin valor", async () => {
    a.revokeStaffCalendarLinkAction.mockResolvedValue({ ok: true, data: null });
    open({ status: "none", link: { expires_at: inDays(5), created_by: "client:ana@cultor.cl" } });
    expect(within(row()).getByText("Enlace enviado · caduca en 5 días")).toBeInTheDocument();
    // data-model.md («Lo que ve cada uno»): who asked for the live link.
    expect(within(row()).getByText("Lo pidió ana@cultor.cl")).toBeInTheDocument();
    await userEvent.click(within(row()).getByRole("button", { name: "Copiar de nuevo el enlace de Lucía" }));
    await waitFor(() => expect(a.staffCalendarLinkAction).toHaveBeenCalledWith({ id: LUCIA }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SHARE));
    const items = await menu();
    expect(within(items).getByRole("menuitem", { name: "Conectar desde aquí" })).toBeInTheDocument();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Anular el enlace" }));
    await waitFor(() => expect(a.revokeStaffCalendarLinkAction).toHaveBeenCalledWith({ id: LUCIA }));
    expect(toasts.success).toHaveBeenCalledWith("Enlace anulado. El que se envió ya no sirve.");
  });

  // El enlace solo se gasta cuando queda conectado con calendario: puede convivir con cualquier otro estado.
  it("enlace vivo sin calendario elegido: «Copiar de nuevo» delante y «Elegir calendario» sigue en el menú", async () => {
    a.staffCalendarsAction.mockResolvedValue({ ok: true, data: { calendars: [{ id: "lucia@gmail.com", name: "lucia@gmail.com", primary: true, used_by: null }] } });
    open({ status: "needs_calendar", account: "lucia@gmail.com", link: { expires_at: inDays(6), created_by: "client:ana@cultor.cl" } });
    expect(within(row()).getByRole("button", { name: "Copiar de nuevo el enlace de Lucía" })).toBeInTheDocument();
    const items = await menu();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Elegir calendario" }));
    expect(await screen.findByRole("dialog", { name: /Lucía/ })).toBeInTheDocument();
  });

  it("enlace vivo mientras Google no termina: «Comprobar» sigue en el menú", async () => {
    a.refreshStaffCalendarAction.mockResolvedValue({ ok: true, data: staff({ calendar: { status: "pending" } }) });
    open({ status: "pending", link: { expires_at: inDays(6), created_by: "client:ana@cultor.cl" } });
    const items = await menu();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Comprobar" }));
    await waitFor(() => expect(a.refreshStaffCalendarAction).toHaveBeenCalledWith({ id: LUCIA }));
  });

  it("si no se puede copiar, enseña el enlace en vez de decir que se copió", async () => {
    writeText.mockRejectedValue(new Error("denied"));
    open();
    await userEvent.click(within(row()).getByRole("button", { name: "Conectar el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Copiar enlace" }));
    expect(await within(dialog).findByDisplayValue(SHARE)).toBeInTheDocument();
    expect(toasts.success).not.toHaveBeenCalled();
    // Copiar otra vez el que está a la vista no pide otro: lo copia y dice cuándo caduca.
    writeText.mockResolvedValue(undefined);
    await userEvent.click(within(dialog).getByRole("button", { name: "Copiar enlace" }));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Enlace para Lucía copiado. Caduca en 7 días."));
    expect(a.staffCalendarLinkAction).toHaveBeenCalledTimes(1);
  });

  it("el proveedor caído se dice en el diálogo y no se va a ningún sitio", async () => {
    a.connectStaffCalendarAction.mockResolvedValue({ ok: false, status: 409, message: SECRET, code: "calendar_unavailable" });
    open();
    await userEvent.click(within(row()).getByRole("button", { name: "Conectar el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Ir a Google" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Google no responde. Inténtalo en un momento.");
    expect(assign).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toContain("abc123");
  });

  it("recién desconectado: dice que espere, no que falló", async () => {
    a.connectStaffCalendarAction.mockResolvedValue({ ok: false, status: 409, message: "", code: "calendar_disconnecting" });
    open();
    await userEvent.click(within(row()).getByRole("button", { name: "Conectar el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Ir a Google" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/Inténtalo después/);
  });

  it("esperando: «Comprobar» mira cómo quedó", async () => {
    a.refreshStaffCalendarAction.mockResolvedValue({ ok: true, data: staff({ calendar: { status: "connected", calendar_name: "lucia@gmail.com", account: "lucia@gmail.com" } }) });
    open({ status: "pending", calendar_name: null, account: null, last_sync_at: null, last_error: null });
    expect(within(row()).getByText(/Esperando a que autorice/)).toBeInTheDocument();
    await userEvent.click(within(row()).getByRole("button", { name: "Comprobar el calendario de Lucía" }));
    await waitFor(() => expect(a.refreshStaffCalendarAction).toHaveBeenCalledWith({ id: LUCIA }));
    await waitFor(() => expect(a.reservasScreenAction).toHaveBeenCalled());
    expect(toasts.success).toHaveBeenCalled();
  });

  it("permiso perdido: dice qué pasa con los huecos y se resuelve desde la fila", async () => {
    open({ status: "needs_reauth", calendar_name: "lucia@gmail.com", account: "lucia@gmail.com", last_sync_at: "2026-10-22T13:00:00Z", last_error: "auth" });
    expect(within(row()).getByText(/no bloquea huecos/)).toBeInTheDocument();
    expect(within(row()).getByText(/Última sincronización/)).toBeInTheDocument();
    await userEvent.click(within(row()).getByRole("button", { name: "Volver a conectar el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Ir a Google" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(LINK));
  });

  it("un error que se arregla solo deja reintentar sin esperar", async () => {
    a.refreshStaffCalendarAction.mockResolvedValue({ ok: true, data: staff({ calendar: { status: "error", last_error: "read" } }) });
    open({ status: "error", calendar_name: "lucia@gmail.com", account: "lucia@gmail.com", last_sync_at: null, last_error: "read" });
    expect(within(row()).getByText(/No pudimos leer su calendario/)).toBeInTheDocument();
    await userEvent.click(within(row()).getByRole("button", { name: "Reintentar el calendario de Lucía" }));
    await waitFor(() => expect(a.refreshStaffCalendarAction).toHaveBeenCalledWith({ id: LUCIA }));
    expect(await within(row()).findByRole("alert")).toHaveTextContent(/Sigue sin funcionar/);
  });

  it("un calendario que ya no existe pide elegir otro, y nunca enseña el texto del proveedor", async () => {
    a.staffCalendarsAction.mockResolvedValue({ ok: true, data: { calendars: [{ id: "otro", name: "Otro", primary: false, used_by: null }] } });
    open({ status: "error", calendar_name: "Viejo", account: "lucia@gmail.com", last_sync_at: null, last_error: "calendar_gone" });
    expect(within(row()).getByText(/ya no existe/)).toBeInTheDocument();
    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    expect(await screen.findByRole("dialog", { name: "Calendario de Lucía" })).toBeInTheDocument();
  });

  it("un código que no conoce la pantalla no se queda sin frase", () => {
    open({ status: "error", calendar_name: "x", account: null, last_sync_at: null, last_error: SECRET });
    expect(within(row()).getByText(/No pudimos sincronizar su calendario/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("abc123");
  });
});

describe("Sin mezclar calendarios", () => {
  it("con la cuenta de otro: lo dice, enseña la cuenta y deja elegir sin pisar a nadie", async () => {
    a.staffCalendarsAction.mockResolvedValue({
      ok: true,
      data: {
        calendars: [
          { id: "marcos@gmail.com", name: "marcos@gmail.com", primary: true, used_by: "Marcos Ibáñez" },
          { id: "sala@group", name: "Sala de arriba", primary: false, used_by: null },
        ],
      },
    });
    a.staffCalendarAction.mockResolvedValue({ ok: true, data: staff() });
    open({ status: "needs_calendar", calendar_name: null, account: "marcos@gmail.com", last_sync_at: null, last_error: "calendar_in_use" });
    expect(within(row()).getByText("marcos@gmail.com")).toBeInTheDocument();
    expect(within(row()).getByText(/ya la usa otra persona/)).toBeInTheDocument();

    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog", { name: "Calendario de Lucía" });
    const taken = await within(dialog).findByRole("radio", { name: /marcos@gmail.com/ });
    expect(taken).toBeDisabled();
    expect(within(dialog).getByText("Lo usa Marcos Ibáñez")).toBeInTheDocument();
    expect(await axeViolations(dialog)).toEqual([]);

    await userEvent.click(within(dialog).getByRole("radio", { name: /Sala de arriba/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(a.staffCalendarAction).toHaveBeenCalledWith({ id: LUCIA, calendar_id: "sala@group" }));
    await waitFor(() => expect(a.reservasScreenAction).toHaveBeenCalled());
  });

  it("si otro se lo quedó mientras tanto, lo dice con su nombre", async () => {
    a.staffCalendarsAction.mockResolvedValue({ ok: true, data: { calendars: [{ id: "sala@group", name: "Sala", primary: false, used_by: null }] } });
    a.staffCalendarAction.mockResolvedValue({ ok: false, status: 409, message: "", code: "calendar_in_use", info: { used_by: "Marcos Ibáñez" } });
    open({ status: "needs_calendar", calendar_name: null, account: "x@gmail.com", last_sync_at: null, last_error: null });
    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(await within(dialog).findByRole("radio", { name: /Sala/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Ese calendario ya lo usa Marcos Ibáñez.");
  });

  // Spec 100 (6.1): el calendario del centro tampoco se puede usar para un profesional, y se dice así, no «center».
  it("el calendario del centro sale sin poder elegirse, con «Lo usa el calendario del centro», y su 409 lo dice igual", async () => {
    a.staffCalendarsAction.mockResolvedValue({
      ok: true,
      data: {
        calendars: [
          { id: "negocio@gmail.com", name: "negocio@gmail.com", primary: true, used_by: "center" },
          { id: "sala@group", name: "Sala de arriba", primary: false, used_by: null },
        ],
      },
    });
    a.staffCalendarAction.mockResolvedValue({ ok: false, status: 409, message: "", code: "calendar_in_use", info: { used_by: "center" } });
    open({ status: "needs_calendar", calendar_name: null, account: "negocio@gmail.com", last_sync_at: null, last_error: null });
    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog", { name: "Calendario de Lucía" });
    expect(await within(dialog).findByRole("radio", { name: /negocio@gmail.com/ })).toBeDisabled();
    expect(within(dialog).getByText("Lo usa el calendario del centro")).toBeInTheDocument();
    expect(within(dialog).queryByText(/center/)).toBeNull();
    await userEvent.click(within(dialog).getByRole("radio", { name: /Sala de arriba/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Ese calendario lo usa el calendario del centro.");
  });

  it("una cuenta sin calendarios en los que escribir pide otra", () => {
    open({ status: "needs_calendar", calendar_name: null, account: null, last_sync_at: null, last_error: "no_calendar" });
    expect(within(row()).getByText(/no tiene calendarios en los que se pueda escribir/)).toBeInTheDocument();
    expect(within(row()).getByRole("button", { name: "Conectar otra cuenta para Lucía" })).toBeInTheDocument();
  });

  it("elegir: cargando, error con reintento y vacío", async () => {
    a.staffCalendarsAction.mockReturnValueOnce(new Promise(() => undefined));
    open({ status: "needs_calendar", calendar_name: null, account: "x@gmail.com", last_sync_at: null, last_error: null });
    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    let dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("status", { name: "Cargando calendarios" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));

    a.staffCalendarsAction.mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "calendar_unavailable" });
    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Google no responde.");

    a.staffCalendarsAction.mockResolvedValueOnce({ ok: true, data: { calendars: [] } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Reintentar" }));
    expect(await within(dialog).findByText(/no tiene calendarios/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Guardar" })).toBeNull();
  });
});

describe("Desconectar", () => {
  it("va en el menú, pide confirmación y dice qué pasa", async () => {
    a.staffCalendarAction.mockResolvedValue({ ok: true, data: staff() });
    open({ status: "connected", calendar_name: "lucia@gmail.com", account: "lucia@gmail.com", last_sync_at: null, last_error: null });
    const items = await menu();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Desconectar" }));
    const dialog = await screen.findByRole("dialog", { name: "¿Desconectar el calendario de Lucía?" });
    // Spec 097 (9.2): el nombre y la cuenta, y que sus citas dejarán de apuntarse allí.
    expect(within(dialog).getByText(/Las citas de Lucía dejarán de apuntarse en el calendario de lucia@gmail\.com/)).toBeInTheDocument();
    expect(within(dialog).getByText(/quitaremos de él los «Ocupado»/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Desconectar" }));
    await waitFor(() => expect(a.staffCalendarAction).toHaveBeenCalledWith({ id: LUCIA, calendar_id: null }));
    await waitFor(() => expect(a.reservasScreenAction).toHaveBeenCalled());
  });

  it("sin conectar no hay menú: no hay nada más que hacer", () => {
    open();
    expect(within(row()).queryByRole("button", { name: /Más opciones/ })).toBeNull();
  });
});

describe("La vuelta de Google", () => {
  function comingBack(status = "success") {
    vi.stubGlobal(
      "location",
      Object.assign(new URL(`https://console.test/reservas?tab=settings&calendar_return=${LUCIA}&status=${status}&connectedAccountId=ca_1`), { assign }),
    );
  }

  it("mira cómo quedó, lo dice una vez y limpia la dirección", async () => {
    comingBack();
    a.refreshStaffCalendarAction.mockResolvedValue({ ok: true, data: staff({ calendar: { status: "connected", calendar_name: "c", account: "c" } }) });
    open({ status: "pending", calendar_name: null, account: null, last_sync_at: null, last_error: null });
    await waitFor(() => expect(a.refreshStaffCalendarAction).toHaveBeenCalledWith({ id: LUCIA }));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Calendario de Lucía conectado."));
    expect(a.reservasScreenAction).toHaveBeenCalled();
    const cleaned = String(router.replace.mock.calls[0]?.[0]);
    expect(cleaned).toContain("tab=settings");
    expect(cleaned).not.toContain("calendar_return");
    expect(cleaned).not.toContain("connectedAccountId");
  });

  it("si Google dice que no terminó, lo dice sin fingir que está conectado", async () => {
    comingBack("failed");
    a.refreshStaffCalendarAction.mockResolvedValue({ ok: true, data: staff({ calendar: { status: "none" } }) });
    open({ status: "pending", calendar_name: null, account: null, last_sync_at: null, last_error: null });
    await waitFor(() => expect(toasts.error).toHaveBeenCalledWith("No se completó la conexión del calendario de Lucía."));
    expect(toasts.success).not.toHaveBeenCalled();
  });

  it("una vuelta de alguien que no es del equipo no llama a nadie", async () => {
    vi.stubGlobal("location", Object.assign(new URL("https://console.test/reservas?tab=settings&calendar_return=nope"), { assign }));
    open();
    await new Promise((r) => setTimeout(r, 0));
    expect(a.refreshStaffCalendarAction).not.toHaveBeenCalled();
  });
});

describe("Los otros estados de la sección", () => {
  it("vacío: sin equipo lo dice", () => {
    open({ status: "none" }, { staff: [] });
    expect(within(section()).getByText("Añade a alguien al equipo para conectar su calendario.")).toBeInTheDocument();
  });

  it("error: sin poder leer el equipo no pinta una lista vacía, y se puede reintentar", () => {
    open({ status: "none" }, { staff: null });
    expect(within(section()).getByText(/No pudimos cargar/)).toBeInTheDocument();
    expect(within(section()).getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });

  it("si Google no dejó usar la cuenta nueva, lo dice y ofrece otra", () => {
    open({ status: "error", calendar_name: "lucia@gmail.com", account: "lucia@gmail.com", last_sync_at: null, last_error: "new_account_refused" });
    expect(within(row()).getByText(/no dejó usar la cuenta nueva/)).toBeInTheDocument();
    expect(within(row()).queryByRole("button", { name: /Reintentar/ })).toBeNull();
  });

  it("lo que bloquea el Google del negocio se dice en la fila de esa persona", () => {
    open({ status: "none", business_busy: true });
    expect(within(row()).getByText("Sin conectar")).toBeInTheDocument();
    expect(within(row()).getByText(/bloqueadas por el Google del negocio/)).toBeInTheDocument();
  });

  it("elegir: una cuenta que ya no está no se confunde con Google caído", async () => {
    a.staffCalendarsAction.mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "calendar_not_connected" });
    open({ status: "needs_calendar", calendar_name: null, account: "x@gmail.com", last_sync_at: null, last_error: null });
    await userEvent.click(within(row()).getByRole("button", { name: "Elegir el calendario de Lucía" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Esa cuenta ya no está conectada.");
    expect(within(dialog).queryByRole("button", { name: "Reintentar" })).toBeNull();
  });

  it("conectar: mientras quita sus citas no promete minutos", async () => {
    a.connectStaffCalendarAction.mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "calendar_disconnecting" });
    open({ status: "none" });
    await userEvent.click(within(row()).getByRole("button", { name: /Conectar/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /Google/ }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("como mucho de una hora");
  });

  it("sin portapapeles el enlace queda a la vista y con su etiqueta", async () => {
    writeText.mockRejectedValueOnce(new Error("denied"));
    open({ status: "none" });
    await userEvent.click(within(row()).getByRole("button", { name: /Conectar/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /Copiar/ }));
    const input = await within(dialog).findByLabelText("Enlace para Lucía");
    expect(input).toHaveValue(SHARE);
    expect(within(dialog).getByText("Enlace para Lucía").tagName).toBe("LABEL");
  });

  it("en inglés también, y un nombre muy largo no desborda", () => {
    const long = "Donaudampfschifffahrtsgesellschaftskapitänin Wilhelmina";
    open({ status: "none" }, { staff: [staff({ name: long })] }, "en");
    const box = section("Google calendars");
    const person = within(box).getByRole("listitem", { name: long });
    expect(within(person).getByText("Not connected")).toBeInTheDocument();
    expect(within(person).getByText(long).className).toContain("truncate");
    expect(person.className).toContain("min-w-0");
  });
});

describe("Avisos de los datos", () => {
  it("un servicio que no hace nadie o que no cabe se dice en su fila", () => {
    open(
      { status: "none" },
      {
        services: [
          service({ name: "Sin nadie", warnings: ["no_staff"] }),
          service({ id: "s2", name: "Muy largo", warnings: ["does_not_fit"] }),
          service({ id: "s3", name: "Bien" }),
        ],
      },
    );
    const box = section("Servicios");
    expect(within(within(box).getByText("Sin nadie").closest("li")!).getByText(/No lo hace nadie/)).toBeInTheDocument();
    expect(within(within(box).getByText("Muy largo").closest("li")!).getByText(/No cabe en el horario/)).toBeInTheDocument();
    expect(within(box).getByText("Bien").closest("li")!.textContent).not.toMatch(/No lo hace|No cabe/);
  });

  it("alguien con horario propio y ningún día se dice en su fila", () => {
    open({ status: "none" }, { staff: [staff({ warnings: ["no_hours"] })] });
    const box = section(/Equipo/);
    expect(within(box).getByText(/No trabaja ningún día/)).toBeInTheDocument();
  });
});

/**
 * Spec 097 (T029; requisitos 7.3, 9.2, 9.3 y 10.3): la fila del calendario en
 * Negocio del partner. Envía un enlace de 7 días, lo anula o lo copia de nuevo,
 * y desconecta con confirmación; nunca va a Google ni elige calendario
 * (decisión 4), y sus textos no le piden que elija.
 */
describe("Variante del partner", () => {
  const ANDREA = "00000000-0000-4000-8000-0000000000cc";

  function partner(members: StaffMember[], actions: Actions) {
    const refresh = vi.fn();
    const view = render(
      <LocaleProvider locale="es">
        <ReservasSettingsActionsProvider value={actions}>
          <ReservasPiecesProvider settings={servicesSettings()} staff={members} refresh={refresh}>
            <StaffCalendarsSection />
          </ReservasPiecesProvider>
        </ReservasSettingsActionsProvider>
      </LocaleProvider>,
    );
    return { ...view, refresh };
  }

  function writer() {
    return {
      linkStaffCalendar: vi.fn(async () => ({ ok: true as const, data: { url: SHARE, expires_at: inDays(7) } })),
      revokeStaffCalendarLink: vi.fn(async () => ({ ok: true as const, data: null })),
      disconnectStaffCalendar: vi.fn(async () => ({ ok: true as const, data: null })),
      refreshStaffCalendar: vi.fn(async () => ({ ok: true as const, data: staff() })),
    } satisfies Actions;
  }

  const LINKED = { status: "none" as const, link: { expires_at: inDays(3), created_by: "console:pedro@agencia.cl" } };
  const CONNECTED = { status: "connected" as const, account: "andrea@gmail.com", calendar_name: "andrea@gmail.com", last_sync_at: null };

  it("sin conectar: «Enviar enlace» lo copia, dice que caduca en 7 días y relee; sin «Ir a Google» ni «Elegir»", async () => {
    const actions = writer();
    const { refresh, container } = partner([staff()], actions);
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(within(row()).getByRole("button", { name: "Enviar enlace a Lucía" }));
    await waitFor(() => expect(actions.linkStaffCalendar).toHaveBeenCalledWith({ id: LUCIA }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SHARE));
    expect(toasts.success).toHaveBeenCalledWith("Enlace para Lucía copiado. Caduca en 7 días.");
    expect(refresh).toHaveBeenCalled();
    expect(a.staffCalendarLinkAction).not.toHaveBeenCalled();
    expect(within(section()).queryByRole("button", { name: /Google|Conectar|Elegir/ })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("sin portapapeles: enseña el enlace a quien lo pidió, sin decir que se copió", async () => {
    writeText.mockRejectedValueOnce(new Error("denied"));
    partner([staff()], writer());
    await userEvent.click(within(row()).getByRole("button", { name: "Enviar enlace a Lucía" }));
    expect(await within(row()).findByLabelText("Enlace para Lucía")).toHaveValue(SHARE);
    expect(toasts.success).not.toHaveBeenCalled();
  });

  it("con un enlace vivo: «Enlace enviado · caduca en N días», «Copiar de nuevo» y «Anular»", async () => {
    const actions = writer();
    const { refresh } = partner([staff({ calendar: LINKED })], actions);
    expect(within(row()).getByText("Enlace enviado · caduca en 3 días")).toBeInTheDocument();
    expect(within(row()).getByText("Lo pidió pedro@agencia.cl")).toBeInTheDocument();
    await userEvent.click(within(row()).getByRole("button", { name: "Copiar de nuevo el enlace de Lucía" }));
    await waitFor(() => expect(actions.linkStaffCalendar).toHaveBeenCalledWith({ id: LUCIA }));
    const items = await menu();
    expect(within(items).queryByRole("menuitem", { name: /Conectar|Cambiar|Elegir/ })).toBeNull();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Anular el enlace" }));
    await waitFor(() => expect(actions.revokeStaffCalendarLink).toHaveBeenCalledWith({ id: LUCIA }));
    expect(refresh).toHaveBeenCalled();
  });

  it("enlace vivo con la conexión rota: «Reintentar» sigue en el menú, y «Comprobar» si Google no terminó", async () => {
    const actions = writer();
    partner(
      [
        staff({ calendar: { status: "error", last_error: "read", account: "lucia@gmail.com", link: LINKED.link } }),
        staff({ id: ANDREA, name: "Andrea", calendar: { status: "pending", link: LINKED.link } }),
      ],
      actions,
    );
    expect(within(row()).getByRole("button", { name: "Copiar de nuevo el enlace de Lucía" })).toBeInTheDocument();
    await userEvent.click(within(await menu()).getByRole("menuitem", { name: "Reintentar" }));
    await waitFor(() => expect(actions.refreshStaffCalendar).toHaveBeenCalledWith({ id: LUCIA }));
    await userEvent.click(within(await menu("Andrea")).getByRole("menuitem", { name: "Comprobar" }));
    await waitFor(() => expect(actions.refreshStaffCalendar).toHaveBeenCalledWith({ id: ANDREA }));
  });

  it("conectado: la cuenta, y «Desconectar» con el nombre y la cuenta en la confirmación", async () => {
    const actions = writer();
    partner([staff({ id: ANDREA, name: "Andrea", calendar: CONNECTED })], actions);
    expect(within(row("Andrea")).getByText("andrea@gmail.com")).toBeInTheDocument();
    expect(within(row("Andrea")).queryByRole("button", { name: /Enviar enlace/ })).toBeNull();
    const items = await menu("Andrea");
    expect(within(items).queryByRole("menuitem", { name: /Cambiar|Elegir|Conectar/ })).toBeNull();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Desconectar" }));
    const dialog = await screen.findByRole("dialog", { name: "¿Desconectar el calendario de Andrea?" });
    expect(within(dialog).getByText(/Las citas de Andrea dejarán de apuntarse en el calendario de andrea@gmail\.com/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Desconectar" }));
    await waitFor(() => expect(actions.disconnectStaffCalendar).toHaveBeenCalledWith({ id: ANDREA }));
    expect(a.staffCalendarAction).not.toHaveBeenCalled();
  });

  it("sin calendario elegido: dice que lo termine en su página o que se le reenvíe el enlace, y no ofrece elegir", () => {
    partner(
      [
        staff({ calendar: { status: "needs_calendar", account: "lucia@gmail.com" } }),
        staff({ id: ANDREA, name: "Andrea", calendar: { status: "error", last_error: "calendar_gone", account: "andrea@gmail.com" } }),
        staff({ id: "00000000-0000-4000-8000-0000000000dd", name: "Pablo", calendar: { status: "needs_reauth", account: "pablo@gmail.com" } }),
      ],
      writer(),
    );
    expect(within(row()).getByText(/tiene que elegir qué calendario usar en su página/)).toBeInTheDocument();
    expect(within(section()).queryByText(/^Elige/)).toBeNull();
    for (const name of ["Lucía", "Andrea", "Pablo"]) {
      expect(within(row(name)).getByRole("button", { name: `Enviar enlace a ${name}` })).toBeInTheDocument();
    }
    expect(within(row("Andrea")).getByText(/Envíale un enlace para que elija otro/)).toBeInTheDocument();
  });

  it("los 409 de pedir el enlace, con su frase", async () => {
    const actions = writer();
    actions.linkStaffCalendar
      .mockResolvedValueOnce({ ok: false, status: 409, message: SECRET, code: "calendar_unavailable" } as never)
      .mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "calendar_already_connected" } as never);
    partner([staff()], actions);
    await userEvent.click(within(row()).getByRole("button", { name: "Enviar enlace a Lucía" }));
    expect(await within(row()).findByRole("alert")).toHaveTextContent("Conectar Google no está disponible ahora. Inténtalo más tarde.");
    await userEvent.click(within(row()).getByRole("button", { name: "Enviar enlace a Lucía" }));
    expect(await within(row()).findByText(/ya tiene un calendario que funciona/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("abc123");
    expect(writeText).not.toHaveBeenCalled();
  });

  it("el analista ve el estado y la cuenta, sin ningún botón ni que se le pida enviar nada", () => {
    partner(
      [
        staff({ calendar: LINKED }),
        staff({ id: ANDREA, name: "Andrea", calendar: CONNECTED }),
        staff({ id: "00000000-0000-4000-8000-0000000000dd", name: "Pablo", calendar: { status: "needs_reauth", account: "pablo@gmail.com" } }),
      ],
      {},
    );
    expect(within(row("Andrea")).getByText("andrea@gmail.com")).toBeInTheDocument();
    expect(within(row()).getByText("Enlace enviado · caduca en 3 días")).toBeInTheDocument();
    expect(within(row("Pablo")).getByText(/Hay que volver a conectar la cuenta/)).toBeInTheDocument();
    expect(within(section()).queryByText(/Envíale/)).toBeNull();
    expect(within(section()).queryByRole("button")).toBeNull();
  });
});

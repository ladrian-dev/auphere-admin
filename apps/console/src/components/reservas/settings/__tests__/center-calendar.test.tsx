import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { ReservasSettings, StaffCalendar, StaffMember } from "@/lib/backend/reservas";

import { ViewRef, a, renderView, resetMocks, router, toasts } from "../../__tests__/harness";
import type { ReservasData } from "../../context";
import { MARCOS, capacitySettings, service, servicesSettings, staff } from "../../model/__tests__/fixtures";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("../../__tests__/harness")).a);
vi.mock("next/navigation", async () => (await import("../../__tests__/harness")).navigation);
vi.mock("sonner", async () => (await import("../../__tests__/toasts")).sonner);
ViewRef.current = (await import("../../reservas-view")).ReservasView;
const { ReservasSettingsActionsProvider } = await import("../actions-context");
const { ReservasPiecesProvider } = await import("../data-provider");
const { StaffCalendarsSection } = await import("../staff-calendars");
type Actions = import("../actions-context").ReservasSettingsActions;

/**
 * Spec 100 (T027; requisitos 1.2, 4.3, 4.5, 7.2, 9.1 y 9.2): la fila del
 * calendario del centro. En la consola del cliente va a Google, copia el
 * enlace, elige y cambia el calendario y desconecta. En Negocio del partner
 * envía el enlace, lo anula, comprueba y desconecta: nunca va a Google ni
 * elige, y no ve el nombre del calendario. El analista la ve sin controles.
 */
const SECRET = "token=abc123 Reunión con Ana";
const LINK = "https://google.test/auth/ca_centro";
const SHARE = "https://console.test/connect/calendar/tok_centro";
const DAY = 24 * 60 * 60 * 1000;
/** A link that expires in `n` days, a minute short so «N días» is what is left. */
const inDays = (n: number) => new Date(Date.now() + n * DAY - 60_000).toISOString();

const NAME = "Calendario del centro";
const CONNECTED: StaffCalendar = {
  status: "connected",
  account: "negocio@gmail.com",
  calendar_name: "Reservas Cultor",
  last_sync_at: "2026-12-09T13:00:00Z",
  last_error: null,
};

/** `null`: an API from before spec 100, with no `center_calendar`. */
function data(center: StaffCalendar | null, o: Partial<ReservasData> = {}): ReservasData {
  return {
    settings: servicesSettings(center ? { center_calendar: center } : {}),
    staff: [staff(), staff({ id: MARCOS, name: "Marcos Ibáñez" })],
    services: [service()],
    bookings: null,
    occupancy: null,
    blocks: null,
    waitlist: null,
    offers: null,
    ...o,
  };
}

function open(center: StaffCalendar | null = { status: "none" }, o: Partial<ReservasData> = {}, locale: "es" | "en" = "es") {
  return renderView(data(center, o), { url: { tab: "settings" }, locale });
}

const section = (name: string | RegExp = "Calendarios de Google") => screen.getByRole("region", { name });
const centre = (name = NAME) => within(section()).getByRole("listitem", { name });

async function menu() {
  await userEvent.click(within(centre()).getByRole("button", { name: "Más opciones del calendario del centro" }));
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
  a.connectCenterCalendarAction.mockResolvedValue({ ok: true, data: { redirect_url: LINK } });
  a.centerCalendarLinkAction.mockResolvedValue({ ok: true, data: { url: SHARE, expires_at: inDays(7) } });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Consola del cliente: la fila del centro", () => {
  it("es la primera fila de «Calendarios de Google», antes de los profesionales, y pasa axe", async () => {
    open();
    const rows = within(section()).getAllByRole("listitem");
    expect(rows[0]).toHaveAccessibleName(NAME);
    expect(rows[1]).toHaveAccessibleName("Lucía");
    expect(within(centre()).getByText("Sin conectar")).toBeInTheDocument();
    expect(within(centre()).getByRole("button", { name: "Conectar el calendario del centro" })).toBeInTheDocument();
    // Lo que dice el bloque ya cuenta el calendario del centro, y no lo confunde con el «Google del negocio».
    expect(within(section()).getByText(/calendario del centro recibe todas las citas/)).toBeInTheDocument();
    expect(within(section()).queryByText(/Google del negocio/)).toBeNull();
    expect(await axeViolations(section())).toEqual([]);
  });

  it.each<[string, StaffCalendar, RegExp | string, string | null]>([
    ["sin conectar", { status: "none" }, "Sin conectar", "Conectar el calendario del centro"],
    [
      "enlace enviado",
      { status: "none", link: { expires_at: inDays(5), created_by: "client:ana@cultor.cl" } },
      "Enlace enviado · caduca en 5 días",
      "Copiar de nuevo el enlace del calendario del centro",
    ],
    ["esperando la autorización", { status: "pending" }, "Esperando a que se autorice en Google.", "Comprobar el calendario del centro"],
    ["elegir calendario", { status: "needs_calendar", account: "negocio@gmail.com" }, "Elige qué calendario de esa cuenta usar.", "Elegir el calendario del centro"],
    ["conectado", CONNECTED, /Sincronizado/, null],
    ["permiso perdido", { status: "needs_reauth", account: "negocio@gmail.com", last_error: "auth" }, /^Permiso perdido/, "Volver a conectar el calendario del centro"],
    ["error", { status: "error", account: "negocio@gmail.com", last_error: "write" }, /No pudimos escribir todas las reservas/, "Reintentar el calendario del centro"],
  ])("los siete estados (9.1) · %s: su frase y su salida", (_label, calendar, text, button) => {
    open(calendar);
    expect(within(centre()).getByText(text)).toBeInTheDocument();
    if (button) expect(within(centre()).getByRole("button", { name: button })).toBeInTheDocument();
    else expect(within(centre()).getAllByRole("button")).toHaveLength(1);
  });

  it("conectado: la cuenta y el calendario elegido, en la consola del cliente", () => {
    open(CONNECTED);
    expect(within(centre()).getByText("negocio@gmail.com · Reservas Cultor")).toBeInTheDocument();
  });

  it("una pasada que no llegó a tiempo lo dice", () => {
    open({ status: "error", account: "negocio@gmail.com", last_error: "slow" });
    expect(within(centre()).getByText(/no llegó a todas las reservas a tiempo/)).toBeInTheDocument();
  });

  it("un calendario que ya no existe pide elegir otro", () => {
    open({ status: "error", account: "negocio@gmail.com", calendar_name: "Viejo", last_error: "calendar_gone" });
    expect(within(centre()).getByText(/ya no existe/)).toBeInTheDocument();
    expect(within(centre()).getByRole("button", { name: "Elegir el calendario del centro" })).toBeInTheDocument();
  });

  it("un código que no conoce la pantalla tiene su frase, y nunca el texto del proveedor", () => {
    open({ status: "error", account: null, last_error: SECRET });
    expect(within(centre()).getByText(/No pudimos sincronizar el calendario del centro/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("abc123");
  });

  it("conectar explica qué se apunta y con qué cuenta, y lleva a Google con la acción del centro", async () => {
    open();
    await userEvent.click(within(centre()).getByRole("button", { name: "Conectar el calendario del centro" }));
    const dialog = await screen.findByRole("dialog", { name: "Conectar el calendario del centro" });
    expect(within(dialog).getByText(/cuenta de Google del negocio/)).toBeInTheDocument();
    expect(within(dialog).getByText(/el nombre del cliente/)).toBeInTheDocument();
    expect(within(dialog).getByText(/no bloquea/)).toBeInTheDocument();
    expect(await axeViolations(dialog)).toEqual([]);

    await userEvent.click(within(dialog).getByRole("button", { name: "Ir a Google" }));
    await waitFor(() => expect(a.connectCenterCalendarAction).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(LINK));
    expect(a.connectStaffCalendarAction).not.toHaveBeenCalled();
  });

  it("«Copiar enlace» da el de 7 días del centro, y la fila lo relee", async () => {
    open();
    await userEvent.click(within(centre()).getByRole("button", { name: "Conectar el calendario del centro" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Copiar enlace" }));
    await waitFor(() => expect(a.centerCalendarLinkAction).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SHARE));
    expect(toasts.success).toHaveBeenCalledWith("Enlace del calendario del centro copiado. Caduca en 7 días.");
    expect(a.reservasScreenAction).toHaveBeenCalled();
    expect(a.connectCenterCalendarAction).not.toHaveBeenCalled();
    expect(a.staffCalendarLinkAction).not.toHaveBeenCalled();
  });

  it("con un enlace vivo: «Copiar de nuevo» crea otro, «Anular» lo deja sin valor y se puede conectar desde aquí", async () => {
    a.revokeCenterCalendarLinkAction.mockResolvedValue({ ok: true, data: null });
    open({ status: "none", link: { expires_at: inDays(5), created_by: "client:ana@cultor.cl" } });
    expect(within(centre()).getByText("Lo pidió ana@cultor.cl")).toBeInTheDocument();
    await userEvent.click(within(centre()).getByRole("button", { name: "Copiar de nuevo el enlace del calendario del centro" }));
    await waitFor(() => expect(a.centerCalendarLinkAction).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SHARE));
    const items = await menu();
    expect(within(items).getByRole("menuitem", { name: "Conectar desde aquí" })).toBeInTheDocument();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Anular el enlace" }));
    await waitFor(() => expect(a.revokeCenterCalendarLinkAction).toHaveBeenCalledTimes(1));
    expect(toasts.success).toHaveBeenCalledWith("Enlace anulado. El que se envió ya no sirve.");
    expect(a.revokeStaffCalendarLinkAction).not.toHaveBeenCalled();
  });

  it("esperando: «Comprobar» mira cómo quedó con la acción del centro", async () => {
    a.refreshCenterCalendarAction.mockResolvedValue({ ok: true, data: CONNECTED });
    open({ status: "pending" });
    await userEvent.click(within(centre()).getByRole("button", { name: "Comprobar el calendario del centro" }));
    await waitFor(() => expect(a.refreshCenterCalendarAction).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Calendario del centro conectado."));
    expect(a.reservasScreenAction).toHaveBeenCalled();
    expect(a.refreshStaffCalendarAction).not.toHaveBeenCalled();
  });

  it("un error que sigue: «Reintentar» lo dice en la fila", async () => {
    a.refreshCenterCalendarAction.mockResolvedValue({ ok: true, data: { status: "error", last_error: "write" } });
    open({ status: "error", account: "negocio@gmail.com", last_error: "write" });
    await userEvent.click(within(centre()).getByRole("button", { name: "Reintentar el calendario del centro" }));
    expect(await within(centre()).findByRole("alert")).toHaveTextContent(/Sigue sin funcionar/);
  });

  it("elegir: ninguno marcado de antemano, el aviso de uno solo para reservas, y el de un profesional sin poder elegirse", async () => {
    a.centerCalendarsAction.mockResolvedValue({
      ok: true,
      data: {
        items: [
          { id: "negocio@gmail.com", name: "negocio@gmail.com", primary: true, used_by: null },
          { id: "reservas@group", name: "Reservas Cultor", primary: false, used_by: null },
          { id: "lucia@group", name: "Agenda de Lucía", primary: false, used_by: "Lucía" },
        ],
      },
    });
    a.centerCalendarAction.mockResolvedValue({ ok: true, data: CONNECTED });
    open({ status: "needs_calendar", account: "negocio@gmail.com" });
    await userEvent.click(within(centre()).getByRole("button", { name: "Elegir el calendario del centro" }));
    const dialog = await screen.findByRole("dialog", { name: NAME });
    const radios = await within(dialog).findAllByRole("radio");
    expect(radios).toHaveLength(3);
    for (const radio of radios) expect(radio).not.toBeChecked();
    expect(within(dialog).getByText(/uno solo para las reservas/)).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /Agenda de Lucía/ })).toBeDisabled();
    expect(within(dialog).getByText("Lo usa Lucía")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Guardar" })).toBeDisabled();
    expect(await axeViolations(dialog)).toEqual([]);

    await userEvent.click(within(dialog).getByRole("radio", { name: /Reservas Cultor/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(a.centerCalendarAction).toHaveBeenCalledWith({ calendar_id: "reservas@group" }));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Calendario guardado."));
    expect(a.reservasScreenAction).toHaveBeenCalled();
    expect(a.staffCalendarAction).not.toHaveBeenCalled();
  });

  it("elegir: si un profesional se lo quedó mientras tanto (409), lo dice con su nombre", async () => {
    a.centerCalendarsAction.mockResolvedValue({ ok: true, data: { items: [{ id: "sala@group", name: "Sala", primary: false, used_by: null }] } });
    a.centerCalendarAction.mockResolvedValue({ ok: false, status: 409, message: "", code: "calendar_in_use", info: { used_by: "Marcos Ibáñez" } });
    open({ status: "needs_calendar", account: "negocio@gmail.com" });
    await userEvent.click(within(centre()).getByRole("button", { name: "Elegir el calendario del centro" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(await within(dialog).findByRole("radio", { name: /Sala/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Ese calendario ya lo usa Marcos Ibáñez.");
  });

  it("elegir: cargando, una cuenta que ya no está y vacío", async () => {
    a.centerCalendarsAction.mockReturnValueOnce(new Promise(() => undefined));
    open({ status: "needs_calendar", account: "negocio@gmail.com" });
    await userEvent.click(within(centre()).getByRole("button", { name: "Elegir el calendario del centro" }));
    let dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("status", { name: "Cargando calendarios" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));

    a.centerCalendarsAction.mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "calendar_not_connected" });
    await userEvent.click(within(centre()).getByRole("button", { name: "Elegir el calendario del centro" }));
    dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Esa cuenta ya no está conectada.");
    expect(within(dialog).queryByRole("button", { name: "Reintentar" })).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));

    a.centerCalendarsAction.mockResolvedValueOnce({ ok: true, data: { items: [] } });
    await userEvent.click(within(centre()).getByRole("button", { name: "Elegir el calendario del centro" }));
    dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/no tiene calendarios/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Guardar" })).toBeNull();
  });

  it("conectado: «Cambiar calendario» en el menú abre la lista", async () => {
    a.centerCalendarsAction.mockResolvedValue({ ok: true, data: { items: [{ id: "otro", name: "Otro", primary: false, used_by: null }] } });
    open(CONNECTED);
    await userEvent.click(within(await menu()).getByRole("menuitem", { name: "Cambiar calendario" }));
    expect(await screen.findByRole("dialog", { name: NAME })).toBeInTheDocument();
    await waitFor(() => expect(a.centerCalendarsAction).toHaveBeenCalledTimes(1));
  });

  it("desconectar pide confirmación con la cuenta, dice que se quitan las citas por venir y deja ir el calendario", async () => {
    a.centerCalendarAction.mockResolvedValue({ ok: true, data: { status: "none" } });
    open(CONNECTED);
    await userEvent.click(within(await menu()).getByRole("menuitem", { name: "Desconectar" }));
    const dialog = await screen.findByRole("dialog", { name: "¿Desconectar el calendario del centro?" });
    expect(within(dialog).getByText(/Quitaremos de negocio@gmail\.com las citas por venir/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Las citas pasadas se quedan/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Desconectar" }));
    await waitFor(() => expect(a.centerCalendarAction).toHaveBeenCalledWith({ calendar_id: null }));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Calendario desconectado."));
    expect(a.reservasScreenAction).toHaveBeenCalled();
  });

  it("sin conectar no hay menú: no hay nada más que hacer", () => {
    open();
    expect(within(centre()).queryByRole("button", { name: /Más opciones/ })).toBeNull();
  });

  it("una API sin el calendario del centro no pinta su fila", () => {
    open(null);
    expect(within(section()).queryByRole("listitem", { name: NAME })).toBeNull();
    expect(within(section()).getByRole("listitem", { name: "Lucía" })).toBeInTheDocument();
  });

  it("en inglés también, con su nombre propio", () => {
    open({ status: "none" }, {}, "en");
    const row = within(section("Google calendars")).getByRole("listitem", { name: "All-bookings calendar" });
    expect(within(row).getByText("Not connected")).toBeInTheDocument();
    expect(row.className).toContain("min-w-0");
  });
});

describe("Consola del cliente: la vuelta de Google", () => {
  function comingBack(value = "center", status = "success") {
    vi.stubGlobal(
      "location",
      Object.assign(new URL(`https://console.test/reservas?tab=settings&calendar_return=${value}&status=${status}&connectedAccountId=ca_1`), { assign }),
    );
  }

  it("calendar_return=center mira cómo quedó el centro, lo dice una vez y limpia la dirección", async () => {
    comingBack();
    a.refreshCenterCalendarAction.mockResolvedValue({ ok: true, data: { status: "needs_calendar", account: "negocio@gmail.com" } });
    open({ status: "pending" });
    await waitFor(() => expect(a.refreshCenterCalendarAction).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Cuenta conectada. Falta elegir el calendario del centro."));
    expect(a.reservasScreenAction).toHaveBeenCalled();
    expect(a.refreshStaffCalendarAction).not.toHaveBeenCalled();
    const cleaned = String(router.replace.mock.calls[0]?.[0]);
    expect(cleaned).toContain("tab=settings");
    expect(cleaned).not.toContain("calendar_return");
    expect(cleaned).not.toContain("connectedAccountId");
  });

  it("si Google no terminó, lo dice sin fingir que está conectado", async () => {
    comingBack("center", "failed");
    a.refreshCenterCalendarAction.mockResolvedValue({ ok: true, data: { status: "none" } });
    open({ status: "pending" });
    await waitFor(() => expect(toasts.error).toHaveBeenCalledWith("No se completó la conexión del calendario del centro."));
    expect(toasts.success).not.toHaveBeenCalled();
  });

  it("la vuelta de un profesional no toca el centro", async () => {
    comingBack(staff().id);
    a.refreshStaffCalendarAction.mockResolvedValue({ ok: true, data: staff({ calendar: { status: "connected", account: "c" } }) });
    open({ status: "none" });
    await waitFor(() => expect(a.refreshStaffCalendarAction).toHaveBeenCalledTimes(1));
    expect(a.refreshCenterCalendarAction).not.toHaveBeenCalled();
  });
});

/**
 * Spec 100 (T027; requisitos 4.3, 6.4, 9.1, 9.2 y 9.3): la fila en Negocio del
 * partner. Inyecta enviar el enlace, anularlo, desconectar y comprobar; nunca
 * «Ir a Google» ni elegir, y la API le da `calendar_name` nulo.
 */
describe("Negocio del partner: la fila del centro", () => {
  function partner(center: StaffCalendar, actions: Actions, o: { members?: StaffMember[] | null } = {}) {
    const refresh = vi.fn();
    const view = render(
      <LocaleProvider locale="es">
        <ReservasSettingsActionsProvider value={actions}>
          <ReservasPiecesProvider settings={servicesSettings({ center_calendar: center })} staff={o.members === undefined ? [staff()] : o.members} refresh={refresh}>
            <StaffCalendarsSection />
          </ReservasPiecesProvider>
        </ReservasSettingsActionsProvider>
      </LocaleProvider>,
    );
    return { ...view, refresh };
  }

  function writer() {
    return {
      linkCenterCalendar: vi.fn(async () => ({ ok: true as const, data: { url: SHARE, expires_at: inDays(7) } })),
      revokeCenterCalendarLink: vi.fn(async () => ({ ok: true as const, data: null })),
      disconnectCenterCalendar: vi.fn(async () => ({ ok: true as const, data: null })),
      refreshCenterCalendar: vi.fn(async () => ({ ok: true as const, data: { status: "pending" as const } })),
    } satisfies Actions;
  }

  const LINKED: StaffCalendar = { status: "none", link: { expires_at: inDays(3), created_by: "console:pedro@agencia.cl" } };
  const PARTNER_CONNECTED: StaffCalendar = { status: "connected", account: "negocio@gmail.com", calendar_name: null, last_sync_at: null };

  it("sin conectar: «Enviar enlace» lo copia, dice que caduca en 7 días y relee; sin «Ir a Google» ni «Elegir»", async () => {
    const actions = writer();
    const { refresh, container } = partner({ status: "none" }, actions);
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(within(centre()).getByRole("button", { name: "Enviar enlace del calendario del centro" }));
    await waitFor(() => expect(actions.linkCenterCalendar).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SHARE));
    expect(toasts.success).toHaveBeenCalledWith("Enlace del calendario del centro copiado. Caduca en 7 días.");
    expect(refresh).toHaveBeenCalled();
    expect(a.centerCalendarLinkAction).not.toHaveBeenCalled();
    expect(within(centre()).queryByRole("button", { name: /Google|^Conectar|Elegir/ })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("sin portapapeles: enseña el enlace a quien lo pidió, sin decir que se copió", async () => {
    writeText.mockRejectedValueOnce(new Error("denied"));
    partner({ status: "none" }, writer());
    await userEvent.click(within(centre()).getByRole("button", { name: "Enviar enlace del calendario del centro" }));
    expect(await within(centre()).findByLabelText("Enlace del calendario del centro")).toHaveValue(SHARE);
    expect(toasts.success).not.toHaveBeenCalled();
  });

  it("con un enlace vivo: «Enlace enviado · caduca en N días», «Copiar de nuevo» y «Anular»", async () => {
    const actions = writer();
    const { refresh } = partner(LINKED, actions);
    expect(within(centre()).getByText("Enlace enviado · caduca en 3 días")).toBeInTheDocument();
    expect(within(centre()).getByText("Lo pidió pedro@agencia.cl")).toBeInTheDocument();
    await userEvent.click(within(centre()).getByRole("button", { name: "Copiar de nuevo el enlace del calendario del centro" }));
    await waitFor(() => expect(actions.linkCenterCalendar).toHaveBeenCalledTimes(1));
    const items = await menu();
    expect(within(items).queryByRole("menuitem", { name: /Conectar|Cambiar|Elegir/ })).toBeNull();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Anular el enlace" }));
    await waitFor(() => expect(actions.revokeCenterCalendarLink).toHaveBeenCalledTimes(1));
    expect(refresh).toHaveBeenCalled();
  });

  it.each<[string, StaffCalendar, RegExp | string, string]>([
    ["sin conectar", { status: "none" }, "Sin conectar", "Enviar enlace del calendario del centro"],
    ["esperando la autorización", { status: "pending" }, "Esperando a que se autorice en Google.", "Comprobar el calendario del centro"],
    ["elegir calendario", { status: "needs_calendar", account: "negocio@gmail.com" }, /falta elegir el calendario/, "Enviar enlace del calendario del centro"],
    ["permiso perdido", { status: "needs_reauth", account: "negocio@gmail.com" }, /^Permiso perdido/, "Enviar enlace del calendario del centro"],
    ["error", { status: "error", account: "negocio@gmail.com", last_error: "write" }, /No pudimos escribir todas las reservas/, "Enviar enlace del calendario del centro"],
  ])("los estados con las palabras del partner · %s", (_label, calendar, text, button) => {
    partner(calendar, writer());
    expect(within(centre()).getByText(text)).toBeInTheDocument();
    expect(within(centre()).getByRole("button", { name: button })).toBeInTheDocument();
    // Nunca le pide que elija: lo hace quien abre el enlace o el cliente (6.4).
    expect(within(centre()).queryByText(/^Elige/)).toBeNull();
  });

  it("permiso perdido: a quien puede enviarlo le dice que un enlace lo arregla", () => {
    partner({ status: "needs_reauth", account: "negocio@gmail.com" }, writer());
    expect(within(centre()).getByText(/Envía un enlace para que la conecten de nuevo/)).toBeInTheDocument();
  });

  it("con la conexión rota: «Reintentar» sigue en el menú y comprueba con la acción del partner", async () => {
    const actions = writer();
    partner({ status: "error", account: "negocio@gmail.com", last_error: "read" }, actions);
    await userEvent.click(within(await menu()).getByRole("menuitem", { name: "Reintentar" }));
    await waitFor(() => expect(actions.refreshCenterCalendar).toHaveBeenCalledTimes(1));
  });

  it("conectado: la cuenta sin el calendario, y «Desconectar» con la cuenta y las citas por venir", async () => {
    const actions = writer();
    const { refresh } = partner(PARTNER_CONNECTED, actions);
    expect(within(centre()).getByText("negocio@gmail.com")).toBeInTheDocument();
    expect(within(centre()).queryByRole("button", { name: /Enviar enlace/ })).toBeNull();
    const items = await menu();
    expect(within(items).queryByRole("menuitem", { name: /Cambiar|Elegir|Conectar/ })).toBeNull();
    await userEvent.click(within(items).getByRole("menuitem", { name: "Desconectar" }));
    const dialog = await screen.findByRole("dialog", { name: "¿Desconectar el calendario del centro?" });
    expect(within(dialog).getByText(/Quitaremos de negocio@gmail\.com las citas por venir/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Desconectar" }));
    await waitFor(() => expect(actions.disconnectCenterCalendar).toHaveBeenCalledTimes(1));
    expect(toasts.success).toHaveBeenCalledWith("Calendario desconectado.");
    expect(refresh).toHaveBeenCalled();
    expect(a.centerCalendarAction).not.toHaveBeenCalled();
  });

  it("los 409 de pedir el enlace, con su frase", async () => {
    const actions = writer();
    actions.linkCenterCalendar
      .mockResolvedValueOnce({ ok: false, status: 409, message: SECRET, code: "calendar_unavailable" } as never)
      .mockResolvedValueOnce({ ok: false, status: 409, message: "", code: "calendar_already_connected" } as never);
    partner({ status: "none" }, actions);
    await userEvent.click(within(centre()).getByRole("button", { name: "Enviar enlace del calendario del centro" }));
    expect(await within(centre()).findByRole("alert")).toHaveTextContent("Conectar Google no está disponible ahora. Inténtalo más tarde.");
    await userEvent.click(within(centre()).getByRole("button", { name: "Enviar enlace del calendario del centro" }));
    expect(await within(centre()).findByText(/El calendario del centro ya funciona/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("abc123");
    expect(writeText).not.toHaveBeenCalled();
  });

  it("va primero aunque no haya equipo, o no se haya podido leer", () => {
    const { unmount } = partner({ status: "none" }, writer(), { members: [] });
    expect(centre()).toBeInTheDocument();
    expect(within(section()).getByText("Añade a alguien al equipo para conectar su calendario.")).toBeInTheDocument();
    unmount();
    partner({ status: "none" }, writer(), { members: null });
    expect(centre()).toBeInTheDocument();
    expect(within(section()).getByText("No pudimos cargar el equipo.")).toBeInTheDocument();
  });

  it("el analista ve el estado y la cuenta, sin ningún botón ni que se le pida enviar nada", () => {
    partner({ status: "needs_reauth", account: "negocio@gmail.com" }, {});
    expect(within(centre()).getByText("negocio@gmail.com")).toBeInTheDocument();
    expect(within(centre()).getByText(/^Permiso perdido/)).toBeInTheDocument();
    expect(within(section()).queryByText(/Envía/)).toBeNull();
    expect(within(section()).queryByRole("button")).toBeNull();
  });
});

/** Spec 100 (T040, T043; requisitos 1.2 y 1.4): en aforo, el bloque es solo el calendario del centro. */
describe("Aforo: el bloque solo con el centro", () => {
  const PARTNER_CONNECTED_CAP: StaffCalendar = { status: "connected", account: "negocio@gmail.com", calendar_name: null, last_sync_at: null };

  async function capacity(center: StaffCalendar | undefined, actions: Actions, settings: Partial<ReservasSettings> = {}) {
    const { CenterCalendarSection } = await import("../center-calendar");
    return render(
      <LocaleProvider locale="es">
        <ReservasSettingsActionsProvider value={actions}>
          <ReservasPiecesProvider settings={capacitySettings({ ...(center ? { center_calendar: center } : {}), ...settings })} staff={null} refresh={vi.fn()}>
            <CenterCalendarSection />
          </ReservasPiecesProvider>
        </ReservasSettingsActionsProvider>
      </LocaleProvider>,
    );
  }

  it("una sola fila, sin profesionales ni el aviso del equipo, y lo que dice va de personas", async () => {
    const { container } = await capacity({ status: "none" }, { linkCenterCalendar: vi.fn() });
    const rows = within(section()).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveAccessibleName(NAME);
    expect(within(section()).queryByText(/equipo/)).toBeNull();
    expect(within(section()).getByText(/número de personas/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("el analista la ve sin controles", async () => {
    await capacity(PARTNER_CONNECTED_CAP, {});
    expect(within(centre()).getByText("negocio@gmail.com")).toBeInTheDocument();
    expect(within(section()).queryByRole("button")).toBeNull();
  });

  it("una API sin el calendario del centro no pinta el bloque", async () => {
    await capacity(undefined, {});
    expect(screen.queryByRole("region", { name: "Calendarios de Google" })).toBeNull();
  });
});

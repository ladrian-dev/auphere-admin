import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LUCIA, capacitySettings, servicesSettings, staff } from "@/components/reservas/model/__tests__/fixtures";
import { LocaleProvider } from "@/i18n/client";
import type { Basics, Hours, Locations, Services, SpecialDates } from "@/lib/backend/business-sections";
import type { ReservasBlock, StaffMember } from "@/lib/backend/reservas";

import type { ReservasRead } from "../reservas-model";

const business = vi.hoisted(() => ({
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
  reloadSectionAction: vi.fn(),
}));
vi.mock("@/app/(console)/clients/[ref]/business/actions", () => business);
const partner = vi.hoisted(() => ({
  partnerReservasAction: vi.fn(),
  partnerTemplatesAction: vi.fn(),
  patchPartnerSettingsAction: vi.fn(),
  createPartnerBlockAction: vi.fn(),
  removePartnerBlockAction: vi.fn(),
  createPartnerStaffAction: vi.fn(),
  updatePartnerStaffAction: vi.fn(),
  archivePartnerStaffAction: vi.fn(),
  partnerStaffCalendarLinkAction: vi.fn(),
  revokePartnerStaffCalendarLinkAction: vi.fn(),
  disconnectPartnerStaffCalendarAction: vi.fn(),
  refreshPartnerStaffCalendarAction: vi.fn(),
}));
vi.mock("@/app/(console)/clients/[ref]/business/reservas-actions", () => partner);
// Las de la lite no pueden llamarse desde Negocio: si alguna pieza las usara, la prueba lo vería.
const lite = vi.hoisted(() => ({
  createStaffAction: vi.fn(),
  updateStaffAction: vi.fn(),
  archiveStaffAction: vi.fn(),
  connectStaffCalendarAction: vi.fn(),
  staffCalendarLinkAction: vi.fn(),
  revokeStaffCalendarLinkAction: vi.fn(),
  refreshStaffCalendarAction: vi.fn(),
  staffCalendarsAction: vi.fn(),
  staffCalendarAction: vi.fn(),
  patchSettingsAction: vi.fn(),
  patchBusinessHoursAction: vi.fn(),
  createBlockAction: vi.fn(),
  removeBlockAction: vi.fn(),
  reservasTemplatesAction: vi.fn(),
}));
vi.mock("@/app/(console)/reservas/actions", () => lite);
vi.mock("@/app/(console)/reservas/templates-actions", () => lite);
vi.mock("@/app/(console)/clients/[ref]/client-v2-actions", () => ({
  confirmSectionAction: vi.fn(async () => ({ ok: true, data: { confirmed: 1 } })),
  putLinksAction: vi.fn(),
  listSourcesAction: vi.fn(async () => ({ ok: true, data: { items: [], removed: [], max_bytes: 10_000_000, allowed: ["add"] } })),
  uploadSourceAction: vi.fn(),
  addSourceUrlAction: vi.fn(),
  rereadSourceAction: vi.fn(),
  removeSourceAction: vi.fn(),
  restoreSourceAction: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => "/clients/barberia-cultor/business",
  useSearchParams: () => new URLSearchParams(),
  unstable_rethrow: () => undefined,
}));

const { BusinessSectionsView } = await import("../business-sections");
const { reservasReadOf, blocksRange } = await import("../reservas-model");

const meta = { allowed: ["edit" as const] };
const BASICS: Basics = {
  ...meta,
  revision: 1,
  state: "complete",
  name: "Barbería Cultor",
  niche: "Barbería de barrio",
  info: null,
  website: null,
  country: "CL",
  timezone: "America/Santiago",
  clock: "24h",
  clock_example: "15:00",
  price_currency: "CLP",
  eu_only: false,
};
const EMPTY_DAYS = { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] };
const HOURS: Hours = { ...meta, revision: 0, state: "pending", location_id: null, inherits: false, layout: null, days: EMPTY_DAYS, label: null };
const LOCATIONS: Locations = { ...meta, revision: 0, state: "pending", items: [], created_id: null };
const SPECIAL: SpecialDates = { ...meta, revision: 0, state: "optional", items: [], created_id: null };
const SERVICES: Services = { ...meta, revision: 0, state: "complete", currency: "CLP", exponent: 0, items: [], agents: [], created_id: null };
const ok = <T,>(data: T) => ({ ok: true as const, data });

function page(reservas: ReservasRead | undefined, o: { canWrite?: boolean; canManageAccess?: boolean } = {}) {
  return render(
    <LocaleProvider locale="es">
      <BusinessSectionsView
        refId="barberia-cultor"
        canWrite={o.canWrite ?? true}
        canManageAccess={o.canManageAccess ?? true}
        data={{ basics: ok(BASICS), locations: ok(LOCATIONS), hours: ok(HOURS), specialDates: ok(SPECIAL), services: ok(SERVICES), reservas }}
      />
    </LocaleProvider>,
  );
}

const index = () => screen.getByRole("navigation", { name: "Secciones de Negocio" });
const equipo = () => screen.getByRole("region", { name: "Equipo" });
const people = () => within(equipo()).getByRole("region", { name: "Equipo y horarios" });
const SVC = servicesSettings();
const TOMAS: StaffMember = staff({ id: "00000000-0000-4000-8000-0000000000bb", name: "Tomás", calendar: { status: "connected", account: "tomas@gmail.com" } });

beforeEach(() => {
  for (const fn of [...Object.values(business), ...Object.values(partner), ...Object.values(lite)]) fn.mockReset();
  business.reloadSectionAction.mockResolvedValue({ ok: true, data: SERVICES });
  partner.partnerTemplatesAction.mockResolvedValue({ ok: true, data: { whatsapp: true, approved: 0, items: [] } });
});

/**
 * Spec 097 (T012; requisitos 1.1, 1.2, 1.3 y 5.3): Equipo en Negocio del
 * partner. Lo monta la página según lo que responde `GET …/reservas/staff`:
 * encendido en modo servicios, apagado (409 `not_configured`) o en modo mesas
 * (409 `wrong_mode`).
 */
describe("Negocio › Equipo", () => {
  it("apagado: no hay Equipo, y el aviso dice que se enciende en Acceso y quién puede hacerlo", async () => {
    const { container } = page({ state: "off" });
    expect(within(index()).queryByRole("link", { name: /Equipo/ })).toBeNull();
    expect(screen.queryByRole("region", { name: "Equipo" })).toBeNull();
    const notice = screen.getByText("Reservas está apagado").closest("[role=status]") as HTMLElement;
    expect(notice).toHaveTextContent(/Se enciende en Acceso/);
    expect(notice).toHaveTextContent(/el dueño y los administradores del partner/);
    expect(within(notice).getByRole("link", { name: "Ir a Acceso" })).toHaveAttribute("href", "/clients/barberia-cultor/access");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("apagado, para quien no puede encenderlo: lo dice igual, sin llevarle a una pestaña que no tiene", () => {
    page({ state: "off" }, { canManageAccess: false });
    const notice = screen.getByText("Reservas está apagado").closest("[role=status]") as HTMLElement;
    expect(notice).toHaveTextContent(/el dueño y los administradores del partner/);
    expect(within(notice).queryByRole("link")).toBeNull();
  });

  it("modo mesas: no hay Equipo ni aviso de apagado", () => {
    page({ state: "capacity", settings: capacitySettings(), blocks: [] });
    expect(within(index()).queryByRole("link", { name: /Equipo/ })).toBeNull();
    expect(screen.queryByRole("region", { name: "Equipo" })).toBeNull();
    expect(screen.queryByText("Reservas está apagado")).toBeNull();
  });

  it("sin datos de Reservas (otra consola): Negocio sigue como siempre", () => {
    page(undefined);
    expect(screen.queryByRole("region", { name: "Equipo" })).toBeNull();
    expect(screen.queryByText("Reservas está apagado")).toBeNull();
  });

  it("vacía: «Añadir profesional» y por qué hace falta; da de alta con la acción del partner y relee", async () => {
    const created = staff({ id: "00000000-0000-4000-8000-0000000000aa", name: "Marta" });
    partner.createPartnerStaffAction.mockResolvedValue({ ok: true, data: created });
    partner.partnerReservasAction.mockResolvedValue({ ok: true, data: { state: "services", settings: SVC, staff: [created] } });
    const { container } = page({ state: "services", settings: SVC, staff: [] });
    expect(within(index()).getByRole("link", { name: /Equipo/ })).toHaveAttribute("href", "#business-team");
    expect(within(equipo()).getByText("Todavía no hay profesionales")).toBeInTheDocument();
    expect(within(equipo()).getByText(/Sin profesionales, el agente no encuentra huecos y no puede dar citas/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(within(equipo()).getByRole("button", { name: "Añadir profesional" }));
    const dialog = await screen.findByRole("dialog", { name: "Añadir persona" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Nombre/ }), "Marta");
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() =>
      expect(partner.createPartnerStaffAction).toHaveBeenCalledWith({
        ref: "barberia-cultor",
        name: "Marta",
        email: null,
        hours: null,
        idempotencyKey: expect.any(String),
      }),
    );
    expect(lite.createStaffAction).not.toHaveBeenCalled();
    // Relee el equipo y los servicios: «Quién lo hace» y sus avisos dependen de él.
    await waitFor(() => expect(partner.partnerReservasAction).toHaveBeenCalledWith({ ref: "barberia-cultor" }));
    await waitFor(() => expect(business.reloadSectionAction).toHaveBeenCalledWith({ ref: "barberia-cultor", section: "services" }));
    expect(await within(await within(equipo()).findByRole("region", { name: "Equipo y horarios" })).findByText("Marta")).toBeInTheDocument();
  });

  // Spec 097 (T035, decisión 4): la fila del calendario envía el enlace y desconecta; nunca va a Google ni elige.
  it("ideal: el equipo con su horario y su calendario, sin «Ir a Google» ni «Elegir calendario»", async () => {
    const { container } = page({ state: "services", settings: SVC, staff: [staff(), TOMAS] });
    const team = within(equipo()).getByRole("region", { name: "Equipo y horarios" });
    expect(within(team).getByText("Lucía")).toBeInTheDocument();
    expect(within(team).getByRole("button", { name: "Añadir persona" })).toBeInTheDocument();
    expect(within(team).getByRole("button", { name: "Editar a Tomás" })).toBeInTheDocument();
    const calendars = within(equipo()).getByRole("region", { name: "Calendarios de Google" });
    expect(within(calendars).getByText("tomas@gmail.com")).toBeInTheDocument();
    expect(within(calendars).getByRole("button", { name: "Enviar enlace a Lucía" })).toBeInTheDocument();
    expect(within(calendars).getByRole("button", { name: "Más opciones del calendario de Tomás" })).toBeInTheDocument();
    // Decisión 4: ni conectar desde aquí, ni elegir, ni «Ir a Google»; tampoco un enlace muerto (`href()` es "#").
    expect(within(equipo()).queryAllByRole("link")).toEqual([]);
    expect(within(equipo()).queryByRole("button", { name: /Google|^Conectar|Elegir/ })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("ideal: «Enviar enlace» y «Desconectar» van por las acciones del partner, con el cliente y el profesional", async () => {
    partner.partnerStaffCalendarLinkAction.mockResolvedValue({
      ok: true,
      data: { url: "https://console.test/connect/calendar/t", expires_at: new Date(Date.now() + 7 * 86_400_000).toISOString() },
    });
    partner.disconnectPartnerStaffCalendarAction.mockResolvedValue({ ok: true, data: null });
    partner.partnerReservasAction.mockResolvedValue({ ok: true, data: { state: "services", settings: SVC, staff: [staff(), TOMAS] } });
    page({ state: "services", settings: SVC, staff: [staff(), TOMAS] });
    const calendars = () => within(equipo()).getByRole("region", { name: "Calendarios de Google" });
    await userEvent.click(within(calendars()).getByRole("button", { name: "Enviar enlace a Lucía" }));
    await waitFor(() => expect(partner.partnerStaffCalendarLinkAction).toHaveBeenCalledWith({ ref: "barberia-cultor", id: LUCIA }));
    await waitFor(() => expect(partner.partnerReservasAction).toHaveBeenCalledWith({ ref: "barberia-cultor" }));

    await userEvent.click(within(calendars()).getByRole("button", { name: "Más opciones del calendario de Tomás" }));
    await userEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Desconectar" }));
    const confirm = await screen.findByRole("dialog", { name: "¿Desconectar el calendario de Tomás?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Desconectar" }));
    await waitFor(() => expect(partner.disconnectPartnerStaffCalendarAction).toHaveBeenCalledWith({ ref: "barberia-cultor", id: TOMAS.id }));
    expect(lite.staffCalendarLinkAction).not.toHaveBeenCalled();
    expect(lite.staffCalendarAction).not.toHaveBeenCalled();
    expect(lite.connectStaffCalendarAction).not.toHaveBeenCalled();
  });

  it("ideal: archivar va por la acción del partner, y un 409 dice cuántas reservas tiene", async () => {
    partner.archivePartnerStaffAction.mockResolvedValue({ ok: false, status: 409, message: "", code: "live_reservations", info: { count: 4 } });
    page({ state: "services", settings: SVC, staff: [staff(), TOMAS] });
    await userEvent.click(within(equipo()).getByRole("button", { name: "Archivar a Tomás" }));
    const confirm = await screen.findByRole("dialog", { name: "¿Archivar a Tomás?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Archivar" }));
    expect(await within(confirm).findByText("Tiene 4 reservas próximas. Muévelas o cancélalas antes de archivar.")).toBeInTheDocument();
    expect(partner.archivePartnerStaffAction).toHaveBeenCalledWith({ ref: "barberia-cultor", id: TOMAS.id });
    expect(lite.archiveStaffAction).not.toHaveBeenCalled();
  });

  it("solo lectura: el analista lo ve entero, sin ningún control para cambiarlo", () => {
    page({ state: "services", settings: SVC, staff: [staff(), TOMAS] }, { canWrite: false, canManageAccess: false });
    expect(within(equipo()).getByText("Solo lectura")).toBeInTheDocument();
    expect(within(people()).getByText("Lucía")).toBeInTheDocument();
    expect(within(equipo()).getByText("tomas@gmail.com")).toBeInTheDocument();
    expect(within(equipo()).queryByRole("button")).toBeNull();
  });

  it("solo lectura y vacía: el porqué, sin «Añadir profesional»", () => {
    page({ state: "services", settings: SVC, staff: [] }, { canWrite: false });
    expect(within(equipo()).getByText(/Sin profesionales, el agente no encuentra huecos/)).toBeInTheDocument();
    expect(within(equipo()).queryByRole("button")).toBeNull();
  });

  it("error: si no se pudo leer el equipo, la sección lo dice y deja reintentar", async () => {
    partner.partnerReservasAction.mockResolvedValue({ ok: true, data: { state: "services", settings: SVC, staff: [TOMAS] } });
    page({ state: "error" });
    expect(within(equipo()).getByText("No se pudo cargar esta sección.")).toBeInTheDocument();
    await userEvent.click(within(equipo()).getByRole("button", { name: "Reintentar" }));
    expect(partner.partnerReservasAction).toHaveBeenCalledWith({ ref: "barberia-cultor" });
    expect(await within(await within(equipo()).findByRole("region", { name: "Equipo y horarios" })).findByText("Tomás")).toBeInTheDocument();
  });
});

describe("reservasReadOf: lo que dicen `GET …/settings`, el equipo y los bloqueos", () => {
  const CAP = capacitySettings();
  it("los ajustes dicen el modo; 409 not_configured es apagado; otro fallo, error", () => {
    const off = { ok: false as const, status: 409, message: "", code: "not_configured" };
    expect(reservasReadOf({ settings: off })).toEqual({ state: "off" });
    expect(reservasReadOf({ settings: { ok: false, status: 503, message: "down" } })).toEqual({ state: "error" });
    expect(reservasReadOf({ settings: { ok: false, status: 403, message: "forbidden" } })).toEqual({ state: "error" });
    expect(reservasReadOf({ settings: { ok: true, data: SVC }, staff: { ok: true, data: { items: [TOMAS] } } })).toEqual({ state: "services", settings: SVC, staff: [TOMAS] });
    // Sin equipo leído, los ajustes siguen; solo Equipo dice que falló.
    expect(reservasReadOf({ settings: { ok: true, data: SVC }, staff: { ok: false, status: 503, message: "down" } })).toEqual({ state: "services", settings: SVC, staff: null });
    expect(reservasReadOf({ settings: { ok: true, data: CAP }, blocks: { ok: true, data: { items: [] } } })).toEqual({ state: "capacity", settings: CAP, blocks: [] });
    expect(reservasReadOf({ settings: { ok: true, data: CAP }, blocks: null })).toEqual({ state: "capacity", settings: CAP, blocks: null });
  });

  it("los bloqueos: del hoy del negocio a 61 días más, lo que sirve la API de una vez", () => {
    expect(blocksRange({ timezone: "America/Santiago" }, new Date("2026-12-10T02:00:00Z"))).toEqual({ from: "2026-12-09", to: "2027-02-08" });
  });
});

const reservas = () => screen.getByRole("region", { name: "Reservas" });
const piece = (name: string) => within(reservas()).getByRole("region", { name });
const BLOCK: ReservasBlock = { id: "00000000-0000-4000-8000-00000000bb01", date: "2099-01-05", from: "21:30", until: "22:00", label: "Cena de empresa", created_by_name: "Valeria Ríos" };
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const NO_CONTROLS = ["button", "switch", "combobox", "spinbutton", "textbox", "radio"] as const;

/**
 * Spec 097 (T022; requisitos 1.1, 1.3, 4.1, 5.1, 5.2, 5.3 y 6.1): Reservas en
 * Negocio del partner, con las piezas de Ajustes del cliente y las acciones del
 * partner. El horario del negocio no sale aquí: está en Negocio › Horario.
 */
describe("Negocio › Reservas", () => {
  it("modo servicios: antelación, lista de espera, recordatorios y plantillas, guardados con la acción del partner", async () => {
    partner.patchPartnerSettingsAction.mockResolvedValue({ ok: true, data: servicesSettings({ version: 5 }) });
    partner.partnerReservasAction.mockResolvedValue({ ok: true, data: { state: "services", settings: servicesSettings({ version: 5 }), staff: [TOMAS] } });
    const { container } = page({ state: "services", settings: SVC, staff: [TOMAS] });
    expect(within(index()).getByRole("link", { name: /Reservas/ })).toHaveAttribute("href", "#business-reservas");
    expect(reservas()).toHaveAttribute("id", "business-reservas");
    for (const name of ["Citas que da el agente", "Lista de espera", "Recordatorios", "Plantillas de WhatsApp"]) expect(piece(name)).toBeInTheDocument();
    for (const name of ["Horario del negocio", "Aforo", "Bloqueos y eventos privados", "Equipo y horarios"]) {
      expect(within(reservas()).queryByRole("region", { name })).toBeNull();
    }
    await waitFor(() => expect(partner.partnerTemplatesAction).toHaveBeenCalledWith({ ref: "barberia-cultor" }));
    expect(lite.reservasTemplatesAction).not.toHaveBeenCalled();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(within(piece("Lista de espera")).getByRole("switch", { name: "Lista de espera activa" }));
    await waitFor(() =>
      expect(partner.patchPartnerSettingsAction).toHaveBeenCalledWith({ ref: "barberia-cultor", version: 4, patch: { waitlist: { enabled: false } } }),
    );
    expect(lite.patchSettingsAction).not.toHaveBeenCalled();
    // Lo guardado se relee: los ajustes y su versión nueva.
    await waitFor(() => expect(partner.partnerReservasAction).toHaveBeenCalledWith({ ref: "barberia-cultor" }));
  });

  it("modo mesas: aforo, horario de reservas, confirmación y bloqueos; sin Equipo ni el modo dicho para el cliente", async () => {
    const { container } = page({ state: "capacity", settings: capacitySettings(), blocks: [BLOCK] });
    expect(screen.queryByRole("region", { name: "Equipo" })).toBeNull();
    for (const name of ["Aforo", "Horario de reservas", "Confirmación por WhatsApp", "Bloqueos y eventos privados", "Lista de espera", "Plantillas de WhatsApp"]) {
      expect(piece(name)).toBeInTheDocument();
    }
    expect(within(reservas()).queryByText(/Lo activa Auphere/)).toBeNull();
    expect(within(piece("Bloqueos y eventos privados")).getByText(/Cena de empresa/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("modo mesas: bloquea y quita con las acciones del partner, y relee", async () => {
    partner.createPartnerBlockAction.mockResolvedValue({ ok: true, data: { block: BLOCK, overlapping_bookings: 0 } });
    partner.removePartnerBlockAction.mockResolvedValue({ ok: true, data: null });
    partner.partnerReservasAction.mockResolvedValue({ ok: true, data: { state: "capacity", settings: capacitySettings(), blocks: [BLOCK] } });
    page({ state: "capacity", settings: capacitySettings(), blocks: [BLOCK] });
    const blocks = piece("Bloqueos y eventos privados");
    await userEvent.click(within(blocks).getByRole("button", { name: "Bloquear horas" }));
    const dialog = await screen.findByRole("dialog", { name: "Bloquear horas" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Bloquear" }));
    await waitFor(() =>
      expect(partner.createPartnerBlockAction).toHaveBeenCalledWith(
        expect.objectContaining({ ref: "barberia-cultor", label: "Evento privado", idempotencyKey: expect.stringMatching(UUID) }),
      ),
    );
    expect(lite.createBlockAction).not.toHaveBeenCalled();
    await waitFor(() => expect(partner.partnerReservasAction).toHaveBeenCalledWith({ ref: "barberia-cultor" }));

    await userEvent.click(within(piece("Bloqueos y eventos privados")).getByRole("button", { name: "Quitar el bloqueo Cena de empresa" }));
    await waitFor(() => expect(partner.removePartnerBlockAction).toHaveBeenCalledWith({ ref: "barberia-cultor", id: BLOCK.id }));
    expect(lite.removeBlockAction).not.toHaveBeenCalled();
  });

  it("solo lectura: el analista ve los ajustes y las plantillas, sin ningún control", async () => {
    page({ state: "services", settings: SVC, staff: [TOMAS] }, { canWrite: false, canManageAccess: false });
    expect(within(reservas()).getByText("Solo lectura")).toBeInTheDocument();
    expect(within(piece("Lista de espera")).getByText("Lista de espera activa")).toBeInTheDocument();
    expect(within(piece("Recordatorios")).getByText("Recordatorio por WhatsApp")).toBeInTheDocument();
    await waitFor(() => expect(partner.partnerTemplatesAction).toHaveBeenCalledWith({ ref: "barberia-cultor" }));
    for (const role of NO_CONTROLS) expect(within(reservas()).queryByRole(role)).toBeNull();
  });

  it("solo lectura en mesas: aforo, horario y bloqueos sin controles", () => {
    page({ state: "capacity", settings: capacitySettings(), blocks: [BLOCK] }, { canWrite: false, canManageAccess: false });
    expect(within(piece("Aforo")).getByText("64")).toBeInTheDocument();
    expect(within(piece("Bloqueos y eventos privados")).getByText(/Cena de empresa/)).toBeInTheDocument();
    for (const role of NO_CONTROLS) expect(within(reservas()).queryByRole(role)).toBeNull();
  });

  it("error: si los ajustes no se pudieron leer, Reservas lo dice y deja reintentar", async () => {
    partner.partnerReservasAction.mockResolvedValue({ ok: true, data: { state: "services", settings: SVC, staff: [TOMAS] } });
    page({ state: "error" });
    expect(reservas()).toHaveAttribute("id", "business-reservas");
    expect(within(reservas()).getByText("No se pudo cargar esta sección.")).toBeInTheDocument();
    await userEvent.click(within(reservas()).getByRole("button", { name: "Reintentar" }));
    expect(partner.partnerReservasAction).toHaveBeenCalledWith({ ref: "barberia-cultor" });
    expect(await within(reservas()).findByRole("region", { name: "Lista de espera" })).toBeInTheDocument();
  });

  it("parcial: sin el equipo leído, Equipo lo dice y deja reintentar, y Reservas enseña sus ajustes", () => {
    page({ state: "services", settings: SVC, staff: null });
    expect(within(equipo()).getByText("No se pudo cargar esta sección.")).toBeInTheDocument();
    expect(within(equipo()).getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    expect(piece("Lista de espera")).toBeInTheDocument();
  });

  it("parcial en mesas: sin los bloqueos leídos, Bloqueos dice que no cargaron, y el resto se ve", () => {
    page({ state: "capacity", settings: capacitySettings(), blocks: null });
    expect(within(piece("Bloqueos y eventos privados")).getByText("No pudimos cargar esta parte.")).toBeInTheDocument();
    expect(piece("Aforo")).toBeInTheDocument();
  });

  it("apagado: no hay Reservas", () => {
    page({ state: "off" });
    expect(screen.queryByRole("region", { name: "Reservas" })).toBeNull();
    expect(within(index()).queryByRole("link", { name: /^Reservas/ })).toBeNull();
  });
});

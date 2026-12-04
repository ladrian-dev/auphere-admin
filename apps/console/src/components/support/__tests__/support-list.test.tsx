import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { TicketList, TicketListItem } from "@/lib/backend/support";

vi.mock("next/navigation", () => ({ usePathname: () => "/soporte", useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
const actions = vi.hoisted(() => ({
  listTicketsAction: vi.fn(),
  openTicketAction: vi.fn(),
  discardUploadAction: vi.fn(),
  supportClientsAction: vi.fn(async () => ({ ok: true, data: [] })),
}));
vi.mock("@/app/(console)/soporte/actions", () => actions);
vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ tickets: 0 }))));

const { SupportProvider } = await import("../support-context");
const { SupportList } = await import("../support-list");

/** Spec 087, historia 3 (4.1, 4.2, 4.8): la lista de Soporte y sus estados. */
function row(over: Partial<TicketListItem> = {}): TicketListItem {
  return {
    ticket_ref: "AU-134",
    title: "El agente de Spa Lumen no lee las fotos",
    kind: "bug",
    status: "waiting_on_partner",
    client_ref: "acme-01",
    client_name: "Spa Lumen",
    opened_by: { kind: "person", name: "Marta Ruiz", is_me: true },
    last_activity_at: new Date().toISOString(),
    last_activity: { kind: "reply", by_name: "Laura de Auphere" },
    unread: true,
    ...over,
  };
}
const list = (items: TicketListItem[], counts = { open: items.length, resolved: 12 }): { ok: true; data: TicketList } => ({
  ok: true,
  data: { items, counts },
});

function View() {
  return (
    <LocaleProvider locale="es">
      <SupportProvider userId="u" build={null} shell="v2">
        <SupportList partnerName="Nodo Digital" />
      </SupportProvider>
    </LocaleProvider>
  );
}

describe("spec 087 — la lista de Soporte", () => {
  beforeEach(() => actions.listTicketsAction.mockReset());

  it("mientras carga pinta filas fantasma y después las filas", async () => {
    let resolve!: (v: unknown) => void;
    actions.listTicketsAction.mockReturnValueOnce(new Promise((r) => (resolve = r)));
    render(<View />);
    expect(screen.getByRole("status", { name: "Cargando" })).toBeInTheDocument();
    resolve(
      list([
        row(),
        row({
          ticket_ref: "AU-129",
          unread: false,
          opened_by: { kind: "companion", name: null, is_me: false },
          status: "in_progress",
          last_activity: { kind: "reply", by_name: "Marta Ruiz", is_me: true },
        }),
      ]),
    );
    const link = await screen.findByRole("link", { name: /AU-134/ });
    expect(link).toHaveAttribute("href", "/soporte/AU-134");
    expect(within(link).getByText("Respuesta sin leer")).toBeInTheDocument();
    expect(within(link).getByText("Esperando tu respuesta")).toBeInTheDocument();
    expect(within(link).getByText(/abierto por ti/)).toBeInTheDocument();
    expect(within(link).getByText(/Laura de Auphere respondió/)).toBeInTheDocument();
    // The caller's own last reply reads «Respondiste», as «Tú» in the detail.
    expect(within(screen.getByRole("link", { name: /AU-129/ })).getByText(/^Respondiste/)).toBeInTheDocument();
    expect(within(screen.getByRole("link", { name: /AU-129/ })).getByText(/desde el Companion/)).toBeInTheDocument();
    expect(screen.getByText("Ves los tickets de todo el equipo de Nodo Digital.")).toBeInTheDocument();
  });

  it("vacía, dice que no hay y ofrece abrir uno", async () => {
    actions.listTicketsAction.mockResolvedValueOnce(list([], { open: 0, resolved: 0 }));
    render(<View />);
    expect(await screen.findByText("No tienes tickets abiertos")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Nuevo ticket" }).length).toBeGreaterThan(0);
  });

  it("si falla lo dice y reintenta", async () => {
    actions.listTicketsAction.mockResolvedValueOnce({ ok: false, status: 502, message: "x" }).mockResolvedValueOnce(list([row()]));
    const user = userEvent.setup();
    render(<View />);
    expect(await screen.findByText("No hemos podido cargar tus tickets")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("link", { name: /AU-134/ })).toBeInTheDocument();
  });

  it("Resueltos pide los resueltos y la búsqueda filtra", async () => {
    actions.listTicketsAction.mockResolvedValue(list([row()]));
    const user = userEvent.setup();
    render(<View />);
    await screen.findByRole("link", { name: /AU-134/ });
    await user.click(screen.getByRole("radio", { name: /Resueltos/ }));
    await waitFor(() => expect(actions.listTicketsAction).toHaveBeenLastCalledWith({ state: "resolved" }));
    await user.type(screen.getByRole("searchbox", { name: "Buscar por título o AU-" }), "fotos");
    await waitFor(() => expect(actions.listTicketsAction).toHaveBeenLastCalledWith({ state: "resolved", q: "fotos" }));
  });

  it("sin violaciones de accesibilidad", async () => {
    actions.listTicketsAction.mockResolvedValueOnce(list([row()]));
    const { container } = render(<View />);
    await screen.findByRole("link", { name: /AU-134/ });
    expect(await axeViolations(container)).toEqual([]);
  });
});

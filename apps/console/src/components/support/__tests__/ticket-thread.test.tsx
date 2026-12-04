import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { TicketDetail } from "@/lib/backend/support";

vi.mock("next/navigation", () => ({ usePathname: () => "/soporte/AU-134", useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
const actions = vi.hoisted(() => ({
  markTicketReadAction: vi.fn(async () => ({ ok: true, data: null })),
  replyTicketAction: vi.fn(),
  transitionTicketAction: vi.fn(),
  getTicketAction: vi.fn(),
  openTicketAction: vi.fn(),
  discardUploadAction: vi.fn(),
  supportClientsAction: vi.fn(async () => ({ ok: true, data: [] })),
}));
vi.mock("@/app/(console)/soporte/actions", () => actions);
vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ tickets: 0 }))));

const { SupportProvider } = await import("../support-context");
const { TicketThread } = await import("../ticket-thread");

/** Spec 087, historia 3 (4.3–4.9): un ticket visto por el partner. */
function ticket(over: Partial<TicketDetail> = {}): TicketDetail {
  return {
    ticket_ref: "AU-134",
    title: "El agente de Spa Lumen no lee las fotos",
    body: "Desde ayer el agente contesta que no puede ver imágenes.",
    kind: "bug",
    impact: "not_blocking",
    status: "waiting_on_partner",
    client_ref: "acme-01",
    client_name: "Spa Lumen",
    opened_by: { kind: "person", name: "Marta Ruiz", is_me: true },
    opened_at: "2026-11-30T10:12:00Z",
    context: { path: "/clients/acme-01", shell: "v2", browser: "Chrome 142 en macOS", viewport: "1440x900", language: "es", timezone: "Europe/Madrid" },
    related: null,
    related_from: [],
    shipped_url: null,
    auto_close_on: null,
    attachments: [{ id: "a1", filename: "clientes.png", content_type: "image/png", width: 10, height: 10, available: true }],
    timeline: [
      { type: "event", kind: "open", from_status: null, to_status: "new", actor_name: "Marta Ruiz", created_at: "2026-11-30T10:12:00Z" },
      { type: "event", kind: "status", from_status: "new", to_status: "in_progress", actor_name: "Laura de Auphere", created_at: "2026-11-30T10:51:00Z" },
      {
        type: "message",
        id: "m1",
        author_kind: "operator",
        author_name: "Laura de Auphere",
        is_me: false,
        body: "¿Nos confirmas si también pasa en Android?",
        created_at: "2026-12-01T09:20:00Z",
        attachments: [],
      },
    ],
    can_reply: true,
    can_resolve: true,
    can_close: false,
    can_reopen: false,
    ...over,
  };
}

function View({ initial }: { initial: TicketDetail }) {
  return (
    <LocaleProvider locale="es">
      <SupportProvider userId="u" build={null} shell="v2">
        <TicketThread initial={initial} />
      </SupportProvider>
    </LocaleProvider>
  );
}

describe("spec 087 — un ticket, visto por el partner", () => {
  beforeEach(() => {
    actions.replyTicketAction.mockReset();
    actions.transitionTicketAction.mockReset();
    actions.markTicketReadAction.mockClear();
  });

  it("pinta la conversación y lo marca como leído al abrirlo", async () => {
    render(<View initial={ticket()} />);
    expect(screen.getByRole("heading", { name: "El agente de Spa Lumen no lee las fotos" })).toBeInTheDocument();
    expect(screen.getByText("¿Nos confirmas si también pasa en Android?")).toBeInTheDocument();
    expect(screen.getByText(/Laura de Auphere lo pasó a «En curso»/)).toBeInTheDocument();
    expect(screen.getAllByText("Esperando tu respuesta").length).toBeGreaterThan(0);
    expect(screen.getByRole("img", { name: "clientes.png" })).toHaveAttribute("src", "/api/support/attachments/a1");
    await waitFor(() => expect(actions.markTicketReadAction).toHaveBeenCalledWith({ ref: "AU-134" }));
  });

  it("responder envía y, si falla, no pierde lo escrito", async () => {
    actions.replyTicketAction.mockResolvedValueOnce({ ok: false, status: 502, message: "x" }).mockResolvedValueOnce({
      ok: true,
      data: { type: "message", id: "m2", author_kind: "partner", author_name: "Marta Ruiz", is_me: true, body: "Sí, también", created_at: "2026-12-01T10:00:00Z", attachments: [] },
    });
    const user = userEvent.setup();
    render(<View initial={ticket()} />);
    const box = screen.getByRole("textbox", { name: "Tu respuesta" });
    await user.type(box, "Sí, también");
    await user.click(screen.getByRole("button", { name: "Enviar respuesta" }));
    expect(await screen.findByText(/No hemos podido enviar tu respuesta/)).toBeInTheDocument();
    expect(box).toHaveValue("Sí, también");
    await user.click(screen.getByRole("button", { name: "Enviar respuesta" }));
    await waitFor(() => expect(box).toHaveValue(""));
    expect(actions.replyTicketAction).toHaveBeenLastCalledWith({ ref: "AU-134", body: "Sí, también", upload_ids: [] });
  });

  it("resuelto pregunta si se ha arreglado, con sus dos respuestas", async () => {
    actions.transitionTicketAction.mockResolvedValue({ ok: true, data: ticket({ status: "closed", can_reply: false, can_resolve: false }) });
    const user = userEvent.setup();
    render(<View initial={ticket({ status: "resolved", can_close: true, can_reopen: true, can_resolve: false, auto_close_on: "2026-12-08" })} />);
    const ask = screen.getByRole("region", { name: "¿Se ha arreglado?" });
    expect(within(ask).getByText(/se cierra el/)).toBeInTheDocument();
    await user.click(within(ask).getByRole("button", { name: "Sí, cerrar" }));
    expect(actions.transitionTicketAction).toHaveBeenCalledWith({ ref: "AU-134", action: "close" });
  });

  it("cerrado no deja responder y ofrece abrir uno nuevo enlazado", async () => {
    const user = userEvent.setup();
    render(<View initial={ticket({ status: "closed", can_reply: false, can_resolve: false })} />);
    expect(screen.queryByRole("textbox", { name: "Tu respuesta" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abrir un ticket nuevo sobre esto" }));
    expect(await screen.findByText("Sobre AU-134")).toBeInTheDocument();
  });

  it("una captura borrada lo dice, y el resto se ve igual", () => {
    render(<View initial={ticket({ attachments: [{ id: "a1", filename: "clientes.png", content_type: "image/png", width: 1, height: 1, available: false }] })} />);
    expect(screen.getByText(/Esta captura ya no está/)).toBeInTheDocument();
    expect(screen.getByText("¿Nos confirmas si también pasa en Android?")).toBeInTheDocument();
  });

  it("sin violaciones de accesibilidad", async () => {
    const { container } = render(<View initial={ticket()} />);
    expect(await axeViolations(container)).toEqual([]);
  });
});

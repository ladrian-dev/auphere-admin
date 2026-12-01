import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import { recordFailedRequest } from "@/lib/failed-requests";

vi.mock("next/navigation", () => ({
  usePathname: () => "/clients/acme-01",
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));
const actions = vi.hoisted(() => ({
  openTicketAction: vi.fn(),
  discardUploadAction: vi.fn(async () => ({ ok: true, data: null })),
  supportClientsAction: vi.fn(async () => ({ ok: true, data: [{ ref: "acme-01", name: "Spa Lumen" }] })),
}));
vi.mock("@/app/(console)/soporte/actions", () => actions);
// jsdom has no canvas: the normalisation is tested on its own.
vi.mock("@nexus/ui/lib/normalize-image", () => ({
  normalizeImage: async (file: Blob) => ({ blob: file, type: file.type, width: 10, height: 10 }),
  ACCEPTED_TYPES: ["image/png", "image/jpeg", "image/webp"],
}));
const upload = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>();
vi.stubGlobal("fetch", upload);
URL.createObjectURL = vi.fn(() => "blob:preview");
URL.revokeObjectURL = vi.fn();

const { SupportProvider } = await import("../support-context");
const { SupportButton } = await import("../support-button");
const { resetSupportDraftForTests } = await import("../draft-store");

/**
 * Spec 087, historia 1 (requisitos 1 y 2): el diálogo «Nuevo ticket».
 */
function Console() {
  return (
    <LocaleProvider locale="es">
      <SupportProvider userId="user-a" build="d48de0c" shell="v2">
        <SupportButton />
      </SupportProvider>
    </LocaleProvider>
  );
}

const ok = <T,>(data: T) => ({ ok: true as const, data });
const opened = ok({
  ticket_ref: "AU-134",
  kind: "bug",
  status: "new",
  category: null,
  topic: "other.console_bug",
  sla: "next_business_day",
  opened_at: "2026-12-01T10:00:00Z",
});

async function openDialog() {
  const user = userEvent.setup();
  const view = render(<Console />);
  await user.click(screen.getByRole("button", { name: /Soporte · cuéntanos/ }));
  const dialog = await screen.findByRole("dialog", { name: "Nuevo ticket" });
  return { user, dialog, view };
}

function png(name = "captura.png") {
  return new File([new Uint8Array([137, 80, 78, 71])], name, { type: "image/png" });
}

describe("spec 087 — el diálogo «Nuevo ticket»", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    resetSupportDraftForTests();
    actions.openTicketAction.mockReset();
    upload.mockReset();
    // The dot polls `/api/support/unread`; only `/api/support/uploads` is an upload.
    upload.mockImplementation(async (url) =>
      String(url) === "/api/support/uploads"
        ? new Response(JSON.stringify({ id: "11111111-1111-4111-8111-111111111111", content_type: "image/png", size_bytes: 4, width: 10, height: 10, filename: "captura.png" }), { status: 201 })
        : new Response(JSON.stringify({ tickets: 0 })),
    );
  });
  afterEach(() => vi.clearAllMocks());

  it("se abre sobre la vista con el foco en el tipo, y Esc lo cierra devolviendo el foco", async () => {
    const { user, dialog } = await openDialog();
    expect(within(dialog).getByRole("radio", { name: /Algo falla/ })).toHaveFocus();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: /Soporte · cuéntanos/ })).toHaveFocus();
  });

  it("una idea o una pregunta no preguntan si bloquea", async () => {
    const { user, dialog } = await openDialog();
    expect(within(dialog).getByRole("radiogroup", { name: "¿Te impide trabajar?" })).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: /Una idea/ }));
    expect(within(dialog).queryByRole("radiogroup", { name: "¿Te impide trabajar?" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: /Una pregunta/ }));
    expect(within(dialog).queryByRole("radiogroup", { name: "¿Te impide trabajar?" })).not.toBeInTheDocument();
  });

  it("al enviar vacío marca título y descripción, lleva el foco al título y no envía", async () => {
    const { user, dialog } = await openDialog();
    await user.click(within(dialog).getByRole("button", { name: "Enviar ticket" }));
    expect(within(dialog).getByText("Escribe un título corto")).toBeInTheDocument();
    expect(within(dialog).getByText("Cuéntanos qué ha pasado")).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: /Título/ })).toHaveFocus();
    expect(actions.openTicketAction).not.toHaveBeenCalled();
  });

  it("si el envío falla no pierde nada y ofrece reintentar; al reintentar, enviado", async () => {
    actions.openTicketAction.mockResolvedValueOnce({ ok: false, status: 502, message: "x", requestId: "req_1" }).mockResolvedValueOnce(opened);
    const { user, dialog } = await openDialog();
    await user.type(within(dialog).getByRole("textbox", { name: /Título/ }), "No lee las fotos");
    await user.type(within(dialog).getByRole("textbox", { name: /Qué ha pasado/ }), "Desde ayer");
    await user.click(within(dialog).getByRole("button", { name: "Enviar ticket" }));
    expect(await within(dialog).findByText(/No hemos podido enviar el ticket/)).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: /Título/ })).toHaveValue("No lee las fotos");
    await user.click(within(dialog).getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("Ticket AU-134 enviado")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver mi ticket" })).toHaveAttribute("href", "/soporte/AU-134");
    const body = actions.openTicketAction.mock.calls[1]![0];
    expect(body).toMatchObject({ kind: "bug", title: "No lee las fotos", body: "Desde ayer", impact: "not_blocking" });
    expect(body.context).toMatchObject({ path: "/clients/acme-01", shell: "v2", build: "d48de0c", client_ref: "acme-01" });
    expect(body.context.failed_request_ids).toContain("req_1");
  });

  it("el borrador sobrevive a cerrar y abrir, y el texto a una recarga", async () => {
    const first = await openDialog();
    await first.user.type(within(first.dialog).getByRole("textbox", { name: /Título/ }), "Borrador");
    await first.user.keyboard("{Escape}");
    await first.user.click(screen.getByRole("button", { name: /Soporte · cuéntanos/ }));
    expect(await screen.findByRole("textbox", { name: /Título/ })).toHaveValue("Borrador");
    first.view.unmount();
    resetSupportDraftForTests({ keepStorage: true });
    const again = await openDialog();
    expect(within(again.dialog).getByRole("textbox", { name: /Título/ })).toHaveValue("Borrador");
  });

  it("pegar una imagen crea su miniatura y la sube sola", async () => {
    const { dialog } = await openDialog();
    const data = { items: [{ kind: "file", type: "image/png", getAsFile: () => png() }], files: [png()] };
    await act(async () => {
      fireEvent.paste(within(dialog).getByRole("textbox", { name: /Título/ }), { clipboardData: data });
    });
    expect(await within(dialog).findByRole("button", { name: "Quitar captura.png" })).toBeInTheDocument();
    expect(upload).toHaveBeenCalledWith("/api/support/uploads", expect.objectContaining({ method: "POST" }));
  });

  it("una imagen que no vale lo dice con su nombre y su motivo", async () => {
    const { dialog } = await openDialog();
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"]')!;
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(["GIF89a"], "anim.gif", { type: "image/gif" })] } });
    });
    expect(await within(dialog).findByText("anim.gif no es una imagen PNG, JPG o WebP.")).toBeInTheDocument();
    expect(upload.mock.calls.filter(([url]) => String(url) === "/api/support/uploads")).toHaveLength(0);
  });

  it("«Ver qué se envía» enseña el contexto", async () => {
    recordFailedRequest("req_7f3a91c2");
    const { user, dialog } = await openDialog();
    await user.click(within(dialog).getByRole("button", { name: "Ver qué se envía" }));
    expect(within(dialog).getByText("/clients/acme-01")).toBeInTheDocument();
    expect(within(dialog).getByText(/req_7f3a91c2/)).toBeInTheDocument();
  });

  it("sin violaciones de accesibilidad", async () => {
    const { dialog } = await openDialog();
    expect(await axeViolations(dialog)).toEqual([]);
  });
});

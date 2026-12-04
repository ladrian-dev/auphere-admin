import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { DIEGO, NOW, OPERATORS, detail } from "./fixtures";

const h = vi.hoisted(() => ({
  refresh: vi.fn(),
  push: vi.fn(),
  patch: vi.fn(),
  reply: vi.fn(),
  note: vi.fn(),
  impersonate: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: h.refresh, push: h.push, replace: vi.fn() }),
  usePathname: () => "/tickets/AU-134",
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/app/(dashboard)/tickets/actions", () => ({
  patchTicketAction: (...a: unknown[]) => h.patch(...a),
  replyTicketAction: (...a: unknown[]) => h.reply(...a),
  addTicketNoteAction: (...a: unknown[]) => h.note(...a),
  createTicketAction: vi.fn(),
}));
vi.mock("@/app/(dashboard)/partners/actions", () => ({
  startImpersonationAction: (...a: unknown[]) => h.impersonate(...a),
}));
// jsdom has no canvas: the normalisation is tested in @nexus/ui. Here an image
// over 5 MB stays too large even reduced, and the rest comes back as WebP.
vi.mock("@nexus/ui/lib/normalize-image", () => {
  class ImageTooLarge extends Error {}
  return {
    ImageTooLarge,
    normalizeImage: async (file: Blob) => {
      if (file.size > 5 * 1024 * 1024) throw new ImageTooLarge();
      return { blob: new Blob(["webp"], { type: "image/webp" }), type: "image/webp", width: 10, height: 10 };
    },
  };
});

const { TicketDetail } = await import("../ticket-detail");
const { TicketDetailSkeleton } = await import("../ticket-skeletons");

/**
 * Spec 087 (T035; requisitos 2.1, 2.5, 8.1–8.9, 9.4) — the panel's working
 * view of a ticket: the timeline with notes and events, the two composer
 * modes, the properties, the context as text and the partner card.
 */

const fetchMock = vi.fn();

beforeEach(() => {
  for (const fn of Object.values(h)) fn.mockReset();
  h.patch.mockResolvedValue({ ok: true, data: null });
  h.reply.mockResolvedValue({ ok: true, data: null });
  h.note.mockResolvedValue({ ok: true, data: null });
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

type Props = Parameters<typeof TicketDetail>[0];

function view(o: Partial<Props> = {}) {
  return render(<TicketDetail ticket={detail()} operators={OPERATORS} canOperate canImpersonate={false} now={NOW} {...o} />);
}

function image(name: string, type: string, bytes = 1024): File {
  return new File([new Uint8Array(bytes)], name, { type });
}

describe("the timeline (8.1)", () => {
  it("shows the opening, the context, the messages, the notes and the events in order", () => {
    view();
    expect(screen.getByRole("heading", { level: 1, name: /no lee las fotos/ })).toBeInTheDocument();
    expect(screen.getByText("AU-134 · desde la consola")).toBeInTheDocument();
    expect(screen.getByText("Puede seguir trabajando")).toBeInTheDocument();
    expect(screen.getByText("Cliente: spa-lumen")).toBeInTheDocument();
    const items = screen.getAllByRole("listitem", { name: /./ }).map((li) => li.getAttribute("aria-label"));
    expect(items).toEqual([
      "Laura lo asignó a Laura",
      "Laura cambió la prioridad: Normal → Alta",
      "Nota interna de Laura",
      "Mensaje de Laura de Auphere",
      "Laura de Auphere cambió el estado: En curso → Esperando al partner",
    ]);
  });

  it("an internal note has its own surface and says «Nota interna · solo equipo»", () => {
    view();
    const note = screen.getByRole("listitem", { name: "Nota interna de Laura" });
    expect(within(note).getByText("Nota interna · solo equipo")).toBeInTheDocument();
    expect(note.querySelector("[data-internal]")?.className).toMatch(/bg-status-warning-bg/);
    const reply = screen.getByRole("listitem", { name: "Mensaje de Laura de Auphere" });
    expect(within(reply).getByText("Lo ve el partner")).toBeInTheDocument();
  });

  it("paints the attached context as text, never as markup or links (8.9)", () => {
    view({
      ticket: detail({
        context: {
          path: '<img src=x onerror="alert(1)">',
          browser: "javascript:alert(1)",
          role: "owner",
          failed_request_ids: ["req_1", "<b>req_2</b>"],
          extra: { nested: "<script>x</script>" },
        },
      }),
    });
    const ctx = screen.getByRole("group", { name: "Contexto adjunto" });
    expect(within(ctx).getByText('<img src=x onerror="alert(1)">')).toBeInTheDocument();
    expect(within(ctx).getByText("javascript:alert(1)")).toBeInTheDocument();
    expect(within(ctx).getByText("req_1, <b>req_2</b>")).toBeInTheDocument();
    expect(ctx.querySelector("a, img, b, script")).toBeNull();
  });

  it("an image the retention deleted says so, and one that fails to load too (partial)", () => {
    const { unmount } = view({
      ticket: detail({ attachments: [{ id: "55555555-5555-4555-8555-555555555555", filename: "clientes.png", content_type: "image/png", width: 10, height: 10, available: false }] }),
    });
    expect(screen.getByText("Esta captura ya no está: las borramos 90 días después de cerrar el ticket.")).toBeInTheDocument();
    unmount();
    view();
    const img = screen.getByRole("img", { name: "clientes.png" });
    expect(img).toHaveAttribute("src", "/api/tickets/attachments/55555555-5555-4555-8555-555555555555");
    expect(img).toHaveAttribute("width");
    expect(img).toHaveAttribute("height");
    fireEvent.error(img);
    expect(screen.getByText(/No se pudo cargar clientes.png/)).toBeInTheDocument();
  });
});

describe("the composer (8.2, 8.3, 2.1, 2.5)", () => {
  it("has two modes, each with its own draft", async () => {
    const user = userEvent.setup();
    view();
    const tabs = screen.getByRole("tablist", { name: "Modo de respuesta" });
    await user.click(within(tabs).getByRole("tab", { name: /Responder al partner/ }));
    await user.type(screen.getByRole("textbox", { name: "Respuesta al partner" }), "Hola, Marta");
    expect(screen.getByText("Lo ve el partner", { selector: "[data-composer-hint]" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enviar al partner" })).toBeInTheDocument();

    await user.click(within(tabs).getByRole("tab", { name: /Nota interna/ }));
    const note = screen.getByRole("textbox", { name: "Nota interna" });
    expect(note).toHaveValue("");
    await user.type(note, "@Diego, ¿entra el jueves?");
    expect(screen.getByText("Nota interna · solo equipo", { selector: "[data-composer-hint]" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar nota" })).toBeInTheDocument();
    expect(screen.getByRole("tabpanel").querySelector("[data-internal]")?.className).toMatch(/bg-status-warning-bg/);

    await user.click(within(tabs).getByRole("tab", { name: /Responder al partner/ }));
    expect(screen.getByRole("textbox", { name: "Respuesta al partner" })).toHaveValue("Hola, Marta");
    await user.click(within(tabs).getByRole("tab", { name: /Nota interna/ }));
    expect(screen.getByRole("textbox", { name: "Nota interna" })).toHaveValue("@Diego, ¿entra el jueves?");
  });

  it("«Guardar nota» saves only the note and clears its draft", async () => {
    const user = userEvent.setup();
    view();
    await user.click(screen.getByRole("tab", { name: /Nota interna/ }));
    await user.type(screen.getByRole("textbox", { name: "Nota interna" }), "Se lo paso a Diego");
    await user.click(screen.getByRole("button", { name: "Guardar nota" }));
    expect(h.note).toHaveBeenCalledWith("AU-134", "Se lo paso a Diego");
    expect(h.reply).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Nota interna" })).toHaveValue(""));
    expect(h.refresh).toHaveBeenCalled();
  });

  it("a failed send keeps the draft and says why", async () => {
    const user = userEvent.setup();
    h.reply.mockResolvedValue({ ok: false, error: "El partner no ve este ticket." });
    view();
    await user.type(screen.getByRole("textbox", { name: "Respuesta al partner" }), "Hola");
    await user.click(screen.getByRole("button", { name: "Enviar al partner" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("El partner no ve este ticket.");
    expect(screen.getByRole("textbox", { name: "Respuesta al partner" })).toHaveValue("Hola");
  });

  it("pasting an image uploads it, and the reply carries it", async () => {
    const user = userEvent.setup();
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ id: "66666666-6666-4666-8666-666666666666", filename: "captura.png", content_type: "image/webp", size_bytes: 10, width: 1, height: 1 }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      }),
    );
    view();
    const box = screen.getByRole("textbox", { name: "Respuesta al partner" });
    await user.type(box, "Mira la captura");
    fireEvent.paste(box, { clipboardData: { files: [image("captura.png", "image/png")], getData: () => "" } });
    expect(await screen.findByRole("img", { name: "captura.png" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/tickets/uploads", expect.objectContaining({ method: "POST" }));
    // What travels is the reduced copy (research R2), not the pasted original.
    const sent = (fetchMock.mock.calls[0]![1] as RequestInit).body as FormData;
    expect((sent.get("file") as File).type).toBe("image/webp");
    expect((sent.get("file") as File).name).toMatch(/\.webp$/);
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviar al partner" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Enviar al partner" }));
    expect(h.reply).toHaveBeenCalledWith("AU-134", "Mira la captura", ["66666666-6666-4666-8666-666666666666"]);
  });

  it("refuses what is not a PNG, JPEG or WebP, or is too large even reduced, saying which", async () => {
    view();
    const box = screen.getByRole("textbox", { name: "Respuesta al partner" });
    fireEvent.paste(box, {
      clipboardData: { files: [image("dibujo.svg", "image/svg+xml"), image("enorme.png", "image/png", 5 * 1024 * 1024 + 1)], getData: () => "" },
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("dibujo.svg: solo PNG, JPEG o WebP");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("enorme.png: pesa demasiado incluso reducida"));
    expect(screen.getByRole("alert")).toHaveTextContent("dibujo.svg: solo PNG, JPEG o WebP");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("no «Responder al partner» when the partner does not see the ticket (8.3)", () => {
    view({ ticket: detail({ partner_visible: false }) });
    expect(screen.queryByRole("tab", { name: /Responder al partner/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviar al partner" })).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Nota interna" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar nota" })).toBeInTheDocument();
  });

  it("pasting an image in a note says notes are text, and uploads nothing", () => {
    view({ ticket: detail({ partner_visible: false }) });
    fireEvent.paste(screen.getByRole("textbox", { name: "Nota interna" }), { clipboardData: { files: [image("a.png", "image/png")], getData: () => "" } });
    expect(screen.getByText(/Las notas internas son solo texto/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("the properties (8.4, 5.2)", () => {
  it("changes status, priority and assignee, one field at a time", async () => {
    const user = userEvent.setup();
    view();
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    const status = within(props).getByLabelText("Estado");
    expect(within(status).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Nuevo",
      "En curso",
      "Bloqueado",
      "Esperando al partner",
      "Resuelto",
      "Cerrado",
    ]);
    await user.selectOptions(status, "resolved");
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { status: "resolved" });
    await user.selectOptions(within(props).getByLabelText("Prioridad"), "urgent");
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { priority: "urgent" });
    await user.selectOptions(within(props).getByLabelText("Asignado"), DIEGO.id);
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { assignee_operator_id: DIEGO.id });
    await user.selectOptions(within(props).getByLabelText("Asignado"), "");
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { assignee_operator_id: null });
  });

  it("labels and the due date", async () => {
    const user = userEvent.setup();
    view();
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    await user.type(within(props).getByLabelText("Añadir etiqueta"), "Urgente{Enter}");
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { labels: ["whatsapp", "visión", "urgente"] });
    await user.click(within(props).getByRole("button", { name: "Quitar la etiqueta whatsapp" }));
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { labels: ["visión", "urgente"] });
    fireEvent.change(within(props).getByLabelText("Fecha límite"), { target: { value: "2026-12-15" } });
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { due_on: "2026-12-15" });
  });

  it("a failed change goes back and says why", async () => {
    const user = userEvent.setup();
    h.patch.mockResolvedValue({ ok: false, error: "Ese cambio de estado no se puede hacer." });
    view();
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    await user.selectOptions(within(props).getByLabelText("Prioridad"), "low");
    expect(await within(props).findByRole("alert")).toHaveTextContent("Ese cambio de estado no se puede hacer.");
    expect(within(props).getByLabelText("Prioridad")).toHaveValue("high");
  });

  it("follows the ticket after a refresh, without remounting the controls", () => {
    const { rerender } = view();
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    const status = within(props).getByLabelText("Estado");
    status.focus();
    rerender(
      <TicketDetail
        ticket={detail({ status: "in_progress", priority: "urgent", assignee: { id: DIEGO.id, name: "Diego" }, labels: ["android"] })}
        operators={OPERATORS}
        canOperate
        canImpersonate={false}
        now={NOW}
      />,
    );
    expect(within(props).getByLabelText("Estado")).toBe(status);
    expect(status).toHaveFocus();
    expect(status).toHaveValue("in_progress");
    expect(within(props).getByLabelText("Prioridad")).toHaveValue("urgent");
    expect(within(props).getByLabelText("Asignado")).toHaveValue(DIEGO.id);
    expect(within(props).getByRole("button", { name: "Quitar la etiqueta android" })).toBeInTheDocument();
  });

  it("the SLA line says the first answer", () => {
    view();
    expect(screen.getByText("1.ª respuesta en 39 min")).toBeInTheDocument();
  });

  it("a final status cannot move", () => {
    view({ ticket: detail({ status: "closed" }) });
    expect(within(screen.getByRole("complementary", { name: "Propiedades" })).getByLabelText("Estado")).toBeDisabled();
  });

  it("an idea uses its own words, and «Disponible» takes an https link", async () => {
    const user = userEvent.setup();
    view({
      ticket: detail({
        kind: "idea",
        status: "shipped",
        impact: null,
        statuses: ["new", "under_review", "planned", "shipped", "declined"],
        sla: { state: "none", due_at: null },
        first_response_at: null,
      }),
    });
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    expect(within(within(props).getByLabelText("Estado")).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Nueva",
      "En valoración",
      "Planificada",
      "Disponible",
      "Descartada",
    ]);
    const link = within(props).getByLabelText("Enlace a la novedad");
    await user.type(link, "http://auphere.com/novedades");
    await user.click(within(props).getByRole("button", { name: "Guardar enlace" }));
    expect(within(props).getByRole("alert")).toHaveTextContent("Tiene que empezar por https://");
    expect(h.patch).not.toHaveBeenCalled();
    await user.clear(link);
    await user.type(link, "https://auphere.com/novedades/shopify");
    await user.click(within(props).getByRole("button", { name: "Guardar enlace" }));
    expect(h.patch).toHaveBeenLastCalledWith("AU-134", { shipped_url: "https://auphere.com/novedades/shopify" });
  });

  it("a legacy closed idea reads «Cerrada»", () => {
    view({ ticket: detail({ kind: "idea", status: "closed", statuses: ["new", "under_review", "planned", "shipped", "declined"] }) });
    const status = within(screen.getByRole("complementary", { name: "Propiedades" })).getByLabelText("Estado");
    expect(status).toBeDisabled();
    expect(within(status).getByRole("option", { selected: true })).toHaveTextContent("Cerrada");
  });
});

describe("showing a hidden ticket to its partner (9.4)", () => {
  it("asks first, warns what the partner will see, then patches one way", async () => {
    const user = userEvent.setup();
    view({ ticket: detail({ partner_visible: false }) });
    await user.click(screen.getByRole("button", { name: "Mostrar al partner" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Nodo Digital verá el título y la descripción");
    await user.click(within(dialog).getByRole("button", { name: "Mostrar al partner" }));
    expect(h.patch).toHaveBeenCalledWith("AU-134", { partner_visible: true });
  });

  it("never offers to hide a visible one, nor to show an internal one", () => {
    const { unmount } = view();
    expect(screen.queryByRole("button", { name: /Mostrar al partner|Ocultar/ })).not.toBeInTheDocument();
    unmount();
    view({ ticket: detail({ partner: null, partner_visible: false, partner_card: null }) });
    expect(screen.queryByRole("button", { name: "Mostrar al partner" })).not.toBeInTheDocument();
    expect(screen.getAllByText("Interno · solo equipo").length).toBeGreaterThan(0);
  });
});

describe("a viewer reads everything and changes nothing (2.4 of historia 2)", () => {
  it("no composer, no editable control, the values as text", () => {
    view({ canOperate: false });
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Guardar|Enviar|Mostrar|Quitar/ })).not.toBeInTheDocument();
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    expect(within(props).getByText("Alta")).toBeInTheDocument();
    expect(within(props).getByText("Laura")).toBeInTheDocument();
    expect(within(props).getByText("Esperando al partner")).toBeInTheDocument();
  });
});

describe("the partner card (8.7)", () => {
  it("has the balance, clients, open tickets, since, links and the other tickets", () => {
    view();
    const card = screen.getByRole("region", { name: "Nodo Digital" });
    expect(within(card).getByText("nodo-digital")).toBeInTheDocument();
    expect(within(card).getByText("96,40 USD")).toBeInTheDocument();
    expect(within(card).getByText("12")).toBeInTheDocument();
    expect(within(card).getByText("3 tickets")).toBeInTheDocument();
    expect(within(card).getByText("sept 2026")).toBeInTheDocument();
    for (const [name, path] of [
      ["Consumo", "wallet"],
      ["Modelos", "models"],
      ["Conocimiento", "knowledge"],
      ["Auditoría", "audit"],
    ]) {
      expect(within(card).getByRole("link", { name })).toHaveAttribute("href", expect.stringMatching(new RegExp(`/${path}$`)));
    }
    const others = screen.getByRole("region", { name: "Otros tickets de Nodo Digital" });
    expect(within(others).getByRole("link", { name: /AU-129/ })).toHaveAttribute("href", "/tickets/AU-129");
  });

  it("a balance that could not be read is «—»", () => {
    const d = detail();
    view({ ticket: { ...d, partner_card: { ...d.partner_card!, balance_cents: null } } });
    expect(within(screen.getByRole("region", { name: "Nodo Digital" })).getByText("—")).toBeInTheDocument();
  });

  it("«Ver como» only with impersonate", () => {
    const { unmount } = view({ canImpersonate: false });
    expect(screen.queryByRole("button", { name: /Ver como/ })).not.toBeInTheDocument();
    unmount();
    view({ canImpersonate: true });
    expect(screen.getByRole("button", { name: "Ver como Nodo Digital" })).toBeInTheDocument();
  });
});

describe("states and axe", () => {
  it("loading: a skeleton the size of the page, no spinner", () => {
    const { container } = render(<TicketDetailSkeleton />);
    expect(screen.getByRole("status", { name: "Cargando el ticket" })).toBeInTheDocument();
    expect(container.querySelector(".animate-spin")).toBeNull();
  });

  it("a ticket with nothing said yet says so", () => {
    view({ ticket: detail({ timeline: [] }) });
    expect(screen.getByText("Todavía no hay respuestas ni notas.")).toBeInTheDocument();
  });

  it("without the list of people the assignee is read-only and says why (partial)", () => {
    view({ operators: null });
    const props = screen.getByRole("complementary", { name: "Propiedades" });
    expect(within(props).queryByLabelText("Asignado")).not.toBeInTheDocument();
    expect(within(props).getByText(/No se pudo leer el equipo/)).toBeInTheDocument();
  });

  it("passes axe with operate and as a viewer", async () => {
    const { container, unmount } = view({ canImpersonate: true });
    expect(await axeViolations(container)).toEqual([]);
    unmount();
    const viewer = view({ canOperate: false });
    expect(await axeViolations(viewer.container)).toEqual([]);
  });
});

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { COUNTS, LAURA, NOW, OPERATORS, PARTNER, PARTNERS, row } from "./fixtures";

const h = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn(), refresh: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: h.replace, push: h.push, refresh: h.refresh }),
  usePathname: () => "/tickets",
}));
vi.mock("@/app/(dashboard)/tickets/actions", () => ({
  createTicketAction: vi.fn(),
  patchTicketAction: vi.fn(),
  replyTicketAction: vi.fn(),
  addTicketNoteAction: vi.fn(),
}));

const { TicketInbox } = await import("../ticket-inbox");
const { TicketInboxSkeleton } = await import("../ticket-skeletons");

/**
 * Spec 087 (T035; requisitos 6.1–6.6 y 7.5) — the panel's inbox: the views
 * with their numbers, the filters in the address, each row's clock and the
 * five states.
 */

beforeEach(() => {
  for (const fn of Object.values(h)) fn.mockReset();
});

type Props = Parameters<typeof TicketInbox>[0];

function inbox(o: Partial<Props> = {}) {
  return render(
    <TicketInbox
      filters={{}}
      rows={[row()]}
      counts={COUNTS}
      partners={PARTNERS}
      operators={OPERATORS}
      canOperate
      now={NOW}
      {...o}
    />,
  );
}

function rowOf(ref: string): HTMLElement {
  const found = screen.getAllByRole("row").find((r) => within(r).queryByText(ref));
  if (!found) throw new Error(`no row for ${ref}`);
  return found;
}

describe("the views (6.1)", () => {
  it("lists every view and every kind with its number, and marks the current one", () => {
    inbox({ filters: { view: "unassigned" } });
    const nav = screen.getByRole("navigation", { name: "Vistas" });
    const expected: [string, string][] = [
      ["Todos abiertos", "7"],
      ["Sin asignar", "2"],
      ["Míos", "3"],
      ["Esperando al partner", "1"],
      ["Internos", "2"],
      ["Resueltos", "14"],
      ["Fallos", "3"],
      ["Ideas", "1"],
      ["Preguntas", "2"],
      ["Tareas", "1"],
    ];
    for (const [label, n] of expected) {
      const link = within(nav).getByRole("link", { name: new RegExp(`^${label}`) });
      expect(link).toHaveTextContent(n);
    }
    expect(within(nav).getByRole("link", { name: /^Sin asignar/ })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: /^Todos abiertos/ })).not.toHaveAttribute("aria-current");
  });

  it("a view keeps the filters; a kind is the open view of that kind", () => {
    inbox({ filters: { priority: "urgent", kind: "bug" } });
    const nav = screen.getByRole("navigation", { name: "Vistas" });
    expect(within(nav).getByRole("link", { name: /^Míos/ })).toHaveAttribute("href", "/tickets?view=mine&priority=urgent");
    expect(within(nav).getByRole("link", { name: /^Ideas/ })).toHaveAttribute("href", "/tickets?kind=idea&priority=urgent");
    expect(within(nav).getByRole("link", { name: /^Fallos/ })).toHaveAttribute("aria-current", "page");
  });
});

describe("the filters and the search live in the address (6.2)", () => {
  it("choosing a priority, a partner or a person rewrites the URL", async () => {
    const user = userEvent.setup();
    inbox({ filters: { view: "waiting" } });
    await user.selectOptions(screen.getByLabelText("Prioridad"), "urgent");
    expect(h.replace).toHaveBeenLastCalledWith("/tickets?view=waiting&priority=urgent");
    await user.selectOptions(screen.getByLabelText("Partner"), PARTNER.id);
    expect(h.replace).toHaveBeenLastCalledWith(`/tickets?view=waiting&partner_id=${PARTNER.id}&priority=urgent`);
    await user.selectOptions(screen.getByLabelText("Asignado"), "none");
    expect(h.replace).toHaveBeenLastCalledWith(`/tickets?view=waiting&partner_id=${PARTNER.id}&priority=urgent&assignee=none`);
    await user.selectOptions(screen.getByLabelText("Asignado"), LAURA.id);
    expect(h.replace).toHaveBeenLastCalledWith(`/tickets?view=waiting&partner_id=${PARTNER.id}&priority=urgent&assignee=${LAURA.id}`);
  });

  it("keeps focus on the control across the navigation, and follows the address when it changes", async () => {
    const user = userEvent.setup();
    const props = { rows: [row()], counts: COUNTS, partners: PARTNERS, operators: OPERATORS, canOperate: true, now: NOW };
    const { rerender } = render(<TicketInbox filters={{}} {...props} />);
    const select = screen.getByLabelText("Prioridad");
    select.focus();
    await user.selectOptions(select, "urgent");
    rerender(<TicketInbox filters={{ priority: "urgent" }} {...props} />);
    expect(screen.getByLabelText("Prioridad")).toBe(select);
    expect(select).toHaveFocus();
    expect(select).toHaveValue("urgent");
    rerender(<TicketInbox filters={{ view: "mine" }} {...props} />);
    expect(select).toHaveValue("");
  });

  it("the search and the label go in on Enter", async () => {
    const user = userEvent.setup();
    inbox();
    await user.type(screen.getByLabelText("Etiqueta"), "WhatsApp");
    await user.type(screen.getByRole("searchbox", { name: "Buscar" }), "AU-13{Enter}");
    expect(h.replace).toHaveBeenLastCalledWith("/tickets?label=whatsapp&q=AU-13");
  });

  it("«Quitar filtros» keeps the view", async () => {
    const user = userEvent.setup();
    inbox({ filters: { view: "mine", priority: "high", q: "fotos" } });
    await user.click(screen.getByRole("button", { name: "Quitar filtros" }));
    expect(h.replace).toHaveBeenLastCalledWith("/tickets?view=mine");
  });
});

describe("each row (6.3, 7.5)", () => {
  it("says ref, title, kind, partner, clock, status, assignee and priority", () => {
    inbox({
      rows: [
        row({ ticket_ref: "AU-137", priority: "urgent", sla: { state: "running", due_at: new Date(NOW + 18 * 60_000).toISOString() } }),
        row({ ticket_ref: "AU-135", kind: "question", sla: { state: "overdue", due_at: new Date(NOW - 2 * 3_600_000).toISOString() } }),
        row({ ticket_ref: "AU-134", status: "waiting_on_partner", sla: { state: "paused", due_at: null }, assignee: { id: LAURA.id, name: "Laura Martín" } }),
        row({ ticket_ref: "AU-136", kind: "task", partner: null, partner_visible: false, status: "in_progress", sla: { state: "none", due_at: null }, due_on: "2026-12-15" }),
        row({ ticket_ref: "AU-133", kind: "idea", status: "under_review", priority: "low", sla: { state: "none", due_at: null } }),
      ],
    });
    const urgent = rowOf("AU-137");
    expect(within(urgent).getByRole("link", { name: /no lee las fotos/ })).toHaveAttribute("href", "/tickets/AU-137");
    expect(within(urgent).getByText("Fallo")).toBeInTheDocument();
    expect(within(urgent).getByText("Nodo Digital")).toBeInTheDocument();
    expect(within(urgent).getByText("Vence en 18 min")).toBeInTheDocument();
    expect(within(urgent).getByText("Nuevo")).toBeInTheDocument();
    expect(within(urgent).getByRole("img", { name: "Prioridad urgente" })).toHaveAttribute("data-urgent", "true");

    expect(within(rowOf("AU-135")).getByText("Vencido 2 h")).toBeInTheDocument();
    expect(within(rowOf("AU-135")).getByText("Pregunta")).toBeInTheDocument();
    expect(within(rowOf("AU-134")).getByText("En pausa")).toBeInTheDocument();
    expect(within(rowOf("AU-134")).getByText("Esperando al partner")).toBeInTheDocument();
    expect(within(rowOf("AU-134")).getByText("LM")).toBeInTheDocument();
    expect(within(rowOf("AU-134")).getByText("Laura Martín")).toHaveClass("sr-only");

    const task = rowOf("AU-136");
    expect(within(task).getByText("15 dic")).toBeInTheDocument();
    expect(within(task).getByText("Interno")).toBeInTheDocument();
    expect(within(task).getByText("Tarea")).toBeInTheDocument();

    const idea = rowOf("AU-133");
    expect(within(idea).getByText("—")).toBeInTheDocument();
    expect(within(idea).getByText("En valoración")).toBeInTheDocument();
    expect(within(idea).getByRole("img", { name: "Prioridad baja" })).not.toHaveAttribute("data-urgent", "true");
  });

  it("an unassigned ticket shows a dashed circle that says so", () => {
    inbox({ rows: [row({ assignee: null })] });
    const circle = within(rowOf("AU-134")).getByTitle("Sin asignar");
    expect(circle.className).toContain("border-dashed");
    expect(within(rowOf("AU-134")).getByText("Sin asignar", { selector: ".sr-only" })).toBeInTheDocument();
  });

  it("keeps the API's order", () => {
    inbox({ rows: [row({ ticket_ref: "AU-2" }), row({ ticket_ref: "AU-9" }), row({ ticket_ref: "AU-1" })] });
    const refs = screen.getAllByRole("row").slice(1).map((r) => within(r).getByText(/^AU-\d+$/).textContent);
    expect(refs).toEqual(["AU-2", "AU-9", "AU-1"]);
  });
});

describe("«Nuevo ticket» (9.1)", () => {
  it("is there with operate, and not for a viewer", () => {
    const { unmount } = inbox({ canOperate: true });
    expect(screen.getByRole("button", { name: "Nuevo ticket" })).toBeInTheDocument();
    unmount();
    inbox({ canOperate: false });
    expect(screen.queryByRole("button", { name: "Nuevo ticket" })).not.toBeInTheDocument();
  });
});

describe("the five states (6.6)", () => {
  it("loading: skeleton rows the size of the real ones, no spinner", () => {
    const { container } = render(<TicketInboxSkeleton />);
    expect(screen.getByRole("status", { name: "Cargando tickets" })).toBeInTheDocument();
    expect(container.querySelectorAll("[data-slot=skeleton-row]").length).toBeGreaterThanOrEqual(6);
    expect(container.querySelector(".animate-spin")).toBeNull();
  });

  it("empty: says why and how out, per view and with filters", () => {
    const { unmount } = inbox({ rows: [], filters: { view: "unassigned" } });
    expect(screen.getByText("Nada sin asignar")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver todos los abiertos" })).toHaveAttribute("href", "/tickets");
    unmount();
    inbox({ rows: [], filters: { priority: "urgent" } });
    expect(screen.getByText("Ningún ticket con estos filtros")).toBeInTheDocument();
  });

  it("error: says so and offers to retry", async () => {
    const user = userEvent.setup();
    inbox({ rows: null });
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudieron leer los tickets");
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(h.refresh).toHaveBeenCalled();
  });

  it("partial: without counts, partners or people the list still shows, and says what is missing", () => {
    inbox({ counts: null, partners: null, operators: null });
    expect(screen.getByText(/No se pudieron leer los números/)).toBeInTheDocument();
    expect(screen.getByText(/filtros de partner y de persona/)).toBeInTheDocument();
    expect(rowOf("AU-134")).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Vistas" })).getByRole("link", { name: "Todos abiertos" })).toBeInTheDocument();
  });

  it("ideal: passes axe", async () => {
    const { container } = inbox({ rows: [row(), row({ ticket_ref: "AU-1", assignee: { id: LAURA.id, name: "Laura" } })] });
    expect(await axeViolations(container)).toEqual([]);
  });

  it("empty and error pass axe", async () => {
    const { container, unmount } = inbox({ rows: [] });
    expect(await axeViolations(container)).toEqual([]);
    unmount();
    const err = inbox({ rows: null });
    expect(await axeViolations(err.container)).toEqual([]);
  });
});

describe("long text (German-length) does not overflow", () => {
  it("the title cell can shrink and wrap", () => {
    inbox({ rows: [row({ title: "Donaudampfschifffahrtsgesellschaftskapitänsmützenabzeichenherstellungsunternehmen ".repeat(3) })] });
    const link = within(rowOf("AU-134")).getByRole("link");
    expect(link.className).toMatch(/break-words|wrap-anywhere|break-all/);
  });
});

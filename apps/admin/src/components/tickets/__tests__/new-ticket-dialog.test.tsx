import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { DIEGO, OPERATORS, PARTNER, PARTNERS } from "./fixtures";

const h = vi.hoisted(() => ({ create: vi.fn(), push: vi.fn(), refresh: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: h.push, refresh: h.refresh, replace: vi.fn() }),
  usePathname: () => "/tickets",
}));
vi.mock("@/app/(dashboard)/tickets/actions", () => ({
  createTicketAction: (...a: unknown[]) => h.create(...a),
  patchTicketAction: vi.fn(),
  replyTicketAction: vi.fn(),
  addTicketNoteAction: vi.fn(),
}));

const { NewTicketDialog } = await import("../new-ticket-dialog");

/**
 * Spec 087 (T058; requisitos 9.1, 9.2, 9.3, 9.5) — «Nuevo ticket» from the
 * panel (maqueta J): internal without a partner, or opened for one, and the
 * switch that shows it to the partner only when there is a partner.
 */

beforeEach(() => {
  for (const fn of Object.values(h)) fn.mockReset();
  h.create.mockResolvedValue({ ok: true, data: { ticket_ref: "AU-140" } });
});

async function open() {
  const user = userEvent.setup();
  render(<NewTicketDialog partners={PARTNERS} operators={OPERATORS} />);
  await user.click(screen.getByRole("button", { name: "Nuevo ticket" }));
  const dialog = await screen.findByRole("dialog", { name: "Nuevo ticket" });
  return { user, dialog };
}

describe("the visibility switch (9.2)", () => {
  it("is off and disabled without a partner, with the hint of the mockup", async () => {
    const { dialog } = await open();
    const toggle = within(dialog).getByRole("switch", { name: "El partner lo ve en su consola" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toHaveAttribute("aria-disabled", "true");
    expect(within(dialog).getByText("Elige un partner para poder mostrárselo.")).toBeInTheDocument();
  });

  it("with a partner it turns on, and warns what the partner will see", async () => {
    const { user, dialog } = await open();
    await user.selectOptions(within(dialog).getByLabelText(/^Partner/), PARTNER.id);
    const toggle = within(dialog).getByRole("switch", { name: "El partner lo ve en su consola" });
    expect(toggle).not.toHaveAttribute("aria-disabled", "true");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(within(dialog).getByText(/Nodo Digital verá el título y la descripción en su consola/)).toBeInTheDocument();
    await user.selectOptions(within(dialog).getByLabelText(/^Partner/), "");
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(within(dialog).queryByText(/verá el título y la descripción/)).not.toBeInTheDocument();
  });
});

describe("creating (9.1, 9.3, 9.5)", () => {
  it("asks for title, kind, partner, person, description and due date; a task by default", async () => {
    const { dialog } = await open();
    const kinds = within(dialog).getByRole("radiogroup", { name: "Tipo" });
    expect(within(kinds).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["Fallo", "Idea", "Pregunta", "Tarea"]);
    expect(within(kinds).getByRole("radio", { name: "Tarea" })).toBeChecked();
    expect(within(dialog).getByLabelText(/^Partner/)).toHaveDisplayValue("Ninguno · solo equipo");
    expect(within(dialog).getByLabelText("Asignar a")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Descripción")).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Fecha límite/)).toBeInTheDocument();
  });

  it("an empty title or description is marked, focused and nothing is sent", async () => {
    const { user, dialog } = await open();
    await user.click(within(dialog).getByRole("button", { name: "Crear ticket" }));
    expect(within(dialog).getByText("Escribe un título corto")).toBeInTheDocument();
    expect(within(dialog).getByText("Escribe qué hay que hacer o qué pasa")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Título")).toHaveFocus();
    expect(within(dialog).getByLabelText("Título")).toHaveAttribute("aria-invalid", "true");
    expect(h.create).not.toHaveBeenCalled();
  });

  it("an internal task goes without partner and hidden, then opens the new ticket", async () => {
    const { user, dialog } = await open();
    await user.type(within(dialog).getByLabelText("Título"), "Rotar la clave de Resend");
    await user.type(within(dialog).getByLabelText("Descripción"), "Crear una en la cuenta de Auphere y revocar la vieja.");
    await user.selectOptions(within(dialog).getByLabelText("Asignar a"), DIEGO.id);
    fireEvent.change(within(dialog).getByLabelText(/^Fecha límite/), { target: { value: "2026-12-15" } });
    await user.click(within(dialog).getByRole("button", { name: "Crear ticket" }));
    expect(h.create).toHaveBeenCalledWith({
      kind: "task",
      title: "Rotar la clave de Resend",
      body: "Crear una en la cuenta de Auphere y revocar la vieja.",
      assignee_operator_id: DIEGO.id,
      due_on: "2026-12-15",
      partner_visible: false,
    });
    expect(h.push).toHaveBeenCalledWith("/tickets/AU-140");
  });

  it("one for a partner, shown in its console", async () => {
    const { user, dialog } = await open();
    await user.click(within(dialog).getByRole("radio", { name: "Fallo" }));
    await user.type(within(dialog).getByLabelText("Título"), "No llegan los mensajes");
    await user.type(within(dialog).getByLabelText("Descripción"), "Nos llamó Kúbica.");
    await user.selectOptions(within(dialog).getByLabelText(/^Partner/), PARTNER.id);
    await user.click(within(dialog).getByRole("switch", { name: "El partner lo ve en su consola" }));
    await user.click(within(dialog).getByRole("button", { name: "Crear ticket" }));
    expect(h.create).toHaveBeenCalledWith({
      kind: "bug",
      title: "No llegan los mensajes",
      body: "Nos llamó Kúbica.",
      partner_id: PARTNER.id,
      partner_visible: true,
    });
  });

  it("a failure keeps everything and says why", async () => {
    h.create.mockResolvedValue({ ok: false, error: "No se pudo crear el ticket." });
    const { user, dialog } = await open();
    await user.type(within(dialog).getByLabelText("Título"), "Algo");
    await user.type(within(dialog).getByLabelText("Descripción"), "Más");
    await user.click(within(dialog).getByRole("button", { name: "Crear ticket" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("No se pudo crear el ticket.");
    expect(within(dialog).getByLabelText("Título")).toHaveValue("Algo");
    expect(h.push).not.toHaveBeenCalled();
  });

  it("without the list of partners it can still create an internal one, and says so (partial)", async () => {
    const user = userEvent.setup();
    render(<NewTicketDialog partners={null} operators={null} />);
    await user.click(screen.getByRole("button", { name: "Nuevo ticket" }));
    const dialog = await screen.findByRole("dialog", { name: "Nuevo ticket" });
    expect(within(dialog).getByText(/No se pudo leer la lista de partners/)).toBeInTheDocument();
  });
});

describe("axe", () => {
  it("passes with the dialog open, and with the switch on", async () => {
    const { user, dialog } = await open();
    expect(await axeViolations(dialog)).toEqual([]);
    await user.selectOptions(within(dialog).getByLabelText(/^Partner/), PARTNER.id);
    await user.click(within(dialog).getByRole("switch", { name: "El partner lo ve en su consola" }));
    expect(await axeViolations(dialog)).toEqual([]);
  });
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";
import { describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "../confirm-dialog";

/**
 * Bug «restaurar un borrador publica sin puerta» (2026-10-29): promover desde el
 * panel de operador es un salto auditado de la puerta y pide el motivo. El
 * diálogo de confirmación lleva el campo y no confirma mientras falte.
 */
function Promote({ onConfirm }: { onConfirm: (reason: string) => void }) {
  const [reason, setReason] = React.useState("");
  return (
    <ConfirmDialog
      open
      onOpenChange={() => {}}
      title="Publicar la versión 4"
      confirmLabel="Publicar"
      cancelLabel="Cancelar"
      confirmDisabled={reason.trim().length < 3}
      onConfirm={() => onConfirm(reason)}
    >
      <label>
        Motivo
        <input value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
    </ConfirmDialog>
  );
}

describe("ConfirmDialog with extra fields", () => {
  it("shows its fields and waits for them before confirming", async () => {
    const onConfirm = vi.fn();
    render(<Promote onConfirm={onConfirm} />);

    const publish = screen.getByRole("button", { name: "Publicar" });
    expect(publish).toBeDisabled();

    await userEvent.type(screen.getByLabelText("Motivo"), "El cliente lo pidió hoy");
    expect(publish).toBeEnabled();
    await userEvent.click(publish);
    expect(onConfirm).toHaveBeenCalledWith("El cliente lo pidió hoy");
  });
});

/**
 * Bug `puertas-ui-lite-y-panel` (2026-12-09): closing a confirmation left the
 * focus on the page's `<body>` — «Archivar a Lucía» in Reservas, «Archivar…»
 * in the panel. Cancel took the focus with `autoFocus` while the dialog was
 * mounting, so base-ui saved Cancel itself as «what had the focus before»
 * and, once Cancel was gone, had nowhere to return to.
 */
function Archive() {
  const [open, setOpen] = React.useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Archivar a Lucía
      </button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="¿Archivar a Lucía?"
        confirmLabel="Archivar"
        cancelLabel="Cancelar"
        onConfirm={() => setOpen(false)}
      />
    </>
  );
}

describe("ConfirmDialog focus", () => {
  it("starts on Cancel, the least destructive control", async () => {
    const user = userEvent.setup();
    render(<Archive />);
    await user.click(screen.getByRole("button", { name: "Archivar a Lucía" }));
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Cancelar" })).toHaveFocus());
  });

  it("starts on Cancel even with a field to type in, which would come first", async () => {
    render(
      <ConfirmDialog
        open
        onOpenChange={() => {}}
        title="¿Borrar Peluquería Cultor?"
        confirmLabel="Borrar"
        cancelLabel="Cancelar"
        destructive
        typeToConfirm="cultor"
        onConfirm={() => {}}
      />,
    );
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Cancelar" })).toHaveFocus());
  });

  it.each([
    ["Escape", async (user: ReturnType<typeof userEvent.setup>) => user.keyboard("{Escape}")],
    ["Cancelar", async (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole("button", { name: "Cancelar" }))],
  ])("goes back to what opened it on %s", async (_how, close) => {
    const user = userEvent.setup();
    render(<Archive />);
    const opener = screen.getByRole("button", { name: "Archivar a Lucía" });
    await user.click(opener);
    await screen.findByRole("dialog");
    await close(user);
    await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await vi.waitFor(() => expect(opener).toHaveFocus());
  });
});

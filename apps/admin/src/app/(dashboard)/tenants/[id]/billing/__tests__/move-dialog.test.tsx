import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PartnerMovePreview, PartnerMoveResult } from "@/lib/backend";

import { MoveDialog } from "../move-dialog";

const preview = vi.fn();
const confirm = vi.fn();
vi.mock("../../../actions", () => ({
  previewPartnerMoveAction: (...a: unknown[]) => preview(...a),
  confirmPartnerMoveAction: (...a: unknown[]) => confirm(...a),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const FROM = { id: "pA", name: "Lumen Partners" };
const TO = { id: "pB", name: "orilla" };

const ok = (over: Partial<PartnerMovePreview> = {}): { ok: true; data: PartnerMovePreview } => ({
  ok: true,
  data: {
    tenant_id: "t1",
    tenant_name: "Panadería Brisa",
    from_partner: FROM,
    to_partner: TO,
    ref: "brisa",
    ref_proposed: "brisa",
    travels: { conversations: 500, contacts: 120, agents: 1, channels: 1, connectors: 1 },
    closes: {
      api_keys: 1,
      machines: 0,
      signup_links: 2,
      people: 2,
      invitations: 1,
      phones: 1,
      bag_balance_micros: 2_000_000,
      bag_currency: "USD",
    },
    keeps_answering: { answers: true, reason: "unlimited" },
    not_allowed: { connectors: [], models: [], channel_betas: [] },
    repairs: [],
    receipt_by_destination: true,
    blockers: [],
    can_confirm: true,
    preview_hash: "h1",
    ...over,
  },
});

const moved: PartnerMoveResult = {
  tenant_id: "t1",
  from_partner_id: "pA",
  to_partner_id: "pB",
  ref: "brisa",
  closed: {
    api_keys: 1,
    machines: 0,
    signup_links: 2,
    people: 2,
    invitations: 1,
    phones: 1,
    bag_returned_micros: 2_000_000,
    bag_currency: "USD",
  },
  repaired: [],
  moved_at: "2026-12-03T18:00:00Z",
};

const onClose = vi.fn();
const onMoved = vi.fn();

function open() {
  return render(
    <MoveDialog tenantId="t1" tenantName="Panadería Brisa" from={FROM} to={TO} onClose={onClose} onMoved={onMoved} />,
  );
}

describe("the move dialog (spec 088, T071): its states", () => {
  beforeEach(() => {
    preview.mockReset();
    confirm.mockReset();
    onClose.mockReset();
    onMoved.mockReset();
  });

  it("while the preview is read it shows a skeleton, never a confirm button", async () => {
    preview.mockReturnValue(new Promise(() => undefined));
    open();
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("status", { name: "Cargando la vista previa del traslado" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();
    expect(preview).toHaveBeenCalledWith("t1", "pB", undefined);
  });

  it("focus enters the dialog", async () => {
    preview.mockResolvedValue(ok());
    open();
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));
  });

  it("a failed read says so and offers to read it again", async () => {
    preview.mockResolvedValueOnce({ ok: false, error: "La API respondió 503." }).mockResolvedValueOnce(ok());
    const user = userEvent.setup();
    open();
    expect(await screen.findByText("No se pudo preparar la vista previa")).toBeInTheDocument();
    expect(screen.getByText("La API respondió 503.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("button", { name: "Trasladar a orilla" })).toBeInTheDocument();
    expect(preview).toHaveBeenCalledTimes(2);
  });

  it("a coded refusal of the preview is said in words, with no retry and no confirm", async () => {
    preview.mockResolvedValue({ ok: false, code: "same_partner", error: "El cliente ya pertenece a ese partner." });
    open();
    expect(await screen.findByText("El cliente ya pertenece a ese partner.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();
    expect(screen.getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
  });

  it("each refusal has its reason in words and there is no confirm button", async () => {
    preview.mockResolvedValue(
      ok({ blockers: [{ code: "workflow_packs" }, { code: "destination_legacy_billing" }], can_confirm: false }),
    );
    open();
    const reasons = await screen.findByRole("region", { name: "No se puede trasladar" });
    expect(within(reasons).getByText(/paquetes de flujos de trabajo/)).toBeInTheDocument();
    expect(within(reasons).getByText(/asignaciones antiguas/)).toBeInTheDocument();
    expect(screen.queryByText("workflow_packs")).toBeNull();
    expect(screen.queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();
    expect(screen.getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
  });

  it("a taken reference asks for another one, and the new one asks for a new preview", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce(ok({ ref: "brisa-orilla", preview_hash: "h2" }));
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toBeRequired();
    expect(screen.getByText(/ya existe en orilla/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();

    await user.clear(field);
    await user.type(field, "brisa-orilla");
    await user.click(screen.getByRole("button", { name: "Comprobar la referencia" }));
    expect(preview).toHaveBeenLastCalledWith("t1", "pB", "brisa-orilla");
    expect(await screen.findByRole("button", { name: "Trasladar a orilla" })).toBeInTheDocument();
  });

  it("a failed check of a typed reference retries with that reference, not the proposed one", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce({ ok: false, error: "La API respondió 502." })
      .mockResolvedValueOnce(ok({ ref: "brisa-orilla", preview_hash: "h2" }));
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa-orilla");
    await user.click(screen.getByRole("button", { name: "Comprobar la referencia" }));
    await user.click(await screen.findByRole("button", { name: "Reintentar" }));
    expect(preview).toHaveBeenLastCalledWith("t1", "pB", "brisa-orilla");
    expect(await screen.findByRole("textbox", { name: /Referencia en orilla/ })).toHaveValue("brisa-orilla");
  });

  it("an invalid reference with no preview on screen is said, and the retry asks for the proposed one", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce({ ok: false, error: "La API respondió 502." })
      .mockResolvedValueOnce({ ok: false, code: "invalid_ref", error: "La referencia solo admite letras." })
      .mockResolvedValueOnce(ok());
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa orilla");
    await user.click(screen.getByRole("button", { name: "Comprobar la referencia" }));
    await user.click(await screen.findByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("La referencia solo admite letras.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(preview).toHaveBeenLastCalledWith("t1", "pB", undefined);
    expect(await screen.findByRole("button", { name: "Trasladar a orilla" })).toBeInTheDocument();
  });

  it("an edited reference that was not checked yet cannot be confirmed", async () => {
    preview.mockResolvedValue(ok());
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.type(field, "-x");
    expect(screen.queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();
    expect(screen.getByRole("button", { name: "Comprobar la referencia" })).toBeInTheDocument();
  });

  it("says the agent keeps answering because of the unlimited consumption", async () => {
    preview.mockResolvedValue(ok());
    open();
    expect(await screen.findByText(/El agente seguirá respondiendo/)).toBeInTheDocument();
    expect(screen.getByText(/consumo ilimitado/)).toBeInTheDocument();
  });

  it("says the agent will not answer until the destination assigns balance", async () => {
    preview.mockResolvedValue(ok({ keeps_answering: { answers: false, reason: "needs_balance" } }));
    open();
    expect(await screen.findByText(/no responderá hasta que orilla le asigne saldo/)).toBeInTheDocument();
  });

  it("lists what travels and what closes, with what is left of the balance at confirmation", async () => {
    preview.mockResolvedValue(ok());
    open();
    const travels = await screen.findByRole("region", { name: "Viaja con el cliente" });
    expect(within(travels).getByText("500")).toBeInTheDocument();
    const closes = screen.getByRole("region", { name: "Se cierra en Lumen Partners" });
    expect(within(closes).getByText(/Claves de API/)).toBeInTheDocument();
    expect(within(closes).getByText(/Enlaces de alta/)).toBeInTheDocument();
    expect(within(closes).getByText(/20,00/)).toBeInTheDocument();
    expect(within(closes).getByText(/lo que quede al confirmar/)).toBeInTheDocument();
  });

  it("says the client's people lose their access and the destination has to invite them again (I23)", async () => {
    preview.mockResolvedValue(ok());
    open();
    const region = await screen.findByRole("region", { name: "Las personas del cliente" });
    expect(
      within(region).getByText("2 personas pierden el acceso; orilla tendrá que volver a invitarlas."),
    ).toBeInTheDocument();
    expect(within(region).getByText(/Invitaciones pendientes \(se anulan\)/)).toBeInTheDocument();
    expect(within(region).getByText(/Teléfonos de la app \(se cierran\)/)).toBeInTheDocument();
    // They do not travel any more.
    const travels = screen.getByRole("region", { name: "Viaja con el cliente" });
    expect(within(travels).queryByText(/Personas/)).toBeNull();
  });

  it("says it in the singular, and says when nobody loses anything", async () => {
    preview.mockResolvedValueOnce(ok({ closes: { ...ok().data.closes, people: 1, invitations: 0, phones: 0 } }));
    const view = open();
    expect(
      await screen.findByText("1 persona pierde el acceso; orilla tendrá que volver a invitarla."),
    ).toBeInTheDocument();
    view.unmount();

    preview.mockResolvedValueOnce(ok({ closes: { ...ok().data.closes, people: 0, invitations: 0, phones: 0 } }));
    open();
    const region = await screen.findByRole("region", { name: "Las personas del cliente" });
    expect(within(region).getByText("Nadie del cliente tiene acceso ahora.")).toBeInTheDocument();
    expect(within(region).queryByText(/volver a invitar/)).toBeNull();
  });

  it("with only pending invitations, says they are cancelled and have to be sent again", async () => {
    preview.mockResolvedValueOnce(ok({ closes: { ...ok().data.closes, people: 0, invitations: 2, phones: 0 } }));
    const view = open();
    const region = await screen.findByRole("region", { name: "Las personas del cliente" });
    expect(
      within(region).getByText("2 invitaciones pendientes se anulan; orilla tendrá que volver a enviarlas."),
    ).toBeInTheDocument();
    view.unmount();

    preview.mockResolvedValueOnce(ok({ closes: { ...ok().data.closes, people: 0, invitations: 1, phones: 0 } }));
    open();
    expect(
      await screen.findByText("1 invitación pendiente se anula; orilla tendrá que volver a enviarla."),
    ).toBeInTheDocument();
  });

  it("the notice after moving counts the people left out", async () => {
    const { toast } = await import("sonner");
    preview.mockResolvedValue(ok());
    confirm.mockResolvedValue({ ok: true, data: moved });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    await waitFor(() => expect(onMoved).toHaveBeenCalled());
    const [, options] = vi.mocked(toast.success).mock.lastCall ?? [];
    expect(String((options as { description?: string } | undefined)?.description)).toMatch(
      /2 personas sin acceso, 1 invitación anulada, 1 teléfono cerrado/,
    );
  });

  it("lists what the destination does not allow, or says there is nothing", async () => {
    preview.mockResolvedValueOnce(
      ok({
        not_allowed: {
          connectors: ["quedate"],
          models: [{ agent_name: "Cobros", model_id: "luna" }],
          channel_betas: ["instagram"],
        },
      }),
    );
    const view = open();
    const region = await screen.findByRole("region", { name: "Lo que orilla no permite" });
    expect(within(region).getByText(/quedate/)).toBeInTheDocument();
    expect(within(region).getByText(/Cobros/)).toBeInTheDocument();
    expect(within(region).getByText(/luna/)).toBeInTheDocument();
    expect(within(region).getByText(/instagram/i)).toBeInTheDocument();
    view.unmount();

    preview.mockResolvedValueOnce(ok());
    open();
    const none = await screen.findByRole("region", { name: "Lo que orilla no permite" });
    expect(within(none).getByText(/Nada/)).toBeInTheDocument();
  });

  it("names what the move repairs", async () => {
    preview.mockResolvedValue(ok({ repairs: ["links_disagree"] }));
    open();
    expect(await screen.findByText(/partners distintos/)).toBeInTheDocument();
  });

  it("says the month's receipt is issued by the destination", async () => {
    preview.mockResolvedValue(ok());
    open();
    expect(await screen.findByText(/El recibo de este mes lo emite orilla/)).toBeInTheDocument();
  });

  it("confirming sends the preview's reference and hash", async () => {
    preview.mockResolvedValue(ok());
    confirm.mockResolvedValue({ ok: true, data: moved });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    expect(confirm).toHaveBeenCalledWith("t1", { to_partner_id: "pB", external_client_ref: "brisa", preview_hash: "h1" });
    await waitFor(() => expect(onMoved).toHaveBeenCalledWith(moved));
  });

  it("a stale preview is read again and the dialog says why", async () => {
    preview.mockResolvedValueOnce(ok()).mockResolvedValueOnce(ok({ preview_hash: "h2", closes: { ...ok().data.closes, api_keys: 2 } }));
    confirm
      .mockResolvedValueOnce({ ok: false, code: "preview_stale", error: "Algo cambió desde la vista previa." })
      .mockResolvedValueOnce({ ok: true, data: moved });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    expect(await screen.findByText(/Algo cambió desde la vista previa/)).toBeInTheDocument();
    expect(preview).toHaveBeenCalledTimes(2);
    expect(onMoved).not.toHaveBeenCalled();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    expect(confirm).toHaveBeenLastCalledWith("t1", { to_partner_id: "pB", external_client_ref: "brisa", preview_hash: "h2" });
  });

  it("a refusal at confirmation reads the preview again and keeps the client as it was", async () => {
    preview
      .mockResolvedValueOnce(ok())
      .mockResolvedValueOnce(ok({ blockers: [{ code: "destination_full" }], can_confirm: false, preview_hash: "h2" }));
    confirm.mockResolvedValue({ ok: false, code: "move_blocked", error: "No se trasladó nada." });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    expect(await screen.findByText(/tope de clientes/)).toBeInTheDocument();
    expect(screen.getByText(/No se trasladó nada/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Trasladar a orilla" })).toBeNull();
    expect(onMoved).not.toHaveBeenCalled();
  });

  it("any other failure at confirmation is said inside the dialog, which stays open", async () => {
    preview.mockResolvedValue(ok());
    confirm.mockResolvedValue({ ok: false, error: "La API respondió 500." });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("La API respondió 500.");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(onMoved).not.toHaveBeenCalled();
  });

  it("cancel closes without moving", async () => {
    preview.mockResolvedValue(ok());
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Cancelar" }));
    expect(onClose).toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
  });
});

/** The element that has focus, checked to be inside the dialog and not the dialog itself. */
function focusedInDialog(): HTMLElement {
  const dialog = screen.getByRole("dialog");
  const active = document.activeElement as HTMLElement;
  expect(dialog).toContainElement(active);
  expect(active).not.toBe(dialog);
  return active;
}

describe("the move dialog (spec 088, UI audit): where focus goes (WCAG 2.4.3, 4.1.3)", () => {
  beforeEach(() => {
    preview.mockReset();
    confirm.mockReset();
    onClose.mockReset();
    onMoved.mockReset();
  });

  it("opens with focus on its title, not on «Cancelar» at the end, while the preview is read", async () => {
    preview.mockReturnValue(new Promise(() => undefined));
    open();
    const title = await screen.findByRole("heading", { name: "Trasladar Panadería Brisa a orilla" });
    await waitFor(() => expect(title).toHaveFocus());
    expect(screen.getByRole("button", { name: "Cancelar" })).not.toHaveFocus();
  });

  it("after checking a free reference, focus goes to a line that says it is free, and «Trasladar a …» is the next Tab", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce(ok({ ref: "brisa-orilla", preview_hash: "h2" }));
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa-orilla");
    await user.click(screen.getByRole("button", { name: "Comprobar la referencia" }));
    const free = await screen.findByText("La referencia «brisa-orilla» está libre en orilla.");
    await waitFor(() => expect(free).toHaveFocus());
    await user.tab();
    expect(screen.getByRole("button", { name: "Trasladar a orilla" })).toHaveFocus();
    expect(confirm).not.toHaveBeenCalled();
  });
  it("checking with Enter from the field goes to that line too: a second Enter does not move the client", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce(ok({ ref: "brisa-orilla", preview_hash: "h2" }));
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa-orilla{Enter}");
    const free = await screen.findByText("La referencia «brisa-orilla» está libre en orilla.");
    await waitFor(() => expect(free).toHaveFocus());
    await user.keyboard("{Enter}{Enter}");
    expect(confirm).not.toHaveBeenCalled();
  });

  it("the line goes away when the reference is edited again", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce(ok({ ref: "brisa-orilla", preview_hash: "h2" }));
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa-orilla{Enter}");
    await screen.findByText("La referencia «brisa-orilla» está libre en orilla.");
    await user.type(screen.getByRole("textbox", { name: /Referencia en orilla/ }), "-x");
    expect(screen.queryByText(/está libre en orilla/)).toBeNull();
  });
  it("when the checked reference is taken too, focus goes back to the field", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce(ok({ ref: "brisa-2", blockers: [{ code: "ref_taken" }], can_confirm: false, preview_hash: "h2" }));
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa-2");
    await user.click(screen.getByRole("button", { name: "Comprobar la referencia" }));
    await waitFor(() => expect(preview).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole("textbox", { name: /Referencia en orilla/ })).toHaveFocus());
  });

  it("when the check fails and the preview is gone, focus goes to the failure", async () => {
    preview
      .mockResolvedValueOnce(ok({ blockers: [{ code: "ref_taken" }], can_confirm: false }))
      .mockResolvedValueOnce({ ok: false, error: "La API respondió 502." });
    const user = userEvent.setup();
    open();
    const field = await screen.findByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(field);
    await user.type(field, "brisa-2");
    await user.click(screen.getByRole("button", { name: "Comprobar la referencia" }));
    const failure = await screen.findByText("La API respondió 502.");
    await waitFor(() => expect(focusedInDialog()).toContainElement(failure));
  });

  it.each([
    ["preview_stale", "Algo cambió desde la vista previa.", ok({ preview_hash: "h2" })],
    [
      "move_blocked",
      "No se trasladó nada.",
      ok({ blockers: [{ code: "destination_full" }], can_confirm: false, preview_hash: "h2" }),
    ],
  ])("a %s answer takes focus to the notice that says why", async (code, error, next) => {
    preview.mockResolvedValueOnce(ok()).mockResolvedValueOnce(next);
    confirm.mockResolvedValue({ ok: false, code, error });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    const notice = await screen.findByText(error);
    await waitFor(() => expect(preview).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(focusedInDialog()).toContainElement(notice));
  });

  it("a retry that works takes focus to the title, never to «Trasladar a …»: «Reintentar» goes away with its failure", async () => {
    preview.mockResolvedValueOnce({ ok: false, error: "La API respondió 503." }).mockResolvedValueOnce(ok());
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Reintentar" }));
    await screen.findByRole("button", { name: "Trasladar a orilla" });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Trasladar Panadería Brisa a orilla" })).toHaveFocus());
  });

  it.each([
    ["client_busy", "El cliente está en otra operación. Vuelve a intentarlo en unos segundos."],
    ["fx_unavailable", "No hay tipo de cambio ahora mismo. Vuelve a intentarlo más tarde."],
  ])("a passing %s refusal of the preview offers to read it again", async (code, error) => {
    preview.mockResolvedValueOnce({ ok: false, code, error }).mockResolvedValueOnce(ok());
    const user = userEvent.setup();
    open();
    expect(await screen.findByText(error)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("button", { name: "Trasladar a orilla" })).toBeInTheDocument();
  });
  it("Enter on «Trasladar» with a stale preview also takes focus to the notice", async () => {
    preview.mockResolvedValueOnce(ok()).mockResolvedValueOnce(ok({ preview_hash: "h2" }));
    confirm.mockResolvedValue({ ok: false, code: "preview_stale", error: "Algo cambió desde la vista previa." });
    const user = userEvent.setup();
    open();
    const go = await screen.findByRole("button", { name: "Trasladar a orilla" });
    go.focus();
    await user.keyboard("{Enter}");
    expect(confirm).toHaveBeenCalledTimes(1);
    const notice = await screen.findByText("Algo cambió desde la vista previa.");
    await waitFor(() => expect(preview).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(focusedInDialog()).toContainElement(notice));
  });

  it("any other failure at confirmation takes focus to its error", async () => {
    preview.mockResolvedValue(ok());
    confirm.mockResolvedValue({ ok: false, error: "La API respondió 500." });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    const error = await screen.findByRole("alert");
    expect(error).toHaveTextContent("La API respondió 500.");
    await waitFor(() => expect(error).toHaveFocus());
  });

  it("a confirmation that does not answer takes focus to its error too", async () => {
    preview.mockResolvedValue(ok());
    confirm.mockRejectedValue(new Error("network"));
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    const error = await screen.findByRole("alert");
    expect(error).toHaveTextContent(/La API no respondió/);
    await waitFor(() => expect(error).toHaveFocus());
  });
});

describe("the move dialog (spec 088, UI audit): what it says", () => {
  beforeEach(() => {
    preview.mockReset();
    confirm.mockReset();
    onMoved.mockReset();
  });

  it("names the partners by their label, when it has one, in its title, its «from → to» line and its notice", async () => {
    const { toast } = await import("sonner");
    // Invented ids; the label is the name with the start of the id.
    const from = { id: "1a2b3c4d-1111-4111-8111-111111111111", name: "Orilla", label: "Orilla · 1a2b3c4d" };
    const to = { id: "5e6f7a8b-2222-4222-8222-222222222222", name: "orilla", label: "orilla · 5e6f7a8b" };
    preview.mockResolvedValue(ok({ from_partner: { id: from.id, name: "Orilla" }, to_partner: { id: to.id, name: "orilla" } }));
    confirm.mockResolvedValue({ ok: true, data: moved });
    const user = userEvent.setup();
    render(<MoveDialog tenantId="t1" tenantName="Panadería Brisa" from={from} to={to} onClose={onClose} onMoved={onMoved} />);
    expect(await screen.findByRole("heading", { name: "Trasladar Panadería Brisa a orilla · 5e6f7a8b" })).toBeInTheDocument();
    expect(
      await screen.findByText(
        (_, el) => el?.tagName === "P" && el.textContent === "DeOrilla · 1a2b3c4daorilla · 5e6f7a8b",
      ),
    ).toBeInTheDocument();
    // The rest of the text keeps the name.
    expect(screen.getByRole("region", { name: "Se cierra en Orilla" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Trasladar a orilla" }));
    await waitFor(() => expect(onMoved).toHaveBeenCalled());
    expect(vi.mocked(toast.success).mock.lastCall?.[0]).toBe("Panadería Brisa está ahora en orilla · 5e6f7a8b");
  });

  it.each(["api_keys", "machines", "signup_links", "people", "invitations", "phones"] as const)(
    "when the move closed %s, its notice stays until it is closed by hand",
    async (key) => {
      const { toast } = await import("sonner");
      const none = { api_keys: 0, machines: 0, signup_links: 0, people: 0, invitations: 0, phones: 0 };
      preview.mockResolvedValue(ok());
      confirm.mockResolvedValue({ ok: true, data: { ...moved, closed: { ...moved.closed, ...none, [key]: 1 } } });
      const user = userEvent.setup();
      open();
      await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
      await waitFor(() => expect(onMoved).toHaveBeenCalled());
      expect(toast.success).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ duration: Infinity }));
    },
  );

  it("when it closed nothing, its notice lasts as usual, even with balance returned", async () => {
    const { toast } = await import("sonner");
    preview.mockResolvedValue(ok());
    confirm.mockResolvedValue({
      ok: true,
      data: {
        ...moved,
        closed: { ...moved.closed, api_keys: 0, machines: 0, signup_links: 0, people: 0, invitations: 0, phones: 0 },
        repaired: ["no_link"],
      },
    });
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "Trasladar a orilla" }));
    await waitFor(() => expect(onMoved).toHaveBeenCalled());
    const [, options] = vi.mocked(toast.success).mock.lastCall ?? [];
    expect(String((options as { description?: string }).description)).toMatch(/devueltos a Lumen Partners/);
    expect(options).not.toHaveProperty("duration");
  });
});

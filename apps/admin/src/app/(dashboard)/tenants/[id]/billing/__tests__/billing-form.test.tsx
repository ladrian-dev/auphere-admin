import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PartnerMovePreview, PartnerOut, TenantBillingOut } from "@/lib/backend";

import { BillingForm } from "../billing-form";

const update = vi.fn();
const preview = vi.fn();
const refresh = vi.fn();
vi.mock("../../../actions", () => ({
  updateTenantBillingAction: (...a: unknown[]) => update(...a),
  createBillingPlanAction: vi.fn(),
  previewPartnerMoveAction: (...a: unknown[]) => preview(...a),
  confirmPartnerMoveAction: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: (...a: unknown[]) => refresh(...a) }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const partner = (id: string, name: string): PartnerOut => ({ id, name, status: "active" }) as PartnerOut;
const PARTNERS = [partner("pA", "Lumen Partners"), partner("pB", "orilla")];

const billing = (over: Partial<TenantBillingOut> = {}): TenantBillingOut => ({
  tenant_id: "t1",
  tenant_name: "Panadería Brisa",
  partner_id: "pA",
  partner_name: "Lumen Partners",
  billing_plan_id: null,
  plan_name: null,
  plan_amount_cents: null,
  price_override_cents: null,
  billing_effective_from: null,
  effective_monthly_cents: null,
  model: "inactive",
  external_client_ref: "brisa",
  repaired: [],
  ...over,
});

function form(b: TenantBillingOut = billing()) {
  return render(<BillingForm tenantId="t1" billing={b} partners={PARTNERS} plans={[]} />);
}

describe("the billing form (spec 088, T074)", () => {
  beforeEach(() => {
    update.mockReset();
    preview.mockReset();
    refresh.mockReset();
    vi.mocked(toast.success).mockReset();
    vi.mocked(toast.error).mockReset();
  });

  it("with a partner, «Auphere (directo)» is not offered and a line says why", () => {
    form();
    const select = screen.getByRole("combobox", { name: "Partner" });
    expect(within(select).queryByRole("option", { name: /Auphere/ })).toBeNull();
    expect(select).toHaveValue("pA");
    expect(screen.getByText(/no puede pasar a ser cliente directo de Auphere/)).toBeInTheDocument();
  });

  it("with a partner, choosing another one opens the move preview instead of saving", async () => {
    preview.mockReturnValue(new Promise(() => undefined));
    const user = userEvent.setup();
    form();
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Trasladar Panadería Brisa a orilla/)).toBeInTheDocument();
    expect(preview).toHaveBeenCalledWith("t1", "pB", undefined);
    expect(update).not.toHaveBeenCalled();
  });

  it("cancelling the move leaves the current partner and gives focus back to the field", async () => {
    preview.mockReturnValue(new Promise(() => undefined));
    const user = userEvent.setup();
    form();
    const select = screen.getByRole("combobox", { name: "Partner" });
    await user.selectOptions(select, "pB");
    await user.click(await screen.findByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(select).toHaveValue("pA");
    await waitFor(() => expect(select).toHaveFocus());
  });

  it("saving keeps the current partner, and the notice says what was repaired", async () => {
    update.mockResolvedValue({ ok: true, data: billing({ repaired: ["no_link"] }) });
    const user = userEvent.setup();
    form();
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    expect(update).toHaveBeenCalledWith("t1", expect.objectContaining({ partner_id: "pA" }));
    expect(update.mock.calls[0][1]).not.toHaveProperty("external_client_ref");
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [title, options] = vi.mocked(toast.success).mock.calls[0];
    expect(title).toBe("Facturación actualizada");
    expect(String((options as { description?: string }).description)).toMatch(/vínculo/);
  });

  it("saving says what the repair closed, and then the notice stays until it is closed by hand", async () => {
    update.mockResolvedValue({
      ok: true,
      data: billing({ repaired: ["links_disagree"], closed: { api_keys: 1, machines: 0, signup_links: 2 } }),
    });
    const user = userEvent.setup();
    form();
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [title, options] = vi.mocked(toast.success).mock.calls[0];
    expect(title).toBe("Facturación actualizada");
    expect(String((options as { description?: string }).description)).toMatch(
      /partners distintos.* 1 clave de API revocada, 2 enlaces de alta revocados\.$/,
    );
    expect(options).toMatchObject({ duration: Infinity });
  });

  it("with nothing closed it says nothing of it, and the notice lasts as usual", async () => {
    update.mockResolvedValue({
      ok: true,
      data: billing({ repaired: ["no_link"], closed: { api_keys: 0, machines: 0, signup_links: 0 } }),
    });
    const user = userEvent.setup();
    form();
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [, options] = vi.mocked(toast.success).mock.calls[0];
    expect(String((options as { description?: string }).description)).not.toMatch(/revocad|desenlazad/);
    expect(options).not.toHaveProperty("duration");
  });

  it("without a partner, choosing one asks for the reference with the proposal", async () => {
    const user = userEvent.setup();
    form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    const select = screen.getByRole("combobox", { name: "Partner" });
    expect(within(select).getByRole("option", { name: /Auphere \(directo/ })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /Referencia en/ })).toBeNull();
    await user.selectOptions(select, "pB");
    const ref = screen.getByRole("textbox", { name: /Referencia en orilla/ });
    expect(ref).toHaveValue("panaderia-brisa");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("an untouched proposal is left to the API; an edited one is sent", async () => {
    update.mockResolvedValue({ ok: true, data: billing({ partner_id: "pB", partner_name: "orilla", external_client_ref: "panaderia-brisa-2" }) });
    const user = userEvent.setup();
    const view = form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    expect(update).toHaveBeenLastCalledWith("t1", expect.objectContaining({ partner_id: "pB" }));
    expect(update.mock.calls[0][1]).not.toHaveProperty("external_client_ref");
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [, options] = vi.mocked(toast.success).mock.calls[0];
    expect(String((options as { description?: string }).description)).toMatch(/panaderia-brisa-2/);
    view.unmount();

    form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    const ref = screen.getByRole("textbox", { name: /Referencia en orilla/ });
    await user.clear(ref);
    await user.type(ref, "brisa");
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    expect(update).toHaveBeenLastCalledWith("t1", expect.objectContaining({ partner_id: "pB", external_client_ref: "brisa" }));
  });

  // What `updateTenantBillingAction` returns for the API's `409 move_blocked` with its reasons.
  const blocked = (...blockers: string[]) => ({
    ok: false,
    code: "move_blocked",
    blockers,
    error: "Los motivos, con nombres genéricos.",
  });

  it("a taken reference is said on its field, named", async () => {
    update.mockResolvedValue(blocked("ref_taken"));
    const user = userEvent.setup();
    form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    const ref = screen.getByRole("textbox", { name: /Referencia en orilla/ });
    await waitFor(() => expect(ref).toHaveAttribute("aria-invalid", "true"));
    expect(screen.getByText("Esa referencia ya existe en orilla. Escribe otra.")).toBeInTheDocument();
    expect(ref).toHaveFocus();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("a taken reference among other reasons: the field says its own, the notice the rest", async () => {
    update.mockResolvedValue(blocked("ref_taken", "destination_full"));
    const user = userEvent.setup();
    form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    const ref = screen.getByRole("textbox", { name: /Referencia en orilla/ });
    await waitFor(() => expect(ref).toHaveAttribute("aria-invalid", "true"));
    expect(screen.getByText("Esa referencia ya existe en orilla. Escribe otra.")).toBeInTheDocument();
    expect(toast.error).toHaveBeenCalledWith("No se pudo guardar", {
      description: "No caben más clientes en orilla: está en su tope de clientes.",
    });
  });

  it("a refused save is said with its reasons", async () => {
    update.mockResolvedValue(blocked("destination_full"));
    const user = userEvent.setup();
    form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("No se pudo guardar", { description: "Los motivos, con nombres genéricos." }),
    );
    expect(screen.getByRole("textbox", { name: /Referencia en orilla/ })).not.toHaveAttribute("aria-invalid");
  });

  it("an invalid reference, which comes on its own, is still said on its field", async () => {
    update.mockResolvedValue({ ok: false, code: "invalid_ref", error: "La referencia solo admite letras." });
    const user = userEvent.setup();
    form(billing({ partner_id: null, partner_name: null, external_client_ref: null }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), "pB");
    await user.click(screen.getByRole("button", { name: "Guardar facturación" }));
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: /Referencia en orilla/ })).toHaveAttribute("aria-invalid", "true"),
    );
    expect(screen.getByText("La referencia solo admite letras.")).toBeInTheDocument();
  });

  it("the current partner is kept even when the list no longer has it", () => {
    form(billing({ partner_id: "pGone", partner_name: "Partner retirado" }));
    const select = screen.getByRole("combobox", { name: "Partner" });
    expect(select).toHaveValue("pGone");
    expect(within(select).getByRole("option", { name: /Partner retirado/ })).toBeInTheDocument();
  });
});

describe("the billing form (spec 088, UI audit): partners called the same but for case", () => {
  // Invented names and ids; the label carries the first 8 characters of the id.
  const LUMEN = "0f1e2d3c-1111-4111-8111-111111111111";
  const ORILLA = "1a2b3c4d-2222-4222-8222-222222222222";
  const ORILLA_LOW = "5e6f7a8b-3333-4333-8333-333333333333";
  const SAME: PartnerOut[] = [
    partner(LUMEN, "Lumen Partners"),
    partner(ORILLA, "Orilla"),
    { ...partner(ORILLA_LOW, "orilla"), status: "suspended" },
  ];

  const movePreview: PartnerMovePreview = {
    tenant_id: "t1",
    tenant_name: "Panadería Brisa",
    from_partner: { id: ORILLA, name: "Orilla" },
    to_partner: { id: ORILLA_LOW, name: "orilla" },
    ref: "brisa",
    ref_proposed: "brisa",
    travels: { conversations: 0, contacts: 0, agents: 0, channels: 0, connectors: 0 },
    closes: {
      api_keys: 0,
      machines: 0,
      signup_links: 0,
      people: 0,
      invitations: 0,
      phones: 0,
      bag_balance_micros: 0,
      bag_currency: "USD",
    },
    keeps_answering: { answers: true, reason: "unlimited" },
    not_allowed: { connectors: [], models: [], channel_betas: [] },
    repairs: [],
    receipt_by_destination: false,
    blockers: [],
    can_confirm: true,
    preview_hash: "h1",
  };

  const onOrilla = () => billing({ partner_id: ORILLA, partner_name: "Orilla" });

  beforeEach(() => {
    preview.mockReset();
  });

  it("the select adds the start of their id, «name · 1a2b3c4d», and only to them", () => {
    render(<BillingForm tenantId="t1" billing={onOrilla()} partners={SAME} plans={[]} />);
    const select = screen.getByRole("combobox", { name: "Partner" });
    expect(within(select).getByRole("option", { name: "Lumen Partners" })).toBeInTheDocument();
    expect(within(select).getByRole("option", { name: "Orilla · 1a2b3c4d" })).toBeInTheDocument();
    expect(within(select).getByRole("option", { name: "orilla · 5e6f7a8b (suspendido)" })).toBeInTheDocument();
  });

  it("a current partner missing from the list still counts: the listed one with its name carries its id", () => {
    render(
      <BillingForm
        tenantId="t1"
        billing={billing({ partner_id: "9c0d1e2f-4444-4444-8444-444444444444", partner_name: "ORILLA" })}
        partners={[partner(LUMEN, "Lumen Partners"), partner(ORILLA_LOW, "orilla")]}
        plans={[]}
      />,
    );
    const select = screen.getByRole("combobox", { name: "Partner" });
    expect(within(select).getByRole("option", { name: "ORILLA · 9c0d1e2f" })).toBeInTheDocument();
    expect(within(select).getByRole("option", { name: "orilla · 5e6f7a8b" })).toBeInTheDocument();
  });

  it("the move dialog names both with the start of their id in its title and its «from → to» line", async () => {
    preview.mockResolvedValue({ ok: true, data: movePreview });
    const user = userEvent.setup();
    render(<BillingForm tenantId="t1" billing={onOrilla()} partners={SAME} plans={[]} />);
    await user.selectOptions(screen.getByRole("combobox", { name: "Partner" }), ORILLA_LOW);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Trasladar Panadería Brisa a orilla · 5e6f7a8b" })).toBeInTheDocument();
    expect(
      await within(dialog).findByText(
        (_, el) => el?.tagName === "P" && el.textContent === "DeOrilla · 1a2b3c4daorilla · 5e6f7a8b",
      ),
    ).toBeInTheDocument();
  });
});

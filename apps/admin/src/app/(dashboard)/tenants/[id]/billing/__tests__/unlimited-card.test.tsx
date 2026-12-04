import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { UnlimitedConsumption } from "@/lib/backend";

import { UnlimitedCard } from "../unlimited-card";

const setUnlimited = vi.fn();
vi.mock("../../../actions", () => ({
  setUnlimitedConsumptionAction: (...a: unknown[]) => setUnlimited(...a),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const state = (over: Partial<UnlimitedConsumption> = {}): UnlimitedConsumption => ({
  tenant_id: "t1",
  partner_id: "pB",
  partner_name: "orilla",
  unlimited: true,
  absorbed_month_cents: 1200,
  would_stop: false,
  ...over,
});

async function turnOff(s: UnlimitedConsumption) {
  const user = userEvent.setup();
  render(<UnlimitedCard tenantId="t1" tenantName="Panadería Brisa" state={s} />);
  await user.click(screen.getByRole("switch", { name: "Consumo ilimitado" }));
  return { user, dialog: await screen.findByRole("dialog") };
}

describe("turning off the unlimited consumption (spec 088, T076)", () => {
  beforeEach(() => {
    setUnlimited.mockReset();
    setUnlimited.mockResolvedValue({ ok: true, data: state({ unlimited: false }) });
  });

  it("with no balance, it warns that the agent will stop answering and asks to confirm", async () => {
    const { user, dialog } = await turnOff(state({ would_stop: true }));
    expect(within(dialog).getByText(/dejará de responder/)).toBeInTheDocument();
    expect(setUnlimited).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Desactivar igualmente" }));
    expect(setUnlimited).toHaveBeenCalledWith("t1", false);
  });

  it("when the balance could not be read, it warns as well", async () => {
    const { dialog } = await turnOff(state({ would_stop: null }));
    expect(within(dialog).getByText(/dejará de responder/)).toBeInTheDocument();
    expect(within(dialog).getByText(/No se pudo comprobar/)).toBeInTheDocument();
  });

  it("an API that does not say it warns too", async () => {
    const s = state();
    delete s.would_stop;
    const { dialog } = await turnOff(s);
    expect(within(dialog).getByText(/dejará de responder/)).toBeInTheDocument();
  });

  it("with balance, it asks as it always did", async () => {
    const { user, dialog } = await turnOff(state({ would_stop: false }));
    expect(within(dialog).queryByText(/dejará de responder/)).toBeNull();
    expect(within(dialog).getByText(/volverá a gastar del saldo de orilla/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Desactivar" }));
    expect(setUnlimited).toHaveBeenCalledWith("t1", false);
  });

  it("turning it on never warns about stopping", async () => {
    const user = userEvent.setup();
    render(<UnlimitedCard tenantId="t1" tenantName="Panadería Brisa" state={state({ unlimited: false, would_stop: true })} />);
    await user.click(screen.getByRole("switch", { name: "Consumo ilimitado" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText(/dejará de responder/)).toBeNull();
  });
});

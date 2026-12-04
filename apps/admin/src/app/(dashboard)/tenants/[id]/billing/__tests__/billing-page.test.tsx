import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TenantBillingOut } from "@/lib/backend";

let role = "admin";
vi.mock("@/lib/session", () => ({
  requireOperator: async () => ({ id: "op-1", access: "ok", role }),
  requirePageOperator: async () => ({ id: "op-1", access: "ok", role }),
}));

const billing: TenantBillingOut = {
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
};

vi.mock("@/lib/backend", () => ({
  backend: {
    getTenantBilling: async () => billing,
    listPartners: async () => [{ id: "pA", name: "Lumen Partners", status: "active" }],
    listBillingPlans: async () => [],
    listTenantPayments: async () => [],
    getUnlimitedConsumption: async () => null,
    getMembership: async () => null,
    listMembershipCharges: async () => [],
  },
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("notFound");
  },
  useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("../../../actions", () => ({
  updateTenantBillingAction: vi.fn(),
  createBillingPlanAction: vi.fn(),
  previewPartnerMoveAction: vi.fn(),
  confirmPartnerMoveAction: vi.fn(),
}));
// The other cards have their own tests; here only the editing card matters.
vi.mock("../membership-card", () => ({ MembershipCard: () => null }));
vi.mock("../payments-card", () => ({ PaymentsCard: () => null }));
vi.mock("../unlimited-card", () => ({ UnlimitedCard: () => null }));

import TenantBillingPage from "../page";

async function page() {
  render(await TenantBillingPage({ params: Promise.resolve({ id: "t1" }) }));
}

describe("the billing page (spec 088, T075): editing needs `money`", () => {
  beforeEach(() => {
    role = "admin";
  });

  it("an operator with `money` sees the editing card and the partner field", async () => {
    await page();
    expect(screen.getByText("Configuración de facturación")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Partner" })).toBeInTheDocument();
  });

  it.each(["qa_operator", "viewer"])("%s does not see the card nor the field, not even disabled", async (r) => {
    role = r;
    await page();
    expect(screen.queryByText("Configuración de facturación")).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Partner" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Guardar facturación" })).toBeNull();
    // What it is billed with is still read.
    expect(screen.getByText("Lumen Partners")).toBeInTheDocument();
  });
});

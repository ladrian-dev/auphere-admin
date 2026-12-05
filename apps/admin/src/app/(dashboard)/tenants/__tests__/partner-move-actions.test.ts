/**
 * Spec 088 (T072): the actions of a partner move. They need `money`, name the
 * operator, and every closed code of contracts/admin-api.md comes back in the
 * operator's words with its code, so the screen can branch on it. The alta
 * (1.2) says why an assignment was refused.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({ revalidatePath: vi.fn() }));

const asked: string[] = [];
vi.mock("@/lib/session", () => ({
  requireOperator: async (permission: string) => {
    asked.push(permission);
    return { id: "op-1", role: "admin", access: "ok" };
  },
}));

vi.mock("@/lib/impersonate", () => ({
  clearImpersonateCookie: async () => undefined,
  setImpersonateCookie: async () => undefined,
}));

const getPartnerMovePreview = vi.fn();
const confirmPartnerMove = vi.fn();
const updateTenantBilling = vi.fn();
const voidTenantPayment = vi.fn();
const putMembership = vi.fn();
const linkPartnerTenant = vi.fn();
const voidPartnerPayment = vi.fn();
const creditPartnerPayment = vi.fn();
vi.mock("@/lib/backend", async (orig) => ({
  ...(await orig<typeof import("@/lib/backend")>()),
  backend: {
    getPartnerMovePreview: (...a: unknown[]) => getPartnerMovePreview(...a),
    confirmPartnerMove: (...a: unknown[]) => confirmPartnerMove(...a),
    updateTenantBilling: (...a: unknown[]) => updateTenantBilling(...a),
    voidTenantPayment: (...a: unknown[]) => voidTenantPayment(...a),
    putMembership: (...a: unknown[]) => putMembership(...a),
    linkPartnerTenant: (...a: unknown[]) => linkPartnerTenant(...a),
    voidPartnerPayment: (...a: unknown[]) => voidPartnerPayment(...a),
    creditPartnerPayment: (...a: unknown[]) => creditPartnerPayment(...a),
  },
}));

const { BackendError } = await import("@/lib/backend");
const { PARTNER_MOVE_ERRORS } = await import("@/lib/partner-move");
const actions = await import("../actions");
const alta = await import("../new/actions");
const partners = await import("../../partners/actions");

const refused = (status: number, code: string) =>
  new BackendError(status, "/admin/x", { detail: { code } });

/** An assignment's or a repair's refusal as the API answers it: `move_blocked` with its reasons. */
const blocked = (...blockers: string[]) =>
  new BackendError(409, "/admin/x", { detail: { code: "move_blocked", blockers: blockers.map((code) => ({ code })) } });

beforeEach(() => {
  asked.length = 0;
  for (const f of [
    getPartnerMovePreview,
    confirmPartnerMove,
    updateTenantBilling,
    voidTenantPayment,
    putMembership,
    linkPartnerTenant,
    voidPartnerPayment,
    creditPartnerPayment,
  ]) {
    f.mockReset();
  }
});

describe("previewPartnerMoveAction and confirmPartnerMoveAction", () => {
  it("the preview needs `money` and names the operator", async () => {
    getPartnerMovePreview.mockResolvedValue({ preview_hash: "h1" });
    const r = await actions.previewPartnerMoveAction("t1", "pB", "brisa-2");
    expect(asked).toEqual(["money"]);
    expect(getPartnerMovePreview).toHaveBeenCalledWith("t1", "pB", "brisa-2", "op-1");
    expect(r).toEqual({ ok: true, data: { preview_hash: "h1" } });
  });

  it("a blank reference asks for the proposed one", async () => {
    getPartnerMovePreview.mockResolvedValue({ preview_hash: "h1" });
    await actions.previewPartnerMoveAction("t1", "pB", "  ");
    expect(getPartnerMovePreview).toHaveBeenCalledWith("t1", "pB", undefined, "op-1");
  });

  it.each([
    [409, "same_partner"],
    [409, "no_partner"],
    [422, "invalid_ref"],
    [403, "forbidden"],
  ])("a %s %s refusal of the preview comes back in words, with its code", async (status, code) => {
    getPartnerMovePreview.mockRejectedValue(refused(status, code));
    const r = await actions.previewPartnerMoveAction("t1", "pB");
    expect(r).toEqual({ ok: false, code, error: PARTNER_MOVE_ERRORS[code] });
  });

  it("confirming needs `money`, sends the preview's hash and names the operator", async () => {
    confirmPartnerMove.mockResolvedValue({ ref: "brisa" });
    const body = { to_partner_id: "pB", external_client_ref: "brisa", preview_hash: "h1" };
    const r = await actions.confirmPartnerMoveAction("t1", body);
    expect(asked).toEqual(["money"]);
    expect(confirmPartnerMove).toHaveBeenCalledWith("t1", body, "op-1");
    expect(r.ok).toBe(true);
  });

  it.each(["preview_stale", "move_blocked"])("a %s confirmation keeps its code", async (code) => {
    confirmPartnerMove.mockRejectedValue(refused(409, code));
    const r = await actions.confirmPartnerMoveAction("t1", { to_partner_id: "pB", external_client_ref: "brisa", preview_hash: "h1" });
    expect(r).toEqual({ ok: false, code, error: PARTNER_MOVE_ERRORS[code] });
  });
});

describe("updateTenantBillingAction (spec 088)", () => {
  it("passes the reference and returns what was repaired", async () => {
    updateTenantBilling.mockResolvedValue({ partner_id: "pB", external_client_ref: "brisa", repaired: ["no_link"] });
    const r = await actions.updateTenantBillingAction("t1", { partner_id: "pB", external_client_ref: "brisa" });
    expect(updateTenantBilling).toHaveBeenCalledWith("t1", { partner_id: "pB", external_client_ref: "brisa" }, "op-1");
    expect(r).toEqual({ ok: true, data: { partner_id: "pB", external_client_ref: "brisa", repaired: ["no_link"] } });
  });

  it.each(["partner_required", "move_requires_preview"])(
    "%s comes back in words, never as an object",
    async (code) => {
      updateTenantBilling.mockRejectedValue(refused(409, code));
      const r = await actions.updateTenantBillingAction("t1", { partner_id: "pB" });
      expect(r).toEqual({ ok: false, code, error: PARTNER_MOVE_ERRORS[code] });
    },
  );

  it("an uncoded refusal keeps the API's sentence, as today", async () => {
    updateTenantBilling.mockRejectedValue(new BackendError(422, "/admin/x", { detail: "unknown partner_id" }));
    const r = await actions.updateTenantBillingAction("t1", { partner_id: "nope" });
    expect(r).toMatchObject({ ok: false, error: "unknown partner_id" });
  });
});

describe("assigning or repairing a partner (spec 088): move_blocked with its reasons, as the API answers", () => {
  it.each([
    [["ref_taken"]],
    [["destination_full", "client_archived"]],
    [["destination_inactive"]],
    [["workflow_packs", "ref_taken"]],
  ])("Facturación says each of %j and keeps them, to mark the reference", async (blockers) => {
    updateTenantBilling.mockRejectedValue(blocked(...blockers));
    const r = await actions.updateTenantBillingAction("t1", { partner_id: "pB" });
    expect(r).toEqual({
      ok: false,
      code: "move_blocked",
      blockers,
      error: blockers.map((b) => PARTNER_MOVE_ERRORS[b]).join(" "),
    });
  });

  it("linking from the partner's page says each reason, never that nothing was moved", async () => {
    linkPartnerTenant.mockRejectedValue(blocked("ref_taken", "destination_full"));
    const r = await partners.linkPartnerTenantAction("pB", { tenant_id: "t1", external_client_ref: "brisa" });
    expect(r).toEqual({
      ok: false,
      error: [PARTNER_MOVE_ERRORS.ref_taken, PARTNER_MOVE_ERRORS.destination_full].join(" "),
    });
  });

  it("the move's own move_blocked keeps its sentence: the dialog reads the preview again", async () => {
    confirmPartnerMove.mockRejectedValue(blocked("destination_full"));
    const r = await actions.confirmPartnerMoveAction("t1", { to_partner_id: "pB", external_client_ref: "brisa", preview_hash: "h1" });
    expect(r).toEqual({ ok: false, code: "move_blocked", error: PARTNER_MOVE_ERRORS.move_blocked });
  });
});

describe("voidTenantPaymentAction (spec 088, 5.4)", () => {
  it("a payment recorded with another partner is refused in words", async () => {
    voidTenantPayment.mockRejectedValue(refused(409, "payment_partner_changed"));
    const r = await actions.voidTenantPaymentAction("t1", "pay-1");
    expect(r).toMatchObject({ ok: false, error: PARTNER_MOVE_ERRORS.payment_partner_changed });
  });
});

describe("the partner's page (spec 088, 1.4 and 5.4)", () => {
  it("linking a client asks for money and sends the operator (1.5)", async () => {
    asked.length = 0;
    linkPartnerTenant.mockResolvedValue({ partner_id: "pB", tenant_id: "t1", external_client_ref: "brisa" });
    const r = await partners.linkPartnerTenantAction("pB", { tenant_id: "t1", external_client_ref: "brisa" });
    expect(r).toMatchObject({ ok: true });
    expect(asked).toEqual(["money"]);
    expect(linkPartnerTenant).toHaveBeenCalledWith(
      "pB",
      { tenant_id: "t1", external_client_ref: "brisa" },
      "op-1",
    );
  });

  it("linking a client that already has another partner points to the move", async () => {
    linkPartnerTenant.mockRejectedValue(refused(409, "use_move"));
    const r = await partners.linkPartnerTenantAction("pB", { tenant_id: "t1", external_client_ref: "brisa" });
    expect(r).toMatchObject({ ok: false, error: PARTNER_MOVE_ERRORS.use_move });
  });

  it("voiding or crediting a payment of before the move is refused in words", async () => {
    voidPartnerPayment.mockRejectedValue(refused(409, "payment_partner_changed"));
    creditPartnerPayment.mockRejectedValue(refused(409, "payment_partner_changed"));
    expect(await partners.voidPartnerPaymentAction("pA", "pay-1")).toMatchObject({
      ok: false,
      error: PARTNER_MOVE_ERRORS.payment_partner_changed,
    });
    expect(await partners.creditPartnerPaymentAction("pA", "pay-1")).toMatchObject({
      ok: false,
      error: PARTNER_MOVE_ERRORS.payment_partner_changed,
    });
  });
});

describe("the review's refusals (spec 088): what passes, and a repair that is a move", () => {
  const body = { to_partner_id: "pB", external_client_ref: "brisa", preview_hash: "h1" };
  const call: Record<string, () => Promise<{ ok: boolean; error?: string; code?: string }>> = {
    preview: () => actions.previewPartnerMoveAction("t1", "pB"),
    confirm: () => actions.confirmPartnerMoveAction("t1", body),
    billing: () => actions.updateTenantBillingAction("t1", { partner_id: "pB" }),
    link: () => partners.linkPartnerTenantAction("pB", { tenant_id: "t1", external_client_ref: "brisa" }),
  };
  const fail = (e: unknown) => {
    for (const f of [getPartnerMovePreview, confirmPartnerMove, updateTenantBilling, linkPartnerTenant]) f.mockRejectedValue(e);
  };

  it.each([
    ["preview", "client_busy"],
    ["confirm", "client_busy"],
    ["billing", "client_busy"],
    ["link", "client_busy"],
    ["preview", "fx_unavailable"],
    ["confirm", "fx_unavailable"],
    ["billing", "fx_unavailable"],
    ["link", "fx_unavailable"],
  ])("%s: a 503 %s says to try again, never the generic text", async (which, code) => {
    fail(refused(503, code));
    const r = await call[which]!();
    expect(r).toMatchObject({ ok: false, error: PARTNER_MOVE_ERRORS[code] });
    expect(r.error).not.toMatch(/La API respondió/);
  });

  it("the screens keep the code of a passing refusal, to offer a retry", async () => {
    fail(refused(503, "client_busy"));
    expect(await call.preview!()).toMatchObject({ code: "client_busy" });
    expect(await call.billing!()).toMatchObject({ code: "client_busy" });
  });

  it.each(["billing", "link"])("%s: repair_requires_move says it is a move and each of its reasons", async (which) => {
    fail(
      new BackendError(409, "/admin/x", {
        detail: {
          code: "repair_requires_move",
          blockers: [{ code: "other_partner_bag" }, { code: "other_partner_client_access" }],
        },
      }),
    );
    const r = await call[which]!();
    expect(r).toMatchObject({
      ok: false,
      error: [
        PARTNER_MOVE_ERRORS.repair_requires_move,
        PARTNER_MOVE_ERRORS.other_partner_bag,
        PARTNER_MOVE_ERRORS.other_partner_client_access,
      ].join(" "),
    });
    expect(r.error).not.toContain(PARTNER_MOVE_ERRORS.other_partner_people);
  });
});

describe("the alta assigns the partner (spec 088, 1.2)", () => {
  it("still assigns it through Facturación", async () => {
    updateTenantBilling.mockResolvedValue({ partner_id: "pB" });
    const r = await alta.finishSendOnlySetupAction("t1", { partnerId: "pB", membership: null });
    expect(updateTenantBilling).toHaveBeenCalledWith("t1", { partner_id: "pB" }, "op-1");
    expect(r).toEqual({ notSaved: [] });
  });

  it("a refused assignment says why: the reasons of its move_blocked, not that nothing was moved", async () => {
    updateTenantBilling.mockRejectedValue(blocked("destination_full"));
    const r = await alta.finishSendOnlySetupAction("t1", { partnerId: "pB", membership: null });
    expect(r.notSaved).toEqual([`el partner (${PARTNER_MOVE_ERRORS.destination_full})`]);
  });
});

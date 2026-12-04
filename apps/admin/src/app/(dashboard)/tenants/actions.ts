"use server";

/**
 * Block M.1 — tenant lifecycle server actions.
 *
 * Pause / Resume / Archive go through ``PUT /admin/tenants/:id`` with the
 * partial body the existing endpoint accepts. Delete uses the new
 * ``DELETE /admin/tenants/:id`` which 409s unless the tenant is already
 * archived — the two-step is intentional safety.
 *
 * All actions revalidate ``/tenants`` and the per-tenant root. Toasts on
 * the client side surface errors verbatim from the backend so the
 * operator sees the real reason instead of a generic message.
 */

import { revalidatePath } from "next/cache";

import {
  BackendError,
  backend,
  type PartnerMoveInput,
  type PartnerMovePreview,
  type PartnerMoveResult,
  type TenantBillingOut,
  type TenantBillingUpdateInput,
  type TenantStatus,
} from "@/lib/backend";
import { toCodedFailure, type Failure, type Result } from "@/lib/action-result";
import { PARTNER_MOVE_ERRORS, assignRefusalText, refusalBlockers, refusalText } from "@/lib/partner-move";
import { SEND_ONLY_ERRORS } from "@/lib/send-only";
import { requireOperator } from "@/lib/session";

export type ActionResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: string };

function err(e: unknown): { ok: false; error: string } {
  if (e instanceof BackendError) {
    const body = e.body as { detail?: string } | null;
    return { ok: false, error: body?.detail ?? `HTTP ${e.status}` };
  }
  return { ok: false, error: e instanceof Error ? e.message : String(e) };
}

/** Not exported: only the two actions below reach it, each after its own guard. */
async function updateStatus(
  tenantId: string,
  status: TenantStatus,
): Promise<ActionResult<{ status: TenantStatus }>> {
  try {
    const r = await backend.updateTenant(tenantId, { status });
    if (!r) return { ok: false, error: "empty response" };
    revalidatePath("/tenants");
    revalidatePath(`/tenants/${tenantId}`);
    return { ok: true, data: { status: r.status } };
  } catch (e) {
    return err(e);
  }
}

/**
 * Spec 079 (2.4): pausing and resuming are day-to-day operation (`operate`);
 * archiving is deleting (constitution §IV) and has its own action. The status
 * arrives from the browser, so it is checked here, not only by its type.
 */
export async function setTenantPausedAction(
  tenantId: string,
  status: "active" | "paused",
): Promise<ActionResult<{ status: TenantStatus }>> {
  await requireOperator("operate");
  if (status !== "active" && status !== "paused") return { ok: false, error: "invalid status" };
  // Reactivating an archived tenant undoes a delete: it asks for `delete` too.
  if (status === "active") {
    const current = await backend.getTenant(tenantId).catch(() => null);
    if (!current || current.status === "archived") await requireOperator("delete");
  }
  return updateStatus(tenantId, status);
}

/** Spec 079 (2.4): archive a tenant — `delete`, like the hard delete below. */
export async function archiveTenantAction(tenantId: string): Promise<ActionResult<{ status: TenantStatus }>> {
  await requireOperator("delete");
  return updateStatus(tenantId, "archived");
}

/**
 * Hard delete a tenant. The backend requires status='archived' first;
 * we surface its 409 verbatim if the caller skips that step. The caller
 * MUST have shown a confirm dialog where the operator typed the slug
 * back to us — the typing is the UX speedbump, not a server check (the
 * tenant could be renamed between dialog open and submit).
 *
 * Caller decides navigation: from the table row, stay on /tenants and
 * let revalidate drop the row; from the per-tenant page, push to
 * /tenants on success.
 */
export async function deleteTenantAction(
  tenantId: string,
): Promise<ActionResult<{ deleted: true }>> {
  await requireOperator("delete");
  try {
    await backend.deleteTenant(tenantId);
    revalidatePath("/tenants");
    return { ok: true, data: { deleted: true } };
  } catch (e) {
    return err(e);
  }
}

// ── Facturación ──────────────────────────────────────────────────────────────

/**
 * Spec 088: a refusal of the partner's ownership, in words and with its code
 * (the screen branches on `ref_taken`, `preview_stale`…). An uncoded refusal
 * keeps the API's sentence, as before.
 */
function ownershipFailure(e: unknown, { assigning = false }: { assigning?: boolean } = {}): Failure {
  const coded = toCodedFailure(e, PARTNER_MOVE_ERRORS);
  if (coded.code && PARTNER_MOVE_ERRORS[coded.code]) {
    const blockers = e instanceof BackendError ? refusalBlockers(e.body) : [];
    // Assigning or repairing answers `move_blocked` too: its reasons, kept so the screen can mark the reference.
    if (assigning && coded.code === "move_blocked") {
      return { ...coded, error: assignRefusalText(coded.code, blockers), blockers };
    }
    // `repair_requires_move` says each of its reasons too.
    return { ...coded, error: refusalText(coded.code, blockers) };
  }
  if (e instanceof BackendError) {
    const detail = (e.body as { detail?: unknown } | null)?.detail;
    if (typeof detail === "string") return { ok: false, error: detail };
    return coded;
  }
  return err(e);
}

/**
 * Spec 088 (3): with the same partner it repairs an incoherent client and says
 * what (`repaired`); without one, it assigns with `external_client_ref` or the
 * proposed one. Another partner is a move: `move_requires_preview`.
 */
export async function updateTenantBillingAction(
  tenantId: string,
  body: TenantBillingUpdateInput,
): Promise<Result<TenantBillingOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.updateTenantBilling(tenantId, body, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePath(`/tenants/${tenantId}/billing`);
    revalidatePath(`/tenants/${tenantId}`);
    return { ok: true, data: r };
  } catch (e) {
    return ownershipFailure(e, { assigning: true });
  }
}

/**
 * Spec 088 (1.1, 6): what moving the client to `toPartnerId` would do. Writes
 * nothing, but it is the door to the move, so it asks for the same permission.
 * `ref`: the operator's reference when the proposed one is taken (3.5).
 */
export async function previewPartnerMoveAction(
  tenantId: string,
  toPartnerId: string,
  ref?: string,
): Promise<Result<PartnerMovePreview>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.getPartnerMovePreview(tenantId, toPartnerId, ref?.trim() || undefined, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    return { ok: true, data: r };
  } catch (e) {
    return ownershipFailure(e);
  }
}

/**
 * Spec 088 (2.1): the move, all or nothing, with the hash of the preview the
 * operator saw. `preview_stale` and `move_blocked` keep their code: the dialog
 * reads the preview again.
 */
export async function confirmPartnerMoveAction(
  tenantId: string,
  body: PartnerMoveInput,
): Promise<Result<PartnerMoveResult>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.confirmPartnerMove(tenantId, body, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePath(`/tenants/${tenantId}`, "layout");
    revalidatePath("/tenants");
    revalidatePath(`/partners/${r.from_partner_id}`, "layout");
    revalidatePath(`/partners/${r.to_partner_id}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return ownershipFailure(e);
  }
}

export async function createBillingPlanAction(
  body: import("@/lib/backend").BillingPlanCreateInput,
): Promise<ActionResult<import("@/lib/backend").BillingPlanOut>> {
  await requireOperator("money");
  try {
    const r = await backend.createBillingPlan(body);
    if (!r) return { ok: false, error: "empty response" };
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

// ── Pagos fuera del proveedor ────────────────────────────────────────────────

export async function recordTenantPaymentAction(
  tenantId: string,
  body: import("@/lib/backend").TenantPaymentInput,
): Promise<ActionResult<import("@/lib/backend").TenantPaymentOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.recordTenantPayment(tenantId, body, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePath(`/tenants/${tenantId}/billing`);
    revalidatePath("/tenants");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

export async function voidTenantPaymentAction(
  tenantId: string,
  paymentId: string,
): Promise<ActionResult<import("@/lib/backend").TenantPaymentOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.voidTenantPayment(tenantId, paymentId, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePath(`/tenants/${tenantId}/billing`);
    revalidatePath("/tenants");
    return { ok: true, data: r };
  } catch (e) {
    // Spec 088 (5.4): `payment_partner_changed` comes as `{code}`.
    return ownershipFailure(e);
  }
}

/** Owner, 2026-10-20: only the Admin turns a client's unlimited consumption
 *  on or off; the audit names the operator. */
export async function setUnlimitedConsumptionAction(
  tenantId: string,
  unlimited: boolean,
): Promise<ActionResult<import("@/lib/backend").UnlimitedConsumption>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.setUnlimitedConsumption(tenantId, unlimited, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePath(`/tenants/${tenantId}/billing`);
    revalidatePath(`/tenants/${tenantId}`);
    revalidatePath("/tenants");
    return { ok: true, data: r };
  } catch (e) {
    if (e instanceof BackendError) {
      const code = (e.body as { detail?: { code?: string } } | null)?.detail?.code;
      if (code === "no_partner") {
        return {
          ok: false,
          error: "Este cliente no tiene partner: nunca se para por saldo.",
        };
      }
    }
    return err(e);
  }
}

/** Spec 077 (1.5): mark or unmark a client as send-only. Asked for with a
 *  confirmation; the audit names the operator. */
export async function setSendOnlyAction(
  tenantId: string,
  sendOnly: boolean,
): Promise<ActionResult<{ send_only: boolean }>> {
  const operator = await requireOperator("operate");
  try {
    const r = await backend.setSendOnly(tenantId, sendOnly, operator.id);
    revalidatePath("/tenants");
    revalidatePath(`/tenants/${tenantId}`, "layout");
    return { ok: true, data: { send_only: r?.send_only ?? sendOnly } };
  } catch (e) {
    const failure = toCodedFailure(e, SEND_ONLY_ERRORS);
    return { ok: false, error: failure.error };
  }
}

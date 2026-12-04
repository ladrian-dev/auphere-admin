"use server";

/**
 * Partner platform server actions (ADR-028).
 *
 * Same contract as ``tenants/actions.ts``: every mutation wraps the
 * backend call, revalidates the affected routes and returns a
 * ``Result<T>`` so the client can toast the backend's real error
 * message (409 slug tomado, 422 origin inválido, etc.) instead of a
 * generic one.
 *
 * IMPORTANT: actions that mint keys (`create` / `rotate`) return the
 * one-time ``plaintext``. It travels server → client exactly once for
 * the un-dismissable reveal dialog and is never persisted here.
 */

import { revalidatePath } from "next/cache";

import { toCodedFailure, toFailure, type Result } from "@/lib/action-result";
import { BackendError, backend } from "@/lib/backend";
import { clearImpersonateCookie, setImpersonateCookie } from "@/lib/impersonate";
import { PARTNER_MOVE_ERRORS, assignRefusalText, refusalBlockers, refusalText } from "@/lib/partner-move";
import { requireOperator } from "@/lib/session";
import type {
  PartnerApiKeyCreatedOut,
  PartnerApiKeyCreateInput,
  PartnerApiKeyOut,
  PartnerCreatedOut,
  PartnerCreateInput,
  PartnerLlmOut,
  PartnerModelsOut,
  PartnerOut,
  PartnerTenantLinkInput,
  PartnerTenantOut,
  PartnerUpdateInput,
  PartnerWalletOut,
  AdminImpersonateOut,
  ReceiptGenerateInput,
  ReceiptOut,
  ReceiptSendOut,
} from "@/lib/backend";

import { INVITATION_WORDS, OPERATOR_DISABLED, PARTNER_MAY_EXIST } from "./_invitation/messages";

export type ActionResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: string };

function err(e: unknown): { ok: false; error: string } {
  if (e instanceof BackendError) {
    const body = e.body as { detail?: string } | null;
    return {
      ok: false,
      error:
        typeof body?.detail === "string" ? body.detail : `HTTP ${e.status}`,
    };
  }
  return { ok: false, error: e instanceof Error ? e.message : String(e) };
}

/** Spec 088: a coded refusal of the client's ownership, in words; anything else as before. */
function ownershipError(e: unknown, { assigning = false }: { assigning?: boolean } = {}): { ok: false; error: string } {
  const coded = toCodedFailure(e, PARTNER_MOVE_ERRORS);
  if (coded.code && PARTNER_MOVE_ERRORS[coded.code]) {
    // `repair_requires_move` says each of its reasons too; an assignment's `move_blocked`, only its reasons.
    const blockers = e instanceof BackendError ? refusalBlockers(e.body) : [];
    const say = assigning ? assignRefusalText : refusalText;
    return { ok: false, error: say(coded.code, blockers) };
  }
  return err(e);
}

// ── partner CRUD ─────────────────────────────────────────────────────────────

/**
 * Spec 052: crea el partner e invita a su propietario. El operador de la sesión
 * firma. Si la respuesta se pierde, puede que el partner exista: se dice eso, y
 * no un error que invite a repetir a ciegas.
 */
export async function createPartnerAction(
  body: PartnerCreateInput,
): Promise<Result<PartnerCreatedOut>> {
  const operator = await requireOperator("people");
  if (operator.access !== "ok") return { ok: false, error: OPERATOR_DISABLED };
  try {
    // Sin `revalidatePath`: repintaría esta página en la misma respuesta, y un
    // fallo ahí se llevaría el único ejemplar del enlace. El listado es dinámico.
    const r = await backend.createPartner(body, operator.id);
    if (!r) return { ok: false, code: "unknown_outcome", error: PARTNER_MAY_EXIST };
    return { ok: true, data: r };
  } catch (e) {
    if (!(e instanceof BackendError) || e.status >= 500) {
      return { ok: false, code: "unknown_outcome", error: PARTNER_MAY_EXIST };
    }
    return toFailure(e, INVITATION_WORDS);
  }
}

export async function updatePartnerAction(
  partnerId: string,
  body: PartnerUpdateInput,
): Promise<ActionResult<PartnerOut>> {
  await requireOperator("operate");
  try {
    const r = await backend.updatePartner(partnerId, body);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath("/partners");
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

// ── API keys ─────────────────────────────────────────────────────────────────

export async function createPartnerKeyAction(
  partnerId: string,
  body: PartnerApiKeyCreateInput,
): Promise<ActionResult<PartnerApiKeyCreatedOut>> {
  await requireOperator("credentials");
  try {
    const r = await backend.createPartnerKey(partnerId, body);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

export async function rotatePartnerKeyAction(
  partnerId: string,
  keyId: string,
  graceHours: number,
): Promise<ActionResult<PartnerApiKeyCreatedOut>> {
  await requireOperator("credentials");
  try {
    const r = await backend.rotatePartnerKey(partnerId, keyId, {
      grace_hours: graceHours,
    });
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

export async function revokePartnerKeyAction(
  partnerId: string,
  keyId: string,
): Promise<ActionResult<PartnerApiKeyOut>> {
  await requireOperator("credentials");
  try {
    const r = await backend.revokePartnerKey(partnerId, keyId);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

// ── tenant mappings ──────────────────────────────────────────────────────────

export async function linkPartnerTenantAction(
  partnerId: string,
  body: PartnerTenantLinkInput,
): Promise<ActionResult<PartnerTenantOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.linkPartnerTenant(partnerId, body, operator.id);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    // Spec 088 (1.4): `use_move` comes as `{code}`; the assignment's refusals as `move_blocked` with their reasons.
    return ownershipError(e, { assigning: true });
  }
}

// ── recibos mensuales ────────────────────────────────────────────────────────

export async function generateReceiptAction(
  partnerId: string,
  body: ReceiptGenerateInput,
): Promise<ActionResult<ReceiptOut>> {
  await requireOperator("money");
  try {
    const r = await backend.generatePartnerReceipt(partnerId, body);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

export async function sendReceiptAction(
  partnerId: string,
  invoiceId: string,
): Promise<ActionResult<ReceiptSendOut>> {
  await requireOperator("money");
  try {
    const r = await backend.sendPartnerReceipt(partnerId, invoiceId);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

// ── C3 wallet (admin recharge) ───────────────────────────────────────────────

/**
 * Spec 033: a top-up in US$ cents. The key comes from the form — the same
 * one on a retry — so the API credits once; the operator signs it.
 */
export async function rechargePartnerWallet(
  partnerId: string,
  amountCents: number,
  idempotencyKey: string,
): Promise<ActionResult<PartnerWalletOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.rechargePartnerWallet(
      partnerId,
      { amount_cents: amountCents, idempotency_key: idempotencyKey },
      operator.id,
    );
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

// ── F2 models + LiteLLM block ───────────────────────────────────────────────

export async function setPartnerModels(
  partnerId: string,
  modelIds: string[],
): Promise<ActionResult<PartnerModelsOut>> {
  await requireOperator("operate");
  try {
    const r = await backend.putPartnerModels(partnerId, modelIds);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

export async function blockPartnerLlm(
  partnerId: string,
  blocked: boolean,
): Promise<ActionResult<PartnerLlmOut>> {
  await requireOperator("money");
  try {
    const r = await backend.blockPartnerLlm(partnerId, blocked);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}



// ── F5 impersonation (admin cookie only) ───────────────────────────────────

export async function startImpersonationAction(
  partnerId: string,
  reason: string,
  ttlSeconds: number,
): Promise<ActionResult<AdminImpersonateOut>> {
  const operator = await requireOperator("impersonate");
  try {
    const r = await backend.startImpersonation(
      partnerId,
      { reason, ttl_seconds: ttlSeconds },
      operator.id,
    );
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    await setImpersonateCookie(r.id, r.ttl_seconds);
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

export async function revokeImpersonationAction(
  sessionId: string,
): Promise<ActionResult<AdminImpersonateOut>> {
  const operator = await requireOperator("impersonate");
  try {
    const r = await backend.revokeImpersonation(sessionId, operator.id);
    if (!r) return { ok: false, error: "Respuesta vacía del backend" };
    await clearImpersonateCookie();
    revalidatePath(`/partners/${r.partner_id}`, "layout");
    return { ok: true, data: r };
  } catch (e) {
    return err(e);
  }
}

/** Spec 041: the postpaid credit line Auphere grants a partner. */
export async function setPartnerCreditLimitAction(
  partnerId: string,
  creditLimitCents: number,
): Promise<ActionResult<null>> {
  const operator = await requireOperator("money");
  try {
    await backend.setPartnerCreditLimit(partnerId, creditLimitCents, operator.id);
    revalidatePath(`/partners/${partnerId}`, "layout");
    return { ok: true, data: null };
  } catch (e) {
    if (e instanceof BackendError) {
      const detail = (e.body as { detail?: { code?: string } } | null)?.detail;
      if (detail?.code === "limit_below_debt")
        return { ok: false, error: "La línea no puede quedar por debajo de lo que el partner ya debe." };
    }
    return err(e);
  }
}

const CHARGING_ERRORS: Record<string, string> = {
  card_required: "El partner todavía no ha guardado una tarjeta: solo puede cobrarse a mano.",
  no_credit_line: "El pospago necesita una línea de crédito. Concédela primero.",
  amount_too_small: "La recarga mínima es de US$5.",
  threshold_required: "Indica el mínimo de saldo que dispara la recarga.",
};

/** Spec 041: Auphere sets how a partner is charged, with the console's rules. */
export async function setPartnerChargingAction(
  partnerId: string,
  body: { mode: "manual" | "auto_recharge" | "postpaid"; recharge_threshold_cents: number | null; recharge_amount_cents: number | null },
): Promise<ActionResult<null>> {
  const operator = await requireOperator("money");
  try {
    await backend.setPartnerCharging(partnerId, body, operator.id);
    revalidatePath(`/partners/${partnerId}`, "layout");
    revalidatePath("/partners");
    return { ok: true, data: null };
  } catch (e) {
    if (e instanceof BackendError) {
      const code = (e.body as { detail?: { code?: string } } | null)?.detail?.code;
      if (code && CHARGING_ERRORS[code]) return { ok: false, error: CHARGING_ERRORS[code] };
    }
    return err(e);
  }
}

// ── Pagos del partner fuera de Stripe (owner, 2026-10-20) ───────────────────

function paymentError(e: unknown): { ok: false; error: string } {
  if (e instanceof BackendError) {
    const detail = (e.body as { detail?: unknown } | null)?.detail;
    if (typeof detail === "string") return { ok: false, error: detail };
  }
  // Spec 088 (5.4): `payment_partner_changed` comes as `{code}`.
  return ownershipError(e);
}

function revalidatePartnerMoney(partnerId: string, tenantId?: string) {
  revalidatePath(`/partners/${partnerId}`, "layout");
  revalidatePath("/partners");
  if (tenantId) revalidatePath(`/tenants/${tenantId}/billing`);
}

export async function recordPartnerPaymentAction(
  partnerId: string,
  body: import("@/lib/backend").TenantPaymentInput & { tenant_id: string },
): Promise<ActionResult<import("@/lib/backend").PartnerPaymentOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.recordPartnerPayment(partnerId, body, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePartnerMoney(partnerId, body.tenant_id);
    return { ok: true, data: r };
  } catch (e) {
    return paymentError(e);
  }
}

export async function voidPartnerPaymentAction(
  partnerId: string,
  paymentId: string,
): Promise<ActionResult<import("@/lib/backend").PartnerPaymentOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.voidPartnerPayment(partnerId, paymentId, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePartnerMoney(partnerId, r.tenant_id);
    return { ok: true, data: r };
  } catch (e) {
    return paymentError(e);
  }
}

export async function creditPartnerPaymentAction(
  partnerId: string,
  paymentId: string,
): Promise<ActionResult<import("@/lib/backend").PartnerPaymentOut>> {
  const operator = await requireOperator("money");
  try {
    const r = await backend.creditPartnerPayment(partnerId, paymentId, operator.id);
    if (!r) return { ok: false, error: "empty response" };
    revalidatePartnerMoney(partnerId, r.tenant_id);
    return { ok: true, data: r };
  } catch (e) {
    return paymentError(e);
  }
}

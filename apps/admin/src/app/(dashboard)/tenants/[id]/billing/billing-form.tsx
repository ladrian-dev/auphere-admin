"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { Button, Input, NativeSelect } from "@nexus/ui";
import type {
  BillingPlanOut,
  PartnerOut,
  TenantBillingOut,
  TenantBillingUpdateInput,
} from "@/lib/backend";
import { FOCUS_RING } from "@/lib/focus-ring";
import { blockerText, closedParts, partnerLabels, repairText, slugifyRef } from "@/lib/partner-move";
import { cn } from "@/lib/utils";
import { settleAction } from "@/lib/settle-action";

import {
  createBillingPlanAction,
  updateTenantBillingAction,
} from "../../actions";
import { MoveDialog } from "./move-dialog";

/** The refusals of an assignment that belong to the reference field. */
const REF_CODES = new Set(["ref_taken", "invalid_ref"]);

function centsToDollars(cents: number | null): string {
  return cents == null ? "" : (cents / 100).toFixed(2);
}

function dollarsToCents(v: string): number | null {
  const t = v.trim();
  if (t === "") return null;
  const n = Number(t);
  if (!Number.isFinite(n) || n < 0) return null;
  return Math.round(n * 100);
}

/**
 * Spec 088 (D11): the «Partner» field is the one flow of a client's ownership.
 * - With a partner: «Auphere (directo)» is not offered (1.3) and choosing
 *   another partner opens the move's preview instead of saving (1.1). Saving
 *   always sends the current partner, which repairs an incoherent client (2.5).
 * - Without one: choosing a partner asks for its reference, with the proposal
 *   (1.2). An untouched proposal is left to the API, which takes the next free
 *   one if it is taken.
 */
export function BillingForm({
  tenantId,
  billing,
  partners,
  plans,
}: {
  tenantId: string;
  billing: TenantBillingOut;
  partners: PartnerOut[];
  plans: BillingPlanOut[];
}) {
  const router = useRouter();
  const currentPartner = billing.partner_id;
  const proposal = slugifyRef(billing.tenant_name);
  const [assignTo, setAssignTo] = useState("");
  const [ref, setRef] = useState(proposal);
  const [refError, setRefError] = useState<string | null>(null);
  const [moveTarget, setMoveTarget] = useState<PartnerOut | null>(null);
  const [planId, setPlanId] = useState(billing.billing_plan_id ?? "");
  const [override, setOverride] = useState(
    centsToDollars(billing.price_override_cents),
  );
  const [effectiveFrom, setEffectiveFrom] = useState(
    billing.billing_effective_from ?? "",
  );
  const [saving, setSaving] = useState(false);

  const partnerSelect = useRef<HTMLSelectElement>(null);
  const refField = useRef<HTMLInputElement>(null);
  const wasMoving = useRef(false);
  const partnerId = useId();
  const refId = useId();
  const planFieldId = useId();
  const overrideId = useId();
  const fromId = useId();

  // Inline "create plan"
  const [showNewPlan, setShowNewPlan] = useState(false);
  const [planCode, setPlanCode] = useState("");
  const [planName, setPlanName] = useState("");
  const [planAmount, setPlanAmount] = useState("");
  const [creatingPlan, setCreatingPlan] = useState(false);

  // The current partner stays listed even if the list no longer has it.
  const currentMissing = currentPartner !== null && !partners.some((p) => p.id === currentPartner);
  const assignTarget = currentPartner === null ? partners.find((p) => p.id === assignTo) ?? null : null;
  // Names equal but for case carry the start of their id; the missing current one counts too.
  const currentName = billing.partner_name ?? "Partner actual";
  const labels = partnerLabels(currentMissing ? [...partners, { id: currentPartner, name: currentName }] : partners);

  // The dialog was opened from the select, not from a trigger: focus goes back to it.
  useEffect(() => {
    if (moveTarget) {
      wasMoving.current = true;
    } else if (wasMoving.current) {
      wasMoving.current = false;
      partnerSelect.current?.focus();
    }
  }, [moveTarget]);

  function onPartnerChange(value: string) {
    if (currentPartner !== null) {
      if (value === currentPartner) return;
      const target = partners.find((p) => p.id === value);
      if (target) setMoveTarget(target);
      return;
    }
    setAssignTo(value);
    setRefError(null);
  }

  async function onSave() {
    setSaving(true);
    setRefError(null);
    try {
      const body: TenantBillingUpdateInput = {
        partner_id: currentPartner ?? (assignTo || null),
        billing_plan_id: planId || null,
        price_override_cents: dollarsToCents(override),
        billing_effective_from: effectiveFrom || null,
      };
      const typedRef = ref.trim();
      if (assignTarget && typedRef && typedRef !== proposal) body.external_client_ref = typedRef;
      const result = await settleAction(updateTenantBillingAction(tenantId, body));
      if (!result.ok) {
        // The API refuses an assignment with `move_blocked` and its reasons: the field says
        // its own, named, and the notice the rest.
        if (assignTarget && result.code === "move_blocked" && result.blockers?.includes("ref_taken")) {
          const names = { to: assignTarget.name };
          setRefError(blockerText("ref_taken", names));
          const rest = result.blockers.filter((b) => b !== "ref_taken");
          if (rest.length > 0) {
            toast.error("No se pudo guardar", { description: rest.map((b) => blockerText(b, names)).join(" ") });
          }
          refField.current?.focus();
          return;
        }
        if (assignTarget && result.code && REF_CODES.has(result.code)) {
          setRefError(result.error);
          refField.current?.focus();
          return;
        }
        toast.error("No se pudo guardar", { description: result.error });
        return;
      }
      const partnerName = assignTarget?.name ?? billing.partner_name ?? "su partner";
      const closed = closedParts(result.data.closed ?? {});
      const lines = [
        assignTarget && result.data.external_client_ref
          ? `${billing.tenant_name} queda en ${assignTarget.name} con la referencia «${result.data.external_client_ref}».`
          : null,
        ...(result.data.repaired ?? []).map((code) => `Reparado: ${repairText(code, { to: partnerName })}`),
        closed.length > 0 ? `${closed.join(", ")}.` : null,
      ].filter((l): l is string => l !== null);
      if (lines.length > 0) {
        toast.success("Facturación actualizada", {
          description: lines.join(" "),
          // As after a move: what was closed is said only here, so it stays until it is closed by hand.
          ...(closed.length > 0 ? { duration: Infinity } : {}),
        });
      } else {
        toast.success("Facturación actualizada");
      }
      router.refresh();
    } finally {
      setSaving(false);
    }
  }

  async function onCreatePlan() {
    const cents = dollarsToCents(planAmount);
    if (!planCode.trim() || !planName.trim() || cents == null) {
      toast.error("Completa código, nombre y monto del plan");
      return;
    }
    setCreatingPlan(true);
    try {
      const result = await settleAction(createBillingPlanAction({
        code: planCode.trim(),
        name: planName.trim(),
        monthly_amount_cents: cents,
      }));
      if (!result.ok) {
        toast.error("No se pudo crear el plan", { description: result.error });
        return;
      }
      toast.success(`Plan "${result.data.name}" creado`);
      setPlanId(result.data.id); // select the fresh plan
      setShowNewPlan(false);
      setPlanCode("");
      setPlanName("");
      setPlanAmount("");
      router.refresh();
    } finally {
      setCreatingPlan(false);
    }
  }

  return (
    <div className="grid min-w-0 max-w-xl gap-5 wrap-anywhere">
      <div className="grid min-w-0 gap-2 text-sm">
        <label htmlFor={partnerId} className="text-muted-foreground">
          Partner
        </label>
        <NativeSelect
          ref={partnerSelect}
          id={partnerId}
          value={currentPartner ?? assignTo}
          onChange={(e) => onPartnerChange(e.target.value)}
          aria-describedby={currentPartner !== null ? `${partnerId}-hint` : undefined}
          className={FOCUS_RING}
        >
          {currentPartner === null ? <option value="">Auphere (directo — sin partner)</option> : null}
          {currentMissing ? <option value={currentPartner}>{labels.get(currentPartner) ?? currentName}</option> : null}
          {partners.map((p) => {
            const label = labels.get(p.id) ?? p.name;
            return (
              <option key={p.id} value={p.id}>
                {p.status === "active" ? label : `${label} (suspendido)`}
              </option>
            );
          })}
        </NativeSelect>
        {currentPartner !== null ? (
          <p id={`${partnerId}-hint`} className="text-xs text-pretty text-muted-foreground">
            Un cliente con partner no puede pasar a ser cliente directo de Auphere: no tendría bolsa de la que cobrar.
            Elegir otro partner abre la vista previa del traslado; nada cambia hasta que la confirmes.
          </p>
        ) : null}
      </div>

      {assignTarget ? (
        <div className="grid min-w-0 gap-2 text-sm">
          <label htmlFor={refId} className="text-muted-foreground">
            Referencia en {assignTarget.name}
          </label>
          <Input
            ref={refField}
            id={refId}
            value={ref}
            onChange={(e) => {
              setRef(e.target.value);
              setRefError(null);
            }}
            aria-invalid={refError ? true : undefined}
            aria-describedby={refError ? `${refId}-error ${refId}-hint` : `${refId}-hint`}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            className={cn("font-mono", FOCUS_RING)}
          />
          {refError ? (
            <p id={`${refId}-error`} role="alert" className="text-xs text-pretty text-destructive">
              {refError}
            </p>
          ) : null}
          <p id={`${refId}-hint`} className="text-xs text-pretty text-muted-foreground">
            Cómo conoce {assignTarget.name} a este cliente. Propuesta a partir del nombre; si ya existe allí y no la
            cambias, se usa la siguiente libre («{proposal}-2»…).
          </p>
        </div>
      ) : null}

      <div className="grid min-w-0 gap-2 text-sm">
        <label htmlFor={planFieldId} className="text-muted-foreground">
          Plan de suscripción
        </label>
        <NativeSelect
          id={planFieldId}
          value={planId}
          onChange={(e) => setPlanId(e.target.value)}
          className={FOCUS_RING}
        >
          <option value="">Sin plan (comisión o inactivo)</option>
          {plans.map((pl) => (
            <option key={pl.id} value={pl.id}>
              {pl.name} — ${(pl.monthly_amount_cents / 100).toFixed(2)}/mes
            </option>
          ))}
        </NativeSelect>
        <Button
          type="button"
          variant="link"
          size="sm"
          aria-expanded={showNewPlan}
          onClick={() => setShowNewPlan((v) => !v)}
          className="justify-self-start px-0 text-muted-foreground hover:text-foreground"
        >
          {showNewPlan ? "Cancelar" : "+ Crear plan nuevo"}
        </Button>
      </div>

      {showNewPlan && (
        <div className="grid gap-3 rounded-md border border-border p-3 md:grid-cols-[1fr_1.4fr_0.8fr_auto] md:items-end">
          <label className="grid min-w-0 gap-1 text-xs">
            <span className="text-muted-foreground">Código</span>
            <Input
              value={planCode}
              onChange={(e) => setPlanCode(e.target.value)}
              placeholder="amacrux_sub_75_usd"
              className={cn("font-mono", FOCUS_RING)}
            />
          </label>
          <label className="grid min-w-0 gap-1 text-xs">
            <span className="text-muted-foreground">Nombre</span>
            <Input
              value={planName}
              onChange={(e) => setPlanName(e.target.value)}
              placeholder="Suscripción $75/mes"
              className={FOCUS_RING}
            />
          </label>
          <label className="grid min-w-0 gap-1 text-xs">
            <span className="text-muted-foreground">USD/mes</span>
            <Input
              value={planAmount}
              onChange={(e) => setPlanAmount(e.target.value)}
              inputMode="decimal"
              placeholder="75"
              className={FOCUS_RING}
            />
          </label>
          <Button size="sm" onClick={onCreatePlan} disabled={creatingPlan}>
            {creatingPlan ? "Creando…" : "Crear"}
          </Button>
        </div>
      )}

      <div className="grid min-w-0 gap-2 text-sm">
        <label htmlFor={overrideId} className="text-muted-foreground">
          Precio negociado (USD/mes, opcional)
        </label>
        <Input
          id={overrideId}
          value={override}
          onChange={(e) => setOverride(e.target.value)}
          inputMode="decimal"
          placeholder="Deja vacío para usar el precio del plan"
          aria-describedby={`${overrideId}-hint`}
          className={FOCUS_RING}
        />
        <p id={`${overrideId}-hint`} className="text-xs text-pretty text-muted-foreground">
          Si lo pones, este monto gana sobre el precio del plan.
        </p>
      </div>

      <div className="grid min-w-0 gap-2 text-sm">
        <label htmlFor={fromId} className="text-muted-foreground">
          Inicio de facturación (opcional)
        </label>
        <Input
          id={fromId}
          type="date"
          value={effectiveFrom}
          onChange={(e) => setEffectiveFrom(e.target.value)}
          aria-describedby={`${fromId}-hint`}
          className={FOCUS_RING}
        />
        <p id={`${fromId}-hint`} className="text-xs text-pretty text-muted-foreground">
          Primer mes que se cobra la suscripción. Vacío = desde el inicio.
        </p>
      </div>

      <div>
        <Button onClick={onSave} disabled={saving}>
          {saving ? "Guardando…" : "Guardar facturación"}
        </Button>
      </div>

      {moveTarget && currentPartner !== null ? (
        <MoveDialog
          key={moveTarget.id}
          tenantId={tenantId}
          tenantName={billing.tenant_name}
          from={{ id: currentPartner, name: billing.partner_name ?? "su partner actual", label: labels.get(currentPartner) }}
          to={{ id: moveTarget.id, name: moveTarget.name, label: labels.get(moveTarget.id) }}
          finalFocus={partnerSelect}
          onClose={() => setMoveTarget(null)}
          onMoved={() => {
            setMoveTarget(null);
            router.refresh();
          }}
        />
      ) : null}
    </div>
  );
}

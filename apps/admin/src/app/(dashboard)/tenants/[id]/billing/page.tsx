import { notFound } from "next/navigation";

import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, Eyebrow } from "@nexus/ui";
import { backend } from "@/lib/backend";

import { BillingForm } from "./billing-form";
import { MembershipCard, type MembershipState } from "./membership-card";
import { PaymentsCard } from "./payments-card";
import { UnlimitedCard } from "./unlimited-card";
import { can } from "@/lib/permissions";
import { requirePageOperator } from "@/lib/session";

const MODEL_LABEL: Record<string, string> = {
  subscription: "Suscripción",
  commission: "Comisión",
  inactive: "Inactivo",
};

function usd(cents: number | null): string {
  return cents == null
    ? "—"
    : (cents / 100).toLocaleString("en-US", {
        style: "currency",
        currency: "USD",
      });
}

/**
 * Facturación del tenant. Muestra cómo se factura este tenant (partner,
 * plan, precio, inicio) y permite editarlo. Un tenant sin partner es un
 * cliente directo de Auphere (Auphere no es un partner). El "plan" aquí es
 * la suscripción en USD, distinta del tier del producto.
 */
export default async function TenantBillingPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const operator = await requirePageOperator("read");
  const { id } = await params;
  // Spec 088 (1.5): changing who a client belongs to is `money`. Without it the
  // editing card is not there at all, not even disabled (constitution §V).
  const canEdit = can(operator, "money");
  const [billing, partners, plans, payments, unlimited, membership, charges] = await Promise.all([
    backend.getTenantBilling(id),
    backend.listPartners(),
    backend.listBillingPlans(),
    backend.listTenantPayments(id),
    backend.getUnlimitedConsumption(id).catch(() => null),
    // Spec 077: `null` = no membership (404); a failed read is said, never taken for «none».
    backend.getMembership(id).then(
      (m) => m,
      () => "error" as const,
    ),
    backend.listMembershipCharges(id).catch(() => null),
  ]);
  if (!billing) notFound();
  const membershipState: MembershipState =
    membership === "error"
      ? { kind: "error" }
      : membership === null
        ? { kind: "none" }
        : { kind: "ok", membership, charges };

  return (
    <div className="grid gap-6">
      <Card>
        <CardHeader>
          <Eyebrow>Facturación</Eyebrow>
          <CardTitle>Cómo se factura {billing.tenant_name}</CardTitle>
          <CardDescription>
            El cobro de este tenant se consolida en el recibo mensual de su
            partner. Sin partner, es cliente directo de Auphere.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1">
              <dt className="text-xs text-muted-foreground">Modelo</dt>
              <dd>
                <Badge variant="secondary">
                  {MODEL_LABEL[billing.model] ?? billing.model}
                </Badge>
              </dd>
            </div>
            <div className="grid gap-1">
              <dt className="text-xs text-muted-foreground">Partner</dt>
              <dd className="text-sm">
                {billing.partner_name ?? (
                  <span className="text-muted-foreground">
                    Auphere (directo)
                  </span>
                )}
              </dd>
            </div>
            {billing.partner_id && billing.external_client_ref ? (
              <div className="grid min-w-0 gap-1">
                <dt className="text-xs text-muted-foreground">
                  Referencia en el partner
                </dt>
                <dd className="font-mono text-sm wrap-anywhere">
                  {billing.external_client_ref}
                </dd>
              </div>
            ) : null}
            <div className="grid gap-1">
              <dt className="text-xs text-muted-foreground">Plan</dt>
              <dd className="text-sm">
                {billing.plan_name ? (
                  <>
                    {billing.plan_name} · {usd(billing.plan_amount_cents)}/mes
                  </>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </dd>
            </div>
            <div className="grid gap-1">
              <dt className="text-xs text-muted-foreground">
                Cobro mensual efectivo
              </dt>
              <dd className="text-sm tabular-nums">
                {billing.model === "commission"
                  ? "2,5% de ventas (variable)"
                  : usd(billing.effective_monthly_cents)}
              </dd>
            </div>
            {billing.billing_effective_from && (
              <div className="grid gap-1">
                <dt className="text-xs text-muted-foreground">
                  Inicio de facturación
                </dt>
                <dd className="text-sm tabular-nums">
                  {billing.billing_effective_from}
                </dd>
              </div>
            )}
          </dl>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <Eyebrow>Membresía</Eyebrow>
          <CardTitle>Membresía mensual</CardTitle>
          <CardDescription>
            Opcional. Si se exige y no está activa, su API no envía. Es aparte del recibo del partner y de los pagos
            anotados a mano, que siguen igual.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <MembershipCard
            tenantId={id}
            tenantName={billing.tenant_name}
            partner={billing.partner_id ? { id: billing.partner_id, name: billing.partner_name } : null}
            state={membershipState}
          />
        </CardContent>
      </Card>

      {unlimited ? (
        <Card>
          <CardHeader>
            <Eyebrow>Consumo</Eyebrow>
            <CardTitle>Que el agente no se pare</CardTitle>
            <CardDescription>
              Solo Auphere lo cambia. Con el consumo ilimitado, el agente
              responde aunque el partner no tenga saldo o el cliente haya
              llegado a su tope, y ese consumo lo asume Auphere: se sigue
              midiendo, pero no se descuenta del partner.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <UnlimitedCard tenantId={id} tenantName={billing.tenant_name} state={unlimited} />
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <Eyebrow>Pagos</Eyebrow>
          <CardTitle>Pagos recibidos fuera de Stripe</CardTitle>
          <CardDescription>
            {billing.partner_id
              ? "Lo que su partner pagó por este cliente fuera de Stripe. Se anota en las Facturas del partner y suma a su saldo."
              : "Mensualidades que este cliente directo pagó por transferencia, efectivo u otro medio. Anotar un pago deja constancia de quién pagó qué mes."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <PaymentsCard
            tenantId={id}
            payments={payments}
            monthlyCents={billing.effective_monthly_cents}
            partner={billing.partner_id ? { id: billing.partner_id, name: billing.partner_name } : null}
          />
        </CardContent>
      </Card>

      {canEdit ? (
        <Card>
          <CardHeader>
            <Eyebrow>Editar</Eyebrow>
            <CardTitle>Configuración de facturación</CardTitle>
            <CardDescription>
              Asigna el partner, el plan de suscripción (USD/mes), un precio
              negociado y la fecha de inicio. Los cambios impactan el próximo
              recibo. Cambiar de partner es un traslado: se confirma después
              de ver su vista previa.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <BillingForm
              tenantId={id}
              billing={billing}
              partners={partners}
              plans={plans}
            />
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

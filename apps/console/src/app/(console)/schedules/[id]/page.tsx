import { notFound, redirect } from "next/navigation";

import { Badge, Card, PageHeader } from "@nexus/ui";

import { RunThread } from "@/components/schedules/run-thread";
import { CrumbName } from "@/components/shell/crumb-names";
import { scheduleCrumb } from "@/components/shell/crumbs-v2";
import { ShellBackButton } from "@/components/shell/shell-back-button";
import { atTheBusiness } from "@/components/schedules/when-model";
import { ScheduleActions } from "@/components/schedules/schedule-actions";
import { pageTitle } from "@/i18n/metadata";
import { getT } from "@/i18n/server";
import { backendFor } from "@/lib/backend";
import { can, requirePartnerPrincipal } from "@/lib/principal";

export const generateMetadata = () => pageTitle("nav.schedules");

/** Los cuatro motivos por los que una rutina está parada. Uno que no
 *  conozcamos se enseña con su clave antes que dejar el hueco en blanco. */
function reasonKey(reason: string) {
  const known = ["manual", "agent_unavailable", "no_balance", "failures"];
  return (known.includes(reason) ? `schedules.reason.${reason}` : "schedules.reason.manual") as never;
}

/**
 * El detalle de una rutina (spec 082, requisito 14.2).
 *
 * Arriba la rutina: qué pide, a quién y cuándo. Debajo el hilo de lo que ha
 * contestado, que es para lo que se entra aquí.
 *
 * El cliente viaja en `?client=`: una rutina vive dentro de un cliente, y sin
 * él no hay a quién preguntar por ella. Sin ese parámetro esta página no
 * existe, en vez de enseñar una rutina desgajada de su negocio.
 */
export default async function ScheduleDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ client?: string }>;
}) {
  const principal = await requirePartnerPrincipal();
  if (!can(principal.role, "schedules:read")) redirect("/");
  const { t } = await getT(principal.locale);
  const { id } = await params;
  const { client } = await searchParams;
  if (!client) notFound();

  const api = backendFor(principal);
  const [schedule, runs, detail] = await Promise.all([
    api.getSchedule(client, id),
    api.listRuns(client, id),
    // Solo por su zona: la rutina corre a la hora del negocio, no a la de
    // quien mira. Pedir la lista entera para sacar un huso sería pagar una
    // consulta de más por un dato que el cliente ya lleva encima.
    api.getClient(client).catch(() => null),
  ]);
  const timezone = detail?.timezone ?? "UTC";
  // Spec 091 (1.4): su formato, el que decide la API; sin el cliente, UTC en 24 h.
  const clock = detail?.clock ?? "24h";
  const writes = can(principal.role, "schedules:write");

  return (
    <>
      <CrumbName id={client} label={detail?.name ?? client} />
      <CrumbName id={scheduleCrumb(id)} label={schedule.name} />
      <PageHeader
        size="display"
        back={<ShellBackButton />}
        title={schedule.name}
        description={t("schedules.detail.of", { agent: schedule.agent.name })}
        actions={
          writes ? <ScheduleActions refId={client} schedule={schedule} /> : undefined
        }
      />

      <Card className="mb-6 space-y-2 p-4">
        <p className="text-sm">«{schedule.instruction}»</p>
        <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Badge variant={schedule.state === "active" ? "default" : "secondary"}>
            {t(`schedules.state.${schedule.state}`)}
          </Badge>
          {schedule.pause_reason ? <span>{t(reasonKey(schedule.pause_reason))}</span> : null}
          <span className="tabular-nums">
            {schedule.next_run_at
              ? atTheBusiness(schedule.next_run_at, timezone, principal.locale, clock)
              : t("schedules.when.never")}
          </span>
        </p>
        <p className="text-sm text-muted-foreground">{t("schedules.tools.note")}</p>
      </Card>

      <RunThread
        refId={client}
        scheduleId={id}
        first={runs}
        canRun={writes}
        timezone={timezone}
        clock={clock}
        locale={principal.locale}
      />
    </>
  );
}

"use client";

import { Badge, Button, Card, EmptyState, Money, type ClockFormat } from "@nexus/ui";
import * as React from "react";

import { useT } from "@/i18n/client";
import type { ScheduleRun, ScheduleRunPage } from "@/lib/backend/schedules-types";

import { listRunsAction, runScheduleAction } from "@/app/(console)/schedules/actions";
import { settleAction } from "@/lib/settle-action";
import { atTheBusiness } from "./when-model";

/**
 * El hilo de una rutina (spec 082, requisito 14).
 *
 * Una tarjeta por ejecución, la más reciente arriba: la respuesta, lo que usó
 * y lo que costó. Lo que **no** pudo usar también se dice, y por eso una
 * respuesta a medias se lee como a medias en vez de pasar por completa.
 *
 * La instrucción va en cada tarjeta, no solo arriba: es la de ese momento, y
 * una respuesta de hace un mes contesta a la pregunta de hace un mes.
 */
export function RunThread({
  refId,
  scheduleId,
  first,
  canRun,
  timezone,
  clock,
  locale,
}: {
  refId: string;
  scheduleId: string;
  first: ScheduleRunPage;
  canRun: boolean;
  timezone: string;
  /** Spec 091: el formato del negocio, de la API. */
  clock: ClockFormat;
  locale: string;
}) {
  const t = useT();
  const [runs, setRuns] = React.useState<ScheduleRun[]>(first.runs);
  const [cursor, setCursor] = React.useState<string | null>(first.next_cursor);
  const [busy, setBusy] = React.useState(false);
  const [queued, setQueued] = React.useState(false);

  async function more() {
    if (!cursor) return;
    setBusy(true);
    const res = await settleAction(listRunsAction({ ref: refId, id: scheduleId, cursor }));
    setBusy(false);
    if (!res.ok) return;
    setRuns((rows) => [...rows, ...res.data.runs]);
    setCursor(res.data.next_cursor);
  }

  async function runNow() {
    setBusy(true);
    const res = await settleAction(runScheduleAction({ ref: refId, id: scheduleId }));
    if (!res.ok) {
      setBusy(false);
      return;
    }
    // La respuesta no llega en esta llamada: se encola y se contesta a su
    // ritmo. Decir «en marcha» es lo honesto; decir «hecho» sería mentir.
    setQueued(true);
    // Pero la ejecución ya existe, así que la tarjeta aparece **ahora**, en
    // «Ejecutándose». Un hilo que sigue vacío después de pulsar deja a quien
    // mira sin saber si pasó algo, y se pulsa otra vez.
    const page = await settleAction(listRunsAction({ ref: refId, id: scheduleId }));
    if (page.ok) {
      setRuns(page.data.runs);
      setCursor(page.data.next_cursor);
    }
    setBusy(false);
  }

  return (
    <section aria-labelledby="run-thread" className="space-y-3">
      <header className="flex items-center justify-between gap-4">
        <h2 id="run-thread" className="text-lg font-medium">
          {t("schedules.detail.thread")}
        </h2>
        {canRun ? (
          <Button variant="outline" onClick={runNow} disabled={busy}>
            {t(busy ? "schedules.detail.running" : "schedules.detail.runNow")}
          </Button>
        ) : null}
      </header>

      {queued ? (
        <p role="status" className="text-sm text-muted-foreground">
          {t("schedules.detail.queued")}
        </p>
      ) : null}

      {runs.length === 0 ? (
        <EmptyState
          title={t("schedules.detail.empty")}
          description={t("schedules.detail.emptyBody")}
          readonly
        />
      ) : (
        <ol className="space-y-3">
          {runs.map((run) => (
            <li key={run.id}>
              <RunCard run={run} timezone={timezone} clock={clock} locale={locale} />
            </li>
          ))}
        </ol>
      )}

      {cursor ? (
        <Button variant="ghost" onClick={more} disabled={busy}>
          {t("schedules.detail.more")}
        </Button>
      ) : null}
    </section>
  );
}

const TONE: Record<ScheduleRun["status"], "default" | "secondary" | "destructive"> = {
  running: "secondary",
  done: "default",
  partial: "secondary",
  failed: "destructive",
};

function RunCard({
  run,
  timezone,
  clock,
  locale,
}: {
  run: ScheduleRun;
  timezone: string;
  clock: ClockFormat;
  locale: string;
}) {
  const t = useT();
  return (
    <Card className="space-y-2 p-4">
      <header className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        <time dateTime={run.scheduled_for} className="tabular-nums">
          {atTheBusiness(run.scheduled_for, timezone, locale, clock)}
        </time>
        <Badge variant={TONE[run.status]}>{t(`schedules.run.status.${run.status}`)}</Badge>
        <span>{t(`schedules.run.trigger.${run.trigger}`)}</span>
        {run.attempts > 1 ? <span>{t("schedules.run.attempts", { count: run.attempts })}</span> : null}
        <span className="ml-auto">
          {run.spend ? (
            // «Costó 0,02 US$»: el importe con su componente, nunca a mano.
            <Money value={run.spend} />
          ) : (
            t("schedules.run.spendPending")
          )}
        </span>
      </header>

      <p data-private className="text-sm text-muted-foreground">«{run.instruction}»</p>

      {run.answer ? (
        <p data-private className="whitespace-pre-wrap text-sm">{run.answer}</p>
      ) : run.error_code ? (
        <p className="text-sm text-destructive">{t(errorKey(run.error_code))}</p>
      ) : null}

      {run.tools_used.length > 0 ? (
        <p className="text-xs text-muted-foreground">
          {t("schedules.run.tools")}: {run.tools_used.join(" · ")}
        </p>
      ) : null}

      {run.withheld && run.withheld.length > 0 ? (
        <div className="rounded-md bg-muted/40 p-2 text-xs text-muted-foreground">
          <p className="font-medium">{t("schedules.run.withheld")}</p>
          <ul className="mt-1 space-y-1">
            {run.withheld.map((w) => (
              <li key={`${w.tool}:${w.reason}`}>{t(withheldKey(w.reason), { tool: w.tool })}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}

/** Los cuatro motivos por los que una herramienta se queda fuera. Uno que no
 *  conozcamos se enseña con su nombre antes que desaparecer. */
function withheldKey(reason: string) {
  const known = ["needs_a_conversation", "picks_an_end_customer", "needs_approval", "not_activated"];
  return (known.includes(reason) ? `schedules.run.withheld.${reason}` : "schedules.run.withheld") as never;
}

function errorKey(code: string) {
  return (code === "model_failed" ? "schedules.run.error.model_failed" : "schedules.run.error.unknown") as never;
}

"use client";

import { Button } from "@nexus/ui";
import * as React from "react";
import { toast } from "sonner";

import { useT } from "@/i18n/client";
import type { ActionResult } from "@/lib/actions";
import type { Schedule } from "@/lib/backend/schedules-types";
import { settleAction } from "@/lib/settle-action";

import {
  archiveScheduleAction,
  pauseScheduleAction,
  restoreScheduleAction,
  resumeScheduleAction,
} from "@/app/(console)/schedules/actions";

/**
 * Pausar, reanudar, archivar y restaurar (spec 082, requisito 7).
 *
 * **No hay borrar**, y no es un olvido: una rutina archivada se puede leer y
 * se puede traer de vuelta, y su historial sigue ahí (constitución §IV).
 *
 * Una rutina parada por el sistema —su agente, el saldo— no se «reanuda» desde
 * aquí: vuelve sola cuando vuelva lo que la paró, y ofrecer un botón que no
 * arregla la causa sería ofrecer un botón que no hace nada.
 */
export function ScheduleActions({ refId, schedule }: { refId: string; schedule: Schedule }) {
  const t = useT();
  const [busy, setBusy] = React.useState(false);
  const one = { ref: refId, id: schedule.id };

  // Sin respuesta, o con un fallo, el botón vuelve y se dice: antes se quedaba ocupado o callaba (AU-5).
  const call = async (fn: (raw: unknown) => Promise<ActionResult<Schedule>>) => {
    setBusy(true);
    const res = await settleAction(fn(one));
    setBusy(false);
    if (!res.ok) toast.error(res.status === 0 ? t("common.error.backend") : t("builder.channel.error"));
  };

  if (schedule.state === "archived") {
    return (
      <Button variant="outline" disabled={busy} onClick={() => call(restoreScheduleAction)}>
        {t("schedules.detail.restore")}
      </Button>
    );
  }
  const systemPaused = schedule.state === "paused" && schedule.pause_reason !== "manual";
  return (
    <span className="flex gap-2">
      {schedule.state === "paused" ? (
        systemPaused ? null : (
          <Button variant="outline" disabled={busy} onClick={() => call(resumeScheduleAction)}>
            {t("schedules.detail.resume")}
          </Button>
        )
      ) : (
        <Button variant="outline" disabled={busy} onClick={() => call(pauseScheduleAction)}>
          {t("schedules.detail.pause")}
        </Button>
      )}
      <Button variant="ghost" disabled={busy} onClick={() => call(archiveScheduleAction)}>
        {t("schedules.detail.archive")}
      </Button>
    </span>
  );
}

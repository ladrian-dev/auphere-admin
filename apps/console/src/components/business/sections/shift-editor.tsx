"use client";

import { Plus, X } from "lucide-react";
import * as React from "react";

import { Button, TimeField, type ClockFormat } from "@nexus/ui";

import { timeLabel } from "@/components/reservas/model/dates";
import { useLocale, useT } from "@/i18n/client";

import { MAX_SHIFTS, isOvernight, newKey, type DraftShift } from "./hours-model";

const DASH = "–";

/**
 * «09:00–14:00» (24 h) o «9:00 a. m. – 2:00 p. m.» (12 h, spec 091) y, si
 * cierra al día siguiente, su rótulo.
 */
export function ShiftText({ open, close, clock }: { open: string; close: string; clock: ClockFormat }) {
  const t = useT();
  const language = useLocale();
  const style = { clock, language };
  // En 12 h cada hora lleva su «a. m.»: el guion sin espacios las pegaría.
  const dash = clock === "12h" ? ` ${DASH} ` : DASH;
  return (
    <span className="inline-flex min-w-0 flex-wrap items-center gap-x-2">
      <span className="tabular-nums">{`${timeLabel(open, style)}${dash}${timeLabel(close, style)}`}</span>
      {isOvernight(open, close) ? <span className="text-xs text-muted-foreground">{t("business.hours.overnight")}</span> : null}
    </span>
  );
}

/**
 * Los turnos de un día (o de un bloque): abrir y cerrar, «Nocturno · cierra al
 * día siguiente» cuando el cierre es igual o anterior a la apertura, añadir
 * hasta {@link MAX_SHIFTS} y quitar. Sin turnos, el día está cerrado.
 *
 * Spec 091 (2.2): las horas se escriben a mano («3pm», «15:00», «3 de la
 * tarde») y se leen en el formato del negocio (`clock`). El cierre acepta
 * «24:00» o «medianoche», que es como la API guarda el cierre a medianoche.
 */
export function ShiftEditor({
  legend,
  shifts,
  onChange,
  canWrite,
  note,
  clock,
}: {
  legend: string;
  shifts: DraftShift[];
  onChange: (next: DraftShift[]) => void;
  canWrite: boolean;
  /** Spec 056 (5.5): «Revísalo» junto al nombre del día. */
  note?: React.ReactNode;
  /** El formato del negocio, de la API (spec 091). */
  clock: ClockFormat;
}) {
  const t = useT();
  const language = useLocale();
  const base = React.useId();
  const full = shifts.length >= MAX_SHIFTS;

  function update(i: number, patch: Partial<DraftShift>) {
    onChange(shifts.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  }

  return (
    <fieldset className="grid min-w-0 gap-2 border-t border-border pt-3 first:border-t-0 first:pt-0">
      <legend className="float-left mb-1 flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium">
        <span>{legend}</span>
        {note}
      </legend>
      <div className="clear-left grid min-w-0 gap-2">
        {shifts.length === 0 ? <p className="text-sm text-muted-foreground">{t("business.hours.closed")}</p> : null}
        {canWrite
          ? shifts.map((s, i) => {
              const n = i + 1;
              // Por la posición, no por `s.key`: la clave sale de un contador
              // que el servidor y el navegador no comparten (hidratación).
              const openId = `${base}-${n}-open`;
              const closeId = `${base}-${n}-close`;
              return (
                <div key={s.key} className="flex min-w-0 flex-wrap items-start gap-2">
                  <TimeField
                    step={30}
                    id={openId}
                    label={t("business.hours.open", { n })}
                    hideLabel
                    value={s.open}
                    onValueChange={(open) => update(i, { open })}
                    clock={clock}
                    language={language}
                    className={clock === "12h" ? "w-32" : "w-28"}
                  />
                  <span aria-hidden="true" className="pt-2">
                    {DASH}
                  </span>
                  <TimeField
                    step={30}
                    id={closeId}
                    label={t("business.hours.close", { n })}
                    hideLabel
                    value={s.close}
                    onValueChange={(close) => update(i, { close })}
                    clock={clock}
                    language={language}
                    allowEndOfDay
                    className={clock === "12h" ? "w-32" : "w-28"}
                  />
                  {isOvernight(s.open, s.close) ? (
                    <span className="pt-2 text-xs text-muted-foreground">{t("business.hours.overnight")}</span>
                  ) : null}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={t("business.hours.remove_shift", { n })}
                    onClick={() => onChange(shifts.filter((_, j) => j !== i))}
                  >
                    <X aria-hidden="true" />
                  </Button>
                </div>
              );
            })
          : shifts.map((s) => (
              <p key={s.key} className="text-sm">
                <ShiftText open={s.open} close={s.close} clock={clock} />
              </p>
            ))}
        {canWrite ? (
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={full}
              onClick={() => onChange([...shifts, { key: newKey(), open: "09:00", close: "14:00" }])}
            >
              <Plus aria-hidden="true" />
              {t("business.hours.add_shift")}
            </Button>
            {full ? <span className="text-xs text-muted-foreground">{t("business.hours.max_shifts")}</span> : null}
          </div>
        ) : null}
      </div>
    </fieldset>
  );
}

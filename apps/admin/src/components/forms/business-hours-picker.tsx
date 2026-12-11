"use client";

import { useState } from "react";

import { Button, Checkbox, TimeField } from "@nexus/ui";

/**
 * Business hours editor for the new-tenant wizard.
 *
 * Serializes to the canonical shape the API stores (bug
 * horario-del-negocio-en-tres-formas): every weekday present, a list of
 * ranges per day, an empty list for a closed day:
 *   { monday: [{ from: "09:00", to: "18:00" }], ..., sunday: [] }
 *
 * The API also accepts the older `"09:00-18:00"` / `"closed"` strings and
 * normalizes them; this editor reads both so an old value still opens.
 *
 * State of the art for booking-style products (Calendly, Cal.com) uses
 * per-day open/closed toggle plus from/to inputs. We keep it minimal:
 * single range per day in the editor, although the stored shape admits more
 * (lunch and dinner), which the client console can edit.
 */

export type BusinessHoursRange = { from: string; to: string };
export type BusinessHoursValue = Record<DayKey, BusinessHoursRange[]>;

export type DayKey =
  | "monday"
  | "tuesday"
  | "wednesday"
  | "thursday"
  | "friday"
  | "saturday"
  | "sunday";

const DAYS: { key: DayKey; label: string }[] = [
  { key: "monday", label: "Lunes" },
  { key: "tuesday", label: "Martes" },
  { key: "wednesday", label: "Miércoles" },
  { key: "thursday", label: "Jueves" },
  { key: "friday", label: "Viernes" },
  { key: "saturday", label: "Sábado" },
  { key: "sunday", label: "Domingo" },
];

export type DayState = { open: boolean; from: string; to: string };

const DEFAULT_FROM = "09:00";
/**
 * The client does not exist yet, so neither does its clock (spec 091 derives
 * it from the business's country, which the wizard does not ask). The panel
 * shows 24 h, as an API from before 091 did; «3pm» is still read (AU-4).
 */
const CLOCK = "24h";
const DEFAULT_TO = "18:00";

/** Reads the canonical shape and the older `"HH:MM-HH:MM"` / `"closed"` one. */
export function parseInitial(
  value: Record<string, unknown> | null,
): Record<DayKey, DayState> {
  const out = Object.fromEntries(
    DAYS.map((d) => [d.key, { open: false, from: DEFAULT_FROM, to: DEFAULT_TO }]),
  ) as Record<DayKey, DayState>;
  if (!value) return out;
  for (const { key } of DAYS) {
    const raw = value[key];
    if (Array.isArray(raw)) {
      const first = raw[0] as Partial<BusinessHoursRange> | undefined;
      if (first && typeof first.from === "string" && typeof first.to === "string") {
        out[key] = { open: true, from: first.from, to: first.to };
      }
      continue;
    }
    if (typeof raw !== "string" || raw === "closed") continue;
    const match = /^(\d{2}:\d{2})-(\d{2}:\d{2})$/.exec(raw);
    if (match) {
      out[key] = { open: true, from: match[1], to: match[2] };
    }
  }
  return out;
}

export function serialize(state: Record<DayKey, DayState>): BusinessHoursValue {
  const out = {} as BusinessHoursValue;
  for (const { key } of DAYS) {
    const s = state[key];
    out[key] = s.open ? [{ from: s.from, to: s.to }] : [];
  }
  return out;
}

export function BusinessHoursPicker({
  value,
  onChange,
}: {
  value: BusinessHoursValue | null;
  onChange: (next: BusinessHoursValue | null) => void;
}) {
  const [state, setState] = useState(() => parseInitial(value));
  const [allClosed, setAllClosed] = useState(
    () => value === null || Object.values(parseInitial(value)).every((d) => !d.open),
  );

  function update(key: DayKey, patch: Partial<DayState>) {
    const next = { ...state, [key]: { ...state[key], ...patch } };
    setState(next);
    const anyOpen = Object.values(next).some((d) => d.open);
    setAllClosed(!anyOpen);
    onChange(anyOpen ? serialize(next) : null);
  }

  function copyMondayToWeekdays() {
    // If the operator hasn't marked any day open yet, the shortcut
    // would copy the default ``open: false`` state across all weekdays
    // and silently do nothing (the 2026-05-13 review caught this:
    // operators clicked the button, the copy text under it changed,
    // and not a single checkbox moved). When monday is closed we
    // treat the click as "open Mon-Fri at the default range" — which
    // is what the button label promises anyway.
    const template: DayState = state.monday.open
      ? state.monday
      : { open: true, from: DEFAULT_FROM, to: DEFAULT_TO };
    const next = { ...state };
    for (const key of [
      "monday",
      "tuesday",
      "wednesday",
      "thursday",
      "friday",
    ] as DayKey[]) {
      next[key] = { ...template };
    }
    setState(next);
    setAllClosed(false);
    onChange(serialize(next));
  }

  return (
    <div className="grid gap-2 rounded-md border border-border bg-card p-3">
      <div className="flex items-center justify-between">
        <span className="text-xs text-muted-foreground">
          {allClosed
            ? "Sin horario configurado — el agente lo trata como información no disponible."
            : "Configurá los días que el negocio atiende."}
        </span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={copyMondayToWeekdays}
          className="text-xs h-auto py-1"
        >
          Aplicar lunes a Mar–Vie
        </Button>
      </div>
      <div className="grid gap-2">
        {DAYS.map(({ key, label }) => {
          const day = state[key];
          return (
            <div
              key={key}
              className="grid grid-cols-[1fr_auto_auto_auto] items-center gap-3 rounded-sm px-2 py-2 hover:bg-muted/40"
            >
              <label className="flex items-center gap-3 cursor-pointer">
                <Checkbox
                  checked={day.open}
                  onCheckedChange={(next) =>
                    update(key, { open: next === true })
                  }
                  aria-label={`${label} abierto`}
                />
                <span className="text-sm">{label}</span>
              </label>
              {day.open ? (
                <>
                  <TimeField
                    label={`${label} desde`}
                    hideLabel
                    step={30}
                    value={day.from}
                    onValueChange={(from) => update(key, { from })}
                    clock={CLOCK}
                    language="es"
                    className="w-28"
                    inputClassName="h-8"
                  />
                  <span
                    className="text-muted-foreground text-xs"
                    aria-hidden="true"
                  >
                    a
                  </span>
                  <TimeField
                    label={`${label} hasta`}
                    hideLabel
                    step={30}
                    value={day.to}
                    onValueChange={(to) => update(key, { to })}
                    clock={CLOCK}
                    language="es"
                    className="w-28"
                    inputClassName="h-8"
                  />
                </>
              ) : (
                <span className="col-span-3 text-xs text-muted-foreground text-right pr-2">
                  Cerrado
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

"use client";

import {
  Button,
  Field,
  Input,
  Label,
  NativeSelect,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  Switch,
  Textarea,
  TimeField,
  type ClockFormat,
} from "@nexus/ui";
import * as React from "react";

import { useLocale, useT } from "@/i18n/client";
import type { Cadence } from "@/lib/backend/schedules-types";

import { WEEKDAY_KEYS, atTheBusiness } from "./when-model";

import { createScheduleAction, previewScheduleAction } from "@/app/(console)/schedules/actions";
import { settleAction } from "@/lib/settle-action";

export const NAME_MAX = 60;
export const INSTRUCTION_MAX = 2000;

export type AgentChoice = { id: string; name: string; attending: boolean };

type State = {
  agentId: string;
  name: string;
  instruction: string;
  cadence: Cadence;
  time: string;
  weekdays: number[];
  dayOfMonth: number;
  runDate: string;
  email: boolean;
};

const EMPTY: State = {
  agentId: "",
  name: "",
  instruction: "",
  cadence: "daily",
  time: "09:00",
  weekdays: [0],
  dayOfMonth: 1,
  runDate: "",
  email: false,
};

/**
 * «Nueva rutina» (spec 082, requisitos 2 y 3.6).
 *
 * Tres cosas se deciden aquí y las tres se enseñan mientras se escribe:
 *
 * - **el agente**, porque una rutina es de un agente y no del cliente;
 * - **la instrucción**, con su contador: el límite se ve antes de toparse con
 *   él, no en un error después de haber escrito;
 * - **la hora**, con las tres próximas ejecuciones calculadas por la API. Las
 *   calcula ella y no esta pantalla: el huso es el del negocio, y un cambio de
 *   hora dos veces al año no se adivina desde el navegador.
 *
 * «Probar ahora» ejecuta la instrucción tal cual, sin guardar la rutina. Cuesta
 * lo mismo que una ejecución de verdad, y por eso se dice.
 */
export function NewScheduleSheet({
  refId,
  agents,
  timezone,
  clock,
  locale,
  onTry,
}: {
  refId: string;
  agents: AgentChoice[];
  /** La del negocio: las próximas se leen en su hora, no en la de quien mira. */
  timezone: string;
  /** Spec 091 (1.4, 2.2): su formato, de la API; la hora se escribe y se lee así. */
  clock: ClockFormat;
  locale: string;
  onTry?: (agentId: string, instruction: string) => void;
}) {
  const t = useT();
  const language = useLocale();
  const [open, setOpen] = React.useState(false);
  const [form, setForm] = React.useState<State>(() => ({
    ...EMPTY,
    agentId: agents[0]?.id ?? "",
  }));
  // La respuesta se guarda **con la pregunta que la produjo**. Así, cambiar la
  // hora deja de enseñar las próximas de la hora anterior sin tener que
  // borrarlas a mano en un efecto: la de antes deja de coincidir y ya no vale.
  const [preview, setPreview] = React.useState<{ key: string; next: string[] } | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [saving, setSaving] = React.useState(false);
  const titleRef = React.useRef<HTMLHeadingElement>(null);

  const set = <K extends keyof State>(key: K, value: State[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  const timing = React.useMemo(
    () => ({
      cadence: form.cadence,
      local_time: form.time,
      weekdays: form.cadence === "weekly" ? form.weekdays : null,
      day_of_month: form.cadence === "monthly" ? form.dayOfMonth : null,
      run_date: form.cadence === "once" ? form.runDate || null : null,
    }),
    [form.cadence, form.time, form.weekdays, form.dayOfMonth, form.runDate],
  );

  // Las próximas, mientras se escribe. Una periodicidad a medias (semanal sin
  // ningún día, una vez sin fecha) no se pregunta: la respuesta sería un error
  // y lo que toca enseñar es el hueco que falta por rellenar.
  const incomplete =
    (form.cadence === "weekly" && form.weekdays.length === 0) ||
    (form.cadence === "once" && !form.runDate);
  const key = JSON.stringify(timing);
  React.useEffect(() => {
    if (!open || incomplete) return;
    let alive = true;
    void settleAction(previewScheduleAction({ ref: refId, ...timing })).then((res) => {
      if (alive && res.ok) setPreview({ key, next: res.data.next });
    });
    return () => {
      alive = false;
    };
  }, [open, incomplete, refId, timing, key]);
  const next = preview?.key === key ? preview.next : null;

  const ready =
    form.agentId !== "" && form.name.trim() !== "" && form.instruction.trim() !== "" && !incomplete;

  async function save() {
    setSaving(true);
    setError(null);
    const res = await settleAction(createScheduleAction({
      ref: refId,
      agent_id: form.agentId,
      name: form.name.trim(),
      instruction: form.instruction.trim(),
      email: form.email,
      ...timing,
    }));
    setSaving(false);
    if (!res.ok) {
      setError(res.code ?? "unknown");
      return;
    }
    setOpen(false);
    setForm({ ...EMPTY, agentId: agents[0]?.id ?? "" });
  }

  const chosen = agents.find((a) => a.id === form.agentId);

  return (
    <>
      <Button onClick={() => setOpen(true)} disabled={agents.length === 0}>
        {t("schedules.new.open")}
      </Button>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent
          initialFocus={titleRef}
          className="flex flex-col gap-0 overflow-hidden data-[side=right]:sm:max-w-xl"
        >
          <SheetHeader>
            <SheetTitle ref={titleRef} tabIndex={-1} className="outline-none">
              {t("schedules.new.title")}
            </SheetTitle>
            <SheetDescription>{t("schedules.new.lead")}</SheetDescription>
          </SheetHeader>

          <div className="flex-1 space-y-5 overflow-y-auto px-4 py-2">
            {/* Requisito 8.3: si el agente no atiende, la rutina nace en
                pausa. Se dice aquí, al elegirlo, y no después de guardar. */}
            <Field
              label={t("schedules.new.agent")}
              htmlFor="schedule-agent"
              hint={chosen && !chosen.attending ? t("schedules.new.agentPaused") : undefined}
            >
              {(a11y) => (
                <NativeSelect
                  {...a11y}
                  value={form.agentId}
                  onChange={(e) => set("agentId", e.target.value)}
                >
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>

            <Field label={t("schedules.new.name")} htmlFor="schedule-name">
              {(a11y) => (
                <Input
                  {...a11y}
                  value={form.name}
                  maxLength={NAME_MAX}
                  onChange={(e) => set("name", e.target.value)}
                  placeholder={t("schedules.new.namePlaceholder")}
                />
              )}
            </Field>

            <Field
              label={t("schedules.new.instruction")}
              htmlFor="schedule-instruction"
              hint={t("schedules.new.counter", {
                count: form.instruction.length,
                max: INSTRUCTION_MAX,
              })}
            >
              {(a11y) => (
                <Textarea
                  {...a11y}
                  rows={5}
                  value={form.instruction}
                  maxLength={INSTRUCTION_MAX}
                  onChange={(e) => set("instruction", e.target.value)}
                  placeholder={t("schedules.new.instructionPlaceholder")}
                />
              )}
            </Field>

            <Field label={t("schedules.new.cadence")} htmlFor="schedule-cadence">
              {(a11y) => (
                <NativeSelect
                  {...a11y}
                  value={form.cadence}
                  onChange={(e) => set("cadence", e.target.value as Cadence)}
                >
                  <option value="daily">{t("schedules.cadence.daily")}</option>
                  <option value="weekly">{t("schedules.cadence.weekly")}</option>
                  <option value="monthly">{t("schedules.cadence.monthly")}</option>
                  <option value="once">{t("schedules.cadence.once")}</option>
                </NativeSelect>
              )}
            </Field>

            {form.cadence === "weekly" ? (
              <fieldset>
                <legend className="mb-2 text-sm font-medium">{t("schedules.new.weekdays")}</legend>
                <div className="flex flex-wrap gap-2">
                  {WEEKDAY_KEYS.map((key, index) => {
                    const on = form.weekdays.includes(index);
                    return (
                      <button
                        key={key}
                        type="button"
                        aria-pressed={on}
                        onClick={() =>
                          set(
                            "weekdays",
                            on
                              ? form.weekdays.filter((d) => d !== index)
                              : [...form.weekdays, index].sort((a, b) => a - b),
                          )
                        }
                        className="rounded-full border px-3 py-1 text-sm aria-pressed:bg-muted"
                      >
                        {t(`schedules.day.${key}`)}
                      </button>
                    );
                  })}
                </div>
              </fieldset>
            ) : null}

            {/* 28 y no 31: un «día 31» no existe en febrero, y una rutina
                que se salta meses enteros no es lo que nadie pidió. */}
            {form.cadence === "monthly" ? (
              <Field
                label={t("schedules.new.dayOfMonth")}
                htmlFor="schedule-day"
                hint={t("schedules.new.dayNote")}
              >
                {(a11y) => (
                  <Input
                    {...a11y}
                    type="number"
                    min={1}
                    max={28}
                    value={form.dayOfMonth}
                    onChange={(e) => set("dayOfMonth", Number(e.target.value))}
                  />
                )}
              </Field>
            ) : null}

            {form.cadence === "once" ? (
              <Field label={t("schedules.new.runDate")} htmlFor="schedule-date">
                {(a11y) => (
                  <Input
                    {...a11y}
                    type="date"
                    value={form.runDate}
                    onChange={(e) => set("runDate", e.target.value)}
                  />
                )}
              </Field>
            ) : null}

            <Field label={t("schedules.new.time")} htmlFor="schedule-time">
              {(a11y) => (
                <TimeField
                  step={15}
                  {...a11y}
                  value={form.time}
                  onValueChange={(v) => set("time", v)}
                  clock={clock}
                  language={language}
                  className="w-40"
                />
              )}
            </Field>

            <div className="flex items-center justify-between gap-4 rounded-lg border p-3">
              <Label htmlFor="schedule-email">{t("schedules.new.email")}</Label>
              <Switch
                id="schedule-email"
                checked={form.email}
                onCheckedChange={(v) => set("email", v)}
              />
            </div>

            <section aria-live="polite" className="rounded-lg bg-muted/40 p-3 text-sm">
              <h3 className="font-medium">{t("schedules.new.next")}</h3>
              {incomplete ? (
                <p className="text-muted-foreground">{t("schedules.new.nextIncomplete")}</p>
              ) : next === null ? (
                <p className="text-muted-foreground">{t("schedules.new.nextLoading")}</p>
              ) : (
                <ul className="mt-1 space-y-1 tabular-nums text-muted-foreground">
                  {next.map((iso) => (
                    <li key={iso}>{atTheBusiness(iso, timezone, locale, clock)}</li>
                  ))}
                </ul>
              )}
            </section>

            <p className="text-sm text-muted-foreground">{t("schedules.tools.note")}</p>
            {error ? (
              <p role="alert" className="text-sm text-destructive">
                {t(errorKey(error))}
              </p>
            ) : null}
          </div>

          <SheetFooter className="gap-2">
            {onTry ? (
              <Button
                variant="outline"
                disabled={!form.agentId || form.instruction.trim() === ""}
                onClick={() => onTry(form.agentId, form.instruction.trim())}
              >
                {t("schedules.new.try")}
              </Button>
            ) : null}
            <Button onClick={save} disabled={!ready || saving}>
              {t(saving ? "schedules.new.saving" : "schedules.new.save")}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </>
  );
}

/** El código cerrado de la API, dicho en una frase. Uno que no conozcamos se
 *  cuenta como «no se pudo guardar» antes que callarse. */
function errorKey(code: string) {
  const known = ["limit_reached", "weekdays_required", "day_of_month_out_of_range", "run_date_required", "name_required", "instruction_required"];
  return (known.includes(code) ? `schedules.error.${code}` : "schedules.error.unknown") as never;
}

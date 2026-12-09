"use client";

import * as React from "react";
import { toast } from "sonner";

import { Button, Callout, Field, NativeSelect, Section, Switch, cn } from "@nexus/ui";

import type { MessageKey } from "@/i18n/messages";
import type { ReservasSettingsPatch } from "@/lib/backend/reservas";
import { settleAction } from "@/lib/settle-action";

import { useReservas } from "../context";
import { failureMessage } from "../model/vocab";
import { useReservasSettingsActions } from "./actions-context";
import { BusinessHoursDialog, HoursTable, LocationHoursNote } from "./hours-editor";

/**
 * Settings saves (spec 043, T025): every PATCH carries the version it read
 * (`If-Match`). A 412 means someone changed the settings meanwhile.
 *
 * Spec 097 (4.3): the screen says so and offers to reload, but does not read
 * again by itself — that would remount the drafts and lose what was written.
 * Reloading is the person's choice, and it says what it drops.
 *
 * The save is the injected `patchSettings` (spec 097, 1.4): the client's
 * console injects the lite's, the partner's Negocio its own. Without it,
 * `canPatch` is false and the pieces show their values with no control.
 *
 * Spec 091 (5.1): a 422 `{field}` whose field the caller says it shows
 * (`inline`) is not a toast: `refused` names that field, and the caller writes
 * the sentence next to it. The next save clears it.
 */
export function useSettingsPatch({ inline }: { inline?: (field: string) => boolean } = {}) {
  const { t, settings, refresh } = useReservas();
  const { patchSettings } = useReservasSettingsActions();
  const version = React.useRef(settings.version);
  React.useEffect(() => {
    version.current = settings.version;
  }, [settings.version]);
  const [busy, setBusy] = React.useState(false);
  const [refused, setRefused] = React.useState<string | null>(null);
  const patch = React.useCallback(
    async (body: ReservasSettingsPatch): Promise<boolean> => {
      if (!patchSettings) return false;
      setBusy(true);
      setRefused(null);
      try {
        const res = await settleAction(patchSettings({ version: version.current, patch: body }));
        if (res.ok) {
          version.current = res.data.version;
          toast.success(t("reservas.settings.saved"));
          refresh();
          return true;
        }
        const field = typeof res.info?.field === "string" ? res.info.field : null;
        if (res.status === 422 && field && inline?.(field)) {
          setRefused(field);
          return false;
        }
        if (res.status === 412) {
          // Stays until it is closed or used (the offer is the way out of a stale version), and
          // one at a time: until a reload, every save of the old version answers 412 again.
          toast.error(t("reservas.settings.stale"), {
            id: "reservas-settings-stale",
            duration: Infinity,
            closeButton: true,
            action: { label: t("reservas.settings.stale.reload"), onClick: () => refresh() },
          });
          return false;
        }
        const f = failureMessage(res);
        toast.error(t(f.key as MessageKey, f.vars));
        return false;
      } catch {
        toast.error(t("common.error.backend"));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [t, refresh, inline, patchSettings],
  );
  return { patch, busy, refused, canPatch: !!patchSettings };
}

/**
 * A setting that is on or off, saved as it is switched (spec 017, R5.4).
 *
 * Spec 091: `control` puts a second control of the same setting (the hours of a
 * notice) before the switch. It is named by the same label (`${id}-label`),
 * described by `${id}-hint` and, with `error`, by `${id}-error`; the row then
 * wraps on a narrow screen.
 */
export function SwitchRow({
  id,
  label,
  hint,
  checked,
  disabled,
  onChange,
  control,
  error,
  readValue,
}: {
  id: string;
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
  control?: React.ReactNode;
  error?: string | null;
  /** Spec 097 (1.3): who cannot change it reads this instead of the switch. */
  readValue?: string;
}) {
  if (readValue !== undefined) return <ReadRow label={label} hint={hint} value={readValue} />;
  return (
    <div className={cn("flex min-w-0 items-start justify-between", control ? "flex-wrap gap-x-4 gap-y-2" : "gap-4")}>
      <div className={cn("flex min-w-0 flex-col gap-1", control && "flex-1 basis-48")}>
        <label id={`${id}-label`} htmlFor={id} className="text-sm font-medium">
          {label}
        </label>
        {hint ? (
          <p id={`${id}-hint`} className="text-xs text-pretty text-muted-foreground">
            {hint}
          </p>
        ) : null}
        {error ? (
          <p id={`${id}-error`} role="alert" className="text-xs text-pretty text-destructive">
            {error}
          </p>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-3">
        {control}
        <Switch
          id={id}
          checked={checked}
          disabled={disabled}
          aria-labelledby={`${id}-label`}
          aria-describedby={hint ? `${id}-hint` : undefined}
          onCheckedChange={onChange}
        />
      </div>
    </div>
  );
}

/**
 * Spec 097 (T025): how the pieces draw their `Section` where they are mounted.
 * In Reservas › Ajustes, cards with an `h2`; inside a section of the partner's
 * Negocio, flat with an `h3` under the section's own title.
 */
const PieceLayout = React.createContext<{ headingLevel?: 2 | 3; flat?: boolean }>({});
export const PieceLayoutProvider = PieceLayout.Provider;
export function usePieceLayout() {
  return React.useContext(PieceLayout);
}

/**
 * Spec 097 (1.3): a setting as it is, for whoever cannot change it — the label,
 * its value in words and its hint, with no control (the analyst of the partner).
 */
export function ReadRow({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
      <span className="min-w-0 text-sm font-medium text-pretty">{label}</span>
      <span className="min-w-0 text-sm text-pretty">{value}</span>
      {hint ? <p className="basis-full text-xs text-pretty text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

/** «Sí» or «No» for a switch read without it. */
export function useYesNo() {
  const { t } = useReservas();
  return React.useCallback((on: boolean) => t(on ? "reservas.settings.yes" : "reservas.settings.no"), [t]);
}

const LEADS = [60, 120, 240, 1440] as const;

export function WaitlistSettings() {
  const { t, settings, mode } = useReservas();
  const { patch, busy, canPatch } = useSettingsPatch();
  const yesNo = useYesNo();
  return (
    <Section title={t("reservas.settings.waitlist.title")} {...usePieceLayout()}>
      <SwitchRow
        id="reservas-waitlist"
        label={t("reservas.settings.waitlist.switch")}
        hint={t(mode === "services" ? "reservas.settings.waitlist.body.services" : "reservas.settings.waitlist.body.capacity")}
        checked={settings.waitlist.enabled}
        disabled={busy}
        onChange={(on) => void patch({ waitlist: { enabled: on } })}
        readValue={canPatch ? undefined : yesNo(settings.waitlist.enabled)}
      />
      {!canPatch ? (
        <ReadRow
          label={t("reservas.settings.lead")}
          hint={t("reservas.settings.lead.hint")}
          value={t("reservas.settings.lead.option", { hours: settings.waitlist.lead_minutes / 60 })}
        />
      ) : (
      <Field label={t("reservas.settings.lead")} hint={t("reservas.settings.lead.hint")}>
        {(a11y) => (
          <NativeSelect
            {...a11y}
            value={settings.waitlist.lead_minutes}
            disabled={busy}
            onChange={(e) => void patch({ waitlist: { lead_minutes: Number(e.target.value) } })}
            wrapperClassName="w-48"
          >
            {LEADS.map((m) => (
              <option key={m} value={m}>
                {t("reservas.settings.lead.option", { hours: m / 60 })}
              </option>
            ))}
          </NativeSelect>
        )}
      </Field>
      )}
    </Section>
  );
}

/** Spec 064 (1.2): what the API takes for the agent's notice; 0 is «sin antelación». */
const NOTICES = [0, 15, 30, 60, 120, 240, 1440] as const;

/**
 * Spec 064 (requisito 1): how soon the agent may give a time. It is the
 * agent's rule only — the business books any future time from here — and it is
 * not the waitlist's «antelación para avisar», which keeps its own name. A
 * stored value outside the list (set by hand through the API) is shown as it
 * is until someone changes it.
 */
export function AgentNoticeSettings() {
  const { t, settings, mode } = useReservas();
  const { patch, busy, canPatch } = useSettingsPatch();
  const current = settings.agent.min_notice_minutes;
  // What was just chosen shows at once, until the new read arrives (`over` is the
  // value it was chosen over). A refusal puts back what is stored.
  const [chosen, setChosen] = React.useState<{ value: number; over: number } | null>(null);
  const shown = chosen && chosen.over === current ? chosen.value : current;
  const options = (NOTICES as readonly number[]).includes(current) ? [...NOTICES] : [...NOTICES, current].sort((x, y) => x - y);
  const label = (m: number) =>
    m === 0
      ? t("reservas.settings.notice.none")
      : m % 60 === 0
        ? t("reservas.settings.notice.hours", { hours: m / 60 })
        : t("reservas.settings.notice.minutes", { minutes: m });
  return (
    <Section title={t(mode === "services" ? "reservas.settings.agent.title.services" : "reservas.settings.agent.title.capacity")} {...usePieceLayout()}>
      {!canPatch ? (
        <ReadRow
          label={t("reservas.settings.notice")}
          hint={t(mode === "services" ? "reservas.settings.notice.hint.services" : "reservas.settings.notice.hint.capacity")}
          value={label(current)}
        />
      ) : (
      <Field
        label={t("reservas.settings.notice")}
        hint={t(mode === "services" ? "reservas.settings.notice.hint.services" : "reservas.settings.notice.hint.capacity")}
      >
        {(a11y) => (
          <NativeSelect
            {...a11y}
            value={shown}
            // Not `disabled`: it would drop the focus of the select it is on.
            aria-disabled={busy || undefined}
            onChange={(e) => {
              if (busy) return;
              const value = Number(e.target.value);
              setChosen({ value, over: current });
              void patch({ agent: { min_notice_minutes: value } }).then((ok) => {
                if (!ok) setChosen(null);
              });
            }}
            wrapperClassName="w-48"
          >
            {options.map((m) => (
              <option key={m} value={m}>
                {label(m)}
              </option>
            ))}
          </NativeSelect>
        )}
      </Field>
      )}
    </Section>
  );
}

export function BusinessHoursSection() {
  const { t, settings } = useReservas();
  // Spec 097: «Editar» only with the action of the week (the partner edits it in Negocio › Horario).
  const { patchBusinessHours } = useReservasSettingsActions();
  const [editing, setEditing] = React.useState(false);
  return (
    <Section
      title={t("reservas.settings.hours.title")}
      description={t("reservas.settings.hours.body")}
      actions={
        patchBusinessHours ? (
          <Button size="sm" variant="outline" aria-label={t("reservas.settings.hours.edit.aria")} onClick={() => setEditing(true)}>
            {t("reservas.settings.hours.edit")}
          </Button>
        ) : undefined
      }
    >
      {settings.hours_missing ? <Callout tone="warning">{t("reservas.settings.hours.missing")}</Callout> : <HoursTable />}
      <LocationHoursNote locations={settings.location_hours} />
      {editing && patchBusinessHours ? <BusinessHoursDialog onClose={() => setEditing(false)} /> : null}
    </Section>
  );
}

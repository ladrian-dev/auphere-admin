"use client";

import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { toast } from "sonner";

import {
  Button,
  Callout,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ConfirmDialog,
  Eyebrow,
  Skeleton,
} from "@nexus/ui";
import type { AgentSilence, AgentSilenceMode } from "@/lib/backend-models";
import { settleAction } from "@/lib/settle-action";

import { setAgentSilenceAction } from "./actions";
import { SILENCE_LABEL, SILENCE_MODES } from "./labels";

const DATE = new Intl.DateTimeFormat("es", { dateStyle: "medium", timeZone: "UTC" });

/** `operator:luis@…` → `luis@…`: the prefix is the API's, not the person's. */
const who = (setBy: string) => setBy.replace(/^operator:/, "");

/** What CE-001 asks before the mode is `on` in production (requisito 4.7). */
const EVALUATION_RULE =
  "En producción, solo se enciende si la evaluación (CE-001) supera su umbral con los modelos que clasifican allí. Si no, se queda en Observación.";

/**
 * Spec 102 (T043; requisitos 4.6 y 4.7; plan D4): Plataforma › Modelos, next to
 * the default model of the agents. The mode of the decision to stay silent
 * before a closing, for every business: `off` answers as before, `shadow`
 * decides and logs but answers, `on` stays silent. Only Auphere changes it, and
 * the partner never sees it (§V). Going to «Encendido» asks first, with the
 * evaluation it needs in production; going back is one click, because turning
 * it off is what fixes a silence where there should be an answer.
 *
 * `data: null` is a read that failed.
 */
export function AgentSilenceCard({ data }: { data: AgentSilence | null }) {
  const router = useRouter();
  const titleId = useId();
  const legendId = useId();
  const hintId = useId();
  const name = useId();
  // The operator's choice, with the read it was made against (mode and when it
  // was set). `router.refresh()` keeps this state: once another read arrives
  // (the save landed, «Reintentar» read it, another operator changed it, even
  // back to the mode of before), the choice is stale and the card shows the mode of now.
  const [choice, setChoice] = useState<{ from: string; mode: AgentSilenceMode } | null>(null);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);

  const header = (
    <CardHeader className="flex flex-col gap-1">
      <Eyebrow>Todos los negocios</Eyebrow>
      <CardTitle>
        <h2 id={titleId} className="text-balance">
          Callar ante un cierre
        </h2>
      </CardTitle>
      <CardDescription className="max-w-prose text-pretty">
        Si el agente deja sin respuesta un «gracias», un «ok» o un 👍 cuando no queda nada pendiente. Lo decide la
        misma llamada que clasifica el turno, y ante la duda responde.
      </CardDescription>
    </CardHeader>
  );

  if (data === null) {
    return (
      <section aria-labelledby={titleId}>
        <Card>
          {header}
          <CardContent>
            <Callout
              tone="danger"
              title="No se pudo leer el modo de callar"
              action={
                <Button size="sm" variant="outline" onClick={() => router.refresh()}>
                  Reintentar
                </Button>
              }
            >
              Los agentes siguen con el modo que tenían. Vuelve a intentarlo en un momento.
            </Callout>
          </CardContent>
        </Card>
      </section>
    );
  }

  const current = data.mode;
  const read = `${current}|${data.set_at ?? ""}`;
  const mode = choice && choice.from === read ? choice.mode : current;
  const label = SILENCE_LABEL[current] ?? current;
  const now = data.set_by
    ? `Ahora: ${label}, lo cambió ${who(data.set_by)}${data.set_at ? ` el ${DATE.format(new Date(data.set_at))}` : ""}.`
    : current === "off"
      ? `Ahora: ${label}, el modo por defecto. Nadie lo ha cambiado desde el panel.`
      : `Ahora: ${label}.`;

  /** The change; `null` when it was saved, else the failure in words. */
  async function apply(next: AgentSilenceMode): Promise<string | null> {
    const result = await settleAction(setAgentSilenceAction(next));
    if (!result.ok) return result.error;
    toast.success(`El modo de callar pasó a ${SILENCE_LABEL[next]}`);
    router.refresh();
    return null;
  }

  async function submit() {
    if (mode === current) return;
    setFailure(null);
    if (mode === "on") {
      setConfirmError(null);
      setConfirming(true);
      return;
    }
    setPending(true);
    try {
      setFailure(await apply(mode));
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-labelledby={titleId}>
      <Card>
        {header}
        <CardContent>
          <form
            className="flex min-w-0 flex-col gap-3"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            {/* `radiogroup` on the fieldset: one of three, and the legend still names it. */}
            <fieldset
              role="radiogroup"
              aria-labelledby={legendId}
              aria-describedby={hintId}
              disabled={pending}
              className="grid min-w-0 gap-2"
            >
              <legend id={legendId} className="mb-1 text-sm font-medium">
                Modo
              </legend>
              {SILENCE_MODES.map((o) => (
                <ModeOption
                  key={o.mode}
                  name={name}
                  option={o}
                  checked={mode === o.mode}
                  onSelect={(next) => setChoice({ from: read, mode: next })}
                />
              ))}
            </fieldset>
            <p id={hintId} className="text-xs text-pretty wrap-anywhere text-muted-foreground">
              {now} Vale para todos los negocios y solo lo cambia Auphere. Los agentes lo aplican en 5 minutos como
              mucho.
            </p>
            <Callout tone="info" title="Antes de encenderlo en producción">
              {EVALUATION_RULE}
            </Callout>
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              <Button type="submit" size="sm" disabled={mode === current || pending}>
                {pending ? "Guardando…" : "Guardar el modo"}
              </Button>
            </div>
            {failure ? (
              <p role="alert" className="text-sm text-pretty text-destructive">
                {failure}
              </p>
            ) : null}
          </form>
        </CardContent>
      </Card>
      <ConfirmDialog
        open={confirming}
        onOpenChange={(open) => {
          if (!open) {
            setConfirming(false);
            setConfirmError(null);
          }
        }}
        title="¿Encender la decisión de callar?"
        description={`Los agentes de todos los negocios dejarán sin respuesta los cierres sin nada pendiente, en 5 minutos como mucho. ${EVALUATION_RULE}`}
        confirmLabel="Encender"
        cancelLabel="Cancelar"
        error={confirmError ?? undefined}
        onConfirm={async () => {
          const error = await apply("on");
          if (error) {
            setConfirmError(error);
            return;
          }
          setConfirming(false);
        }}
      />
    </section>
  );
}

function ModeOption({
  name,
  option,
  checked,
  onSelect,
}: {
  name: string;
  option: (typeof SILENCE_MODES)[number];
  checked: boolean;
  onSelect: (mode: AgentSilenceMode) => void;
}) {
  const labelId = useId();
  const helpId = useId();
  return (
    <label className="flex min-h-6 min-w-0 cursor-pointer items-start gap-3 rounded-md border border-input p-3 text-sm transition-colors has-[:checked]:border-primary has-[:checked]:ring-1 has-[:checked]:ring-primary has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-70 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring motion-reduce:transition-none">
      <input
        type="radio"
        name={name}
        value={option.mode}
        checked={checked}
        onChange={() => onSelect(option.mode)}
        aria-labelledby={labelId}
        aria-describedby={helpId}
        className="mt-1 size-4 shrink-0 accent-primary"
      />
      <span className="grid min-w-0 gap-1">
        <span id={labelId} className="font-medium">
          {option.label}
        </span>
        <span id={helpId} className="text-xs text-pretty text-muted-foreground">
          {option.help}
        </span>
      </span>
    </label>
  );
}

/** The card while it is read, as tall as the real one. */
export function AgentSilenceSkeleton() {
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 pt-6" role="status" aria-label="Cargando el modo de callar">
        <Skeleton className="h-3 w-24" />
        <Skeleton className="h-5 w-2/5" />
        <Skeleton className="h-4 w-11/12" />
        <div className="flex flex-col gap-2">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
        <Skeleton className="h-4 w-4/5" />
        <Skeleton className="h-14 w-full" />
        <Skeleton className="h-8 w-32" />
      </CardContent>
    </Card>
  );
}

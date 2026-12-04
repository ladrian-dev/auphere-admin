import Link from "next/link";
import type { ReactNode } from "react";

import { Badge, Card, EmptyState, type ClockFormat } from "@nexus/ui";

import type { Schedule, SchedulePage, ScheduleState } from "@/lib/backend/schedules-types";

import { atTheBusiness, hhmmLabel } from "./when-model";

export type ListCopy = {
  filters: { everyAgent: string; all: string; active: string; paused: string; archived: string };
  columns: { routine: string; agent: string; when: string; next: string; runs: string; state: string };
  states: Record<ScheduleState, string>;
  reasons: Record<string, string>;
  when: { daily: (t: string) => string; weekly: (d: string, t: string) => string; monthly: (d: string, t: string) => string; once: (d: string, t: string) => string };
  days: string[];
  noMatch: string;
  empty: { title: string; body: string };
  toolsNote: string;
  never: string;
};

const FILTERS: (ScheduleState | "all")[] = ["all", "active", "paused", "archived"];

/**
 * La lista de rutinas de un cliente (spec 082, requisito 14).
 *
 * El estado y su motivo llegan ya resueltos por la API: son el **efectivo**, no
 * lo que guarda la fila. Una rutina cuyo agente está en pausa aparece en pausa
 * aquí sin que nadie la haya tocado, y vuelve sola cuando el agente vuelva.
 *
 * El motivo se enseña en la propia lista: tener que abrir una rutina para
 * saber por qué está parada es justo lo que hace que nadie lo mire.
 */
export function ScheduleList({
  refId,
  page,
  state,
  agent,
  agents,
  locale,
  newAction,
  copy,
}: {
  refId: string;
  page: SchedulePage;
  state: string;
  agent: string;
  agents: { id: string; name: string }[];
  locale: string;
  /** «Nueva rutina», o nada cuando quien mira solo puede leer. */
  newAction?: ReactNode;
  copy: ListCopy;
}) {
  const href = (next: Partial<{ state: string; agent: string }>) => {
    const params = new URLSearchParams({ client: refId });
    const chosen = next.state ?? state;
    const who = next.agent ?? agent;
    if (chosen && chosen !== "all") params.set("state", chosen);
    if (who) params.set("agent", who);
    return `/schedules?${params.toString()}`;
  };

  if (page.counts.all === 0) {
    // La salida de un vacío es la acción que lo llena. Quien solo lee no tiene
    // ninguna, y entonces es `readonly`: un botón apagado no es una salida.
    return (
      <EmptyState
        title={copy.empty.title}
        description={copy.empty.body}
        action={newAction}
        readonly={!newAction}
      />
    );
  }

  return (
    <section aria-labelledby="schedule-list">
      <h2 id="schedule-list" className="sr-only">
        {copy.columns.routine}
      </h2>
      <nav className="mb-4 flex flex-wrap gap-2" aria-label={copy.columns.state}>
        {FILTERS.map((option) => (
          <Link
            key={option}
            href={href({ state: option })}
            aria-current={state === option ? "page" : undefined}
            className="rounded-full border px-3 py-1 text-sm aria-[current]:bg-muted"
          >
            {copy.filters[option === "all" ? "all" : option]}
            <span className="ml-2 tabular-nums text-muted-foreground">
              {option === "all" ? page.counts.all : page.counts[option]}
            </span>
          </Link>
        ))}
        {/* Por agente: un cliente con varios agentes tiene rutinas de cada
            uno, y mirarlas todas juntas no dice de quién es cada cual. */}
        {agents.length > 1 ? (
          <span className="ml-auto flex flex-wrap gap-2">
            <Link
              href={href({ agent: "" })}
              aria-current={agent === "" ? "page" : undefined}
              className="rounded-full border px-3 py-1 text-sm aria-[current]:bg-muted"
            >
              {copy.filters.everyAgent}
            </Link>
            {agents.map((a) => (
              <Link
                key={a.id}
                href={href({ agent: a.id })}
                aria-current={agent === a.id ? "page" : undefined}
                className="rounded-full border px-3 py-1 text-sm aria-[current]:bg-muted"
              >
                {a.name}
              </Link>
            ))}
          </span>
        ) : null}
      </nav>

      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th scope="col" className="p-3">{copy.columns.routine}</th>
              <th scope="col" className="p-3">{copy.columns.agent}</th>
              <th scope="col" className="p-3">{copy.columns.when}</th>
              <th scope="col" className="p-3">{copy.columns.next}</th>
              <th scope="col" className="p-3">{copy.columns.runs}</th>
              <th scope="col" className="p-3">{copy.columns.state}</th>
            </tr>
          </thead>
          <tbody>
            {page.schedules.length === 0 ? (
              <tr>
                <td colSpan={6} className="p-6 text-center text-muted-foreground">
                  {copy.noMatch}
                </td>
              </tr>
            ) : (
              page.schedules.map((row) => (
                <Row
                  key={row.id}
                  row={row}
                  refId={refId}
                  timezone={page.timezone}
                  clock={page.clock}
                  locale={locale}
                  copy={copy}
                />
              ))
            )}
          </tbody>
        </table>
      </Card>

      {/* Decisión 9: se dice en pantalla, no solo en el alta. */}
      <p className="mt-4 text-sm text-muted-foreground">{copy.toolsNote}</p>
    </section>
  );
}

function Row({
  row,
  refId,
  timezone,
  clock,
  locale,
  copy,
}: {
  row: Schedule;
  refId: string;
  timezone: string;
  clock: ClockFormat;
  locale: string;
  copy: ListCopy;
}) {
  return (
    <tr className="border-t align-top">
      <td className="p-3">
        <Link href={`/schedules/${encodeURIComponent(row.id)}?client=${encodeURIComponent(refId)}`} className="font-medium underline-offset-2 hover:underline">
          {row.name}
        </Link>
        <span className="block max-w-[36ch] truncate text-muted-foreground">«{row.instruction}»</span>
      </td>
      <td className="p-3">{row.agent.name}</td>
      <td className="p-3">{whenText(row, copy, locale, clock)}</td>
      <td className="p-3 tabular-nums">
        {row.next_run_at ? atTheBusiness(row.next_run_at, timezone, locale, clock) : copy.never}
      </td>
      <td className="p-3 tabular-nums">{row.month.runs}</td>
      <td className="p-3">
        <Badge variant={row.state === "active" ? "default" : "secondary"}>{copy.states[row.state]}</Badge>
        {row.pause_reason ? (
          <span className="block text-xs text-muted-foreground">
            {copy.reasons[row.pause_reason] ?? row.pause_reason}
          </span>
        ) : null}
      </td>
    </tr>
  );
}

/** El cuándo, en una línea y con sus palabras. Los días llegan con **lunes 0**,
 *  que es como los cuenta la API; JavaScript cuenta desde el domingo, y esa es
 *  exactamente la resta que pone un informe un día antes. */
function whenText(row: Schedule, copy: ListCopy, locale: string, clock: ClockFormat): string {
  const { cadence, local_time, weekdays, day_of_month: day, run_date: date } = row.when;
  // Spec 091 (1.4): la hora de la rutina, en el formato del negocio.
  const time = hhmmLabel(local_time, locale, clock);
  if (cadence === "daily") return copy.when.daily(time);
  if (cadence === "weekly") {
    const days = (weekdays ?? []).map((i) => copy.days[i] ?? String(i)).join(", ");
    return copy.when.weekly(days, time);
  }
  if (cadence === "monthly") return copy.when.monthly(String(day ?? ""), time);
  return copy.when.once(date ?? "", time);
}

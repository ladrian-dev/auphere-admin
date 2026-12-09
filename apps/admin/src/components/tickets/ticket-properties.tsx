"use client";

import { Eye, EyeOff, Lock, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";

import { Button, ConfirmDialog, Input, Label, NativeSelect } from "@nexus/ui";

import { patchTicketAction } from "@/app/(dashboard)/tickets/actions";
import type { AdminTicketDetail, AdminTicketOperator, AdminTicketPatch, TicketPriority, TicketStatus } from "@/lib/backend";
import {
  LABEL_MAX,
  LABELS_MAX,
  PRIORITY_WORD,
  TICKET_PRIORITIES,
  dueDate,
  initials,
  isFinalStatus,
  slaLine,
  statusWord,
} from "@/lib/tickets";
import { settleAction } from "@/lib/settle-action";

import { PriorityBars, TicketStatus as StatusPill } from "./ticket-bits";

type Props = {
  ticket: AdminTicketDetail;
  /** `null`: the team could not be read; the assignee is read-only. */
  operators: AdminTicketOperator[] | null;
  canOperate: boolean;
  now: number;
};

type Values = {
  status: TicketStatus;
  priority: TicketPriority;
  assignee: string;
  labels: string[];
  dueOn: string;
};

/**
 * Spec 087 (T037; requisitos 8.4, 5.2, 9.4, 7.5) — the side panel: status,
 * priority, person, labels, due date, the SLA line, the link of a shipped idea
 * and the visibility. Each control saves on its own; a refusal puts the old
 * value back and says why. A viewer reads the same values as text.
 */
export function TicketProperties({ ticket, operators, canOperate, now }: Props) {
  const router = useRouter();
  const id = useId();
  const server: Values = {
    status: ticket.status,
    priority: ticket.priority,
    assignee: ticket.assignee?.id ?? "",
    labels: ticket.labels,
    dueOn: ticket.due_on ?? "",
  };
  const [values, setValues] = useState<Values>(server);
  // After a refresh (a partner's reply, a colleague's change) the controls show
  // what the API says, without remounting them.
  const [seen, setSeen] = useState(() => JSON.stringify(server));
  const current = JSON.stringify(server);
  if (seen !== current) {
    setSeen(current);
    setValues(server);
  }
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function save(next: Partial<Values>, changes: AdminTicketPatch) {
    const before = values;
    setValues({ ...values, ...next });
    setError(null);
    setPending(true);
    try {
      const result = await settleAction(patchTicketAction(ticket.ticket_ref, changes));
      if (!result.ok) {
        setValues(before);
        setError(result.error);
        return;
      }
      router.refresh();
    } finally {
      setPending(false);
    }
  }

  const final = isFinalStatus(values.status);
  const statusOptions = ticket.statuses.includes(values.status) ? ticket.statuses : [values.status, ...ticket.statuses];
  const assigneeName = ticket.assignee?.name ?? null;
  const people = operators
    ? ticket.assignee && !operators.some((o) => o.id === ticket.assignee!.id)
      ? [{ id: ticket.assignee.id, name: ticket.assignee.name, email: "" }, ...operators]
      : operators
    : null;
  const shippedIdea = ticket.kind === "idea" && values.status === "shipped";

  return (
    <aside aria-label="Propiedades" aria-busy={pending || undefined} className="flex min-w-0 flex-col gap-4 rounded-md border border-border bg-card p-4">
      <h2 className="text-sm font-semibold">Propiedades</h2>
      <dl className="flex min-w-0 flex-col gap-3 text-sm">
        <Row term="Estado" htmlFor={canOperate ? `${id}-status` : undefined}>
          {canOperate ? (
            <div className="flex min-w-0 flex-col gap-1">
              <NativeSelect
                id={`${id}-status`}
                size="sm"
                value={values.status}
                disabled={final}
                aria-describedby={final ? `${id}-status-hint` : undefined}
                onChange={(e) => void save({ status: e.target.value as TicketStatus }, { status: e.target.value as TicketStatus })}
                wrapperClassName="w-full"
              >
                {statusOptions.map((s) => (
                  <option key={s} value={s} disabled={!ticket.statuses.includes(s)}>
                    {statusWord(ticket.kind, s)}
                  </option>
                ))}
              </NativeSelect>
              {final ? (
                <p id={`${id}-status-hint`} className="text-xs text-pretty text-muted-foreground">
                  Es un estado final: el ticket ya no cambia.
                </p>
              ) : null}
            </div>
          ) : (
            <StatusPill kind={ticket.kind} status={values.status} />
          )}
        </Row>

        <Row term="Prioridad" htmlFor={canOperate ? `${id}-priority` : undefined}>
          {canOperate ? (
            <div className="flex min-w-0 items-center gap-2">
              <PriorityBars priority={values.priority} />
              <NativeSelect
                id={`${id}-priority`}
                size="sm"
                value={values.priority}
                onChange={(e) => void save({ priority: e.target.value as TicketPriority }, { priority: e.target.value as TicketPriority })}
                wrapperClassName="w-full"
              >
                {TICKET_PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_WORD[p]}
                  </option>
                ))}
              </NativeSelect>
            </div>
          ) : (
            <span className="inline-flex items-center gap-2">
              <PriorityBars priority={values.priority} />
              <span>{PRIORITY_WORD[values.priority]}</span>
            </span>
          )}
        </Row>

        <Row term="Asignado" htmlFor={canOperate && people ? `${id}-assignee` : undefined}>
          {canOperate && people ? (
            <NativeSelect
              id={`${id}-assignee`}
              size="sm"
              value={values.assignee}
              onChange={(e) => void save({ assignee: e.target.value }, { assignee_operator_id: e.target.value || null })}
              wrapperClassName="w-full"
            >
              <option value="">Sin asignar</option>
              {people.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </NativeSelect>
          ) : (
            <div className="flex min-w-0 flex-col gap-1">
              <PersonText name={assigneeName} />
              {canOperate ? (
                <p className="text-xs text-pretty text-muted-foreground">No se pudo leer el equipo: ahora no se puede reasignar.</p>
              ) : null}
            </div>
          )}
        </Row>

        <Row term="Etiquetas">
          <Labels
            labels={values.labels}
            editable={canOperate}
            inputId={`${id}-label`}
            onChange={(labels) => void save({ labels }, { labels })}
            onInvalid={setError}
          />
        </Row>

        <Row term="Fecha límite" htmlFor={canOperate ? `${id}-due` : undefined}>
          {canOperate ? (
            <div className="flex min-w-0 items-center gap-2">
              <Input
                id={`${id}-due`}
                type="date"
                value={values.dueOn}
                onChange={(e) => void save({ dueOn: e.target.value }, { due_on: e.target.value || null })}
                className="h-8"
              />
              {values.dueOn ? (
                <Button type="button" variant="ghost" size="icon-sm" aria-label="Quitar la fecha límite" onClick={() => void save({ dueOn: "" }, { due_on: null })}>
                  <X aria-hidden="true" />
                </Button>
              ) : null}
            </div>
          ) : (
            <span>{values.dueOn ? dueDate(values.dueOn) : "Sin fecha"}</span>
          )}
        </Row>

        <Row term="SLA">
          <span className="text-pretty">{slaLine(ticket, now)}</span>
        </Row>

        <Row term="Visibilidad">
          <Visibility ticket={ticket} canOperate={canOperate} onShow={() => save({}, { partner_visible: true })} />
        </Row>
      </dl>

      {shippedIdea ? <ShippedLink ticketRef={ticket.ticket_ref} initial={ticket.shipped_url} canOperate={canOperate} /> : null}

      {error ? (
        <p role="alert" className="text-sm text-pretty text-destructive">
          {error}
        </p>
      ) : null}
    </aside>
  );
}

function Row({ term, htmlFor, children }: { term: string; htmlFor?: string; children: React.ReactNode }) {
  return (
    <div className="grid min-w-0 grid-cols-[6rem_minmax(0,1fr)] items-start gap-3">
      <dt className="pt-1 text-muted-foreground">{htmlFor ? <Label htmlFor={htmlFor} className="font-normal text-muted-foreground">{term}</Label> : term}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

function PersonText({ name }: { name: string | null }) {
  if (!name) {
    return (
      <span className="inline-flex items-center gap-2 text-muted-foreground">
        <span aria-hidden="true" className="inline-block size-6 rounded-full border border-dashed border-muted-foreground" />
        Sin asignar
      </span>
    );
  }
  return (
    <span className="inline-flex min-w-0 items-center gap-2">
      <span aria-hidden="true" className="inline-grid size-6 shrink-0 place-items-center rounded-full bg-secondary text-xs font-medium">
        {initials(name)}
      </span>
      <span className="min-w-0 truncate">{name}</span>
    </span>
  );
}

function Labels({
  labels,
  editable,
  inputId,
  onChange,
  onInvalid,
}: {
  labels: string[];
  editable: boolean;
  inputId: string;
  onChange: (labels: string[]) => void;
  onInvalid: (message: string) => void;
}) {
  const [draft, setDraft] = useState("");
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {labels.length > 0 ? (
        <ul className="flex min-w-0 flex-wrap gap-1" aria-label="Etiquetas">
          {labels.map((label) => (
            <li key={label} className="inline-flex h-6 max-w-full min-w-0 items-center gap-1 rounded-full bg-secondary pl-2 text-xs font-medium text-secondary-foreground">
              <span className={editable ? "min-w-0 truncate" : "min-w-0 truncate pr-2"}>{label}</span>
              {editable ? (
                <button
                  type="button"
                  aria-label={`Quitar la etiqueta ${label}`}
                  onClick={() => onChange(labels.filter((l) => l !== label))}
                  className="inline-grid size-6 shrink-0 place-items-center rounded-full outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <X aria-hidden="true" className="size-3" />
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : editable ? null : (
        <span className="text-muted-foreground">Sin etiquetas</span>
      )}
      {editable ? (
        <Input
          id={inputId}
          aria-label="Añadir etiqueta"
          placeholder="Añadir y pulsar Intro"
          value={draft}
          maxLength={LABEL_MAX}
          className="h-8"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            const label = draft.trim().toLowerCase();
            if (!label) return;
            if (labels.includes(label)) {
              setDraft("");
              return;
            }
            if (labels.length >= LABELS_MAX) {
              onInvalid(`Hasta ${LABELS_MAX} etiquetas por ticket.`);
              return;
            }
            setDraft("");
            onChange([...labels, label]);
          }}
        />
      ) : null}
    </div>
  );
}

function Visibility({ ticket, canOperate, onShow }: { ticket: AdminTicketDetail; canOperate: boolean; onShow: () => Promise<void> }) {
  const [confirming, setConfirming] = useState(false);
  if (!ticket.partner) {
    return (
      <span className="inline-flex items-center gap-1 text-muted-foreground">
        <Lock aria-hidden="true" className="size-4 shrink-0" />
        Interno · solo equipo
      </span>
    );
  }
  if (ticket.partner_visible) {
    return (
      <span className="inline-flex items-center gap-1">
        <Eye aria-hidden="true" className="size-4 shrink-0" />
        Lo ve el partner
      </span>
    );
  }
  const name = ticket.partner.name;
  return (
    <div className="flex min-w-0 flex-col items-start gap-2">
      <span className="inline-flex items-center gap-1 text-muted-foreground">
        <EyeOff aria-hidden="true" className="size-4 shrink-0" />
        Oculto a {name}
      </span>
      {canOperate ? (
        <>
          <Button type="button" variant="outline" size="sm" onClick={() => setConfirming(true)}>
            Mostrar al partner
          </Button>
          <ConfirmDialog
            open={confirming}
            onOpenChange={setConfirming}
            title={`¿Mostrar ${ticket.ticket_ref} a ${name}?`}
            description={`${name} verá el título y la descripción de este ticket en su consola, y le llegará un aviso. Las notas internas siguen siendo del equipo. Un ticket visible ya no se puede volver a ocultar.`}
            confirmLabel="Mostrar al partner"
            cancelLabel="Cancelar"
            onConfirm={async () => {
              await onShow();
              setConfirming(false);
            }}
          />
        </>
      ) : null}
    </div>
  );
}

function ShippedLink({ ticketRef, initial, canOperate }: { ticketRef: string; initial: string | null; canOperate: boolean }) {
  const router = useRouter();
  const id = useId();
  const [value, setValue] = useState(initial ?? "");
  const [seen, setSeen] = useState(initial);
  if (seen !== initial) {
    setSeen(initial);
    setValue(initial ?? "");
  }
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!canOperate) {
    return initial ? (
      <p className="min-w-0 text-sm break-words">
        Enlace a la novedad:{" "}
        <a href={initial} target="_blank" rel="noopener noreferrer" className="text-primary-text underline underline-offset-4">
          {initial}
        </a>
      </p>
    ) : null;
  }

  async function submit() {
    const url = value.trim();
    setError(null);
    if (url && !url.startsWith("https://")) {
      setError("Tiene que empezar por https://");
      return;
    }
    setBusy(true);
    try {
      const result = await settleAction(patchTicketAction(ticketRef, { shipped_url: url || null }));
      if (!result.ok) setError(result.error);
      else router.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      noValidate
      className="flex min-w-0 flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <Label htmlFor={`${id}-url`}>Enlace a la novedad</Label>
      <Input
        id={`${id}-url`}
        type="url"
        inputMode="url"
        placeholder="https://"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-url-error` : undefined}
      />
      {error ? (
        <p id={`${id}-url-error`} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      ) : null}
      <Button type="submit" variant="outline" size="sm" loading={busy} className="self-start">
        Guardar enlace
      </Button>
    </form>
  );
}

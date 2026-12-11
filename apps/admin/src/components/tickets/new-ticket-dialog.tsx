"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState } from "react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Field,
  Input,
  NativeSelect,
  Switch,
  Textarea,
  cn,
} from "@nexus/ui";

import { createTicketAction } from "@/app/(dashboard)/tickets/actions";
import type { AdminTicketCreate, AdminTicketOperator, TicketKind } from "@/lib/backend";
import { BODY_MAX, KIND_WORD, TICKET_KINDS, TITLE_MAX } from "@/lib/tickets";
import { settleAction } from "@/lib/settle-action";

type Props = {
  partners: { id: string; name: string }[] | null;
  operators: AdminTicketOperator[] | null;
};

type Errors = { title?: string; body?: string };

/**
 * Spec 087 (T058; requisitos 9.1–9.5, maqueta J) — «Nuevo ticket» from the
 * panel. Without a partner it is an internal task the console never sees; with
 * one it can be shown in that partner's console, after saying what they will
 * read. A task (Tarea) exists only here.
 */
export function NewTicketDialog({ partners, operators }: Props) {
  const router = useRouter();
  const id = useId();
  const titleRef = useRef<HTMLInputElement>(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<TicketKind>("task");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [partnerId, setPartnerId] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [dueOn, setDueOn] = useState("");
  const [visible, setVisible] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const partnerName = partners?.find((p) => p.id === partnerId)?.name ?? "";

  function reset() {
    setKind("task");
    setTitle("");
    setBody("");
    setPartnerId("");
    setAssigneeId("");
    setDueOn("");
    setVisible(false);
    setErrors({});
    setFailure(null);
  }

  async function submit() {
    const next: Errors = {};
    if (!title.trim()) next.title = "Escribe un título corto";
    if (!body.trim()) next.body = "Escribe qué hay que hacer o qué pasa";
    setErrors(next);
    if (next.title) return titleRef.current?.focus();
    if (next.body) return bodyRef.current?.focus();
    const input: AdminTicketCreate = { kind, title: title.trim(), body: body.trim(), partner_visible: Boolean(partnerId) && visible };
    if (partnerId) input.partner_id = partnerId;
    if (assigneeId) input.assignee_operator_id = assigneeId;
    if (dueOn) input.due_on = dueOn;
    setBusy(true);
    setFailure(null);
    try {
      const result = await settleAction(createTicketAction(input));
      if (!result.ok) {
        setFailure(result.error);
        return;
      }
      setOpen(false);
      reset();
      router.push(`/tickets/${result.data.ticket_ref}`);
    } finally {
      setBusy(false);
    }
  }

  const switchLabel = `${id}-visible-label`;
  const switchHint = `${id}-visible-hint`;
  const kindLabel = `${id}-kind`;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <Button>
            <Plus aria-hidden="true" />
            Nuevo ticket
          </Button>
        }
      />
      <DialogContent className="max-h-svh overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Nuevo ticket</DialogTitle>
          <DialogDescription>Sin partner es una tarea interna. Con partner puedes abrirlo en su nombre.</DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="flex min-w-0 flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <Field label="Título" error={errors.title} required>
            {(a11y) => (
              <Input {...a11y} ref={titleRef} value={title} maxLength={TITLE_MAX} onChange={(e) => setTitle(e.target.value)} autoComplete="off" />
            )}
          </Field>

          <div className="flex min-w-0 flex-col gap-2">
            <span id={kindLabel} className="text-sm font-medium">
              Tipo
            </span>
            <div role="radiogroup" aria-labelledby={kindLabel} className="flex flex-wrap gap-2">
              {TICKET_KINDS.map((k) => (
                <label
                  key={k}
                  className={cn(
                    "inline-flex h-8 cursor-pointer items-center rounded-full border border-border px-3 text-sm",
                    "has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground",
                    "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring",
                  )}
                >
                  <input type="radio" name={`${id}-kind`} value={k} checked={kind === k} onChange={() => setKind(k)} className="sr-only" />
                  {KIND_WORD[k]}
                </label>
              ))}
            </div>
          </div>

          <div className="grid min-w-0 gap-4 sm:grid-cols-2">
            <Field
              label="Partner"
              optionalLabel="(opcional)"
              hint={partners ? undefined : "No se pudo leer la lista de partners: el ticket será interno."}
            >
              {(a11y) => (
                <NativeSelect
                  {...a11y}
                  value={partnerId}
                  onChange={(e) => {
                    setPartnerId(e.target.value);
                    if (!e.target.value) setVisible(false);
                  }}
                  wrapperClassName="w-full"
                >
                  <option value="">Ninguno · solo equipo</option>
                  {(partners ?? []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
            <Field label="Asignar a" hint={operators ? undefined : "No se pudo leer el equipo: quedará sin asignar."}>
              {(a11y) => (
                <NativeSelect {...a11y} value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)} wrapperClassName="w-full">
                  <option value="">Sin asignar</option>
                  {(operators ?? []).map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
          </div>

          <Field label="Descripción" error={errors.body} required>
            {(a11y) => (
              <Textarea {...a11y} ref={bodyRef} value={body} maxLength={BODY_MAX} rows={4} onChange={(e) => setBody(e.target.value)} />
            )}
          </Field>

          <Field label="Fecha límite" optionalLabel="(opcional)">
            {(a11y) => <Input {...a11y} type="date" value={dueOn} onChange={(e) => setDueOn(e.target.value)} className="w-48" />}
          </Field>

          <div className="flex min-w-0 flex-col gap-2">
            <div className="flex items-center gap-3">
              <Switch
                checked={visible}
                disabled={!partnerId}
                onCheckedChange={(next) => setVisible(Boolean(next) && Boolean(partnerId))}
                aria-labelledby={switchLabel}
                aria-describedby={switchHint}
              />
              <span id={switchLabel} className={cn("text-sm", !partnerId && "text-muted-foreground")}>
                El partner lo ve en su consola
              </span>
            </div>
            <div id={switchHint} aria-live="polite">
              {!partnerId ? (
                <p className="text-xs text-pretty text-muted-foreground">Elige un partner para poder mostrárselo.</p>
              ) : visible ? (
                <p className="rounded-md border border-status-warning-border bg-status-warning-bg px-3 py-2 text-sm text-pretty">
                  {partnerName} verá el título y la descripción en su consola, y le llegará un aviso. Un ticket visible ya no se puede ocultar.
                </p>
              ) : (
                <p className="text-xs text-pretty text-muted-foreground">Apagado, es un ticket interno sobre {partnerName} que su consola no ve.</p>
              )}
            </div>
          </div>

          {failure ? (
            <p role="alert" className="text-sm text-pretty text-destructive">
              {failure}
            </p>
          ) : null}

          <DialogFooter className="mt-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              Cancelar
            </Button>
            <Button type="submit" loading={busy}>
              Crear ticket
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

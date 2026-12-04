"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState, useTransition } from "react";

import { Button, Input, Label, NativeSelect } from "@nexus/ui";

import type { AdminTicketFilters, AdminTicketOperator } from "@/lib/backend";
import { PRIORITY_WORD, TICKET_PRIORITIES, hasFilters, inboxHref } from "@/lib/tickets";

type Props = {
  filters: AdminTicketFilters;
  /** `null`: the list could not be read; the filter is left out. */
  partners: { id: string; name: string }[] | null;
  operators: AdminTicketOperator[] | null;
};

type Values = { q: string; partner_id: string; priority: string; assignee: string; label: string };

const valuesOf = (f: AdminTicketFilters): Values => ({
  q: f.q ?? "",
  partner_id: f.partner_id ?? "",
  priority: f.priority ?? "",
  assignee: f.assignee ?? "",
  label: f.label ?? "",
});

/**
 * Spec 087 (6.2) — partner, priority, person and label, plus the search, all in
 * the address so a view can be shared and reloaded. A list applies at once; the
 * search and the label go in with Enter. The controls stay mounted across the
 * navigation (focus stays where it was) and follow the address when it changes.
 */
export function TicketFilters({ filters, partners, operators }: Props) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const id = useId();
  const [values, setValues] = useState<Values>(() => valuesOf(filters));
  const [seen, setSeen] = useState(() => JSON.stringify(filters));
  const current = JSON.stringify(filters);
  if (seen !== current) {
    // The address changed (a view link, «Quitar filtros», back): show it.
    setSeen(current);
    setValues(valuesOf(filters));
  }

  function go(next: Values) {
    setValues(next);
    const label = next.label.trim().toLowerCase();
    const q = next.q.trim();
    startTransition(() =>
      router.replace(
        inboxHref(filters, {
          partner_id: next.partner_id || undefined,
          priority: next.priority || undefined,
          assignee: next.assignee || undefined,
          label: label || undefined,
          q: q || undefined,
        }),
      ),
    );
  }

  const choose = (field: keyof Values) => (e: React.ChangeEvent<HTMLSelectElement>) => go({ ...values, [field]: e.target.value });

  return (
    <form
      role="search"
      aria-label="Filtrar tickets"
      aria-busy={pending || undefined}
      className="flex min-w-0 flex-wrap items-end gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        go(values);
      }}
    >
      <div className="flex min-w-0 flex-1 basis-64 flex-col gap-2">
        <Label htmlFor={`${id}-q`}>Buscar</Label>
        <Input
          id={`${id}-q`}
          type="search"
          value={values.q}
          onChange={(e) => setValues({ ...values, q: e.target.value })}
          placeholder="Título, partner o AU-…"
          maxLength={120}
        />
      </div>
      {partners ? (
        <div className="flex min-w-0 flex-col gap-2">
          <Label htmlFor={`${id}-partner`}>Partner</Label>
          <NativeSelect id={`${id}-partner`} value={values.partner_id} onChange={choose("partner_id")} wrapperClassName="max-w-56">
            <option value="">Todos</option>
            {partners.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </NativeSelect>
        </div>
      ) : null}
      <div className="flex min-w-0 flex-col gap-2">
        <Label htmlFor={`${id}-priority`}>Prioridad</Label>
        <NativeSelect id={`${id}-priority`} value={values.priority} onChange={choose("priority")}>
          <option value="">Todas</option>
          {[...TICKET_PRIORITIES].reverse().map((p) => (
            <option key={p} value={p}>
              {PRIORITY_WORD[p]}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-2">
        <Label htmlFor={`${id}-assignee`}>Asignado</Label>
        <NativeSelect id={`${id}-assignee`} value={values.assignee} onChange={choose("assignee")} wrapperClassName="max-w-56">
          <option value="">Cualquiera</option>
          <option value="none">Sin asignar</option>
          {(operators ?? []).map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-2">
        <Label htmlFor={`${id}-label`}>Etiqueta</Label>
        <Input
          id={`${id}-label`}
          value={values.label}
          onChange={(e) => setValues({ ...values, label: e.target.value })}
          maxLength={32}
          className="w-40"
        />
      </div>
      <Button type="submit" variant="outline">
        <Search aria-hidden="true" />
        Aplicar
      </Button>
      {hasFilters(filters) ? (
        <Button type="button" variant="ghost" onClick={() => go({ q: "", partner_id: "", priority: "", assignee: "", label: "" })}>
          Quitar filtros
        </Button>
      ) : null}
    </form>
  );
}

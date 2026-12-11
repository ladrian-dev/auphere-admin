"use client";

import { Archive, ChevronRight, Pencil, Plus } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  Field,
  Input,
  NativeSelect,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Textarea,
  cn,
} from "@nexus/ui";

import {
  archiveServiceAction,
  createServiceAction,
  duplicateServiceAction,
  setServiceAgentsAction,
  updateServiceAction,
} from "@/app/(console)/clients/[ref]/business/actions";
import { currencyOptions, displayName } from "@/components/clients/client-modal-model";
import { RowActions, type RowAction } from "@/components/row-actions";
import { foldsIntoMenu } from "@/components/row-actions-rule";
import { useLocale, useT } from "@/i18n/client";
import type { MessageKey } from "@/i18n/messages";
import { amountInput, parseAmount } from "@/lib/amount";
import type { Price, SectionState, Service, ServiceBody, Services, ServiceWarning } from "@/lib/backend/business-sections";
import { CATEGORY_MAX, NAME_MAX } from "@/lib/business-rules";
import { settleAction } from "@/lib/settle-action";

import { matchesText } from "./business-search";
import { ConflictNotice, SectionFrame, problemOf, useReportState, type Result } from "./section-frame";
import { DURATIONS, byCategory, categoriesOf, openGroupsByDefault, priceText, unusedColumns } from "./services-model";

type Act<B> = (body: B) => Promise<Result<Services>>;
export type ServicesActions = {
  create: Act<{ ref: string; revision: number; body: ServiceBody }>;
  update: Act<{ ref: string; revision: number; id: string; body: ServiceBody }>;
  archive: Act<{ ref: string; revision: number; id: string }>;
  /** Spec 047 (T168): la consola lite no duplica ni elige quién lo ofrece; sin ellas, no se pintan. */
  duplicate?: Act<{ ref: string; revision: number; id: string }>;
  setAgents?: Act<{ ref: string; revision: number; id: string; body: { mode: "all_agents" | "list"; agent_ids: string[] } }>;
};

const SERVER_ACTIONS: ServicesActions = {
  create: (b) => settleAction(createServiceAction(b)),
  update: (b) => settleAction(updateServiceAction(b)),
  archive: (b) => settleAction(archiveServiceAction(b)),
  duplicate: (b) => settleAction(duplicateServiceAction(b)),
  setAgents: (b) => settleAction(setServiceAgentsAction(b)),
};

const FORM_ERRORS = new Set([
  "duration_required",
  // Spec 056 (5.2, 5.4): los códigos de las reglas compartidas con Reservas.
  "bad_duration",
  "amount_too_large",
  "name_too_long",
  "rename_not_allowed",
  "price_amount_required",
  "price_invalid",
  "name_required",
  "agents_required",
  "price_currency_required",
  "category_too_long",
  // Spec 097 (3.3): alguien de la lista ya no está en el equipo (archivado u otro cliente).
  "unknown_staff",
]);

/** Spec 097 (3.2): los avisos de Reservas, con las palabras de la consola del cliente. */
const WARNING_TEXT: Record<ServiceWarning, MessageKey> = {
  no_staff: "reservas.svc.warning.noStaff",
  does_not_fit: "reservas.svc.warning.doesNotFit",
};

/** Una persona del equipo de Reservas, para «Quién lo hace». */
export type TeamMember = { id: string; name: string };

/**
 * «Servicios» de Negocio (spec 047, T060; requisito 11, historia 6): reservable
 * o no (con su duración), el precio con los decimales de su moneda, «Lo usan»,
 * quién lo ofrece, duplicar y archivar («Eliminar» archiva: las reservas pasadas
 * conservan el nombre).
 */
export function ServicesSection({
  refId,
  services: initial,
  canWrite,
  actions = SERVER_ACTIONS,
  renameable = true,
  confirmable = false,
  onStateChange,
  onPriceCurrencyChange,
  categorizable = true,
  query = "",
  team = null,
}: {
  refId: string;
  services: Services;
  canWrite: boolean;
  actions?: ServicesActions;
  /** Spec 047 (T168): en la consola lite el nombre de un servicio que ya existe no se cambia. */
  renameable?: boolean;
  /** «Es correcto» de lo leído de la web: solo en la consola del partner. */
  confirmable?: boolean;
  onStateChange?: (state: SectionState) => void;
  /** Spec 055: se eligió aquí la moneda del negocio. */
  onPriceCurrencyChange?: () => void;
  /** Spec 055: la consola lite enseña los grupos pero no edita la categoría. */
  categorizable?: boolean;
  /** Spec 073 (4.1): lo buscado arriba de Negocio. */
  query?: string;
  /**
   * Spec 097 (3.1): el equipo de Reservas, si el cliente lo tiene encendido en
   * modo servicios. Con él, el editor pregunta «Quién lo hace»; sin él (`null`),
   * Reservas está apagado o en modo mesas y no se pregunta.
   */
  team?: readonly TeamMember[] | null;
}) {
  const t = useT();
  const locale = useLocale();
  const [services, setServices] = React.useState(initial);
  const [editing, setEditing] = React.useState<Service | "new" | null>(null);
  const [choosing, setChoosing] = React.useState<Service | null>(null);
  // Spec 056 (12.1): archivar pide confirmación, como en Reservas.
  const [archiving, setArchiving] = React.useState<Service | null>(null);
  const [conflict, setConflict] = React.useState(false);
  const [pending, startTransition] = React.useTransition();
  useReportState(services.state, onStateChange);
  const confirm = confirmable
    ? { refId, section: "services" as const, onConfirmed: () => setServices((prev) => ({ ...prev, state: "complete" as const })) }
    : undefined;
  const live = services.items.filter((s) => !s.archived);
  // Spec 073 (4.1): lo buscado filtra; los grupos con resultados se abren.
  const searching = query.trim() !== "";
  const matched = searching ? live.filter((s) => matchesText(query, s.name, s.description, s.category)) : live;
  const groups = byCategory(matched, locale);
  const grouped = byCategory(live, locale).some((g) => g.category !== null);
  // Spec 073 (4.2): con más de 12, plegados salvo el primero.
  const [open, setOpen] = React.useState(() => openGroupsByDefault(byCategory(live, locale)));
  const isOpen = (category: string | null) => searching || !grouped || open.has(category);
  const toggle = (category: string | null) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });
  // Spec 073 (4.3): lo que es igual en todos se dice una vez, sin su columna.
  const same = unusedColumns(live);
  const columns = 1 + (same.booking ? 0 : 1) + (same.price ? 0 : 1) + (same.agent ? 0 : 1) + (canWrite ? 1 : 0);

  // Spec 056 (13.1): el dinero con el formato del idioma de la persona (`lib/amount.ts`).
  const price = (s: Service) =>
    priceText(s.price, s.currency, locale, { free: t("business.services.price.free"), none: t("business.services.price.none") });

  async function apply(res: Result<Services>, okMessage: MessageKey): Promise<string | null> {
    if (res.ok) {
      if (res.data.currency !== services.currency) onPriceCurrencyChange?.();
      setServices(res.data);
      setConflict(false);
      toast.success(t(okMessage));
      return null;
    }
    const code = problemOf(res);
    if (code === "conflict") {
      setConflict(true);
      return "conflict";
    }
    return FORM_ERRORS.has(code) ? code : "generic";
  }

  function run(work: () => Promise<Result<Services>>, okMessage: MessageKey) {
    startTransition(async () => {
      const problem = await apply(await work(), okMessage);
      if (problem && problem !== "conflict") toast.error(t("business.section.error.generic"));
    });
  }

  const archive = (s: Service) => setArchiving(s);
  const duplicate = actions.duplicate;
  // La regla de los tres puntos: el partner tiene cuatro acciones por fila
  // (editar, quién lo ofrece, duplicar y archivar) y van tras «⋯»; la lite, dos.
  const menu = foldsIntoMenu(2 + (actions.setAgents ? 1 : 0) + (duplicate ? 1 : 0));
  const rowActions = (s: Service): RowAction[] => [
    { label: t("business.services.menu.edit"), onSelect: () => setEditing(s), primary: true },
    ...(actions.setAgents ? [{ label: t("business.services.menu.who"), onSelect: () => setChoosing(s) }] : []),
    ...(duplicate
      ? [
          {
            label: t("business.services.menu.duplicate"),
            disabled: pending,
            onSelect: () => run(() => duplicate({ ref: refId, revision: services.revision, id: s.id }), "business.services.duplicated"),
          },
        ]
      : []),
    { label: t("business.services.menu.archive"), disabled: pending, onSelect: () => archive(s) },
  ];

  return (
    <SectionFrame
      id="business-services"
      title={t("business.services.title")}
      state={services.state}
      canWrite={canWrite}
      confirm={confirm}
      action={
        <Button type="button" size="sm" variant="outline" onClick={() => setEditing("new")}>
          <Plus aria-hidden="true" />
          {t("business.services.add")}
        </Button>
      }
    >
      <div className="grid min-w-0 gap-4">
        {conflict ? <ConflictNotice /> : null}
        {live.length > 0 && (same.price || same.booking || same.agent) ? (
          <ul aria-label={t("business.services.same.label")} className="grid min-w-0 gap-1 text-sm text-pretty text-muted-foreground" data-slot="services-same">
            {same.price ? (
              <li className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                <span>{t("business.services.same.price", { n: live.length })}</span>
                {canWrite ? (
                  <Button type="button" size="sm" variant="link" className="h-auto px-0" onClick={() => setEditing(live[0]!)}>
                    {t("business.services.same.price.fix")}
                  </Button>
                ) : null}
              </li>
            ) : null}
            {same.booking ? <li>{t("business.services.same.booking")}</li> : null}
            {same.agent ? <li>{t("business.services.same.agent", { agent: same.agent })}</li> : null}
          </ul>
        ) : null}
        {live.length === 0 ? (
          <EmptyState title={t("business.services.empty")} readonly />
        ) : matched.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("business.services.search.none", { q: query.trim() })}</p>
        ) : (
          <div className="min-w-0 overflow-x-auto" data-scroll-x>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("business.services.columns.service")}</TableHead>
                  {same.booking ? null : <TableHead>{t("business.services.columns.booking")}</TableHead>}
                  {same.price ? null : <TableHead>{t("business.services.price")}</TableHead>}
                  {same.agent ? null : <TableHead>{t("business.services.used_by")}</TableHead>}
                  {canWrite ? <TableHead className="text-right">{t("business.services.columns.actions")}</TableHead> : null}
                </TableRow>
              </TableHeader>
              <TableBody>
                {groups.map((group) => (
                  <React.Fragment key={group.category ?? ""}>
                    {grouped ? (
                      <TableRow data-slot="service-category">
                        <TableHead colSpan={columns} scope="colgroup" className="bg-muted/50 text-xs font-medium text-muted-foreground">
                          <button
                            type="button"
                            aria-expanded={isOpen(group.category)}
                            disabled={searching}
                            onClick={() => toggle(group.category)}
                            className="inline-flex min-w-0 items-center gap-1 rounded-sm text-left hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-default"
                          >
                            <ChevronRight aria-hidden="true" className={cn("size-4 shrink-0 transition-transform motion-reduce:transition-none", isOpen(group.category) && "rotate-90")} />
                            {t("business.services.group", { category: group.category ?? t("business.services.category.none"), n: group.items.length })}
                          </button>
                        </TableHead>
                      </TableRow>
                    ) : null}
                    {(isOpen(group.category) ? group.items : []).map((s) => (
                      <TableRow key={s.id}>
                        <TableCell className="min-w-40 whitespace-normal">
                          <span className="font-medium text-pretty break-words">{s.name}</span>
                          {s.description ? <span className="block text-xs text-pretty text-muted-foreground">{s.description}</span> : null}
                          <Warnings warnings={s.warnings} />
                        </TableCell>
                        {same.booking ? null : (
                          <TableCell>
                            {s.bookable && s.duration_min ? t("business.services.minutes", { n: s.duration_min }) : t("business.services.not_bookable")}
                          </TableCell>
                        )}
                        {same.price ? null : <TableCell className="tabular-nums">{price(s)}</TableCell>}
                        {same.agent ? null : (
                          <TableCell className="min-w-32 whitespace-normal">
                            {s.used_by.length ? s.used_by.map((a) => a.name).join(", ") : t("business.services.used_by.nobody")}
                          </TableCell>
                        )}
                        {canWrite ? (
                          <TableCell className="text-right">
                            {menu ? (
                              <RowActions menu ariaLabel={t("business.services.actions", { name: s.name })} actions={rowActions(s)} />
                            ) : (
                              <div className="inline-flex gap-1">
                                <Button variant="ghost" size="icon" aria-label={t("business.services.edit", { name: s.name })} onClick={() => setEditing(s)}>
                                  <Pencil aria-hidden="true" />
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  disabled={pending}
                                  aria-label={t("business.services.archive", { name: s.name })}
                                  onClick={() => archive(s)}
                                >
                                  <Archive aria-hidden="true" />
                                </Button>
                              </div>
                            )}
                          </TableCell>
                        ) : null}
                      </TableRow>
                    ))}
                  </React.Fragment>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>

      {editing ? (
        <ServiceDialog
          service={editing === "new" ? null : editing}
          currency={services.currency_set === false ? null : services.currency}
          categories={categorizable ? categoriesOf(services.items, locale) : null}
          renameable={renameable || editing === "new"}
          team={team}
          onClose={() => setEditing(null)}
          onSave={async (body) => {
            const res =
              editing === "new"
                ? await actions.create({ ref: refId, revision: services.revision, body })
                : await actions.update({ ref: refId, revision: services.revision, id: editing.id, body });
            const problem = await apply(res, "business.section.saved");
            if (problem === null || problem === "conflict") setEditing(null);
            return problem;
          }}
        />
      ) : null}

      <ConfirmDialog
        open={archiving !== null}
        onOpenChange={(open) => (open ? undefined : setArchiving(null))}
        title={archiving ? t("business.services.archive.title", { name: archiving.name }) : ""}
        description={t("business.services.archive.body")}
        confirmLabel={t("business.services.menu.archive")}
        cancelLabel={t("business.section.cancel")}
        destructive
        onConfirm={() => {
          const target = archiving;
          setArchiving(null);
          if (target) run(() => actions.archive({ ref: refId, revision: services.revision, id: target.id }), "business.services.archived");
        }}
      />

      {choosing && actions.setAgents ? (
        <AgentsDialog
          service={choosing}
          agents={services.agents}
          onClose={() => setChoosing(null)}
          onSave={async (body) => {
            const setAgents = actions.setAgents;
            if (!setAgents) return null;
            const problem = await apply(await setAgents({ ref: refId, revision: services.revision, id: choosing.id, body }), "business.section.saved");
            if (problem === null || problem === "conflict") setChoosing(null);
            return problem;
          }}
        />
      ) : null}
    </SectionFrame>
  );
}

/** Por qué un servicio no se podrá reservar (spec 097, 3.2): se dice, y se deja guardar. */
function Warnings({ warnings }: { warnings?: readonly ServiceWarning[] }) {
  const t = useT();
  if (!warnings?.length) return null;
  return (
    <>
      {warnings.map((w) => (
        <span key={w} className="block text-xs text-pretty text-warning">
          {t(WARNING_TEXT[w])}
        </span>
      ))}
    </>
  );
}

/** Lo que el servicio tenía, con solo las personas que siguen en el equipo. */
function staffOf(service: Service | null, team: readonly TeamMember[] | null): { who: "all" | "some"; some: string[] } {
  const staff = service?.staff ?? "all";
  if (staff === "all") return { who: "all", some: [] };
  const known = new Set((team ?? []).map((p) => p.id));
  return { who: "some", some: staff.filter((id) => known.has(id)) };
}

function ServiceDialog({
  service,
  currency,
  categories = null,
  renameable = true,
  team = null,
  onClose,
  onSave,
}: {
  service: Service | null;
  currency: string | null;
  /** Las que ya usa el negocio; `null`, sin campo (la consola lite). */
  categories?: readonly string[] | null;
  renameable?: boolean;
  /** Spec 097 (3.1): el equipo de Reservas; `null`, sin «Quién lo hace». */
  team?: readonly TeamMember[] | null;
  onClose: () => void;
  onSave: (body: ServiceBody) => Promise<string | null>;
}) {
  const t = useT();
  const locale = useLocale();
  const [name, setName] = React.useState(service?.name ?? "");
  const [description, setDescription] = React.useState(service?.description ?? "");
  const [category, setCategory] = React.useState(service?.category ?? "");
  const [bookable, setBookable] = React.useState(service?.bookable ?? false);
  const [duration, setDuration] = React.useState(service?.duration_min ?? 30);
  const [kind, setKind] = React.useState<Price["kind"]>(service?.price.kind ?? "none");
  const [amount, setAmount] = React.useState(
    service?.price.kind === "amount" && service.price.amount_minor != null ? amountInput(service.price.amount_minor, service.currency, locale) : "",
  );
  // Spec 055 (D2): sin moneda en el negocio, se elige aquí y queda para todos sus precios.
  const [chosen, setChosen] = React.useState("");
  // Spec 097 (3.1): quién lo hace, solo si se reserva y Reservas está en modo servicios.
  const [initialStaff] = React.useState(() => staffOf(service, team));
  const [who, setWho] = React.useState(initialStaff.who);
  const [some, setSome] = React.useState(initialStaff.some);
  const asksWho = team !== null && bookable;
  const [error, setError] = React.useState<string | null>(null);
  const [pending, startTransition] = React.useTransition();
  const base = React.useId();
  const title = service ? t("business.services.edit", { name: service.name }) : t("business.services.add");

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) return setError("name_required");
    let price: Price = { kind };
    if (kind === "amount") {
      if (!currency && !chosen) return setError("price_currency_required");
      // Spec 056 (13.2): coma o punto, con el tope de las reglas (`amount_too_large`).
      const parsed = parseAmount(amount, currency ?? chosen);
      if (parsed.kind !== "ok") return setError(parsed.kind === "invalid" ? parsed.code : "price_amount_required");
      price = { kind, amount_minor: parsed.minor };
    }
    // Las mismas reglas que el cliente: una lista lleva al menos una persona.
    if (asksWho && who === "some" && some.length === 0) return setError("who_none");
    const staff = who === "all" ? ("all" as const) : some;
    // Al editar, solo si cambió: un servicio que apunta a alguien archivado no
    // debe dar 422 por cambiarle el precio.
    const staffChanged = !service || who !== initialStaff.who || (who === "some" && JSON.stringify([...some].sort()) !== JSON.stringify([...initialStaff.some].sort()));
    const body: ServiceBody = {
      name: name.trim(),
      description: description.trim() || null,
      bookable,
      duration_min: bookable ? duration : null,
      price,
      ...(kind === "amount" && !currency && chosen ? { price_currency: chosen } : {}),
      ...(categories ? { category: category.trim() || null } : {}),
      ...(asksWho && staffChanged ? { staff } : {}),
    };
    startTransition(async () => {
      const problem = await onSave(body);
      if (problem && problem !== "conflict") setError(problem);
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{t("business.services.intro")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid min-w-0 gap-4" noValidate>
          <Field
            label={t("business.services.name")}
            required
            hint={renameable ? undefined : t("business.services.name.fixed")}
            error={error === "name_required" ? t("business.services.error.name_required") : undefined}
          >
            {(a11y) => <Input {...a11y} value={name} maxLength={NAME_MAX} readOnly={!renameable} onChange={(e) => setName(e.target.value)} />}
          </Field>
          {categories ? (
            <Field
              label={t("business.services.category")}
              hint={t("business.services.category.hint")}
              error={error === "category_too_long" ? t("business.services.error.category_too_long") : undefined}
            >
              {(a11y) => (
                <>
                  <Input {...a11y} value={category} maxLength={CATEGORY_MAX} list={`${base}-categories`} autoComplete="off" onChange={(e) => setCategory(e.target.value)} />
                  <datalist id={`${base}-categories`}>
                    {categories.map((c) => (
                      <option key={c} value={c} />
                    ))}
                  </datalist>
                </>
              )}
            </Field>
          ) : null}
          <Field label={t("business.services.description")}>
            {(a11y) => <Textarea {...a11y} value={description} maxLength={1000} onChange={(e) => setDescription(e.target.value)} />}
          </Field>
          <label className="flex min-h-6 items-center gap-2 text-sm">
            <input type="checkbox" className="size-4 accent-primary" checked={bookable} onChange={(e) => setBookable(e.target.checked)} />
            {t("business.services.bookable")}
          </label>
          {bookable ? (
            <div className="grid gap-2">
              <label htmlFor={`${base}-duration`} className="text-sm font-medium">
                {t("business.services.duration")}
              </label>
              <NativeSelect id={`${base}-duration`} value={String(duration)} onChange={(e) => setDuration(Number(e.target.value))}>
                {DURATIONS.map((d) => (
                  <option key={d} value={d}>
                    {t("business.services.minutes", { n: d })}
                  </option>
                ))}
              </NativeSelect>
            </div>
          ) : null}
          <fieldset className="grid min-w-0 gap-2">
            <legend className="text-sm font-medium">{t("business.services.price")}</legend>
            <div className="flex min-w-0 flex-wrap gap-4">
              {(["none", "free", "amount"] as const).map((k) => (
                <label key={k} className="flex min-h-6 items-center gap-2 text-sm">
                  <input type="radio" name={`${base}-price`} className="size-4 accent-primary" checked={kind === k} onChange={() => setKind(k)} />
                  {t(`business.services.price.${k}` as MessageKey)}
                </label>
              ))}
            </div>
            {kind === "none" ? <p className="text-xs text-muted-foreground">{t("business.services.price.none.hint")}</p> : null}
            {kind === "amount" && !currency ? (
              <Field
                label={t("business.services.price.currency")}
                hint={t("business.services.price.currency.hint")}
                error={error === "price_currency_required" ? t("business.services.error.price_currency_required") : undefined}
              >
                {(a11y) => (
                  <NativeSelect {...a11y} value={chosen} onChange={(e) => setChosen(e.target.value)} wrapperClassName="max-w-64">
                    <option value="">{t("business.services.price.currency.choose")}</option>
                    {currencyOptions(null).map((c) => (
                      <option key={c} value={c}>
                        {`${c} · ${displayName(locale, "currency", c)}`}
                      </option>
                    ))}
                  </NativeSelect>
                )}
              </Field>
            ) : null}
            {kind === "amount" ? (
              <Field
                label={currency || chosen ? t("business.services.price.amount_in", { currency: currency ?? chosen }) : t("business.services.price.amount")}
                error={
                  error === "price_amount_required" || error === "price_invalid" || error === "amount_too_large"
                    ? t(`business.services.error.${error}` as MessageKey)
                    : undefined
                }
              >
                {(a11y) => <Input {...a11y} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className="max-w-48" />}
              </Field>
            ) : null}
          </fieldset>
          {asksWho ? (
            <WhoDoesIt
              team={team ?? []}
              who={who}
              some={some}
              warnings={service?.warnings}
              error={error === "who_none" ? t("reservas.svc.who.none") : error === "unknown_staff" ? t("business.who.error.unknownStaff") : null}
              onWho={(next) => (setWho(next), setError(null))}
              onSome={(next) => (setSome(next), setError(null))}
            />
          ) : null}
          {error && !["name_required", "price_amount_required", "price_invalid", "amount_too_large", "price_currency_required", "category_too_long", "who_none", "unknown_staff"].includes(error) ? (
            <p role="alert" className="text-sm text-destructive">
              {FORM_ERRORS.has(error) ? t(`business.services.error.${error}` as MessageKey) : t("business.section.error.generic")}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {t("business.section.cancel")}
            </Button>
            <Button type="submit" disabled={pending}>
              {t("business.services.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/**
 * «Quién lo hace» (spec 097, 3.1 y 3.2): todo el equipo o una lista, con las
 * palabras de la consola del cliente, y por qué no se podrá reservar si la API
 * lo dijo.
 */
function WhoDoesIt({
  team,
  who,
  some,
  warnings,
  error,
  onWho,
  onSome,
}: {
  team: readonly TeamMember[];
  who: "all" | "some";
  some: readonly string[];
  warnings?: readonly ServiceWarning[];
  error: string | null;
  onWho: (who: "all" | "some") => void;
  onSome: (some: string[]) => void;
}) {
  const t = useT();
  const base = React.useId();
  return (
    <fieldset className="grid min-w-0 gap-2" aria-describedby={error ? `${base}-error` : undefined}>
      <legend className="mb-1 text-sm font-medium">{t("reservas.svc.who")}</legend>
      <div className="flex min-w-0 flex-wrap gap-x-4 gap-y-2">
        <label className="flex min-h-6 items-center gap-2 text-sm">
          <input type="radio" name={`${base}-who`} className="size-4 accent-primary" checked={who === "all"} onChange={() => onWho("all")} />
          {t("reservas.svc.who.all")}
        </label>
        <label className="flex min-h-6 items-center gap-2 text-sm">
          <input type="radio" name={`${base}-who`} className="size-4 accent-primary" checked={who === "some"} onChange={() => onWho("some")} />
          {t("reservas.svc.who.some")}
        </label>
      </div>
      {who === "some" ? (
        team.length ? (
          <ul className="grid min-w-0 gap-2 pl-6">
            {team.map((p) => (
              <li key={p.id} className="min-w-0">
                <label className="flex min-h-6 min-w-0 items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="size-4 shrink-0 accent-primary"
                    checked={some.includes(p.id)}
                    onChange={(e) => onSome(e.target.checked ? [...some, p.id] : some.filter((x) => x !== p.id))}
                  />
                  <span className="min-w-0 break-words">{p.name}</span>
                </label>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-pretty text-muted-foreground">{t("reservas.team.empty")}</p>
        )
      ) : null}
      <Warnings warnings={warnings} />
      {error ? (
        <p id={`${base}-error`} role="alert" className="text-xs text-pretty text-destructive">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}

function AgentsDialog({
  service,
  agents,
  onClose,
  onSave,
}: {
  service: Service;
  agents: Services["agents"];
  onClose: () => void;
  onSave: (body: { mode: "all_agents" | "list"; agent_ids: string[] }) => Promise<string | null>;
}) {
  const t = useT();
  const [mode, setMode] = React.useState(service.agents.mode);
  const [picked, setPicked] = React.useState<Set<string>>(() => new Set(service.agents.agent_ids));
  const [error, setError] = React.useState<string | null>(null);
  const [pending, startTransition] = React.useTransition();
  const base = React.useId();

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const agentIds = agents.filter((a) => !a.serves_all && picked.has(a.id)).map((a) => a.id);
    if (mode === "list" && agentIds.length === 0) return setError(t("business.services.error.agents_required"));
    startTransition(async () => {
      const problem = await onSave({ mode, agent_ids: mode === "list" ? agentIds : [] });
      if (problem && problem !== "conflict") setError(t("business.section.error.generic"));
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("business.services.who.title")}</DialogTitle>
          <DialogDescription>{service.name}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid min-w-0 gap-4" noValidate>
          <fieldset className="grid min-w-0 gap-2">
            <legend className="sr-only">{t("business.services.who.title")}</legend>
            <label className="flex min-h-6 items-start gap-2 text-sm">
              <input type="radio" name={`${base}-mode`} className="mt-1 size-4 accent-primary" checked={mode === "all_agents"} onChange={() => setMode("all_agents")} />
              <span className="grid">
                {t("business.services.who.all")}
                <span className="text-xs text-muted-foreground">{t("business.services.who.all.hint")}</span>
              </span>
            </label>
            <label className="flex min-h-6 items-center gap-2 text-sm">
              <input type="radio" name={`${base}-mode`} className="size-4 accent-primary" checked={mode === "list"} onChange={() => setMode("list")} />
              {t("business.services.who.list")}
            </label>
          </fieldset>
          {mode === "list" ? (
            agents.length ? (
              <ul className="grid min-w-0 gap-2">
                {agents.map((a) => (
                  <li key={a.id}>
                    <label className="flex min-h-6 items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        checked={a.serves_all || picked.has(a.id)}
                        disabled={a.serves_all}
                        onChange={(e) => {
                          const next = new Set(picked);
                          if (e.target.checked) next.add(a.id);
                          else next.delete(a.id);
                          setPicked(next);
                        }}
                      />
                      {a.serves_all ? t("business.services.who.serves_all", { name: a.name }) : a.name}
                    </label>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">{t("business.services.who.no_agents")}</p>
            )
          ) : null}
          {error ? (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {t("business.section.cancel")}
            </Button>
            <Button type="submit" disabled={pending}>
              {t("business.section.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

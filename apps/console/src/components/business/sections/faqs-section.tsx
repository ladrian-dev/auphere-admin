"use client";

import { ChevronRight, Loader2, Plus, Sparkles } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import { Button, Field, Input, Skeleton, Textarea, cn } from "@nexus/ui";

import { archiveFaqAction, createFaqAction, reloadSectionAction, updateFaqAction } from "@/app/(console)/clients/[ref]/business/actions";
import { clientBuilderJobAction, suggestFaqAction } from "@/app/(console)/clients/[ref]/business/client-builder-actions";
import { decideSuggestionAction, getBusinessAction } from "@/app/(console)/clients/[ref]/client-v2-actions";
import { sleep } from "@/components/builder/builder-model";
import { waitForJob } from "@/components/builder/quality-model";
import { RowActions } from "@/components/row-actions";
import { useT } from "@/i18n/client";
import type { ClientBuilderResult } from "@/lib/backend/agent-life-types";
import type { QualityJob } from "@/lib/backend/agent-quality-types";
import type { Faq, FaqBody, FaqPatch, Faqs, SectionState } from "@/lib/backend/business-sections";
import type { BusinessRecord, Suggestion } from "@/lib/backend/client-records";
import { settleAction } from "@/lib/settle-action";

import { matchesText } from "./business-search";
import { asFaq, faqSuggestions, sourceKey, type FaqValue } from "./proposals-model";
import { ConflictNotice, SectionFrame, problemOf, useReportState, useSectionEdit, type Result } from "./section-frame";
import { SuggestionCard, type Decision } from "./suggestion-card";

export type FaqsActions = {
  create: (body: { ref: string; revision: number; body: FaqBody }) => Promise<Result<Faqs>>;
  update: (body: { ref: string; revision: number; id: string; body: FaqPatch }) => Promise<Result<Faqs>>;
  archive: (body: { ref: string; revision: number; id: string }) => Promise<Result<Faqs>>;
  decide: (body: { ref: string; id: string; decision: Decision; value?: unknown }) => Promise<Result<unknown>>;
  reload: (body: { ref: string; section: "faqs" }) => Promise<Result<unknown>>;
  /** Spec 084 (4.1): «Sugerir otra» — el constructor, pedido para una sola pregunta. */
  suggest: (body: { ref: string }) => Promise<Result<{ job_id: string }>>;
  poll: (body: { ref: string; job: string }) => Promise<Result<QualityJob>>;
  load: (body: { ref: string }) => Promise<Result<BusinessRecord>>;
};

// Flechas perezosas: un test que simula el módulo sin alguna acción solo falla si la usa.
const SERVER_ACTIONS: FaqsActions = {
  create: (b) => settleAction(createFaqAction(b)),
  update: (b) => settleAction(updateFaqAction(b)),
  archive: (b) => settleAction(archiveFaqAction(b)),
  decide: (b) => settleAction(decideSuggestionAction(b)),
  reload: (b) => settleAction(reloadSectionAction(b)),
  suggest: (b) => settleAction(suggestFaqAction(b)),
  poll: (b) => settleAction(clientBuilderJobAction(b)),
  load: (b) => settleAction(getBusinessAction(b)),
};

/** Spec 084 (3.1): las que ve a la vez quien decide. */
const SHOWN = 2;
/** Lo más que se espera al trabajo antes de decir que no se pudo (los reintentos del modelo caben de sobra). */
const JOB_WAIT_MS = 180_000;

/** Una por confirmar: guardada como sugerida (`suggested`) o propuesta pendiente (`/faqs/-`). */
type Pending = { kind: "saved"; faq: Faq } | { kind: "proposal"; suggestion: Suggestion };

/** Spec 084 (3.1): las guardadas como sugeridas y después las propuestas, las más antiguas primero. */
function pendingQueue(saved: readonly Faq[], proposals: readonly Suggestion[]): Pending[] {
  const oldest = [...proposals].sort((a, b) => a.created_at.localeCompare(b.created_at));
  return [...saved.map((faq) => ({ kind: "saved" as const, faq })), ...oldest.map((suggestion) => ({ kind: "proposal" as const, suggestion }))];
}

function pendingId(p: Pending): string {
  return p.kind === "saved" ? p.faq.id : p.suggestion.id;
}

function pendingQuestion(p: Pending): string {
  return p.kind === "saved" ? p.faq.q : (asFaq(p.suggestion.proposed_value)?.q ?? "");
}

/** «Sugerir otra»: nada en marcha, pensando, sin ninguna distinta o con un fallo que se puede reintentar. */
type More = { phase: "idle" } | { phase: "thinking" } | { phase: "none" } | { phase: "failed"; message: string; retry: (() => void) | null };

/**
 * «Preguntas frecuentes» de Negocio (spec 047, enmienda del 2026-10-29;
 * requisitos 60.4 y 60.5): las confirmadas, que entran en el prompt de todos sus
 * agentes, cada una con «Editar» y «Quitar», y «Añadir pregunta». Debajo, «Por
 * confirmar»: las guardadas como sugeridas (`suggested`, que no entran en el
 * prompt hasta confirmarlas) y las propuestas pendientes de la ficha
 * (`/faqs/-`), marcadas «Sugerido · confirma» con su procedencia y aceptar,
 * editar o descartar. Una guardada como sugerida se acepta con `suggested:
 * false` y se descarta archivándola; una propuesta, con `POST …/decide`.
 *
 * Spec 084 (requisito 3): quien decide ve como mucho dos por confirmar, con el total en
 * el título; al decidir una, ocupa su sitio la siguiente. «Sugerir otra» enseña primero
 * la siguiente que espera, sin llamar a nada; sin ninguna esperando, pide una al
 * constructor (esqueleto mientras piensa, la nueva anunciada y el foco en el botón).
 * Quien solo lee las ve todas, sin botones.
 */
export function FaqsSection({
  refId,
  faqs: initial,
  suggestions: initialSuggestions,
  canWrite,
  actions = SERVER_ACTIONS,
  onStateChange,
  confirmable = false,
  query = "",
  wait = sleep,
}: {
  refId: string;
  faqs: Faqs;
  suggestions: Suggestion[] | null;
  canWrite: boolean;
  actions?: FaqsActions;
  onStateChange?: (state: SectionState) => void;
  /** Spec 073 (4.5): «Es correcto» de lo leído, también aquí. */
  confirmable?: boolean;
  /** Spec 073 (4.1): lo buscado arriba de Negocio; las que coinciden salen abiertas. */
  query?: string;
  /** La espera entre consultas del trabajo; los tests pasan una que no espera. */
  wait?: (ms: number) => Promise<void>;
}) {
  const t = useT();
  const suggestedId = React.useId();
  const [faqs, setFaqs] = React.useState(initial);
  useReportState(faqs.state, onStateChange);
  const [suggestions, setSuggestions] = React.useState(() => (initialSuggestions ? faqSuggestions(initialSuggestions) : null));
  const add = useSectionEdit("business-faqs");
  const searching = query.trim() !== "";
  const confirmed = faqs.items.filter((f) => !f.suggested && (!searching || matchesText(query, f.q, f.a)));
  const savedSuggested = faqs.items.filter((f) => f.suggested);
  const queue = pendingQueue(savedSuggested, suggestions ?? []);
  const toConfirm = queue.length;
  const [shown, setShown] = React.useState(SHOWN);
  const visible = canWrite ? queue.slice(0, shown) : queue;
  const [more, setMore] = React.useState<More>({ phase: "idle" });
  const [announced, setAnnounced] = React.useState("");
  const thinking = more.phase === "thinking";
  // 3.11: sin la ficha no se sabría enseñar lo nuevo; sin permiso, no hay botón (3.10).
  const canAsk = canWrite && suggestions !== null;
  const moreRef = React.useRef<HTMLButtonElement>(null);
  const alive = React.useRef(true);
  React.useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function failed(res: { status?: number; code?: string | null } | null, retry: () => void) {
    const blocked = res?.code === "build_budget_exhausted" || res?.status === 402;
    setAnnounced("");
    // 3.9: sin partida, reintentar no sirve; lo dice con el texto de la partida.
    setMore({ phase: "failed", message: blocked ? t("money.build.blocked") : t("business.faqs.more.failed"), retry: blocked ? null : retry });
  }

  /** 3.3–3.5: primero lo que espera, sin coste; si no queda nada, el constructor. */
  function askForAnother() {
    if (thinking) return;
    const next = queue[shown];
    if (next) {
      setShown(shown + 1);
      setMore({ phase: "idle" });
      setAnnounced(t("business.faqs.more.added", { q: pendingQuestion(next) }));
      return;
    }
    void think();
  }

  /** «Reintentar» se desmonta al pulsarlo: el foco vuelve a «Sugerir otra» (2.4.3). */
  function retryWith(step: () => Promise<void>) {
    return () => {
      moreRef.current?.focus();
      void step();
    };
  }

  function startThinking() {
    setMore({ phase: "thinking" });
    setAnnounced(t("business.faqs.more.thinking"));
  }

  async function think() {
    startThinking();
    const again = retryWith(think);
    const started = await actions.suggest({ ref: refId }).catch(() => null);
    if (!alive.current) return;
    if (!started?.ok) return failed(started, again);
    // Una consulta que revienta (red, despliegue) o que no acaba no deja la tarjeta pensando para siempre.
    let waited = 0;
    const done = await waitForJob(() => actions.poll({ ref: refId, job: started.data.job_id }), {
      wait: (ms) => {
        waited += ms;
        return wait(ms);
      },
      cancelled: () => !alive.current || waited > JOB_WAIT_MS,
    }).catch(() => null);
    if (!alive.current) return;
    if (!done) return failed(null, again);
    if (!done.ok) return failed(done, again);
    if (done.data.status !== "done") return failed({ code: done.data.error_code }, again);
    const ids = (done.data.result as Partial<ClientBuilderResult> | null)?.sections?.faqs ?? [];
    if (!ids.length) {
      setMore({ phase: "none" });
      setAnnounced(t("business.faqs.more.none"));
      return;
    }
    await reveal(ids);
  }

  /** La nueva ya está en la ficha: se lee y se enseña, aunque ya hubiera dos a la vista (3.4). */
  async function reveal(ids: readonly string[]) {
    const record = await actions.load({ ref: refId }).catch(() => null);
    if (!alive.current) return;
    // Reintentar solo vuelve a leer (la pregunta ya está pagada), y enseña que piensa.
    if (!record?.ok)
      return failed(
        record,
        retryWith(async () => {
          startThinking();
          await reveal(ids);
        }),
      );
    const next = faqSuggestions(record.data.suggestions);
    setSuggestions(next);
    const fresh = pendingQueue(savedSuggested, next);
    const at = fresh.findIndex((p) => ids.includes(pendingId(p)));
    if (at < 0) {
      setMore({ phase: "none" });
      setAnnounced(t("business.faqs.more.none"));
      return;
    }
    setShown((n) => Math.max(n, at + 1));
    setMore({ phase: "idle" });
    setAnnounced(t("business.faqs.more.added", { q: pendingQuestion(fresh[at]!) }));
  }

  /** Tras un 412: la lista de ahora (con su revisión); lo que se estaba escribiendo se queda. */
  async function reloadAfterConflict(): Promise<boolean> {
    const res = await actions.reload({ ref: refId, section: "faqs" });
    if (res.ok) setFaqs(res.data as Faqs);
    return res.ok;
  }

  async function proposalDecided(id: string, decision: Decision) {
    setSuggestions((prev) => (prev ? prev.filter((s) => s.id !== id) : prev));
    if (decision === "discard") return;
    const res = await actions.reload({ ref: refId, section: "faqs" });
    if (res.ok) setFaqs(res.data as Faqs);
  }

  /** Una guardada como sugerida: aceptar es confirmarla, editar la confirma con lo editado, descartar la archiva. */
  async function decideSaved(faq: Faq, decision: Decision, value?: FaqValue): Promise<Result<Faqs>> {
    const res =
      decision === "discard"
        ? await actions.archive({ ref: refId, revision: faqs.revision, id: faq.id })
        : await actions.update({ ref: refId, revision: faqs.revision, id: faq.id, body: decision === "edit" && value ? { ...value, suggested: false } : { suggested: false } });
    if (res.ok) setFaqs(res.data);
    return res;
  }

  return (
    <SectionFrame
      id="business-faqs"
      title={t("business.faqs.title")}
      state={faqs.state}
      canWrite={canWrite}
      confirm={confirmable ? { refId, section: "faqs", onConfirmed: () => setFaqs((prev) => ({ ...prev, state: "complete" as const })) } : undefined}
      action={
        add.editing ? null : (
          <Button type="button" size="sm" variant="outline" onClick={add.open}>
            <Plus aria-hidden="true" />
            {t("business.faqs.add")}
          </Button>
        )
      }
    >
      <p className="text-sm text-pretty text-muted-foreground">{t("business.proposals.everyAgent")}</p>
      {canWrite && add.editing ? (
        <FaqForm
          initial={{ q: "", a: "" }}
          onCancel={add.close}
          onReload={reloadAfterConflict}
          onSave={async (body) => {
            const res = await actions.create({ ref: refId, revision: faqs.revision, body });
            if (res.ok) {
              setFaqs(res.data);
              add.close();
              toast.success(t("business.faqs.saved"));
            }
            return res;
          }}
        />
      ) : null}

      {confirmed.length ? (
        <ul aria-label={t("business.faqs.list")} className="grid min-w-0 divide-y divide-border">
          {confirmed.map((faq) => (
            <FaqRow
              key={faq.id}
              faq={faq}
              canWrite={canWrite}
              openAtFirst={searching}
              onReload={reloadAfterConflict}
              onSave={async (body) => {
                const res = await actions.update({ ref: refId, revision: faqs.revision, id: faq.id, body });
                if (res.ok) {
                  setFaqs(res.data);
                  toast.success(t("business.faqs.saved"));
                }
                return res;
              }}
              onRemove={async () => {
                const res = await actions.archive({ ref: refId, revision: faqs.revision, id: faq.id });
                if (res.ok) {
                  setFaqs(res.data);
                  toast.success(t("business.faqs.removed"));
                } else {
                  toast.error(t("business.section.error.generic"));
                }
              }}
            />
          ))}
        </ul>
      ) : searching ? (
        <p className="text-sm text-muted-foreground">{t("business.faqs.search.none", { q: query.trim() })}</p>
      ) : !toConfirm && !add.editing ? (
        <p className="text-sm text-muted-foreground">{t("business.faqs.empty")}</p>
      ) : null}

      {toConfirm || thinking ? (
        <div className="grid min-w-0 gap-2">
          <h3 id={suggestedId} className="text-sm font-medium text-balance">
            {toConfirm ? t("business.faqs.suggested.count", { count: toConfirm }) : t("business.faqs.suggested")}
          </h3>
          <ul aria-labelledby={suggestedId} aria-busy={thinking || undefined} className="grid min-w-0 gap-2">
            {visible.map((p) => {
              if (p.kind === "saved") {
                const faq = p.faq;
                return (
                  <SuggestionCard
                    key={faq.id}
                    title={faq.q}
                    value={{ q: faq.q, a: faq.a }}
                    sourceLabel={t("business.suggested.from.other")}
                    canWrite={canWrite}
                    onDecide={(decision, value) => decideSaved(faq, decision, typeof value === "object" ? value : undefined)}
                    onDecided={() => undefined}
                  />
                );
              }
              const s = p.suggestion;
              const value = asFaq(s.proposed_value) ?? { q: "", a: "" };
              return (
                <SuggestionCard
                  key={s.id}
                  title={value.q}
                  value={value}
                  sourceLabel={t(sourceKey(s.source))}
                  canWrite={canWrite}
                  onDecide={(decision, edited) => actions.decide({ ref: refId, id: s.id, decision, ...(decision === "edit" ? { value: edited } : {}) })}
                  onDecided={(decision) => void proposalDecided(s.id, decision)}
                />
              );
            })}
            {thinking ? <SuggestionSkeleton /> : null}
          </ul>
        </div>
      ) : null}
      {canAsk ? (
        <div className="grid min-w-0 gap-2">
          <div>
            {/* El foco se queda aquí mientras piensa (3.4): ocupado con aria-disabled, no con disabled, que lo soltaría. */}
            <Button
              ref={moreRef}
              type="button"
              size="sm"
              variant="outline"
              aria-busy={thinking || undefined}
              aria-disabled={thinking || undefined}
              className="aria-disabled:cursor-progress"
              onClick={askForAnother}
            >
              {thinking ? <Loader2 aria-hidden="true" className="animate-spin motion-reduce:animate-none" /> : <Sparkles aria-hidden="true" />}
              {toConfirm ? t("business.faqs.more") : t("business.faqs.more.first")}
            </Button>
          </div>
          {/* Siempre montada: una región que nace con su texto a menudo no se anuncia. */}
          <p role="status" className={more.phase === "none" ? "text-sm text-pretty text-muted-foreground" : "sr-only"}>
            {announced}
          </p>
          {more.phase === "failed" ? (
            <div role="alert" className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 text-sm text-pretty text-destructive">
              <p className="min-w-0 flex-1 basis-48">{more.message}</p>
              {more.retry ? (
                <Button type="button" size="sm" variant="outline" onClick={more.retry}>
                  {t("business.faqs.more.retry")}
                </Button>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
      {suggestions === null ? <p className="text-xs text-pretty text-muted-foreground">{t("business.suggested.unavailable")}</p> : null}
    </SectionFrame>
  );
}

/** Spec 084 (3.6): lo que ocupa una sugerencia mientras el constructor piensa. */
function SuggestionSkeleton() {
  return (
    <li aria-hidden="true" data-slot="faq-suggestion-skeleton" className="grid min-w-0 gap-2 rounded-md border border-dashed border-input bg-card p-3">
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <Skeleton className="h-5 w-3/5 motion-reduce:animate-none" />
        <Skeleton className="h-5 w-28 motion-reduce:animate-none" />
      </div>
      <Skeleton className="h-4 w-2/5 motion-reduce:animate-none" />
      <Skeleton className="h-5 w-full motion-reduce:animate-none" />
      <Skeleton className="h-8 w-56 max-w-full motion-reduce:animate-none" />
    </li>
  );
}

/** Una pregunta confirmada: se lee, y con permiso se edita o se quita. */
function FaqRow({
  faq,
  canWrite,
  openAtFirst = false,
  onSave,
  onRemove,
  onReload,
}: {
  faq: Faq;
  canWrite: boolean;
  /** Spec 073 (4.1): al buscar, las que coinciden salen abiertas. */
  openAtFirst?: boolean;
  onSave: (body: FaqBody) => Promise<Result<Faqs>>;
  onRemove: () => Promise<void>;
  onReload: () => Promise<boolean>;
}) {
  const t = useT();
  const edit = useSectionEdit(`business-faqs-${faq.id}`);
  const [removing, setRemoving] = React.useState(false);
  const [open, setOpen] = React.useState(openAtFirst);
  // Al empezar o dejar de buscar, abierta o cerrada según lo buscado (sin un efecto).
  const [seen, setSeen] = React.useState(openAtFirst);
  if (seen !== openAtFirst) {
    setSeen(openAtFirst);
    setOpen(openAtFirst);
  }
  const answerId = React.useId();
  if (canWrite && edit.editing) {
    return (
      <li className="min-w-0 py-3">
        <FaqForm
          initial={{ q: faq.q, a: faq.a }}
          onCancel={edit.close}
          onReload={onReload}
          onSave={async (body) => {
            const res = await onSave(body);
            if (res.ok) edit.close();
            return res;
          }}
        />
      </li>
    );
  }
  // Spec 073 (4.4): se ve la pregunta y se abre para leer la respuesta;
  // «Editar» y «Quitar» van en su ⋯, no a la vista en cada una.
  return (
    <li className="flex min-w-0 items-start justify-between gap-x-3 py-2">
      <div className="grid min-w-0 flex-1 gap-1">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={open ? answerId : undefined}
          onClick={() => setOpen((v) => !v)}
          className="flex min-w-0 items-start gap-2 rounded-sm py-1 text-left text-sm font-medium text-pretty break-words hover:text-primary-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <ChevronRight aria-hidden="true" className={cn("size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none", open && "rotate-90")} />
          <span className="min-w-0">{faq.q}</span>
        </button>
        {open ? (
          <p id={answerId} className="min-w-0 pl-6 text-sm text-pretty break-words whitespace-pre-line text-muted-foreground">
            {faq.a}
          </p>
        ) : null}
      </div>
      {canWrite ? (
        <RowActions
          menu
          ariaLabel={t("business.faqs.actions", { q: faq.q })}
          actions={[
            { label: t("business.section.edit"), onSelect: edit.open, primary: true },
            {
              label: t("business.faqs.remove"),
              disabled: removing,
              onSelect: async () => {
                setRemoving(true);
                await onRemove();
                setRemoving(false);
              },
            },
          ]}
        />
      ) : null}
    </li>
  );
}

/** Pregunta (≤ 300) y respuesta (≤ 2.000), las dos obligatorias. Tras un 412, «Recargar» lee la lista sin perder lo escrito. */
function FaqForm({
  initial,
  onSave,
  onCancel,
  onReload,
}: {
  initial: FaqValue;
  onSave: (body: FaqBody) => Promise<Result<Faqs>>;
  onCancel: () => void;
  onReload: () => Promise<boolean>;
}) {
  const t = useT();
  const [q, setQ] = React.useState(initial.q);
  const [a, setA] = React.useState(initial.a);
  const [problem, setProblem] = React.useState<string | null>(null);
  const [pending, startTransition] = React.useTransition();

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const body = { q: q.trim(), a: a.trim() };
    if (!body.q || !body.a) {
      setProblem(t("business.faqs.error.required"));
      return;
    }
    startTransition(async () => {
      const res = await onSave(body);
      if (res.ok) {
        setProblem(null);
        return;
      }
      setProblem(problemOf(res) === "conflict" ? "conflict" : t("business.section.error.generic"));
    });
  }

  return (
    <form onSubmit={submit} noValidate className="grid min-w-0 gap-3 rounded-md border border-border p-3">
      <Field label={t("business.faqs.q")} required>
        {(a11y) => <Input {...a11y} value={q} maxLength={300} autoComplete="off" onChange={(e) => setQ(e.target.value)} />}
      </Field>
      <Field label={t("business.faqs.a")} required>
        {(a11y) => <Textarea {...a11y} value={a} rows={3} maxLength={2000} onChange={(e) => setA(e.target.value)} />}
      </Field>
      {problem === "conflict" ? (
        <ConflictNotice
          onReload={() =>
            startTransition(async () => {
              setProblem((await onReload()) ? null : t("business.section.error.generic"));
            })
          }
        />
      ) : null}
      {problem && problem !== "conflict" ? (
        <p role="alert" className="text-xs text-pretty text-destructive">
          {problem}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" loading={pending}>
          {t("business.faqs.save")}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          {t("business.section.cancel")}
        </Button>
      </div>
    </form>
  );
}

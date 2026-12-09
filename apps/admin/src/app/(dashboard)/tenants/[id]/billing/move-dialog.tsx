"use client";

import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode, type RefObject } from "react";
import { ArrowRight } from "lucide-react";
import { toast } from "sonner";

import {
  Button,
  Callout,
  DescriptionList,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Skeleton,
} from "@nexus/ui";
import type { PartnerMovePreview, PartnerMoveResult } from "@/lib/backend";
import { FOCUS_RING } from "@/lib/focus-ring";
import { formatMicrosExact } from "@/lib/levers";
import { blockerText, closedParts, isTransient, moveWords, repairText } from "@/lib/partner-move";
import { cn } from "@/lib/utils";
import { settleAction, type UnsettledCall } from "@/lib/settle-action";

import { confirmPartnerMoveAction, previewPartnerMoveAction } from "../../actions";

type PartnerRef = {
  id: string;
  name: string;
  /**
   * How it is told apart where the dialog identifies it (the title, the «from →
   * to» line, the notice): «name · 1a2b3c4d» when another partner has its name
   * but for case (`partnerLabels`). The rest of the text uses the name.
   */
  label?: string;
};

/** A failed read: `retry` when it may work a second time (network, 5xx), never for a coded refusal. */
type Failure = { message: string; retry: boolean };

/**
 * Where focus goes once the dialog settles after an action whose control went
 * away or was disabled (WCAG 2.4.3). Never to «Trasladar»: a second Enter, or
 * the key held, would move the client.
 * - `checked`: the line that says the reference is free, else the reference, else the failure.
 * - `retried`: the title, else the failure.
 * - `notice`: a refused confirmation's notice. `error`: a failed one's error.
 */
type FocusNext = "checked" | "retried" | "notice" | "error";

type PreviewResult = Awaited<ReturnType<typeof previewPartnerMoveAction>>;

/**
 * A call the server never answered, in this dialog's words: a move may have
 * happened or not, so it says how to find out (`settleAction`'s own sentence
 * is the panel's generic one). A tab from an older deployment keeps its own.
 */
const unansweredPreview = (failure: UnsettledCall) =>
  failure.code === "unreachable" ? { ...failure, error: "La API no respondió." } : failure;
const unansweredMove = (failure: UnsettledCall) =>
  failure.code === "unreachable"
    ? { ...failure, error: "La API no respondió. Puede que no haya cambiado nada: cierra y vuelve a abrir la vista previa." }
    : failure;

const CHANNEL_BETA: Record<string, string> = {
  instagram: "Instagram",
  messenger: "Messenger",
  tiktok: "TikTok",
  whatsapp: "WhatsApp",
};

const COUNT = new Intl.NumberFormat("es-ES");

/**
 * The inline list with the value column sized by its content and the term
 * column taking the rest and wrapping. The primitive's `auto 1fr` gives the
 * term its full width first: a long partner name would crush the numbers.
 */
const COUNTS_LIST =
  "grid-cols-[minmax(0,1fr)_auto] tabular-nums [&_dd]:whitespace-nowrap [&_dt]:min-w-0 [&_dt]:text-pretty";

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Whether the move closed keys, machines, links, people, invitations or phones; the returned balance is not a closure. */
function closedAnything({ closed }: PartnerMoveResult): boolean {
  return closedParts(closed).length > 0;
}

/** What the move closed, in one sentence for the notice. */
function closedSummary(result: PartnerMoveResult, from: string, to: string): string {
  const { closed } = result;
  const parts = [
    ...closedParts(closed),
    closed.bag_returned_micros > 0
      ? `${formatMicrosExact(closed.bag_returned_micros, closed.bag_currency)} devueltos a ${from}`
      : null,
  ].filter((p): p is string => p !== null);
  const repaired = result.repaired.map((code) => repairText(code, { to }));
  return [`Referencia en ${to}: «${result.ref}».`, parts.length > 0 ? `${parts.join(", ")}.` : null, ...repaired]
    .filter(Boolean)
    .join(" ");
}

/**
 * Spec 088 (requirement 6, D11): the preview of moving a client to another
 * partner, and its confirmation. It is opened by choosing another partner in
 * Facturación; nothing changes until «Trasladar». A refusal is said with its
 * reason and offers no confirmation (constitution §V: the absence is designed).
 * The confirmation sends the hash of the preview on screen; if anything changed
 * since (`preview_stale`) or a reason appeared (`move_blocked`), the preview is
 * read again and the dialog says why.
 */
export function MoveDialog({
  tenantId,
  tenantName,
  from,
  to,
  onClose,
  onMoved,
  finalFocus,
}: {
  tenantId: string;
  tenantName: string;
  from: PartnerRef;
  to: PartnerRef;
  onClose: () => void;
  onMoved: (result: PartnerMoveResult) => void;
  /** Where focus goes back: the field it was opened from. */
  finalFocus?: RefObject<HTMLElement | null>;
}) {
  const [preview, setPreview] = useState<PartnerMovePreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [refInput, setRefInput] = useState("");
  const [refError, setRefError] = useState<string | null>(null);
  /** The reference a check found free, until another preview or an edit. */
  const [checkedRef, setCheckedRef] = useState<string | null>(null);
  const request = useRef(0);
  /** Whether the request on its way is a check of the reference. */
  const checking = useRef(false);
  /** The reference of the last request: a retry asks for the same one, so a typed reference is not lost. */
  const lastRef = useRef<string | undefined>(undefined);
  /** Whether a preview is on screen, for an answer that arrives later (the state is not read from a callback). */
  const shown = useRef(false);
  const refField = useRef<HTMLInputElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const failureRef = useRef<HTMLDivElement>(null);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const freeLine = useRef<HTMLParagraphElement>(null);
  const focusNext = useRef<FocusNext | null>(null);

  const formId = useId();
  const refId = useId();
  const words = moveWords({ from: from.name, to: to.name });
  const fromLabel = from.label ?? from.name;
  const toLabel = to.label ?? to.name;

  /** What a preview's answer does to the dialog, unless a newer request was made since. */
  const settle = useCallback((id: number, result: PreviewResult) => {
    if (id !== request.current) return;
    setLoading(false);
    const wasCheck = checking.current;
    checking.current = false;
    setCheckedRef(wasCheck && result.ok ? result.data.ref : null);
    if (result.ok) {
      shown.current = true;
      setPreview(result.data);
      setRefInput(result.data.ref);
      setRefError(null);
      setFailure(null);
      return;
    }
    if (result.code === "invalid_ref") {
      if (shown.current) {
        // The previous preview stays; the field says what is wrong with the new one.
        setRefError(result.error);
        refField.current?.focus();
        return;
      }
      // No field on screen to fix it in: say it, and let the retry ask for the proposed one.
      lastRef.current = undefined;
      setFailure({ message: result.error, retry: true });
      return;
    }
    shown.current = false;
    setPreview(null);
    // A refusal that passes (`client_busy`, `fx_unavailable`) can be read again.
    setFailure({ message: result.error, retry: !result.code || isTransient(result.code) });
  }, []);

  /** One preview at a time: an answer that arrives after a newer request is dropped. */
  const fetchPreview = useCallback(
    (ref?: string): Promise<void> => {
      const id = ++request.current;
      lastRef.current = ref;
      return settleAction(previewPartnerMoveAction(tenantId, to.id, ref), unansweredPreview).then((result) =>
        settle(id, result),
      );
    },
    [tenantId, to.id, settle],
  );

  function load(ref?: string, check = false): Promise<void> {
    setLoading(true);
    checking.current = check;
    return fetchPreview(ref);
  }

  useEffect(() => {
    // The first read; `loading` already starts true.
    void fetchPreview();
  }, [fetchPreview]);

  // After every commit: once nothing is pending, focus goes where `focusNext` says.
  useEffect(() => {
    const next = focusNext.current;
    if (next === null || loading || confirming) return;
    focusNext.current = null;
    const target =
      next === "notice"
        ? noticeRef.current
        : next === "error"
          ? errorRef.current
          : next === "retried"
            ? preview
              ? titleRef.current
              : failureRef.current
            : (freeLine.current ?? refField.current ?? failureRef.current);
    target?.focus();
  });

  const refTaken = preview?.blockers.some((b) => b.code === "ref_taken") ?? false;
  const otherBlockers = preview?.blockers.filter((b) => b.code !== "ref_taken") ?? [];
  const refDirty = preview !== null && refInput.trim() !== preview.ref;
  const refreshing = loading && preview !== null;
  const refFree = checkedRef !== null && preview?.ref === checkedRef && !refTaken && !refDirty && !refreshing;
  const canCheckRef = preview !== null && (refDirty || refTaken);
  const canConfirm = preview !== null && preview.can_confirm && !refDirty && !refreshing;
  const closeOnly = !loading && (failure ? !failure.retry : preview !== null && !canConfirm && !canCheckRef);

  function checkRef(e?: FormEvent) {
    e?.preventDefault();
    if (!preview) return;
    const ref = refInput.trim();
    if (!ref) {
      setRefError("Escribe la referencia con la que la conocerá el partner de destino.");
      refField.current?.focus();
      return;
    }
    if (ref === preview.ref && refTaken) {
      setRefError(words.ref_taken);
      refField.current?.focus();
      return;
    }
    setNotice(null);
    setConfirmError(null);
    // The check button is disabled, then gone: the new preview says where focus goes (WCAG 4.1.3 too).
    focusNext.current = "checked";
    void load(ref, true);
  }

  function retry() {
    // «Reintentar» goes away with the failure it belongs to.
    focusNext.current = "retried";
    void load(lastRef.current);
  }

  async function confirm() {
    if (!preview || !canConfirm) return;
    setConfirming(true);
    setConfirmError(null);
    setNotice(null);
    try {
      const result = await settleAction(confirmPartnerMoveAction(tenantId, {
        to_partner_id: to.id,
        external_client_ref: preview.ref,
        preview_hash: preview.preview_hash,
      }), unansweredMove);
      if (result.ok) {
        toast.success(`${tenantName} está ahora en ${toLabel}`, {
          description: closedSummary(result.data, from.name, to.name),
          // What it closed is said only here: the notice stays until it is closed by hand.
          ...(closedAnything(result.data) ? { duration: Infinity } : {}),
        });
        onMoved(result.data);
        return;
      }
      if (result.code === "preview_stale" || result.code === "move_blocked") {
        // Nothing changed. The preview of now, never the shape of the 409, decides what follows.
        focusNext.current = "notice";
        setNotice(result.error);
        await load(preview.ref === preview.ref_proposed ? undefined : preview.ref);
        return;
      }
      focusNext.current = "error";
      setConfirmError(result.error);
    } catch {
      focusNext.current = "error";
      setConfirmError("La API no respondió. Puede que no haya cambiado nada: cierra y vuelve a abrir la vista previa.");
    } finally {
      setConfirming(false);
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !confirming) onClose();
      }}
    >
      {/* `max-h-svh` + scroll: at 360 px or 200 % zoom the whole dialog can be reached (WCAG 1.4.10). */}
      <DialogContent
        className="max-h-svh overflow-y-auto wrap-anywhere sm:max-w-lg"
        aria-busy={loading || confirming || undefined}
        // The title, not the first tabbable: while the preview is read that is «Cancelar», at the end.
        initialFocus={titleRef}
        finalFocus={finalFocus ?? true}
      >
        <DialogHeader>
          {/* A start for focus, not a control: no ring, as the console's sheets do. */}
          <DialogTitle ref={titleRef} tabIndex={-1} className="text-balance wrap-anywhere outline-none">
            Trasladar {tenantName} a {toLabel}
          </DialogTitle>
          <DialogDescription className="text-pretty">
            Revisa lo que va a pasar. Nada cambia hasta que confirmes.
          </DialogDescription>
        </DialogHeader>

        {/* `Callout` takes no ref nor tabIndex: the wrapper is what focus goes to. */}
        {notice ? (
          <div ref={noticeRef} tabIndex={-1} className={cn("min-w-0 rounded-md", FOCUS_RING)}>
            <Callout tone="info">{notice}</Callout>
          </div>
        ) : null}

        {preview === null && loading && !failure ? <PreviewSkeleton /> : null}

        {failure ? (
          <div ref={failureRef} tabIndex={-1} className={cn("min-w-0 rounded-md", FOCUS_RING)}>
            {failure.retry ? (
              <Callout
                tone="danger"
                title="No se pudo preparar la vista previa"
                action={
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={retry}
                    aria-busy={loading || undefined}
                  >
                    Reintentar
                  </Button>
                }
              >
                {failure.message}
              </Callout>
            ) : (
              <Callout tone="danger">{failure.message}</Callout>
            )}
          </div>
        ) : null}

        {preview ? (
          <div className="flex min-w-0 flex-col gap-4" aria-busy={refreshing || undefined}>
            <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
              <span className="sr-only">De</span>
              <span className="min-w-0 wrap-anywhere">{fromLabel}</span>
              <ArrowRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="sr-only">a</span>
              <span className="min-w-0 font-medium wrap-anywhere">{toLabel}</span>
            </p>

            <form id={formId} className="flex min-w-0 flex-col gap-2" noValidate onSubmit={checkRef}>
              <label htmlFor={refId} className="text-sm font-medium">
                Referencia en {to.name}
                {refTaken ? <span className="ml-2 text-xs font-normal text-muted-foreground">Obligatoria</span> : null}
              </label>
              <Input
                ref={refField}
                id={refId}
                value={refInput}
                onChange={(e) => {
                  setRefInput(e.target.value);
                  setRefError(null);
                }}
                required={refTaken}
                aria-invalid={refError || (refTaken && !refDirty) ? true : undefined}
                aria-describedby={`${refId}-hint${refError || (refTaken && !refDirty) ? ` ${refId}-error` : ""}`}
                autoComplete="off"
                autoCapitalize="off"
                spellCheck={false}
                className={cn("font-mono", FOCUS_RING)}
              />
              {refError || (refTaken && !refDirty) ? (
                <p id={`${refId}-error`} role="alert" className="text-xs text-pretty text-destructive">
                  {refError ?? words.ref_taken}
                </p>
              ) : null}
              <p id={`${refId}-hint`} className="text-xs text-pretty text-muted-foreground">
                En {from.name} es «{preview.ref_proposed}». Al cambiarla se vuelve a preparar la vista previa.
              </p>
            </form>

            {otherBlockers.length > 0 ? (
              <Section title="No se puede trasladar">
                <Callout tone="danger">
                  <ul className="flex list-disc flex-col gap-1 pl-4">
                    {otherBlockers.map((b) => (
                      <li key={b.code} className="text-pretty">
                        {blockerText(b.code, { from: from.name, to: to.name })}
                      </li>
                    ))}
                  </ul>
                </Callout>
              </Section>
            ) : null}

            {preview.keeps_answering.answers ? (
              <Callout tone="positive" title="El agente seguirá respondiendo">
                {preview.keeps_answering.reason === "unlimited"
                  ? `Tiene el consumo ilimitado encendido, y el traslado no lo cambia: su consumo lo asume Auphere hasta que lo apagues.`
                  : null}
              </Callout>
            ) : (
              <Callout tone="warning" title={`El agente no responderá hasta que ${to.name} le asigne saldo`}>
                Su bolsa llega vacía a {to.name} y no tiene el consumo ilimitado encendido.
              </Callout>
            )}

            <Section title="Viaja con el cliente">
              <DescriptionList
                layout="inline"
                dense
                items={[
                  { term: "Conversaciones", detail: COUNT.format(preview.travels.conversations), align: "end" },
                  { term: "Contactos", detail: COUNT.format(preview.travels.contacts), align: "end" },
                  { term: "Agentes", detail: COUNT.format(preview.travels.agents), align: "end" },
                  { term: "Canales", detail: COUNT.format(preview.travels.channels), align: "end" },
                  { term: "Conectores", detail: COUNT.format(preview.travels.connectors), align: "end" },
                ]}
                className={COUNTS_LIST}
              />
            </Section>

            <Section title="Las personas del cliente">
              <People preview={preview} to={to.name} />
            </Section>

            <Section title={`Se cierra en ${from.name}`}>
              <DescriptionList
                layout="inline"
                dense
                items={[
                  { term: "Claves de API (se revocan)", detail: COUNT.format(preview.closes.api_keys), align: "end" },
                  { term: "Máquinas emparejadas (se desenlazan)", detail: COUNT.format(preview.closes.machines), align: "end" },
                  { term: "Enlaces de alta (se revocan)", detail: COUNT.format(preview.closes.signup_links), align: "end" },
                  {
                    term: `Saldo de la bolsa que vuelve a ${from.name}`,
                    detail: formatMicrosExact(preview.closes.bag_balance_micros, preview.closes.bag_currency),
                    align: "end",
                  },
                ]}
                className={COUNTS_LIST}
              />
              <p className="text-xs text-pretty text-muted-foreground">
                Es el saldo de ahora: vuelve lo que quede al confirmar, con su movimiento en el libro de {from.name}.
              </p>
            </Section>

            <Section title={`Lo que ${to.name} no permite`}>
              <NotAllowed preview={preview} to={to.name} />
            </Section>

            {preview.repairs.length > 0 ? (
              <Section title="Se corrige">
                <ul className="flex list-disc flex-col gap-1 pl-4 text-pretty">
                  {preview.repairs.map((code) => (
                    <li key={code}>{repairText(code, { to: to.name })}</li>
                  ))}
                </ul>
              </Section>
            ) : null}

            {preview.receipt_by_destination ? (
              <p className="text-pretty text-muted-foreground">
                El recibo de este mes lo emite {to.name}, entero, el día 1 del mes siguiente. No se prorratea.
              </p>
            ) : null}
          </div>
        ) : null}

        {confirmError ? (
          <p
            ref={errorRef}
            tabIndex={-1}
            role="alert"
            className={cn("rounded-sm text-sm text-pretty text-destructive", FOCUS_RING)}
          >
            {confirmError}
          </p>
        ) : null}

        {refreshing ? (
          <p role="status" className="sr-only">
            Preparando la vista previa…
          </p>
        ) : null}

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose} disabled={confirming}>
            {closeOnly ? "Cerrar" : "Cancelar"}
          </Button>
          {preview === null && loading && !failure ? <Skeleton className="h-9 w-full sm:w-44" /> : null}
          {canCheckRef && !confirming ? (
            <Button type="submit" form={formId} disabled={refreshing}>
              {refreshing ? "Comprobando…" : "Comprobar la referencia"}
            </Button>
          ) : null}
          {/*
            Where focus goes after a check that found the reference free, so that a
            second Enter does nothing. Right before «Trasladar» in the DOM: it is the
            next Tab. Shown first on screen (left, or on top on a phone).
          */}
          {refFree ? (
            <p
              ref={freeLine}
              tabIndex={-1}
              className={cn(
                "order-last min-w-0 rounded-sm text-sm text-pretty wrap-anywhere sm:order-first sm:mr-auto sm:self-center",
                FOCUS_RING,
              )}
            >
              La referencia «{checkedRef}» está libre en {to.name}.
            </p>
          ) : null}
          {canConfirm || confirming ? (
            <Button
              type="button"
              onClick={() => void confirm()}
              disabled={confirming}
              className="h-auto min-h-9 py-2 whitespace-normal text-balance"
            >
              {confirming ? "Trasladando…" : `Trasladar a ${to.name}`}
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-2">
      <h3 id={id} className="text-sm font-medium text-balance wrap-anywhere">
        {title}
      </h3>
      {children}
    </section>
  );
}

/**
 * I23 (Luis, 2026-12-03: «Todas fuera, se reinvitan»): nobody of the client comes
 * in after the move. Its people, their pending invitations and their app phones
 * close, and the destination invites them again from the client's Acceso tab.
 */
function People({ preview, to }: { preview: PartnerMovePreview; to: string }) {
  const { people, invitations, phones } = preview.closes;
  if (people === 0 && invitations === 0 && phones === 0) {
    return <p className="text-pretty text-muted-foreground">Nadie del cliente tiene acceso ahora.</p>;
  }
  const lost =
    people > 0
      ? `${plural(people, "persona pierde", "personas pierden")} el acceso; ${to} tendrá que volver a ${
          people === 1 ? "invitarla" : "invitarlas"
        }.`
      : invitations > 0
        ? `${plural(invitations, "invitación pendiente se anula", "invitaciones pendientes se anulan")}; ${to} tendrá que volver a ${
            invitations === 1 ? "enviarla" : "enviarlas"
          }.`
        : `Los teléfonos de la app se cierran; ${to} tendrá que volver a invitar a quien haga falta.`;
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {/* A sentence, not a warning callout: those are `role="alert"`, and the preview already has its alerts. */}
      <p className="text-pretty font-medium">{lost}</p>
      <DescriptionList
        layout="inline"
        dense
        items={[
          { term: "Personas con acceso (lo pierden)", detail: COUNT.format(people), align: "end" },
          { term: "Invitaciones pendientes (se anulan)", detail: COUNT.format(invitations), align: "end" },
          { term: "Teléfonos de la app (se cierran)", detail: COUNT.format(phones), align: "end" },
        ]}
        className={COUNTS_LIST}
      />
      <p className="text-xs text-pretty text-muted-foreground">
        Sus datos, sus conversaciones y sus avisos se quedan con el cliente. {to} las verá como retiradas en la
        pestaña Acceso del cliente y las invita desde ahí; al aceptar, vuelven a entrar.
      </p>
    </div>
  );
}

function NotAllowed({ preview, to }: { preview: PartnerMovePreview; to: string }) {
  const { connectors, models, channel_betas } = preview.not_allowed;
  if (connectors.length === 0 && models.length === 0 && channel_betas.length === 0) {
    return <p className="text-pretty text-muted-foreground">Nada: {to} permite todo lo que el cliente usa hoy.</p>;
  }
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <ul className="flex list-disc flex-col gap-1 pl-4 text-pretty">
        {connectors.length > 0 ? (
          <li className="wrap-anywhere">Conectores: {connectors.join(", ")}</li>
        ) : null}
        {models.length > 0 ? (
          <li className="wrap-anywhere">
            Modelos: {models.map((m) => `${m.agent_name} (${m.model_id})`).join(", ")}
          </li>
        ) : null}
        {channel_betas.length > 0 ? (
          <li className="wrap-anywhere">
            Betas de canal: {channel_betas.map((c) => CHANNEL_BETA[c] ?? c).join(", ")}
          </li>
        ) : null}
      </ul>
      <p className="text-xs text-pretty text-muted-foreground">
        No impide el traslado. Es lo que el cliente usa hoy y {to} no tiene habilitado: revísalo con {to} antes de
        confirmar.
      </p>
    </div>
  );
}

/** The preview while it is read: the same blocks, as tall as the real ones. */
function PreviewSkeleton() {
  return (
    <div role="status" aria-label="Cargando la vista previa del traslado" className="flex min-w-0 flex-col gap-4">
      <Skeleton className="h-5 w-2/3" />
      <div className="flex flex-col gap-2">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="h-9 w-full" />
        <Skeleton className="h-3 w-3/4" />
      </div>
      <Skeleton className="h-16 w-full" />
      <div className="flex flex-col gap-2">
        <Skeleton className="h-4 w-36" />
        <Skeleton className="h-40 w-full" />
      </div>
      <div className="flex flex-col gap-2">
        <Skeleton className="h-4 w-44" />
        <Skeleton className="h-24 w-full" />
      </div>
      <Skeleton className="h-4 w-11/12" />
    </div>
  );
}

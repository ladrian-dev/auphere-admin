/**
 * Rich message bubble — Bloque B (operator observability).
 *
 * Renders one ``MessageOut`` row with the full observability stack
 * the operator needs to debug a turn at a glance:
 *
 * - Header: direction · format · intent · model · datetime · delivery status badge.
 * - Quoted-reply chip (when ``context_message_id`` is set).
 * - Body: the readable text (spec 103), or the plain content from an older API.
 * - **Interactive component preview** (B1): buttons / list / cta_url
 *   rendered as visual chips, not as raw JSON.
 * - **Media preview** (B1): icon + filename + size for image/audio/
 *   video/document outbounds.
 * - **Reaction line**: emoji + the wamid being reacted to.
 * - **Tool calls panel** (B2): per-call name + status + JSON args/result,
 *   color-coded by status (ok / skipped / error).
 * - **Outcome grader badge** (B3): pass/fail/skipped/error with the
 *   feedback string on hover when failed.
 * - **Raw content** (spec 103): the stored ``content``, folded, when it
 *   differs from the readable text — what the model reads, for diagnosis.
 * - **Footer** (B5): latency + cost + provider_message_id for support.
 *
 * The component is read-only — no actions. Pause / takeover lives in
 * the page header (existing ``AgentToggle``); per-message intervention
 * (e.g. "respond as operator on this thread") is Bloque C.
 */

import { Badge, Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@nexus/ui";
import type {
  InteractivePayload,
  MessageFormat,
  MessageOut,
  MessageStatus,
  OutcomeVerdict,
} from "@/lib/backend";
import { FOCUS_RING } from "@/lib/focus-ring";
import {
  formatBytes,
  formatCostUsd,
  formatLatency,
  fullDateTime,
  type BusinessZone,
} from "@/lib/format";

/**
 * Spec 103 (D1, D2; requisito 9.1): the API's readable text when it sends one —
 * `""` included, a file without a caption — else `content`, as before the 103.
 */
function readableOf(message: MessageOut): string | null {
  return typeof message.readable === "string" ? message.readable : null;
}

/** `zone`: the business's zone and format (spec 091, 6.2): the hour is its own. */
export function MessageBubble({ message, zone }: { message: MessageOut; zone: BusinessZone }) {
  const inbound = message.direction === "inbound";
  const readable = readableOf(message);
  const body = readable ?? message.content;
  // `min-w-0` and `wrap-anywhere`: the bubble is a row of the history's grid; a
  // long URL would otherwise widen it past the card, which clips it (measured
  // at 360 px: 619 px in a 326 px column). The tool call entry has its own.
  return (
    <div
      className={
        "flex min-w-0 flex-col gap-2 rounded-md border border-border px-3 py-2 " +
        (inbound ? "bg-status-info-bg " : "bg-muted/40")
      }
      data-testid={`message-bubble-${message.id}`}
    >
      <MessageHeader message={message} inbound={inbound} zone={zone} />
      {message.context_message_id ? (
        <QuotedReplyChip wamid={message.context_message_id} />
      ) : null}
      {body ? (
        <p className="text-sm whitespace-pre-wrap wrap-anywhere">
          {body}
        </p>
      ) : null}
      {message.interactive_payload ? (
        <InteractivePreview payload={message.interactive_payload} />
      ) : null}
      {message.media_kind ? <MediaPreview message={message} /> : null}
      {message.reaction_emoji ? (
        <ReactionLine
          emoji={message.reaction_emoji}
          wamid={message.reaction_target_wamid}
        />
      ) : null}
      {message.tool_calls.length > 0 ? (
        <ToolCallsPanel calls={message.tool_calls} />
      ) : null}
      {readable !== null && message.content && message.content !== readable ? (
        <RawContent content={message.content} />
      ) : null}
      <MessageFooter message={message} />
    </div>
  );
}

// ── header ────────────────────────────────────────────────────────────

function MessageHeader({
  message,
  inbound,
  zone,
}: {
  message: MessageOut;
  inbound: boolean;
  zone: BusinessZone;
}) {
  return (
    <div className="flex items-center justify-between gap-2 text-[10px] font-mono uppercase text-muted-foreground tabular-nums">
      <span
        className="flex items-center gap-2 flex-wrap tracking-eyebrow"
      >
        <span>{inbound ? "← Cliente" : "→ Agente"}</span>
        {message.format ? (
          <span data-testid="message-format">· {formatLabel(message.format)}</span>
        ) : null}
        {message.intent ? <span>· {message.intent}</span> : null}
        {message.model ? <span>· {message.model}</span> : null}
        {!inbound ? <StatusBadge status={message.status} /> : null}
        {message.outcome_overall ? (
          <OutcomeBadge
            verdict={message.outcome_overall}
            retries={message.outcome_retries}
            feedback={message.outcome_feedback}
          />
        ) : null}
      </span>
      {/* Spec 091: «9:30 p. m.» se lee en minúsculas; la cabecera va en mayúsculas. */}
      <span className="normal-case">{fullDateTime(message.created_at, zone)}</span>
    </div>
  );
}

/**
 * Spec 103 (requisito 9.1): each format in the operator's words. A format the
 * panel does not know yet shows as the API names it: this is a diagnostic
 * screen, and the name is better than nothing.
 */
const FORMAT_LABEL: Record<MessageFormat, string> = {
  text: "Texto",
  image: "Foto",
  sticker: "Sticker",
  audio: "Audio",
  video: "Vídeo",
  document: "Documento",
  location: "Ubicación",
  contacts: "Contacto",
  interactive_reply: "Botón elegido",
  order: "Pedido",
  shared: "Publicación compartida",
  story: "Historia",
  edit: "Edición",
  delete: "Borrado",
  unsupported: "No soportado",
  template: "Plantilla",
  interactive: "Botones o lista",
  reaction: "Reacción",
};

function formatLabel(format: string): string {
  return FORMAT_LABEL[format as MessageFormat] ?? format;
}

const STATUS_VARIANTS: Record<
  MessageStatus,
  { label: string; variant: "default" | "secondary" | "outline" | "destructive" }
> = {
  pending: { label: "Pendiente", variant: "outline" },
  sent: { label: "Enviado", variant: "secondary" },
  delivered: { label: "Entregado", variant: "default" },
  read: { label: "Leído", variant: "default" },
  failed: { label: "Falló", variant: "destructive" },
};

function StatusBadge({ status }: { status: MessageStatus }) {
  const spec = STATUS_VARIANTS[status] ?? STATUS_VARIANTS.pending;
  return (
    <Badge variant={spec.variant} className="text-[10px] uppercase">
      {spec.label}
    </Badge>
  );
}

// ── outcome grader badge (B3) ─────────────────────────────────────────

const OUTCOME_VARIANTS: Record<
  OutcomeVerdict,
  { label: string; className: string }
> = {
  pass: {
    label: "Pass",
    className:
      "border-status-positive-border bg-status-positive-bg text-status-positive-text  ",
  },
  fail: {
    label: "Fail",
    className:
      "border-status-danger-border bg-status-danger-bg text-status-danger-text  ",
  },
  skipped: {
    label: "Skipped",
    className: "border-muted-foreground/30 text-muted-foreground",
  },
  error: {
    label: "Error",
    className:
      "border-status-warning-border bg-status-warning-bg text-status-warning-text  ",
  },
};

function OutcomeBadge({
  verdict,
  retries,
  feedback,
}: {
  verdict: OutcomeVerdict;
  retries: number | null;
  feedback: string | null;
}) {
  const spec = OUTCOME_VARIANTS[verdict] ?? OUTCOME_VARIANTS.skipped;
  const trigger = (
    <span
      className={
        "rounded-full border px-2 py-1 text-[10px] uppercase font-medium " +
        spec.className
      }
      data-testid={`outcome-badge-${verdict}`}
    >
      {spec.label}
      {retries && retries > 0 ? (
        <span className="ml-1 opacity-70">· r{retries}</span>
      ) : null}
    </span>
  );
  if (!feedback) return trigger;
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger render={trigger} />
        <TooltipContent className="max-w-sm text-xs">
          {feedback}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

// ── quoted reply chip ─────────────────────────────────────────────────

function QuotedReplyChip({ wamid }: { wamid: string }) {
  return (
    <div className="text-[11px] text-muted-foreground italic border-l-2 border-muted-foreground/30 pl-2">
      ↪ respondiendo a{" "}
      <code className="font-mono text-[10px]">{wamid.slice(0, 24)}…</code>
    </div>
  );
}

// ── interactive preview (B1) ──────────────────────────────────────────

function InteractivePreview({ payload }: { payload: InteractivePayload }) {
  return (
    <div
      className="grid gap-2 rounded-md border border-dashed border-muted-foreground/30 bg-background/60 p-2"
      data-testid="interactive-preview"
    >
      <span className="text-[10px] font-mono uppercase text-muted-foreground">
        Componente interactivo
      </span>
      {payload.header ? (
        <p className="text-xs font-semibold">{payload.header}</p>
      ) : null}
      <p className="text-sm">{payload.body}</p>
      {payload.buttons ? <ButtonsRow buttons={payload.buttons} /> : null}
      {payload.list ? <ListPreview list={payload.list} /> : null}
      {payload.cta_url ? <CtaUrlPreview cta={payload.cta_url} /> : null}
      {payload.footer ? (
        <p className="text-[11px] text-muted-foreground italic">
          {payload.footer}
        </p>
      ) : null}
    </div>
  );
}

function ButtonsRow({
  buttons,
}: {
  buttons: NonNullable<InteractivePayload["buttons"]>;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {buttons.map((b) => (
        <span
          key={b.id}
          className="rounded-full border border-input bg-background px-3 py-1 text-xs"
          data-testid="interactive-button"
        >
          {b.title}
        </span>
      ))}
    </div>
  );
}

function ListPreview({
  list,
}: {
  list: NonNullable<InteractivePayload["list"]>;
}) {
  return (
    <div className="grid gap-1">
      <span className="text-[10px] font-mono uppercase text-muted-foreground">
        Botón: {list.button} · {list.items.length} ítems
      </span>
      <ul className="grid gap-1">
        {list.items.slice(0, 6).map((item) => (
          <li
            key={item.id}
            className="rounded-sm bg-muted/60 px-2 py-1 text-xs"
            data-testid="interactive-list-item"
          >
            <strong>{item.title}</strong>
            {item.description ? (
              <span className="text-muted-foreground"> — {item.description}</span>
            ) : null}
          </li>
        ))}
        {list.items.length > 6 ? (
          <li className="text-[11px] italic text-muted-foreground">
            +{list.items.length - 6} más
          </li>
        ) : null}
      </ul>
    </div>
  );
}

function CtaUrlPreview({
  cta,
}: {
  cta: NonNullable<InteractivePayload["cta_url"]>;
}) {
  return (
    <div className="flex items-center gap-2">
      <span
        className="rounded-md border border-primary/40 bg-primary/10 px-3 py-1 text-xs font-medium"
        data-testid="interactive-cta-url"
      >
        {cta.text}
      </span>
      <code className="text-[11px] text-muted-foreground truncate">
        {cta.url}
      </code>
    </div>
  );
}

// ── media preview (B1) ────────────────────────────────────────────────

const MEDIA_ICONS: Record<string, string> = {
  image: "🖼️",
  audio: "🎙️",
  video: "🎞️",
  document: "📄",
};

function MediaPreview({ message }: { message: MessageOut }) {
  const kind = message.media_kind ?? "document";
  const icon = MEDIA_ICONS[kind] ?? "📎";
  return (
    <div
      className="flex items-center gap-2 rounded-md bg-muted/50 px-2 py-2"
      data-testid={`media-preview-${kind}`}
    >
      <span className="text-base" aria-hidden="true">
        {icon}
      </span>
      <div className="flex flex-col gap-1 min-w-0">
        <span className="text-xs font-medium truncate">
          {message.media_filename ?? FORMAT_LABEL[kind as MessageFormat] ?? "Archivo"}
        </span>
        <span className="text-[10px] text-muted-foreground">
          {message.media_mime ?? "—"} · {formatBytes(message.media_size_bytes)}
        </span>
      </div>
      {message.media_transcript ? (
        <details className="ml-auto text-[10px] text-muted-foreground">
          <summary className="cursor-pointer">Transcripción</summary>
          <p className="mt-1 max-w-sm whitespace-pre-wrap text-xs italic">
            {message.media_transcript}
          </p>
        </details>
      ) : null}
    </div>
  );
}

// ── reaction line ─────────────────────────────────────────────────────

function ReactionLine({
  emoji,
  wamid,
}: {
  emoji: string;
  wamid: string | null;
}) {
  return (
    <div
      className="flex items-center gap-2 text-xs text-muted-foreground"
      data-testid="reaction-line"
    >
      <span className="text-lg leading-none">{emoji}</span>
      {wamid ? (
        <span>
          reaccionó a{" "}
          <code className="font-mono text-[10px]">{wamid.slice(0, 16)}…</code>
        </span>
      ) : (
        <span>reacción</span>
      )}
    </div>
  );
}

// ── tool calls panel (B2) ─────────────────────────────────────────────

type ToolEnvelope = {
  tool?: string;
  intent?: string;
  status?: string;
  error?: string;
  result?: Record<string, unknown>;
};

const TOOL_STATUS_TONE: Record<string, string> = {
  ok: "border-status-positive-border bg-status-positive-bg ",
  "skipped:not_in_whitelist":
    "border-status-warning-border bg-status-warning-bg ",
  "skipped:dry_run":
    "border-status-warning-border bg-status-warning-bg ",
  error: "border-status-danger-border bg-status-danger-bg ",
};

function ToolCallsPanel({ calls }: { calls: Array<Record<string, unknown>> }) {
  return (
    <details
      className="text-xs text-muted-foreground"
      data-testid="tool-calls-panel"
    >
      <summary className="cursor-pointer font-mono">
        {calls.length} tool call{calls.length === 1 ? "" : "s"}
      </summary>
      <div className="mt-2 grid gap-2">
        {calls.map((raw, idx) => {
          const envelope = raw as ToolEnvelope;
          const status = envelope.status ?? "ok";
          const tone =
            TOOL_STATUS_TONE[status] ??
            "border-border bg-muted/30";
          return (
            <div
              key={idx}
              // `min-w-0`: a grid item; without it the `<pre>` sets its width and the card clips it.
              className={"min-w-0 rounded-md border px-2 py-2 " + tone}
              data-testid="tool-call-entry"
            >
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="font-mono font-medium">
                  {envelope.tool ?? "(unnamed)"}
                </span>
                <span className="font-mono uppercase tracking-wider text-[10px]">
                  {status}
                </span>
              </div>
              {envelope.error ? (
                <p className="mt-1 text-status-danger-text ">
                  {envelope.error}
                </p>
              ) : null}
              {envelope.result &&
              Object.keys(envelope.result).length > 0 ? (
                <pre className="mt-1 overflow-x-auto rounded bg-background/60 p-2 text-[10px] leading-tight">
                  {JSON.stringify(envelope.result, null, 2)}
                </pre>
              ) : null}
            </div>
          );
        })}
      </div>
    </details>
  );
}

// ── raw content (spec 103) ────────────────────────────────────────────

/** What is stored and the model reads, markers and all, folded: for diagnosis only. */
function RawContent({ content }: { content: string }) {
  return (
    <details className="text-xs text-muted-foreground" data-testid="raw-content">
      <summary
        className={
          "min-h-6 w-fit cursor-pointer rounded-sm py-1 font-mono " + FOCUS_RING
        }
      >
        Contenido en crudo
      </summary>
      <pre className="mt-1 overflow-x-auto whitespace-pre-wrap wrap-anywhere rounded-sm bg-background/60 p-2 font-mono text-xs">
        {content}
      </pre>
    </details>
  );
}

// ── footer (B5) ───────────────────────────────────────────────────────

function MessageFooter({ message }: { message: MessageOut }) {
  const hasTelemetry =
    message.latency_ms !== null ||
    message.cost_usd !== null ||
    message.provider_message_id !== null ||
    message.attempts > 1 ||
    message.failure_code !== null;
  if (!hasTelemetry) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] font-mono text-muted-foreground tabular-nums border-t border-border/50 pt-1">
      {message.latency_ms !== null ? (
        <span>⏱ {formatLatency(message.latency_ms)}</span>
      ) : null}
      {message.cost_usd !== null ? (
        <span>💰 {formatCostUsd(message.cost_usd)}</span>
      ) : null}
      {message.attempts > 1 ? (
        <span title="Intentos de envío">⟲ {message.attempts}</span>
      ) : null}
      {message.failure_code ? (
        <span
          className="text-status-danger-text "
          title={message.last_error ?? undefined}
        >
          err:{message.failure_code}
        </span>
      ) : null}
      {message.provider_message_id ? (
        <span className="truncate" title={message.provider_message_id}>
          wamid:{message.provider_message_id.slice(0, 12)}…
        </span>
      ) : null}
    </div>
  );
}

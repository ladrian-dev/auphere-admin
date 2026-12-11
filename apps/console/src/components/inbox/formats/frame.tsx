"use client";

import { AlertTriangle, ExternalLink as ExternalIcon, type LucideIcon } from "lucide-react";
import * as React from "react";

import { Button, cn } from "@nexus/ui";

import { useT } from "@/i18n/client";

/**
 * Spec 103: the pieces every format shares — the card each one sits in, the
 * outside link, and the states of a file (6.1). Inside the bubble that already
 * exists: the same radii, paddings and tones as the text and the file box of
 * the Inbox, nothing new to learn.
 */

/**
 * Who sent it decides the surface, as the bubble already does: the customer
 * and the agent's files on `muted`, the agent's own words on the primary tint,
 * a person of the business on ink.
 */
export type Tone = "muted" | "agent" | "inverse";

export const surface: Record<Tone, string> = {
  muted: "bg-muted text-foreground",
  // Primary at 15 % — not `accent-soft`, which does not follow the theme (message-bubble.tsx).
  agent: "bg-primary/15 text-foreground",
  inverse: "bg-bg-inverse text-fg-on-dark",
};
/** Secondary text on each surface. On ink it stays the same ink-on colour: dimmed would fail contrast. */
export const quiet: Record<Tone, string> = {
  muted: "text-muted-foreground",
  agent: "text-muted-foreground",
  inverse: "text-fg-on-dark",
};

/** One card per format, named for the screen reader in the interface's language (7.1). */
export function FormatCard({
  label,
  format,
  tone,
  wide = false,
  children,
}: {
  label: string;
  format: string;
  tone: Tone;
  /** The cards with several lines (a place, a contact, an order) keep one width so the thread reads as a column. */
  wide?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      data-format={format}
      className={cn(
        "flex max-w-full min-w-0 flex-col items-start gap-1 rounded-md px-3 py-2 text-sm leading-relaxed text-pretty [overflow-wrap:anywhere]",
        wide && "w-64",
        surface[tone],
      )}
    >
      {children}
    </div>
  );
}

/** The title row of a card: its icon and what it is. */
export function CardTitle({ icon: Icon, children }: { icon: LucideIcon; children: React.ReactNode }) {
  return (
    <span className="flex min-w-0 items-center gap-2 font-medium">
      <Icon className="size-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0">{children}</span>
    </span>
  );
}

const focusRing = "rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

/**
 * A link out of the console (6.4): `http(s)` only — the caller passes what
 * `httpUrl`/`mapUrl` let through —, a new tab with no handle back to the Inbox,
 * and 24 px tall at least (WCAG 2.5.8).
 */
export function OutsideLink({ href, tone, children }: { href: string; tone: Tone; children: React.ReactNode }) {
  const t = useT();
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={cn(
        "inline-flex min-h-6 items-center gap-1 text-sm font-medium underline underline-offset-4",
        tone === "inverse" ? "text-fg-on-dark" : "text-foreground",
        focusRing,
      )}
    >
      {children}
      <ExternalIcon className="size-3 shrink-0" aria-hidden="true" />
      <span className="sr-only"> ({t("inbox.ad.opens")})</span>
    </a>
  );
}

/** A link to the file itself, through the BFF route: open it or save it. */
export function FileLink({ href, download, tone, children }: { href: string; download?: boolean; tone: Tone; children: React.ReactNode }) {
  return (
    <a
      href={href}
      {...(download ? { download: "" } : { target: "_blank", rel: "noopener noreferrer" })}
      className={cn(
        "inline-flex min-h-6 items-center gap-1 text-sm font-medium underline underline-offset-4",
        tone === "inverse" ? "text-fg-on-dark" : "text-foreground",
        focusRing,
      )}
    >
      {children}
    </a>
  );
}

// ── the states of a file (6.1) ──────────────────────────────────────────

const REDUCE = "(prefers-reduced-motion: reduce)";
function subscribe(onChange: () => void) {
  const mq = window.matchMedia?.(REDUCE);
  mq?.addEventListener?.("change", onChange);
  return () => mq?.removeEventListener?.("change", onChange);
}
/** `prefers-reduced-motion`, live: a sticker stops if the person turns it on (7.3). */
export function usePrefersReducedMotion(): boolean {
  return React.useSyncExternalStore(
    subscribe,
    () => Boolean(window.matchMedia?.(REDUCE)?.matches),
    () => false,
  );
}

export type Phase = "loading" | "ready" | "error";
/**
 * Loading until the file says it arrived, error if it does not. «Reintentar»
 * mounts a new element (`key={attempt}`): the route answers `no-store`, so the
 * browser asks again — no `blob:` URL, which the console's CSP does not allow.
 */
export function useFileLoad() {
  const [attempt, setAttempt] = React.useState(0);
  const [phase, setPhase] = React.useState<Phase>("loading");
  return {
    attempt,
    phase,
    loaded: React.useCallback(() => setPhase((p) => (p === "loading" ? "ready" : p)), []),
    failed: React.useCallback(() => setPhase("error"), []),
    retry: React.useCallback(() => {
      setAttempt((a) => a + 1);
      setPhase("loading");
    }, []),
  };
}

/**
 * What stands for a file that is not shown: empty (no copy was kept), error
 * (it did not load, with «Reintentar») or partial (this browser does not play
 * that format, with «Descargar»). Always says what kind of file it was.
 */
export function FileNotice({
  label,
  icon: Icon,
  tone,
  format,
  message,
  onRetry,
  children,
}: {
  label: string;
  icon: LucideIcon;
  tone: Tone;
  format: string;
  message: string;
  onRetry?: () => void;
  children?: React.ReactNode;
}) {
  const t = useT();
  return (
    <div
      role="group"
      aria-label={label}
      data-format={format}
      className={cn("flex w-64 max-w-full min-w-0 flex-col items-start gap-1 rounded-md px-3 py-2 text-sm", surface[tone])}
    >
      <span className="flex min-w-0 items-center gap-2 font-medium">
        <Icon className="size-4 shrink-0" aria-hidden="true" />
        <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span>
      </span>
      <span className={cn("flex items-center gap-1 text-xs", quiet[tone])}>
        <AlertTriangle className="size-3 shrink-0" aria-hidden="true" />
        <span>{message}</span>
      </span>
      {children || onRetry ? (
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {onRetry ? (
            <Button type="button" variant="outline" size="sm" onClick={onRetry}>
              {t("inbox.thread.retry")}
            </Button>
          ) : null}
          {children}
        </span>
      ) : null}
    </div>
  );
}

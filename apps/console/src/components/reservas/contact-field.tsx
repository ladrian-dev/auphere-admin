"use client";

import { MessageCircle, X } from "lucide-react";
import * as React from "react";

import { Button, Field, Input, Skeleton, cn, type FieldA11y } from "@nexus/ui";

import { searchContactsAction } from "@/app/(console)/reservas/actions";
import { BrandLogo, hasBrandLogo } from "@/components/brand-logo";
import { atUsername } from "@/components/inbox/inbox-model";
import { useT } from "@/i18n/client";
import type { MessageKey } from "@/i18n/messages";
import type { ActionResult } from "@/lib/actions";
import type { ContactSummary, ContactsPage } from "@/lib/backend/contacts";
import { settleAction } from "@/lib/settle-action";

import { useActionLoad } from "./model/use-load";
import { SESSION_EXPIRED } from "./model/vocab";
import { signInHref } from "./session";
import { FailureLine } from "./shared";

/** Spec 086 (R6): a pause in the typing before asking, and the API's page (8). */
const PAUSE_MS = 250;
const PAGE = 8;

/**
 * Whether `query` is worth asking for (R6): two characters, or three digits
 * when it reads as a phone — fewer would match half the contacts, and the API
 * refuses them.
 */
export function searchable(query: string): boolean {
  const q = query.trim();
  if (q.length < 2) return false;
  if (/^[+\d\s().-]+$/.test(q)) return q.replace(/\D/g, "").length >= 3;
  return true;
}

/**
 * A contact's phone as the forms take it, with its country prefix: the API
 * keeps the digits only («34600111222»). Empty when it has none.
 */
export function phoneOf(c: ContactSummary): string {
  const p = (c.phone ?? "").trim();
  if (!p) return "";
  return p.startsWith("+") ? p : `+${p}`;
}

/**
 * Whether booking for this contact has to ask for a phone (spec 086, 2.4). Not when it
 * has one, nor when it writes by WhatsApp without a visible phone: that is a contact known
 * by its BSUID, which the API reaches there and never gives a typed phone to. If the API
 * still answers `phone_required`, the dialog says so and the person types it.
 */
export function needsAPhone(c: ContactSummary): boolean {
  return !phoneOf(c) && !c.channels.includes("whatsapp");
}

/** The name a booking gets from a contact; one without a name goes by its @username or phone. */
function nameOf(c: ContactSummary): string {
  return c.name.trim() || atUsername(c.username) || phoneOf(c);
}

/** What tells a contact apart in a list: its @username and its phone, those it has. */
function detailOf(c: ContactSummary): string {
  return [atUsername(c.username), phoneOf(c) || null].filter(Boolean).join(" · ");
}

// ── the state of the field ───────────────────────────────────────────────

/** `brought`: the phone the contact picked put in the field ("" = none: it had none, or one was typed). */
type ChoiceState = { name: string; phone: string; picked: ContactSummary | null; brought: string };

export type ContactChoice = ChoiceState & {
  /** The contact picked, to send as `customer_id`; `null` = none (the API decides by the phone). */
  customerId: string | null;
  /** The contact picked has no phone: the dialog asks for one next to the field (2.4). */
  needsPhone: boolean;
  /** Something changed since the dialog opened (a prefilled contact is not a change). */
  dirty: boolean;
  /** Typing the name: a contact picked goes (the name is no longer its own). */
  setName: (name: string) => void;
  setPhone: (phone: string) => void;
  pick: (contact: ContactSummary) => void;
  /** Lets the contact go, with the phone it brought if nobody touched it. */
  clear: () => void;
  /** Lets the contact go and keeps what is written (the API said it no longer exists). */
  drop: () => void;
  /** Empty again, after a write that went well. */
  reset: () => void;
};

const empty: ChoiceState = { name: "", phone: "", picked: null, brought: "" };

const fromContact = (c: ContactSummary): ChoiceState => ({ name: nameOf(c), phone: phoneOf(c), picked: c, brought: phoneOf(c) });

/** The phone that came with the contact goes with it, if it is still the one written; a typed one stays. */
const withoutContact = (s: ChoiceState): ChoiceState => ({
  ...s,
  picked: null,
  brought: "",
  phone: s.picked && s.brought && s.phone === s.brought ? "" : s.phone,
});

const differs = (a: ChoiceState, b: ChoiceState) =>
  a.name.trim() !== b.name.trim() || a.phone.trim() !== b.phone.trim() || (a.picked?.id ?? null) !== (b.picked?.id ?? null);

/**
 * The client of «Nueva reserva», of the waitlist and of a walk-in (spec 086,
 * requisito 2): the name and the phone written, and the contact picked, if
 * any. `initial` is a contact already picked (the Inbox's «Crear reserva»).
 */
export function useContactChoice(initial: ContactSummary | null = null): ContactChoice {
  const [state, setState] = React.useState<ChoiceState>(() => (initial ? fromContact(initial) : empty));
  const [start, setStart] = React.useState(state);
  // A contact that arrives once the dialog is open (the Inbox's link, read
  // meanwhile) is taken as if it had been there from the start — not a change
  // to ask about on closing —, but only while nothing was written: what the
  // person did meanwhile wins.
  const [given, setGiven] = React.useState(initial);
  if (given !== initial) {
    setGiven(initial);
    if (initial && !differs(state, start)) {
      const arrived = fromContact(initial);
      setState(arrived);
      setStart(arrived);
    }
  }
  return React.useMemo(
    () => ({
      ...state,
      customerId: state.picked?.id ?? null,
      needsPhone: state.picked !== null && needsAPhone(state.picked),
      dirty: differs(state, start),
      setName: (name) => setState((s) => ({ ...(s.picked ? withoutContact(s) : s), name })),
      setPhone: (phone) => setState((s) => ({ ...s, phone })),
      // A phone already typed is the person's: the contact's does not overwrite it
      // (it goes on the booking, and the API says if it is another contact's).
      pick: (c) =>
        setState((s) => {
          const typed = withoutContact(s).phone;
          return typed.trim() ? { name: nameOf(c), phone: typed, picked: c, brought: "" } : fromContact(c);
        }),
      clear: () => setState(withoutContact),
      drop: () => setState((s) => ({ ...s, picked: null, brought: "" })),
      reset: () => setState(empty),
    }),
    [state, start],
  );
}

// ── the field ────────────────────────────────────────────────────────────

type FieldProps = {
  choice: ContactChoice;
  /**
   * The person can see the client's Inbox (requisito 2.8). Without it the field
   * is the one of today — a name — with no suggestions and nothing said about
   * what is missing (§V).
   */
  enabled: boolean;
  label: string;
  required?: boolean;
  requiredLabel?: string;
  optionalLabel?: string;
  error?: string | null;
  hint?: string | null;
  placeholder?: string;
  /** The person left the field (the dialog shows what is missing from then on). */
  onBlur?: () => void;
  /**
   * The contact of the Inbox's «Crear reserva» is still being read: a
   * placeholder chip stands where it goes, until it arrives or something is
   * written (spec 086, UI review).
   */
  loading?: boolean;
  /**
   * The list takes its place in the flow, pushing what is below, instead of
   * lying over it: for a short dialog that scrolls (the walk-in), where a list
   * laid over the little below the field would be cut at the dialog's edge.
   */
  inline?: boolean;
};

/**
 * The client field (spec 086, requisitos 2.1–2.8, R6): typing two letters (or
 * three digits) asks for the client's contacts after a pause, and offers them
 * with their channel and their @username or phone. Picking one fixes the
 * contact the booking goes to, shown as a chip that can be taken away; typing
 * again lets it go. A name that matches nobody is simply a new client.
 *
 * The ARIA combobox pattern (APG «list autocomplete»): the input keeps the
 * focus, the options are pointed at with `aria-activedescendant`, the arrows
 * move, Enter picks, Escape closes the list without closing the dialog. The
 * list opens under the field, inside the dialog: a portal would sit outside
 * its focus trap.
 */
export function ContactField({
  choice,
  enabled,
  label,
  required,
  requiredLabel,
  optionalLabel,
  error,
  hint,
  placeholder,
  onBlur,
  loading = false,
  inline = false,
}: FieldProps) {
  return (
    <Field label={label} required={required} requiredLabel={requiredLabel} optionalLabel={optionalLabel} error={error} hint={hint}>
      {(a11y) =>
        enabled ? (
          <ContactCombobox a11y={a11y} choice={choice} placeholder={placeholder} onBlur={onBlur} loading={loading} inline={inline} />
        ) : (
          <Input
            {...a11y}
            value={choice.name}
            onChange={(e) => choice.setName(e.target.value)}
            onBlur={onBlur}
            placeholder={placeholder}
            autoComplete="off"
            maxLength={120}
          />
        )
      }
    </Field>
  );
}

function channelName(t: (key: MessageKey) => string, kind: string): string {
  if (kind === "whatsapp" || kind === "instagram" || kind === "messenger") return t(`inbox.channel.${kind}` as MessageKey);
  return kind.charAt(0).toLocaleUpperCase() + kind.slice(1);
}

/**
 * The marks overlap, each ringed in the colour of what is behind it: the list's
 * (and the active option's) or the chip's.
 */
const MARK_RING = {
  list: "ring-popover group-aria-selected:ring-accent",
  chip: "ring-muted",
} as const;

function ChannelMarks({ channels, on }: { channels: string[]; on: keyof typeof MARK_RING }) {
  if (channels.length === 0) return null;
  return (
    <span aria-hidden="true" className="flex shrink-0 -space-x-1">
      {channels.map((kind) =>
        hasBrandLogo(kind) ? (
          <BrandLogo key={kind} brand={kind} size="sm" className={cn("ring-2", MARK_RING[on])} />
        ) : (
          <span key={kind} className={cn("grid size-6 place-items-center rounded-sm bg-muted text-muted-foreground ring-2", MARK_RING[on])}>
            <MessageCircle className="size-3" />
          </span>
        ),
      )}
    </span>
  );
}

function ContactCombobox({
  a11y,
  choice,
  placeholder,
  onBlur,
  loading,
  inline,
}: {
  a11y: FieldA11y;
  choice: ContactChoice;
  placeholder?: string;
  onBlur?: () => void;
  loading: boolean;
  inline: boolean;
}) {
  const t = useT();
  const listId = `${a11y.id}-contacts`;
  const inputRef = React.useRef<HTMLInputElement>(null);
  const [open, setOpen] = React.useState(false);
  const [active, setActive] = React.useState(-1);
  const [retries, setRetries] = React.useState(0);

  const query = choice.name.trim();
  const asking = open && choice.picked === null && searchable(query);
  const result = useActionLoad<ContactsPage>(
    asking ? `${query}|${retries}` : null,
    async (): Promise<ActionResult<ContactsPage>> => {
      const res = await settleAction(searchContactsAction({ q: query }));
      // A query the API does not take (422) matches nobody: it is not a failure to show.
      return !res.ok && res.status === 422 ? { ok: true, data: { items: [] } } : res;
    },
    { delayMs: PAUSE_MS },
  );

  // While the next answer travels, the last list stays (marked busy) instead of
  // flashing the skeleton at every key; the skeleton is for the first wait.
  const [kept, setKept] = React.useState<ContactSummary[] | null>(null);
  const fresh = result.kind === "ok" ? result.data.items : null;
  if (fresh && fresh !== kept) setKept(fresh);
  if (!asking && kept !== null) setKept(null);
  const items = fresh ?? (result.kind === "loading" ? kept : null);
  const busy = result.kind === "loading";
  // A new list starts with no option pointed at.
  const [seen, setSeen] = React.useState(items);
  if (seen !== items) {
    setSeen(items);
    setActive(-1);
  }

  const listed = asking && items !== null && items.length > 0;
  const activeId = listed && active >= 0 && items[active] ? `${listId}-${items[active].id}` : undefined;

  React.useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest" });
  }, [activeId]);

  function close() {
    setOpen(false);
    setActive(-1);
  }

  function pick(c: ContactSummary) {
    choice.pick(c);
    close();
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    const n = listed ? items.length : 0;
    switch (e.key) {
      case "ArrowDown":
      case "ArrowUp": {
        e.preventDefault();
        if (!open) {
          if (choice.picked === null && searchable(query)) setOpen(true);
          return;
        }
        if (n === 0) return;
        const down = e.key === "ArrowDown";
        setActive((i) => (down ? (i + 1) % n : i <= 0 ? n - 1 : i - 1));
        return;
      }
      case "Enter":
        if (listed && active >= 0 && items[active]) {
          e.preventDefault();
          pick(items[active]);
        }
        return;
      case "Escape":
        // The list closes; the dialog under it stays (it would close on this same key).
        if (open) {
          e.preventDefault();
          e.stopPropagation();
          close();
        }
        return;
    }
  }

  const count = !asking || busy || items === null ? "" : items.length === 0 ? t("reservas.contact.count.none") : items.length === 1 ? t("reservas.contact.count.one") : t("reservas.contact.count.other", { count: items.length });
  // What the status region says: how many matched while searching, and which contact is picked once one is
  // (picked from the list or arrived from the Inbox's link) — a pick that empties the region is not heard.
  const said = count || (choice.picked ? t("reservas.contact.chosen", { name: nameOf(choice.picked) }) : "");
  // The Inbox's contact on its way: its placeholder, until it lands or something is written.
  const waiting = loading && choice.picked === null && !choice.dirty;

  return (
    <div
      className="flex min-w-0 flex-col gap-2"
      onBlur={(e) => {
        // Leaving the field closes the list; moving to «Reintentar» or to the chip's button does not.
        if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
        close();
        onBlur?.();
      }}
    >
      {/* The list hangs from the input's own box: whatever goes below the field (the chip, its placeholder) does not move it. */}
      <div className="relative min-w-0">
        <Input
          {...a11y}
          ref={inputRef}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={listed}
          aria-controls={listed ? listId : undefined}
          aria-activedescendant={activeId}
          value={choice.name}
          onChange={(e) => {
            choice.setName(e.target.value);
            setOpen(searchable(e.target.value));
            setActive(-1);
          }}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          autoComplete="off"
          spellCheck={false}
          maxLength={120}
        />
        {asking ? (
          <div
            data-slot="contact-suggestions"
            // Under the input, never taller than 18rem or 40 % of the dynamic viewport, whichever is less,
            // scrolling inside. Laid over what follows, or in the flow (`inline`).
            className={cn(
              "mt-1 max-h-[min(18rem,40dvh)] overflow-y-auto rounded-md bg-popover p-1 text-popover-foreground shadow-md ring-1 ring-foreground/10",
              !inline && "absolute inset-x-0 top-full z-50",
            )}
          >
            {result.kind === "error" && result.code === SESSION_EXPIRED ? (
              // The session expired: retrying would fail again. To sign in and back.
              <div className="px-2 py-2">
                <FailureLine failure={{ text: t("reservas.error.sessionExpired"), signIn: signInHref() }} />
              </div>
            ) : result.kind === "error" && (result.status === 401 || result.status === 403) ? (
              // Not allowed to see the client's contacts: said once, plainly; the name goes on as a new client.
              <div className="px-2 py-2">
                <FailureLine failure={{ text: t("reservas.contact.forbidden"), signIn: null }} />
              </div>
            ) : result.kind === "error" ? (
              <div role="alert" className="flex flex-wrap items-center gap-2 px-2 py-2 text-sm text-pretty">
                <span className="text-destructive">{t("reservas.contact.error")}</span>
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  onClick={() => {
                    inputRef.current?.focus();
                    setRetries((n) => n + 1);
                  }}
                >
                  {t("common.retry")}
                </Button>
              </div>
            ) : items === null ? (
              <div role="status" aria-label={t("reservas.contact.searching")} className="flex flex-col gap-1 p-1">
                {[0, 1, 2].map((i) => (
                  <div key={i} className="flex min-h-10 items-center gap-3 px-1">
                    <Skeleton className="size-6 shrink-0 rounded-sm" />
                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <Skeleton className="h-4 w-1/2" />
                      <Skeleton className="h-3 w-1/3" />
                    </div>
                  </div>
                ))}
              </div>
            ) : items.length === 0 ? (
              <p aria-hidden="true" className="px-2 py-2 text-sm text-muted-foreground text-pretty">
                {t("reservas.contact.empty")}
              </p>
            ) : (
              <>
                <ul id={listId} role="listbox" aria-label={t("reservas.contact.list")} aria-busy={busy || undefined} className={cn("flex flex-col", busy && "opacity-60")}>
                  {items.map((c, i) => {
                    const detail = detailOf(c);
                    return (
                      <li
                        key={c.id}
                        id={`${listId}-${c.id}`}
                        role="option"
                        aria-selected={i === active}
                        // The input keeps the focus: a press on an option must not blur it first.
                        onMouseDown={(e) => e.preventDefault()}
                        onMouseEnter={() => setActive(i)}
                        onClick={() => pick(c)}
                        // The active option is told by more than its colour (WCAG 2.4.7, 1.4.11): an inset ring
                        // in the focus colour, 3:1 on the accent and on the popover (`contrast.test.ts`).
                        className="group flex min-h-10 cursor-pointer items-center gap-3 rounded-sm px-2 py-1 text-sm aria-selected:bg-accent aria-selected:text-accent-foreground aria-selected:ring-2 aria-selected:ring-ring aria-selected:ring-inset"
                      >
                        <ChannelMarks channels={c.channels} on="list" />
                        <span className="flex min-w-0 flex-1 flex-col">
                          <span className="truncate font-medium">{nameOf(c)}</span>
                          {detail ? <span className="truncate text-xs text-muted-foreground">{detail}</span> : null}
                        </span>
                        {c.channels.length > 0 ? <span className="sr-only">{c.channels.map((k) => channelName(t, k)).join(", ")}</span> : null}
                      </li>
                    );
                  })}
                </ul>
                {items.length >= PAGE ? <p className="px-2 pt-1 text-xs text-muted-foreground text-pretty">{t("reservas.contact.more")}</p> : null}
              </>
            )}
          </div>
        ) : null}
      </div>
      {/* Always there, so a screen reader hears how many matched, and which contact is picked (WCAG 4.1.3). */}
      <p role="status" className="sr-only">
        {said}
      </p>
      {choice.picked ? (
        <div
          role="group"
          aria-label={t("reservas.contact.picked")}
          className="inline-flex max-w-full min-w-0 items-center gap-2 self-start rounded-full border border-border bg-muted p-1 text-sm"
        >
          <ChannelMarks channels={choice.picked.channels} on="chip" />
          <span className="min-w-0 truncate font-medium">{nameOf(choice.picked)}</span>
          {detailOf(choice.picked) ? <span className="min-w-0 truncate text-xs text-muted-foreground">{detailOf(choice.picked)}</span> : null}
          {choice.picked.channels.length > 0 ? (
            <span className="sr-only">{choice.picked.channels.map((k) => channelName(t, k)).join(", ")}</span>
          ) : null}
          <button
            type="button"
            aria-label={t("reservas.contact.clear", { name: nameOf(choice.picked) })}
            onClick={() => {
              choice.clear();
              inputRef.current?.focus();
            }}
            className="grid size-6 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors duration-(--duration-hover) hover:bg-background hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
      ) : waiting ? (
        <div
          role="status"
          aria-label={t("reservas.contact.loading")}
          className="inline-flex max-w-full min-w-0 items-center gap-2 self-start rounded-full border border-border p-1"
        >
          <Skeleton className="size-6 shrink-0 rounded-full" />
          <Skeleton className="h-4 w-28 max-w-full" />
          <span className="size-6 shrink-0" />
        </div>
      ) : null}
    </div>
  );
}

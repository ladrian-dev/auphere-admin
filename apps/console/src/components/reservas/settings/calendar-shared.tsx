"use client";

import { MoreHorizontal } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import {
  Button,
  Callout,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Skeleton,
} from "@nexus/ui";

import type { MessageKey } from "@/i18n/messages";
import type { StaffCalendar, StaffCalendarOption } from "@/lib/backend/reservas";

import { useReservas } from "../context";
import { failureMessage } from "../model/vocab";

/**
 * What a professional's row (`staff-calendars.tsx`) and the all-bookings
 * calendar's row (`center-calendar.tsx`, spec 100) share: the main action of
 * each state, the menu, choosing a calendar and the sentences of a failure.
 * Each row keeps its own words: «el calendario de Lucía» is not «el calendario
 * del centro».
 */

export type T = ReturnType<typeof useReservas>["t"];
export type Failure = { status: number; code?: string | null; info?: Record<string, unknown> };

/** Spec 100 (6.1): what `used_by` says when the all-bookings calendar uses it (`USED_BY_CENTER` in the API). */
export const USED_BY_CENTER = "center";
/** `?calendar_return=center`: the all-bookings calendar coming back from Google (spec 100, contract). */
export const CENTER_RETURN = "center";
/** What Google and the provider add to the way back, taken off so a reload doesn't say it again. */
export const RETURN_PARAMS = ["calendar_return", "status", "connectedAccountId", "connected_account_id", "appName"] as const;

const FAILURES: Record<string, MessageKey> = {
  unknown_calendar: "reservas.calendar.fail.unknown",
  calendar_not_connected: "reservas.calendar.fail.notConnected",
  calendar_unavailable: "reservas.calendar.fail.unavailable",
  calendar_disconnecting: "reservas.calendar.fail.disconnecting",
  calendar_already_connected: "reservas.calendar.fail.alreadyConnected",
};

export function failure(res: Failure, t: T): string {
  if (res.code === "calendar_in_use") {
    // Spec 100 (6.1): a professional's calendar can't be the all-bookings one, and it is said so, never «center».
    const by = res.info?.used_by;
    return by === USED_BY_CENTER ? t("reservas.calendar.fail.inUse.center") : t("reservas.calendar.fail.inUse", { name: String(by ?? "") });
  }
  const ours = res.code ? FAILURES[res.code] : undefined;
  if (ours) return t(ours);
  const f = failureMessage(res);
  return t(f.key as MessageKey, f.vars);
}

/** «Lo usa Lucía», or «Lo usa el calendario del centro» (spec 100, 6.1). */
export function usedByText(t: T, usedBy: string): string {
  return usedBy === USED_BY_CENTER ? t("reservas.calendar.usedBy.center") : t("reservas.calendar.usedBy", { name: usedBy });
}

const DAY_MS = 24 * 60 * 60 * 1000;
/** A browser clock a few minutes behind would make a new 7-day link say 8. */
const CLOCK_SKEW_MS = 10 * 60 * 1000;
/** Whole days left, rounded up: a link of 7 days says 7 until it has less than 6 left. */
export function daysLeft(expiresAt: string): number {
  return Math.max(1, Math.ceil((Date.parse(expiresAt) - Date.now() - CLOCK_SKEW_MS) / DAY_MS));
}

/**
 * Who asked for the live link (097 data-model.md, «Lo que ve cada uno»): the API
 * says `console:<email>` (the partner) or `client:<email>` (the client). Only
 * an email is shown; any other actor, nothing.
 */
export function askedBy(createdBy: string): string | null {
  const who = createdBy.slice(createdBy.indexOf(":") + 1);
  return who.includes("@") ? who : null;
}

/** The link to the clipboard; `false` when it could not be written there. */
export async function copied(url: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(url);
    return true;
  } catch {
    return false;
  }
}

/** A link sent and still alive; once connected, it no longer matters. */
export const liveLink = (cal: StaffCalendar) => (cal.status !== "connected" ? (cal.link ?? null) : null);

/** The one thing that resolves each state (spec 043, R12.1): everything else is in the menu. */
export type Primary = "connect" | "reconnect" | "otherAccount" | "check" | "retry" | "choose" | "sendLink" | "copyAgain" | null;

/** What a row may offer, from the actions injected: what is not there is not offered. */
export type Can = {
  /** «Ir a Google» from here: the client's console. Without it, the row speaks of the link's page. */
  connect: boolean;
  link: boolean;
  revoke: boolean;
  look: boolean;
  /** Choosing needs the account's calendars and the write; the partner has neither (097 9.3, 100 6.4). */
  choose: boolean;
  disconnect: boolean;
};

/** The states the 7-day link resolves for whoever cannot connect from here (spec 097, 7.4). */
const SENDS_LINK: ReadonlySet<StaffCalendar["status"]> = new Set(["none", "needs_calendar", "needs_reauth", "error"]);

export function primaryOf(cal: StaffCalendar): Primary {
  switch (cal.status) {
    case "none":
      return "connect";
    case "pending":
      return "check";
    case "needs_reauth":
      return "reconnect";
    case "needs_calendar":
      return cal.last_error === "no_calendar" ? "otherAccount" : "choose";
    case "error":
      if (cal.last_error === "new_account_refused") return "otherAccount";
      return cal.last_error === "calendar_gone" ? "choose" : "retry";
    default:
      return null;
  }
}

/** The row's main action, if its action is injected; otherwise none. */
function offered(primary: Primary, can: Can): Primary {
  switch (primary) {
    case "connect":
    case "reconnect":
    case "otherAccount":
      return can.connect ? primary : null;
    case "check":
    case "retry":
      return can.look ? primary : null;
    case "choose":
      return can.choose ? primary : null;
    default:
      return null;
  }
}

/**
 * Spec 097 (7.3, 7.4): with a live link, «Copiar de nuevo». Whoever cannot
 * connect from here (the partner) resolves the broken states by sending the
 * link. Otherwise, the main action of today, if injected.
 */
export function rowActions(cal: StaffCalendar, can: Can): { primary: Primary; displaced: Primary } {
  const base: Primary = !can.connect && can.link && SENDS_LINK.has(cal.status) ? "sendLink" : offered(primaryOf(cal), can);
  if (!(liveLink(cal) && can.link)) return { primary: base, displaced: null };
  // A live link is only spent once connected with a calendar: what the state asks for goes to the menu.
  return { primary: "copyAgain", displaced: base === "sendLink" ? null : base };
}

/** What a displaced main action says in the menu. */
const DISPLACED_LABEL: Partial<Record<NonNullable<Primary>, MessageKey>> = {
  connect: "reservas.calendar.connectHere",
  reconnect: "reservas.calendar.reconnect",
  otherAccount: "reservas.calendar.otherAccount",
  check: "reservas.calendar.check",
  retry: "common.retry",
  choose: "reservas.calendar.choose",
};

export type Opening = "connect" | "choose" | "disconnect";

/** The row's main button. `aria` says it with whose calendar it is. */
export function CalendarPrimary({
  primary,
  busy,
  aria,
  onLink,
  onLook,
  onOpen,
}: {
  primary: Primary;
  busy: boolean;
  aria: (primary: NonNullable<Primary>) => string;
  onLink: () => void;
  onLook: () => void;
  onOpen: (kind: Opening) => void;
}) {
  const { t } = useReservas();
  if (primary === null) return null;
  if (primary === "sendLink" || primary === "copyAgain") {
    return (
      <Button size="xs" variant="outline" loading={busy} disabled={busy} aria-label={aria(primary)} onClick={onLink}>
        {t(primary === "sendLink" ? "reservas.calendar.link.send" : "reservas.calendar.link.again")}
      </Button>
    );
  }
  if (primary === "check" || primary === "retry") {
    return (
      <Button size="xs" variant="outline" loading={busy} disabled={busy} aria-label={aria(primary)} onClick={onLook}>
        {t(primary === "check" ? "reservas.calendar.check" : "common.retry")}
      </Button>
    );
  }
  if (primary === "choose") {
    return (
      <Button size="xs" variant="outline" aria-label={aria(primary)} onClick={() => onOpen("choose")}>
        {t("reservas.calendar.choose")}
      </Button>
    );
  }
  return (
    <Button size="xs" variant="outline" aria-label={aria(primary)} onClick={() => onOpen("connect")}>
      {t(primary === "connect" ? "reservas.calendar.connect" : primary === "reconnect" ? "reservas.calendar.reconnect" : "reservas.calendar.otherAccount")}
    </Button>
  );
}

/** The rest of what a row can do, after its main action; destructive last (Apple HIG). */
export function CalendarMenu({
  calendar,
  can,
  primary,
  displaced,
  label,
  onOpen,
  onLook,
  onRevoke,
}: {
  calendar: StaffCalendar;
  can: Can;
  primary: Primary;
  /** The main action «Copiar de nuevo» took the place of: still one click away. */
  displaced: Primary;
  /** The trigger's name: whose calendar these options are for. */
  label: string;
  onOpen: (kind: Opening) => void;
  onLook: () => void;
  onRevoke: () => void;
}) {
  const { t } = useReservas();
  const status = calendar.status;
  const displacedLabel = displaced ? DISPLACED_LABEL[displaced] : undefined;
  const runDisplaced = () =>
    displaced === "check" || displaced === "retry" ? onLook() : onOpen(displaced === "choose" ? "choose" : "connect");
  const displacedConnects = displaced === "connect" || displaced === "reconnect" || displaced === "otherAccount";
  const canChoose = can.choose && (status === "connected" || status === "error") && primary !== "choose" && displaced !== "choose";
  const canConnect =
    can.connect &&
    primary !== "copyAgain" &&
    (status === "pending" || status === "error" || status === "needs_calendar") &&
    primary !== "otherAccount";
  // With a live link, the client can still connect from here (097 7.5: «Ir a Google» stays).
  const connectHere = can.connect && primary === "copyAgain" && !displacedConnects;
  // Whoever sends a link for a broken connection can still look again (the partner).
  const canLook = can.look && !can.connect && status === "error";
  const canRevoke = can.revoke && liveLink(calendar) !== null;
  // Nothing to let go without a connection; destructive, so last (Apple HIG).
  const canDisconnect = can.disconnect && status !== "none";
  if (!displacedLabel && !canChoose && !canConnect && !connectHere && !canLook && !canRevoke && !canDisconnect) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={label}
        className="inline-flex size-8 shrink-0 items-center justify-center rounded-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
      >
        <MoreHorizontal aria-hidden="true" className="size-4" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        {displacedLabel ? <DropdownMenuItem onClick={runDisplaced}>{t(displacedLabel)}</DropdownMenuItem> : null}
        {canChoose ? <DropdownMenuItem onClick={() => onOpen("choose")}>{t("reservas.calendar.change")}</DropdownMenuItem> : null}
        {connectHere ? <DropdownMenuItem onClick={() => onOpen("connect")}>{t("reservas.calendar.connectHere")}</DropdownMenuItem> : null}
        {canLook ? <DropdownMenuItem onClick={onLook}>{t("common.retry")}</DropdownMenuItem> : null}
        {canConnect ? (
          <DropdownMenuItem onClick={() => onOpen("connect")}>
            {t(status === "pending" ? "reservas.calendar.linkAgain" : "reservas.calendar.otherAccount")}
          </DropdownMenuItem>
        ) : null}
        {canRevoke ? <DropdownMenuItem onClick={onRevoke}>{t("reservas.calendar.link.revoke")}</DropdownMenuItem> : null}
        {canDisconnect ? <DropdownMenuItem onClick={() => onOpen("disconnect")}>{t("reservas.calendar.disconnect")}</DropdownMenuItem> : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export type LoadedCalendars = { ok: true; data: { calendars: StaffCalendarOption[] } } | ({ ok: false } & Failure);
type Saved = { ok: true } | ({ ok: false } & Failure);

/** No answer reads as Google not answering: it can be tried again. */
export const UNANSWERED = () => ({ ok: false as const, status: 0, code: "calendar_unavailable" });

/**
 * Choosing which calendar of the account. Nothing comes picked (spec 100, 5.3);
 * one somebody else uses is there, without being choosable, with who uses it.
 *
 * `load` must be stable (`useCallback`): reading again follows it.
 */
export function ChooseCalendarDialog({
  title,
  lead,
  notice,
  group,
  load,
  save,
  onClose,
}: {
  title: string;
  lead: string;
  /** Said above the list, once there is one. */
  notice?: string;
  /** The radio group's name, unique on the page. */
  group: string;
  load: () => Promise<LoadedCalendars>;
  save: (calendarId: string) => Promise<Saved>;
  onClose: () => void;
}) {
  const { t, refresh } = useReservas();
  const [attempt, setAttempt] = React.useState(0);
  // Its own read and not `useActionLoad`: the refusal has to say why. «It's no longer connected»
  // is not «Google isn't answering», and only one of them is worth trying again.
  const [loaded, setLoaded] = React.useState<{ attempt: number; res: LoadedCalendars } | null>(null);
  React.useEffect(() => {
    let live = true;
    void load().then((res) => {
      if (live) setLoaded({ attempt, res });
    });
    return () => {
      live = false;
    };
  }, [load, attempt]);
  const answer = loaded?.attempt === attempt ? loaded.res : null;
  const [picked, setPicked] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const options: StaffCalendarOption[] | null = answer?.ok ? answer.data.calendars : null;

  async function confirm() {
    if (!picked) return;
    setBusy(true);
    setError(null);
    try {
      const res = await save(picked);
      if (res.ok) {
        toast.success(t("reservas.calendar.saved"));
        refresh();
        onClose();
        return;
      }
      setError(failure(res, t));
    } catch {
      setError(t("common.error.backend"));
    }
    setBusy(false);
  }

  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{lead}</DialogDescription>
        </DialogHeader>
        {answer !== null && !answer.ok ? (
          <Callout
            tone="danger"
            action={
              answer.code === "calendar_not_connected" ? undefined : (
                <Button size="xs" variant="outline" onClick={() => setAttempt((n) => n + 1)}>
                  {t("common.retry")}
                </Button>
              )
            }
          >
            {failure(answer, t)}
          </Callout>
        ) : options === null ? (
          <div role="status" aria-label={t("reservas.calendar.loading")} className="flex min-w-0 flex-col gap-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : options.length === 0 ? (
          <p className="text-sm text-pretty text-muted-foreground">{t("reservas.calendar.noCalendars")}</p>
        ) : (
          <>
            {notice ? <Callout tone="info">{notice}</Callout> : null}
            <fieldset className="flex min-w-0 flex-col gap-1">
              <legend className="sr-only">{title}</legend>
              {options.map((c) => (
                <label
                  key={c.id}
                  className="flex min-h-10 min-w-0 items-center gap-2 rounded-sm px-2 py-1 text-sm has-[:disabled]:text-muted-foreground has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring"
                >
                  <input
                    type="radio"
                    name={group}
                    value={c.id}
                    disabled={c.used_by !== null || busy}
                    checked={picked === c.id}
                    onChange={() => setPicked(c.id)}
                    className="size-4 shrink-0 accent-primary"
                  />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate" title={c.name}>
                      {c.name}
                    </span>
                    {c.used_by !== null ? <span className="truncate text-xs">{usedByText(t, c.used_by)}</span> : null}
                  </span>
                </label>
              ))}
            </fieldset>
          </>
        )}
        {error ? (
          <p role="alert" className="text-sm text-pretty text-destructive">
            {error}
          </p>
        ) : null}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          {options !== null && options.length > 0 ? (
            <Button disabled={!picked || busy} loading={busy} onClick={() => void confirm()}>
              {t("common.save")}
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

"use client";

import { MoreHorizontal } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import {
  Button,
  Callout,
  ConfirmDialog,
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
  Input,
  Label,
  Section,
  Skeleton,
} from "@nexus/ui";

import type { MessageKey } from "@/i18n/messages";
import type { StaffCalendar, StaffCalendarOption, StaffCalendarShare, StaffMember } from "@/lib/backend/reservas";
import { settleAction } from "@/lib/settle-action";

import { useReservas, useWords } from "../context";
import { failureMessage } from "../model/vocab";
import { Initials } from "../shared";
import { useReservasSettingsActions } from "./actions-context";

type T = ReturnType<typeof useReservas>["t"];
type Failure = { status: number; code?: string | null; info?: Record<string, unknown> };

/** `last_error` is a code of ours; one this screen doesn't know yet gets the general sentence. */
const STATE_OF_ERROR: Record<string, MessageKey> = {
  read: "reservas.calendar.state.read",
  write: "reservas.calendar.state.write",
  calendar_gone: "reservas.calendar.state.gone",
  new_account_refused: "reservas.calendar.state.newAccountRefused",
};

const FAILURES: Record<string, MessageKey> = {
  unknown_calendar: "reservas.calendar.fail.unknown",
  calendar_not_connected: "reservas.calendar.fail.notConnected",
  calendar_unavailable: "reservas.calendar.fail.unavailable",
  calendar_disconnecting: "reservas.calendar.fail.disconnecting",
  calendar_already_connected: "reservas.calendar.fail.alreadyConnected",
};

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Spec 097 (7.4, 7.6): asking for the 7-day link. Unavailable is not «Google
 * isn't answering»: the provider isn't set up, and the link stays unasked.
 */
function linkFailure(res: Failure, t: T, name: string): string {
  if (res.code === "calendar_unavailable") return t("reservas.calendar.link.fail.unavailable");
  if (res.code === "calendar_already_connected") return t("reservas.calendar.link.fail.alreadyConnected", { name });
  return failure(res, t);
}

const DAY_MS = 24 * 60 * 60 * 1000;
/** A browser clock a few minutes behind would make a new 7-day link say 8. */
const CLOCK_SKEW_MS = 10 * 60 * 1000;
/** Whole days left, rounded up: a link of 7 days says 7 until it has less than 6 left. */
function daysLeft(expiresAt: string): number {
  return Math.max(1, Math.ceil((Date.parse(expiresAt) - Date.now() - CLOCK_SKEW_MS) / DAY_MS));
}

function failure(res: Failure, t: T): string {
  if (res.code === "calendar_in_use") {
    return t("reservas.calendar.fail.inUse", { name: String(res.info?.used_by ?? "") });
  }
  const ours = res.code ? FAILURES[res.code] : undefined;
  if (ours) return t(ours);
  const f = failureMessage(res);
  return t(f.key as MessageKey, f.vars);
}

/** The one thing that resolves each state (spec 043, R12.1): everything else is in the menu. */
type Primary = "connect" | "reconnect" | "otherAccount" | "check" | "retry" | "choose" | "sendLink" | "copyAgain" | null;

/** The states the 7-day link resolves for whoever cannot connect from here (spec 097, 7.4). */
const SENDS_LINK: ReadonlySet<StaffCalendar["status"]> = new Set(["none", "needs_calendar", "needs_reauth", "error"]);

function primaryOf(cal: StaffCalendar): Primary {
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

type Opening = { member: StaffMember; kind: "connect" | "choose" | "disconnect" };

/** What this row may offer, from the actions injected: what is not there is not offered. */
function useCalendarControls() {
  const actions = useReservasSettingsActions();
  return {
    /** «Ir a Google» from here: the client's console. Without it, the row speaks of the professional's page. */
    connect: actions.connectStaffCalendar !== undefined,
    link: actions.linkStaffCalendar !== undefined,
    revoke: actions.revokeStaffCalendarLink !== undefined,
    look: actions.refreshStaffCalendar !== undefined,
    // Choosing needs the account's calendars and the write; the partner has neither (spec 9.3).
    choose: actions.staffCalendars !== undefined && actions.setStaffCalendar !== undefined,
    disconnect: actions.disconnectStaffCalendar !== undefined,
    refreshStaffCalendar: actions.refreshStaffCalendar,
  };
}

/** A link sent and still alive; once connected, it no longer matters. */
const liveLink = (cal: StaffCalendar) => (cal.status !== "connected" ? (cal.link ?? null) : null);

/**
 * Spec 097 (7.3, 7.4): with a live link, «Copiar de nuevo». Whoever cannot
 * connect from here (the partner) resolves the broken states by sending the
 * link. Otherwise, the main action of today, if injected.
 */
function rowActions(cal: StaffCalendar, can: ReturnType<typeof useCalendarControls>): { primary: Primary; displaced: Primary } {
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

/** The row's main action, if its action is injected; otherwise none. */
function offered(primary: Primary, can: ReturnType<typeof useCalendarControls>): Primary {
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
type LoadedCalendars = { ok: true; data: { calendars: StaffCalendarOption[] } } | ({ ok: false } & Failure);

/**
 * Spec 043, requirement 12: each professional connects their own Google account from here.
 * Reservas is what counts (R11): this only says what comes in and what goes out.
 *
 * One row per person, one main action per state and the rest in a menu. A state nobody can
 * resolve from this row is a bug: there is nobody else to ask.
 *
 * Spec 097 (T015, T035, decision 4): each control is there only if its action is
 * injected (`actions-context`). The client's console injects them all. The partner's
 * Negocio injects the 7-day link, voiding it, disconnecting and looking: it never
 * goes to Google nor chooses a calendar, and the row's words point to the
 * professional's page instead. The analyst gets none: the state and the account.
 */
export function StaffCalendarsSection({ headingLevel = 2, flat = false }: { headingLevel?: 2 | 3; flat?: boolean } = {}) {
  const { t, data, refresh } = useReservas();
  const [opening, setOpening] = React.useState<Opening | null>(null);
  useReturnFromGoogle();
  const staff = data.staff;
  return (
    <Section title={t("reservas.calendar.title")} description={t("reservas.calendar.body")} headingLevel={headingLevel} flat={flat}>
      {staff === null ? (
        <Callout
          tone="danger"
          action={
            <Button size="xs" variant="outline" onClick={() => refresh()}>
              {t("common.retry")}
            </Button>
          }
        >
          {t("reservas.calendar.loadError")}
        </Callout>
      ) : staff.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("reservas.calendar.noTeam")}</p>
      ) : (
        <ul className="flex min-w-0 flex-col divide-y divide-border">
          {staff.map((s) => (
            <PersonRow key={s.id} member={s} onOpen={(kind) => setOpening({ member: s, kind })} />
          ))}
        </ul>
      )}
      {opening?.kind === "connect" ? <ConnectDialog member={opening.member} onClose={() => setOpening(null)} /> : null}
      {opening?.kind === "choose" ? <ChooseDialog member={opening.member} onClose={() => setOpening(null)} /> : null}
      <DisconnectDialog member={opening?.kind === "disconnect" ? opening.member : null} onClose={() => setOpening(null)} />
    </Section>
  );
}

/**
 * Coming back from Google: `?calendar_return={id}`. It looks at how that person ended up
 * without waiting for the next pass, says it once, and takes what the provider added off the
 * address so a reload doesn't say it again.
 */
function useReturnFromGoogle() {
  const { t, data, refresh } = useReservas();
  const { refreshStaffCalendar } = useReservasSettingsActions();
  const router = useRouter();
  const done = React.useRef(false);
  React.useEffect(() => {
    if (done.current) return;
    done.current = true;
    // Only where one can go to Google from: without the action to look, nobody came back from there.
    if (!refreshStaffCalendar) return;
    const here = new URL(window.location.href);
    const id = here.searchParams.get("calendar_return");
    if (!id) return;
    for (const key of ["calendar_return", "status", "connectedAccountId", "connected_account_id", "appName"]) here.searchParams.delete(key);
    // By the router: a refresh would bring back what ``history`` alone took off the address.
    router.replace(`${here.pathname}${here.search}`, { scroll: false });
    if (!UUID_RE.test(id)) return;
    const name = data.staff?.find((s) => s.id === id)?.name ?? "";
    void settleAction(refreshStaffCalendar({ id }))
      .then((res) => {
        const status = res.ok ? res.data.calendar.status : null;
        if (status === "connected") toast.success(t("reservas.calendar.back.connected", { name }));
        else if (status === "needs_calendar") toast.success(t("reservas.calendar.back.choose", { name }));
        else if (status === "pending") toast.success(t("reservas.calendar.back.pending", { name }));
        else toast.error(t("reservas.calendar.back.failed", { name }));
        refresh();
      })
      .catch(() => toast.error(t("reservas.calendar.back.failed", { name })));
    // Once, on arrival.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

function PersonRow({ member, onOpen }: { member: StaffMember; onOpen: (kind: Opening["kind"]) => void }) {
  const { t, refresh } = useReservas();
  const can = useCalendarControls();
  const { linkStaffCalendar, revokeStaffCalendarLink } = useReservasSettingsActions();
  const nameId = React.useId();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  // The link when it could not be copied: shown once, to whoever asked (spec 7.1).
  const [shown, setShown] = React.useState<string | null>(null);
  const cal = member.calendar;
  const name = member.name;

  /** «Enviar enlace» and «Copiar de nuevo»: a new 7-day link (the last one stops working), to the clipboard. */
  async function sendLink() {
    if (!linkStaffCalendar) return;
    setBusy(true);
    setError(null);
    setShown(null);
    try {
      const res = await settleAction(linkStaffCalendar({ id: member.id }));
      if (!res.ok) {
        setError(linkFailure(res, t, name));
        return;
      }
      if (await copied(res.data.url)) toast.success(linkCopiedText(t, name, res.data));
      // Without the clipboard, the link itself: never say it was copied when it wasn't.
      else setShown(res.data.url);
      refresh();
    } catch {
      setError(t("common.error.backend"));
    } finally {
      setBusy(false);
    }
  }

  async function revoke() {
    if (!revokeStaffCalendarLink) return;
    setError(null);
    setShown(null);
    try {
      const res = await settleAction(revokeStaffCalendarLink({ id: member.id }));
      if (!res.ok) {
        setError(failure(res, t));
        return;
      }
      toast.success(t("reservas.calendar.link.revoked"));
    } catch {
      setError(t("common.error.backend"));
      return;
    }
    refresh();
  }

  async function look() {
    const { refreshStaffCalendar } = can;
    if (!refreshStaffCalendar) return;
    setBusy(true);
    setError(null);
    try {
      const res = await settleAction(refreshStaffCalendar({ id: member.id }));
      if (!res.ok) {
        setError(failure(res, t));
      } else if (res.data.calendar.status === "connected") {
        toast.success(t(primaryOf(cal) === "retry" ? "reservas.calendar.synced.again" : "reservas.calendar.back.connected", { name }));
      } else if (res.data.calendar.status === "pending") {
        setError(t("reservas.calendar.stillPending"));
      } else if (res.data.calendar.status === "error") {
        setError(t("reservas.calendar.stillFailing"));
      }
    } catch {
      setError(t("common.error.backend"));
    } finally {
      setBusy(false);
    }
    refresh();
  }

  const { primary, displaced } = rowActions(cal, can);
  return (
    <li aria-labelledby={nameId} className="flex min-w-0 flex-wrap items-start gap-3 py-3">
      <Initials name={name} />
      <div className="flex min-w-0 flex-1 basis-40 flex-col gap-1">
        <span id={nameId} className="truncate text-sm font-medium" title={name}>
          {name}
        </span>
        <CalendarState calendar={cal} fromHere={can.connect} canSend={can.link} />
        {error ? (
          <p role="alert" className="text-xs text-pretty text-destructive">
            {error}
          </p>
        ) : null}
        {shown ? (
          <div className="flex min-w-0 flex-col gap-1 pt-1">
            <Label htmlFor={`calendar-share-${member.id}`}>{t("reservas.calendar.linkLabel", { name })}</Label>
            <Input id={`calendar-share-${member.id}`} readOnly value={shown} onFocus={(e) => e.currentTarget.select()} />
          </div>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {primary === "sendLink" || primary === "copyAgain" ? (
          <Button
            size="xs"
            variant="outline"
            loading={busy}
            disabled={busy}
            aria-label={t(primary === "sendLink" ? "reservas.calendar.link.send.aria" : "reservas.calendar.link.again.aria", { name })}
            onClick={() => void sendLink()}
          >
            {t(primary === "sendLink" ? "reservas.calendar.link.send" : "reservas.calendar.link.again")}
          </Button>
        ) : primary === "check" || primary === "retry" ? (
          <Button
            size="xs"
            variant="outline"
            loading={busy}
            disabled={busy}
            aria-label={t(primary === "check" ? "reservas.calendar.check.aria" : "reservas.calendar.retry.aria", { name })}
            onClick={() => void look()}
          >
            {t(primary === "check" ? "reservas.calendar.check" : "common.retry")}
          </Button>
        ) : primary === "choose" ? (
          <Button size="xs" variant="outline" aria-label={t("reservas.calendar.choose.aria", { name })} onClick={() => onOpen("choose")}>
            {t("reservas.calendar.choose")}
          </Button>
        ) : primary !== null ? (
          <Button
            size="xs"
            variant="outline"
            aria-label={t(
              primary === "connect"
                ? "reservas.calendar.connect.aria"
                : primary === "reconnect"
                  ? "reservas.calendar.reconnect.aria"
                  : "reservas.calendar.otherAccount.aria",
              { name },
            )}
            onClick={() => onOpen("connect")}
          >
            {t(primary === "connect" ? "reservas.calendar.connect" : primary === "reconnect" ? "reservas.calendar.reconnect" : "reservas.calendar.otherAccount")}
          </Button>
        ) : null}
        <PersonMenu
          member={member}
          primary={primary}
          displaced={displaced}
          onOpen={onOpen}
          onLook={() => void look()}
          onRevoke={() => void revoke()}
        />
      </div>
    </li>
  );
}

function PersonMenu({
  member,
  primary,
  displaced,
  onOpen,
  onLook,
  onRevoke,
}: {
  member: StaffMember;
  primary: Primary;
  /** The main action «Copiar de nuevo» took the place of: still one click away. */
  displaced: Primary;
  onOpen: (kind: Opening["kind"]) => void;
  onLook: () => void;
  onRevoke: () => void;
}) {
  const { t } = useReservas();
  const can = useCalendarControls();
  const status = member.calendar.status;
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
  // With a live link, the client can still connect from here (spec 7.5: «Ir a Google» stays).
  const connectHere = can.connect && primary === "copyAgain" && !displacedConnects;
  // Whoever sends a link for a broken connection can still look again (the partner).
  const canLook = can.look && !can.connect && status === "error";
  const canRevoke = can.revoke && liveLink(member.calendar) !== null;
  // Nothing to let go without a connection; destructive, so last (Apple HIG).
  const canDisconnect = can.disconnect && status !== "none";
  if (!displacedLabel && !canChoose && !canConnect && !connectHere && !canLook && !canRevoke && !canDisconnect) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={t("reservas.calendar.menu.aria", { name: member.name })}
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

/** Says what's going to happen before leaving for Google, and which account it has to be. */
function ConnectDialog({ member, onClose }: { member: StaffMember; onClose: () => void }) {
  const { t, refresh } = useReservas();
  const { connectStaffCalendar, linkStaffCalendar } = useReservasSettingsActions();
  const name = member.name;
  const [busy, setBusy] = React.useState<"go" | "copy" | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [link, setLink] = React.useState<StaffCalendarShare | null>(null);

  /** «Ir a Google»: the provider's own link, for whoever is here now. */
  async function ask(): Promise<string | null> {
    if (!connectStaffCalendar) return null;
    setError(null);
    try {
      const res = await settleAction(connectStaffCalendar({ id: member.id }));
      if (res.ok) return res.data.redirect_url;
      setError(failure(res, t));
    } catch {
      setError(t("common.error.backend"));
    }
    return null;
  }

  /** Spec 097 (7.5): «Copiar enlace» gives the 7-day link with its page, never the provider's. */
  async function share(): Promise<StaffCalendarShare | null> {
    if (!linkStaffCalendar) return null;
    setError(null);
    try {
      const res = await settleAction(linkStaffCalendar({ id: member.id }));
      if (res.ok) return res.data;
      setError(linkFailure(res, t, name));
    } catch {
      setError(t("common.error.backend"));
    }
    return null;
  }

  async function go() {
    setBusy("go");
    const url = await ask();
    if (url) {
      window.location.assign(url);
      return;
    }
    setBusy(null);
  }

  async function copy() {
    setBusy("copy");
    // Otro enlace dejaría sin valor el que ya está a la vista.
    const got = link ? null : await share();
    setBusy(null);
    const sent = link ?? got;
    if (!sent) return;
    if (!link) refresh();
    // Without the clipboard, the link itself: never say it was copied when it wasn't.
    if (!(await copied(sent.url))) {
      setLink(sent);
      return;
    }
    toast.success(linkCopiedText(t, name, sent));
    onClose();
  }

  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("reservas.calendar.connect.title", { name })}</DialogTitle>
          <DialogDescription>{t("reservas.calendar.connect.lead", { name })}</DialogDescription>
        </DialogHeader>
        <ul className="flex min-w-0 list-disc flex-col gap-1 pl-5 text-sm text-pretty">
          <li>{t("reservas.calendar.connect.reads")}</li>
          <li>{t("reservas.calendar.connect.writes")}</li>
          <li>{t("reservas.calendar.connect.rules")}</li>
        </ul>
        <p className="text-sm text-pretty text-muted-foreground">{t("reservas.calendar.connect.notHere", { name })}</p>
        {link ? (
          <div className="flex min-w-0 flex-col gap-1">
            <Label htmlFor={`calendar-link-${member.id}`}>{t("reservas.calendar.linkLabel", { name })}</Label>
            <Input id={`calendar-link-${member.id}`} readOnly value={link.url} onFocus={(e) => e.currentTarget.select()} />
          </div>
        ) : null}
        {error ? (
          <p role="alert" className="text-sm text-pretty text-destructive">
            {error}
          </p>
        ) : null}
        <DialogFooter>
          {linkStaffCalendar ? (
            <Button variant="outline" disabled={busy !== null} loading={busy === "copy"} onClick={() => void copy()}>
              {t("reservas.calendar.copyLink")}
            </Button>
          ) : null}
          <Button disabled={busy !== null} loading={busy === "go"} onClick={() => void go()}>
            {t("reservas.calendar.goToGoogle")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ChooseDialog({ member, onClose }: { member: StaffMember; onClose: () => void }) {
  const { t, refresh } = useReservas();
  const { staffCalendars, setStaffCalendar } = useReservasSettingsActions();
  const [attempt, setAttempt] = React.useState(0);
  // Its own read and not `useActionLoad`: the refusal has to say why. «It's no longer connected»
  // is not «Google isn't answering», and only one of them is worth trying again.
  const [loaded, setLoaded] = React.useState<{ attempt: number; res: LoadedCalendars } | null>(null);
  React.useEffect(() => {
    if (!staffCalendars) return;
    let live = true;
    // Sin respuesta, lo mismo que cuando Google no contesta: se puede volver a intentar.
    void settleAction(staffCalendars({ id: member.id }), () => ({ ok: false as const, status: 0, code: "calendar_unavailable" })).then(
      (res) => {
        if (live) setLoaded({ attempt, res });
      },
    );
    return () => {
      live = false;
    };
  }, [member.id, attempt, staffCalendars]);
  const answer = loaded?.attempt === attempt ? loaded.res : null;
  const [picked, setPicked] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const options: StaffCalendarOption[] | null = answer?.ok ? answer.data.calendars : null;

  async function save() {
    if (!picked || !setStaffCalendar) return;
    setBusy(true);
    setError(null);
    try {
      const res = await settleAction(setStaffCalendar({ id: member.id, calendar_id: picked }));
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
          <DialogTitle>{t("reservas.calendar.choose.title", { name: member.name })}</DialogTitle>
          <DialogDescription>{t("reservas.calendar.choose.lead")}</DialogDescription>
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
          <fieldset className="flex min-w-0 flex-col gap-1">
            <legend className="sr-only">{t("reservas.calendar.choose.title", { name: member.name })}</legend>
            {options.map((c) => (
              <label
                key={c.id}
                className="flex min-h-10 min-w-0 items-center gap-2 rounded-sm px-2 py-1 text-sm has-[:disabled]:text-muted-foreground has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring"
              >
                <input
                  type="radio"
                  name={`calendar-${member.id}`}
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
                  {c.used_by !== null ? <span className="truncate text-xs">{t("reservas.calendar.usedBy", { name: c.used_by })}</span> : null}
                </span>
              </label>
            ))}
          </fieldset>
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
            <Button disabled={!picked || busy} loading={busy} onClick={() => void save()}>
              {t("common.save")}
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DisconnectDialog({ member, onClose }: { member: StaffMember | null; onClose: () => void }) {
  const { t, refresh } = useReservas();
  const { disconnectStaffCalendar } = useReservasSettingsActions();
  const [error, setError] = React.useState<string | null>(null);
  const account = member?.calendar.account ?? null;
  return (
    <ConfirmDialog
      open={member !== null}
      onOpenChange={(o) => {
        if (!o) {
          setError(null);
          onClose();
        }
      }}
      title={member ? t("reservas.calendar.disconnect.title", { name: member.name }) : ""}
      // Spec 097 (9.2): the name and the account, and that their appointments stop going there.
      description={
        member && account ? t("reservas.calendar.disconnect.bodyFor", { name: member.name, account }) : t("reservas.calendar.disconnect.body")
      }
      confirmLabel={t("reservas.calendar.disconnect")}
      cancelLabel={t("common.cancel")}
      destructive
      error={error}
      onConfirm={async () => {
        if (!member || !disconnectStaffCalendar) return;
        setError(null);
        try {
          const res = await settleAction(disconnectStaffCalendar({ id: member.id }));
          if (!res.ok) {
            setError(failure(res, t));
            return;
          }
        } catch {
          setError(t("common.error.backend"));
          return;
        }
        toast.success(t("reservas.calendar.disconnected"));
        refresh();
        onClose();
      }}
    />
  );
}

/**
 * Who asked for the live link (data-model.md, «Lo que ve cada uno»): the API
 * says `console:<email>` (the partner) or `client:<email>` (the client). Only
 * an email is shown; any other actor, nothing.
 */
function askedBy(createdBy: string): string | null {
  const who = createdBy.slice(createdBy.indexOf(":") + 1);
  return who.includes("@") ? who : null;
}

/** What the row says: which account and calendar, how the last pass went, and what it means for the slots. */
function CalendarState({ calendar, fromHere, canSend }: { calendar: StaffCalendar; fromHere: boolean; canSend: boolean }) {
  const { t } = useReservas();
  const link = liveLink(calendar);
  const days = link ? daysLeft(link.expires_at) : 0;
  const by = link ? askedBy(link.created_by) : null;
  return (
    <>
      <OwnCalendarState calendar={calendar} fromHere={fromHere} canSend={canSend} />
      {link ? (
        <p className="text-xs text-pretty text-muted-foreground">
          {days === 1 ? t("reservas.calendar.link.sent.one") : t("reservas.calendar.link.sent", { days })}
        </p>
      ) : null}
      {by ? <p className="min-w-0 break-words text-xs text-muted-foreground">{t("reservas.calendar.link.by", { who: by })}</p> : null}
      {calendar.business_busy ? (
        <p className="text-xs text-pretty text-muted-foreground">{t("reservas.calendar.businessBusy")}</p>
      ) : null}
    </>
  );
}

/**
 * Spec 097 (decision 4): `fromHere` is false where nobody connects nor chooses
 * from this console (the partner's Negocio): the states that ask for it say
 * what the professional does on their page and, to whoever can send it
 * (`canSend`; never the analyst), that a link does it.
 */
const PARTNER_STATE: Record<string, { state: MessageKey; hint: MessageKey }> = {
  choose: { state: "reservas.calendar.partner.state.choose", hint: "reservas.calendar.partner.hint.resend" },
  calendar_in_use: { state: "reservas.calendar.partner.state.inUse", hint: "reservas.calendar.partner.hint.resend" },
  no_calendar: { state: "reservas.calendar.partner.state.noCalendar", hint: "reservas.calendar.partner.hint.connectOther" },
  calendar_gone: { state: "reservas.calendar.partner.state.gone", hint: "reservas.calendar.partner.hint.chooseOther" },
  reauth: { state: "reservas.calendar.partner.state.reauth", hint: "reservas.calendar.partner.hint.reconnect" },
  new_account_refused: { state: "reservas.calendar.partner.state.newAccountRefused", hint: "reservas.calendar.partner.hint.tryOther" },
};

function OwnCalendarState({ calendar, fromHere, canSend }: { calendar: StaffCalendar; fromHere: boolean; canSend: boolean }) {
  const { t } = useReservas();
  const partnerText = (keys: { state: MessageKey; hint: MessageKey }) => (canSend ? `${t(keys.state)} ${t(keys.hint)}` : t(keys.state));
  const words = useWords();
  const when = calendar.last_sync_at ? words.instant(calendar.last_sync_at) : null;
  const account = calendar.account ?? null;
  const name = calendar.calendar_name ?? null;
  const which = account && name && name !== account ? `${account} · ${name}` : (account ?? name);
  const line = which ? (
    <span className="truncate text-xs text-muted-foreground" title={which}>
      {which}
    </span>
  ) : null;
  switch (calendar.status) {
    case "none":
      return <span className="text-xs text-muted-foreground">{t("reservas.calendar.state.none")}</span>;
    case "pending":
      return (
        <>
          {line}
          <p className="text-xs text-pretty text-muted-foreground">{t("reservas.calendar.state.pending")}</p>
        </>
      );
    case "connected":
      return (
        <>
          {line}
          <p className="text-xs text-pretty text-muted-foreground">{when ? t("reservas.calendar.synced", { when }) : t("reservas.calendar.firstSync")}</p>
        </>
      );
    case "needs_calendar":
      return (
        <>
          {line}
          <p className="text-xs text-pretty text-warning">
            {!fromHere
              ? partnerText(PARTNER_STATE[calendar.last_error ?? ""] ?? PARTNER_STATE.choose!)
              : t(
                  calendar.last_error === "calendar_in_use"
                    ? "reservas.calendar.state.inUse"
                    : calendar.last_error === "no_calendar"
                      ? "reservas.calendar.state.noCalendar"
                      : "reservas.calendar.state.choose",
                )}
          </p>
        </>
      );
    default: {
      const partner = fromHere ? undefined : PARTNER_STATE[calendar.status === "needs_reauth" ? "reauth" : (calendar.last_error ?? "")];
      const key: MessageKey =
        calendar.status === "needs_reauth" ? "reservas.calendar.state.reauth" : (STATE_OF_ERROR[calendar.last_error ?? ""] ?? "reservas.calendar.state.other");
      return (
        <>
          {line}
          <p className="text-xs text-pretty text-destructive">{partner ? partnerText(partner) : t(key)}</p>
          {when ? <p className="text-xs text-pretty text-muted-foreground">{t("reservas.calendar.lastSync", { when })}</p> : null}
        </>
      );
    }
  }
}

/** The link to the clipboard; `false` when it could not be written there. */
async function copied(url: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(url);
    return true;
  } catch {
    return false;
  }
}

function linkCopiedText(t: T, name: string, share: StaffCalendarShare): string {
  const days = daysLeft(share.expires_at);
  return days === 1 ? t("reservas.calendar.link.copied.one", { name }) : t("reservas.calendar.link.copied", { name, days });
}

"use client";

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
  Input,
  Label,
  Section,
  buttonVariants,
} from "@nexus/ui";

import type { MessageKey } from "@/i18n/messages";
import type { StaffCalendar, StaffCalendarShare, StaffMember } from "@/lib/backend/reservas";
import { settleAction } from "@/lib/settle-action";

import { useReservas, useWords } from "../context";
import { Initials } from "../shared";
import { useReservasSettingsActions } from "./actions-context";
import {
  CENTER_RETURN,
  CalendarMenu,
  CalendarPrimary,
  ChooseCalendarDialog,
  RETURN_PARAMS,
  UNANSWERED,
  askedBy,
  copied,
  daysLeft,
  failure,
  liveLink,
  primaryOf,
  rowActions,
  type Can,
  type Failure,
  type LoadedCalendars,
  type Opening as OpeningKind,
  type Primary,
  type T,
} from "./calendar-shared";
import { CenterCalendarRow } from "./center-calendar";

/** `last_error` is a code of ours; one this screen doesn't know yet gets the general sentence. */
const STATE_OF_ERROR: Record<string, MessageKey> = {
  read: "reservas.calendar.state.read",
  write: "reservas.calendar.state.write",
  calendar_gone: "reservas.calendar.state.gone",
  new_account_refused: "reservas.calendar.state.newAccountRefused",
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

type Opening = { member: StaffMember; kind: OpeningKind };

/** What this row may offer, from the actions injected: what is not there is not offered. */
function useCalendarControls(): Can & { refreshStaffCalendar: ReturnType<typeof useReservasSettingsActions>["refreshStaffCalendar"] } {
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

/** Each main action, said with whose calendar it is. */
const PRIMARY_ARIA: Record<NonNullable<Primary>, MessageKey> = {
  connect: "reservas.calendar.connect.aria",
  reconnect: "reservas.calendar.reconnect.aria",
  otherAccount: "reservas.calendar.otherAccount.aria",
  check: "reservas.calendar.check.aria",
  retry: "reservas.calendar.retry.aria",
  choose: "reservas.calendar.choose.aria",
  sendLink: "reservas.calendar.link.send.aria",
  copyAgain: "reservas.calendar.link.again.aria",
};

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
/**
 * `teamHref`: where the team is edited, when it is not right next to this piece. In
 * Negocio of the partner's console the calendars sit at the end of Reservas and the
 * team in its own section (spec 100, 1.3): with nobody yet, it leads there.
 */
/**
 * Spec 100 (1.2): the block starts with the all-bookings calendar («calendario
 * del centro»), when the API sends it, and goes on with one row per person.
 * With no team, or none read, the centre's row is still first.
 */
export function StaffCalendarsSection({
  headingLevel = 2,
  flat = false,
  teamHref,
}: { headingLevel?: 2 | 3; flat?: boolean; teamHref?: string } = {}) {
  const { t, data, settings, refresh } = useReservas();
  const [opening, setOpening] = React.useState<Opening | null>(null);
  useReturnFromGoogle();
  const staff = data.staff;
  const center = Boolean(settings.center_calendar);
  const people = staff ?? [];
  return (
    <Section
      title={t("reservas.calendar.title")}
      description={t(center ? "reservas.center.body.services" : "reservas.calendar.body")}
      headingLevel={headingLevel}
      flat={flat}
    >
      {center || people.length > 0 ? (
        <ul className="flex min-w-0 flex-col divide-y divide-border">
          {center ? <CenterCalendarRow /> : null}
          {people.map((s) => (
            <PersonRow key={s.id} member={s} onOpen={(kind) => setOpening({ member: s, kind })} />
          ))}
        </ul>
      ) : null}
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
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
          <p className="min-w-0 text-sm text-pretty text-muted-foreground">{t("reservas.calendar.noTeam")}</p>
          {teamHref ? (
            <a href={teamHref} className={buttonVariants({ variant: "outline", size: "xs" })}>
              {t("reservas.calendar.toTeam")}
            </a>
          ) : null}
        </div>
      ) : null}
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
    // The all-bookings calendar's way back is its own row's (`center-calendar.tsx`).
    if (!id || id === CENTER_RETURN) return;
    for (const key of RETURN_PARAMS) here.searchParams.delete(key);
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
        <CalendarPrimary
          primary={primary}
          busy={busy}
          aria={(p) => t(PRIMARY_ARIA[p], { name })}
          onLink={() => void sendLink()}
          onLook={() => void look()}
          onOpen={onOpen}
        />
        <CalendarMenu
          calendar={cal}
          can={can}
          primary={primary}
          displaced={displaced}
          label={t("reservas.calendar.menu.aria", { name })}
          onOpen={onOpen}
          onLook={() => void look()}
          onRevoke={() => void revoke()}
        />
      </div>
    </li>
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
  const { t } = useReservas();
  const { staffCalendars, setStaffCalendar } = useReservasSettingsActions();
  const load = React.useCallback(
    async (): Promise<LoadedCalendars> => (staffCalendars ? settleAction(staffCalendars({ id: member.id }), UNANSWERED) : UNANSWERED()),
    [staffCalendars, member.id],
  );
  return (
    <ChooseCalendarDialog
      title={t("reservas.calendar.choose.title", { name: member.name })}
      lead={t("reservas.calendar.choose.lead")}
      group={`calendar-${member.id}`}
      load={load}
      save={async (calendarId) => (setStaffCalendar ? settleAction(setStaffCalendar({ id: member.id, calendar_id: calendarId })) : UNANSWERED())}
      onClose={onClose}
    />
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

function linkCopiedText(t: T, name: string, share: StaffCalendarShare): string {
  const days = daysLeft(share.expires_at);
  return days === 1 ? t("reservas.calendar.link.copied.one", { name }) : t("reservas.calendar.link.copied", { name, days });
}

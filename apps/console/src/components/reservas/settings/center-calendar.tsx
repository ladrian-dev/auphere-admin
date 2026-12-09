"use client";

import { CalendarDays } from "lucide-react";
import { useRouter } from "next/navigation";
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
  Input,
  Label,
  Section,
} from "@nexus/ui";

import type { MessageKey } from "@/i18n/messages";
import type { CenterCalendar, StaffCalendarShare } from "@/lib/backend/reservas";
import { settleAction } from "@/lib/settle-action";

import { useReservas, useWords } from "../context";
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
  type Opening,
  type Primary,
  type T,
} from "./calendar-shared";

/**
 * Spec 100: the all-bookings calendar («calendario del centro»). One Google
 * calendar of the business where every live booking shows up, with service,
 * client and professional (or people and client, in Aforo). It goes with the
 * professionals' calendars, never instead of them.
 *
 * The row is the professional's row with its own words (`calendar-shared.tsx`):
 * each control is there only if its action is injected (`actions-context`).
 * The client's console injects them all, so it goes to Google, copies the link,
 * chooses and changes the calendar and disconnects. The partner's Negocio
 * injects the 7-day link, voiding it, disconnecting and looking: never «Ir a
 * Google», the account's calendars nor choosing (6.4), and the API gives it the
 * account without the calendar's name. The analyst gets none.
 *
 * An API from before spec 100 sends no `center_calendar`: then there is no row.
 */
export function CenterCalendarRow() {
  const { t, settings, refresh } = useReservas();
  const actions = useReservasSettingsActions();
  const can: Can = {
    connect: actions.connectCenterCalendar !== undefined,
    link: actions.linkCenterCalendar !== undefined,
    revoke: actions.revokeCenterCalendarLink !== undefined,
    look: actions.refreshCenterCalendar !== undefined,
    choose: actions.centerCalendars !== undefined && actions.setCenterCalendar !== undefined,
    disconnect: actions.disconnectCenterCalendar !== undefined,
  };
  useReturnFromGoogle();
  const nameId = React.useId();
  const shareId = React.useId();
  const [opening, setOpening] = React.useState<Opening | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  // The link when it could not be copied: shown once, to whoever asked (4.1).
  const [shown, setShown] = React.useState<string | null>(null);
  const cal = settings.center_calendar;
  if (!cal) return null;
  const name = t("reservas.center.name");

  /** «Enviar enlace» and «Copiar de nuevo»: a new 7-day link (the last one stops working), to the clipboard. */
  async function sendLink() {
    const { linkCenterCalendar } = actions;
    if (!linkCenterCalendar) return;
    setBusy(true);
    setError(null);
    setShown(null);
    try {
      const res = await settleAction(linkCenterCalendar());
      if (!res.ok) {
        setError(linkFailure(res, t));
        return;
      }
      if (await copied(res.data.url)) toast.success(linkCopiedText(t, res.data));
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
    const { revokeCenterCalendarLink } = actions;
    if (!revokeCenterCalendarLink) return;
    setError(null);
    setShown(null);
    try {
      const res = await settleAction(revokeCenterCalendarLink());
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

  async function look(before: CenterCalendar) {
    const { refreshCenterCalendar } = actions;
    if (!refreshCenterCalendar) return;
    setBusy(true);
    setError(null);
    try {
      const res = await settleAction(refreshCenterCalendar());
      if (!res.ok) {
        setError(failure(res, t));
      } else if (res.data.status === "connected") {
        toast.success(t(primaryOf(before) === "retry" ? "reservas.center.synced.again" : "reservas.center.back.connected"));
      } else if (res.data.status === "pending") {
        setError(t("reservas.center.stillPending"));
      } else if (res.data.status === "error") {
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
      <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-full bg-accent text-accent-foreground">
        <CalendarDays className="size-4" />
      </span>
      <div className="flex min-w-0 flex-1 basis-40 flex-col gap-1">
        <span id={nameId} className="truncate text-sm font-medium" title={name}>
          {name}
        </span>
        <CenterState calendar={cal} fromHere={can.connect} canSend={can.link} />
        {error ? (
          <p role="alert" className="text-xs text-pretty text-destructive">
            {error}
          </p>
        ) : null}
        {shown ? (
          <div className="flex min-w-0 flex-col gap-1 pt-1">
            <Label htmlFor={shareId}>{t("reservas.center.linkLabel")}</Label>
            <Input id={shareId} readOnly value={shown} onFocus={(e) => e.currentTarget.select()} />
          </div>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <CalendarPrimary
          primary={primary}
          busy={busy}
          aria={(p) => t(PRIMARY_ARIA[p])}
          onLink={() => void sendLink()}
          onLook={() => void look(cal)}
          onOpen={setOpening}
        />
        <CalendarMenu
          calendar={cal}
          can={can}
          primary={primary}
          displaced={displaced}
          label={t("reservas.center.menu.aria")}
          onOpen={setOpening}
          onLook={() => void look(cal)}
          onRevoke={() => void revoke()}
        />
      </div>
      {opening === "connect" ? <ConnectDialog onClose={() => setOpening(null)} /> : null}
      {opening === "choose" ? <ChooseDialog onClose={() => setOpening(null)} /> : null}
      <DisconnectDialog open={opening === "disconnect"} account={cal.account ?? null} onClose={() => setOpening(null)} />
    </li>
  );
}

/**
 * Spec 100 (1.2, 1.5): in Aforo there are no professionals, so the block
 * «Calendarios de Google» is only the all-bookings calendar. In Servicios the
 * row goes first inside `StaffCalendarsSection` instead.
 */
export function CenterCalendarSection({ headingLevel = 2, flat = false }: { headingLevel?: 2 | 3; flat?: boolean } = {}) {
  const { t, settings } = useReservas();
  if (!settings.center_calendar) return null;
  return (
    <Section title={t("reservas.calendar.title")} description={t("reservas.center.body.capacity")} headingLevel={headingLevel} flat={flat}>
      <ul className="flex min-w-0 flex-col divide-y divide-border">
        <CenterCalendarRow />
      </ul>
    </Section>
  );
}

/** Each main action, said as the all-bookings calendar's. */
const PRIMARY_ARIA: Record<NonNullable<Primary>, MessageKey> = {
  connect: "reservas.center.connect.aria",
  reconnect: "reservas.center.reconnect.aria",
  otherAccount: "reservas.center.otherAccount.aria",
  check: "reservas.center.check.aria",
  retry: "reservas.center.retry.aria",
  choose: "reservas.center.choose.aria",
  sendLink: "reservas.center.link.send.aria",
  copyAgain: "reservas.center.link.again.aria",
};

/**
 * 4.4 and 4.7: asking for the link. Unavailable is not «Google isn't answering»:
 * the provider isn't set up, and the link stays unasked. A connection that
 * works has to be let go first.
 */
function linkFailure(res: Failure, t: T): string {
  if (res.code === "calendar_unavailable") return t("reservas.calendar.link.fail.unavailable");
  if (res.code === "calendar_already_connected") return t("reservas.center.link.fail.alreadyConnected");
  return failure(res, t);
}

function linkCopiedText(t: T, share: StaffCalendarShare): string {
  const days = daysLeft(share.expires_at);
  return days === 1 ? t("reservas.center.link.copied.one") : t("reservas.center.link.copied", { days });
}

/**
 * Coming back from Google: `?calendar_return=center` (the professionals' come
 * with their id). It looks at how the calendar ended up without waiting for the
 * next pass, says it once, and takes what the provider added off the address.
 */
function useReturnFromGoogle() {
  const { t, refresh } = useReservas();
  const { connectCenterCalendar, refreshCenterCalendar } = useReservasSettingsActions();
  const router = useRouter();
  const done = React.useRef(false);
  React.useEffect(() => {
    if (done.current) return;
    done.current = true;
    // Only where one goes to Google from (the client's console): nobody else comes back from there.
    if (!connectCenterCalendar || !refreshCenterCalendar) return;
    const here = new URL(window.location.href);
    if (here.searchParams.get("calendar_return") !== CENTER_RETURN) return;
    for (const key of RETURN_PARAMS) here.searchParams.delete(key);
    // By the router: a refresh would bring back what ``history`` alone took off the address.
    router.replace(`${here.pathname}${here.search}`, { scroll: false });
    void settleAction(refreshCenterCalendar())
      .then((res) => {
        const status = res.ok ? res.data.status : null;
        if (status === "connected") toast.success(t("reservas.center.back.connected"));
        else if (status === "needs_calendar") toast.success(t("reservas.center.back.choose"));
        else if (status === "pending") toast.success(t("reservas.calendar.back.pending"));
        else toast.error(t("reservas.center.back.failed"));
        refresh();
      })
      .catch(() => toast.error(t("reservas.center.back.failed")));
    // Once, on arrival.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

/** Says what is going to be written there before leaving for Google, and which account it has to be (4.5). */
function ConnectDialog({ onClose }: { onClose: () => void }) {
  const { t, mode, refresh } = useReservas();
  const { connectCenterCalendar, linkCenterCalendar } = useReservasSettingsActions();
  const linkId = React.useId();
  const [busy, setBusy] = React.useState<"go" | "copy" | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [link, setLink] = React.useState<StaffCalendarShare | null>(null);

  /** «Ir a Google»: the provider's own link, for whoever is here now. */
  async function go() {
    if (!connectCenterCalendar) return;
    setBusy("go");
    setError(null);
    try {
      const res = await settleAction(connectCenterCalendar());
      if (res.ok) {
        window.location.assign(res.data.redirect_url);
        return;
      }
      setError(failure(res, t));
    } catch {
      setError(t("common.error.backend"));
    }
    setBusy(null);
  }

  /** «Copiar enlace» gives the 7-day link with its page, never the provider's (097, 7.5). */
  async function copy() {
    if (!linkCenterCalendar) return;
    setBusy("copy");
    setError(null);
    let sent = link;
    // Otro enlace dejaría sin valor el que ya está a la vista.
    if (!sent) {
      try {
        const res = await settleAction(linkCenterCalendar());
        if (res.ok) sent = res.data;
        else setError(linkFailure(res, t));
      } catch {
        setError(t("common.error.backend"));
      }
    }
    setBusy(null);
    if (!sent) return;
    if (!link) refresh();
    // Without the clipboard, the link itself: never say it was copied when it wasn't.
    if (!(await copied(sent.url))) {
      setLink(sent);
      return;
    }
    toast.success(linkCopiedText(t, sent));
    onClose();
  }

  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("reservas.center.connect.title")}</DialogTitle>
          <DialogDescription>{t("reservas.center.connect.lead")}</DialogDescription>
        </DialogHeader>
        <ul className="flex min-w-0 list-disc flex-col gap-1 pl-5 text-sm text-pretty">
          <li>{t(mode === "capacity" ? "reservas.center.connect.writes.capacity" : "reservas.center.connect.writes.services")}</li>
          <li>{t("reservas.center.connect.mirror")}</li>
        </ul>
        <p className="text-sm text-pretty text-muted-foreground">{t("reservas.center.connect.notHere")}</p>
        {link ? (
          <div className="flex min-w-0 flex-col gap-1">
            <Label htmlFor={linkId}>{t("reservas.center.linkLabel")}</Label>
            <Input id={linkId} readOnly value={link.url} onFocus={(e) => e.currentTarget.select()} />
          </div>
        ) : null}
        {error ? (
          <p role="alert" className="text-sm text-pretty text-destructive">
            {error}
          </p>
        ) : null}
        <DialogFooter>
          {linkCenterCalendar ? (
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

/** 6.5: choose or change it, nothing picked beforehand, and a professional's calendar can't be it (6.1). */
function ChooseDialog({ onClose }: { onClose: () => void }) {
  const { t } = useReservas();
  const { centerCalendars, setCenterCalendar } = useReservasSettingsActions();
  const load = React.useCallback(async (): Promise<LoadedCalendars> => {
    if (!centerCalendars) return UNANSWERED();
    const res = await settleAction(centerCalendars(), UNANSWERED);
    return res.ok ? { ok: true, data: { calendars: res.data.items } } : res;
  }, [centerCalendars]);
  return (
    <ChooseCalendarDialog
      title={t("reservas.center.name")}
      lead={t("reservas.center.choose.lead")}
      notice={t("reservas.center.choose.notice")}
      group="calendar-center"
      load={load}
      save={async (calendarId) => (setCenterCalendar ? settleAction(setCenterCalendar({ calendar_id: calendarId })) : UNANSWERED())}
      onClose={onClose}
    />
  );
}

/** 7.2: with the account, and that the bookings ahead leave that calendar. */
function DisconnectDialog({ open, account, onClose }: { open: boolean; account: string | null; onClose: () => void }) {
  const { t, refresh } = useReservas();
  const { disconnectCenterCalendar } = useReservasSettingsActions();
  const [error, setError] = React.useState<string | null>(null);
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={(o) => {
        if (!o) {
          setError(null);
          onClose();
        }
      }}
      title={t("reservas.center.disconnect.title")}
      description={account ? t("reservas.center.disconnect.bodyFor", { account }) : t("reservas.center.disconnect.body")}
      confirmLabel={t("reservas.calendar.disconnect")}
      cancelLabel={t("common.cancel")}
      destructive
      error={error}
      onConfirm={async () => {
        if (!disconnectCenterCalendar) return;
        setError(null);
        try {
          const res = await settleAction(disconnectCenterCalendar());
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

/** `last_error` is a code of ours; one this screen doesn't know yet gets the general sentence. */
const STATE_OF_ERROR: Record<string, MessageKey> = {
  read: "reservas.center.state.read",
  write: "reservas.center.state.write",
  slow: "reservas.center.state.slow",
  calendar_gone: "reservas.center.state.gone",
  new_account_refused: "reservas.calendar.state.newAccountRefused",
};

/**
 * Where nobody connects nor chooses from this console (the partner's Negocio),
 * the states that ask for it say who does it, and to whoever can send it
 * (`canSend`; never the analyst) that a link does it (6.4).
 */
const PARTNER_STATE: Record<string, { state: MessageKey; hint: MessageKey }> = {
  choose: { state: "reservas.center.partner.state.choose", hint: "reservas.center.partner.hint.resend" },
  calendar_in_use: { state: "reservas.center.partner.state.inUse", hint: "reservas.center.partner.hint.resend" },
  no_calendar: { state: "reservas.calendar.partner.state.noCalendar", hint: "reservas.center.partner.hint.connectOther" },
  calendar_gone: { state: "reservas.center.partner.state.gone", hint: "reservas.center.partner.hint.chooseOther" },
  reauth: { state: "reservas.center.partner.state.reauth", hint: "reservas.center.partner.hint.reconnect" },
  new_account_refused: { state: "reservas.calendar.partner.state.newAccountRefused", hint: "reservas.center.partner.hint.tryOther" },
};

/**
 * 9.1: one of the seven states with its way out. Connected, the account (both
 * consoles) and the calendar (the client's: the partner's read has no name).
 */
function CenterState({ calendar, fromHere, canSend }: { calendar: CenterCalendar; fromHere: boolean; canSend: boolean }) {
  const { t } = useReservas();
  const words = useWords();
  const partnerText = (keys: { state: MessageKey; hint: MessageKey }) => (canSend ? `${t(keys.state)} ${t(keys.hint)}` : t(keys.state));
  const when = calendar.last_sync_at ? words.instant(calendar.last_sync_at) : null;
  const account = calendar.account ?? null;
  const calendarName = calendar.calendar_name ?? null;
  const which = account && calendarName && calendarName !== account ? `${account} · ${calendarName}` : (account ?? calendarName);
  const line = which ? (
    <span className="truncate text-xs text-muted-foreground" title={which}>
      {which}
    </span>
  ) : null;
  const link = liveLink(calendar);
  const days = link ? daysLeft(link.expires_at) : 0;
  const by = link ? askedBy(link.created_by) : null;
  const sent = (
    <>
      {link ? (
        <p className="text-xs text-pretty text-muted-foreground">
          {days === 1 ? t("reservas.calendar.link.sent.one") : t("reservas.calendar.link.sent", { days })}
        </p>
      ) : null}
      {by ? <p className="min-w-0 break-words text-xs text-muted-foreground">{t("reservas.calendar.link.by", { who: by })}</p> : null}
    </>
  );
  switch (calendar.status) {
    case "none":
      return (
        <>
          <span className="text-xs text-muted-foreground">{t("reservas.calendar.state.none")}</span>
          {sent}
        </>
      );
    case "pending":
      return (
        <>
          {line}
          <p className="text-xs text-pretty text-muted-foreground">{t("reservas.center.state.pending")}</p>
          {sent}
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
                    ? "reservas.center.state.inUse"
                    : calendar.last_error === "no_calendar"
                      ? "reservas.calendar.state.noCalendar"
                      : "reservas.calendar.state.choose",
                )}
          </p>
          {sent}
        </>
      );
    default: {
      const partner = fromHere ? undefined : PARTNER_STATE[calendar.status === "needs_reauth" ? "reauth" : (calendar.last_error ?? "")];
      const key: MessageKey =
        calendar.status === "needs_reauth" ? "reservas.center.state.reauth" : (STATE_OF_ERROR[calendar.last_error ?? ""] ?? "reservas.center.state.other");
      return (
        <>
          {line}
          <p className="text-xs text-pretty text-destructive">{partner ? partnerText(partner) : t(key)}</p>
          {when ? <p className="text-xs text-pretty text-muted-foreground">{t("reservas.calendar.lastSync", { when })}</p> : null}
          {sent}
        </>
      );
    }
  }
}

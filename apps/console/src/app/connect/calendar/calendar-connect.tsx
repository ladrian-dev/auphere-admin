"use client";

import { CalendarCheck, CheckCircle2, CloudOff, Hourglass, type LucideIcon } from "lucide-react";
import * as React from "react";

import { Button, Callout, EmptyState, ErrorState, Skeleton, formatDate, formatDateTime } from "@nexus/ui";

import { useLocale, useT } from "@/i18n/client";
import type { ActionResult } from "@/lib/actions";
import type { ChannelSignupCalendarItem, ChannelSignupCalendarNow } from "@/lib/backend";
import { settleAction, type UnsettledCall } from "@/lib/settle-action";

import { calendarChooseAction, calendarRefreshAction, calendarStartAction } from "./actions";
import { goTo } from "./go-to";

type Dead = "used" | "revoked" | "expired" | "unknown";
/** What «Volver a intentarlo» repeats: going to Google, or looking at the account. */
type Retry = "start" | "check";

type View =
  | { kind: "offer"; note: "unfinished" | "noCalendars" | null }
  | { kind: "checking" }
  | { kind: "checkFailed"; message: string }
  | { kind: "choose"; calendars: ChannelSignupCalendarItem[] }
  | { kind: "done"; account: string | null; calendarName: string | null }
  | { kind: "already" }
  | { kind: "unavailable"; retry: Retry }
  | { kind: "disconnecting"; retry: Retry }
  | { kind: "dead"; state: Dead };

type Failure = Extract<ActionResult<unknown>, { ok: false }> | UnsettledCall;
type T = ReturnType<typeof useT>;
/** Whose calendar the link connects: a professional's (097) or the all-bookings one (spec 100, `calendar_center`). */
export type CalendarTarget = "staff" | "center";

/** Spec 100 (6.1): what `used_by` says when the all-bookings calendar uses it. */
const USED_BY_CENTER = "center";

/** The link stopped working while the page was open: spec 040's words. */
const DEAD: Partial<Record<string, Dead>> = {
  link_used: "used",
  link_revoked: "revoked",
  link_expired: "expired",
  link_unknown: "unknown",
  // A token of another channel's link: here it does not exist.
  link_channel_mismatch: "unknown",
};

/** A failure that changes the whole page; `null` when it is said next to the button. */
function pageFor(res: Failure, retry: Retry): View | null {
  const dead = DEAD[res.code ?? ""];
  if (dead) return { kind: "dead", state: dead };
  if (res.status === 404) return { kind: "dead", state: "unknown" };
  if (res.code === "calendar_already_connected") return { kind: "already" };
  if (res.code === "calendar_unavailable") return { kind: "unavailable", retry };
  if (res.code === "calendar_disconnecting") return { kind: "disconnecting", retry };
  return null;
}

/** The sentence for a failure said next to the button. The 429's detail is plain text: its status says it. */
function sentence(res: Failure, t: T): string {
  if (res.status === 429) return t("connect.calendar.error.slow");
  if (res.code === "calendar_in_use") {
    const name = res.info?.used_by;
    // Spec 100 (6.1): a professional's link can't take the all-bookings calendar, and it is said so, never «center».
    if (name === USED_BY_CENTER) return t("connect.calendar.error.inUse.center");
    return typeof name === "string" && name ? t("connect.calendar.error.inUse", { name }) : t("connect.calendar.error.inUse.anon");
  }
  if (res.code === "unknown_calendar") return t("connect.calendar.error.unknownCalendar");
  return t("connect.error.generic");
}

/** How the calendar stands after the professional's pass (043, 12.3). */
function after(now: ChannelSignupCalendarNow): View {
  if (now.status === "connected") return { kind: "done", account: now.account, calendarName: now.calendar_name };
  if (now.status === "needs_calendar") {
    return now.calendars?.length ? { kind: "choose", calendars: now.calendars } : { kind: "offer", note: "noCalendars" };
  }
  // Google did not finish (or the account needs authorizing again): the link still works (8.6).
  return { kind: "offer", note: "unfinished" };
}

const HEADING = "text-2xl font-semibold text-balance outline-none";
const BODY = "text-sm text-pretty text-muted-foreground";

/**
 * Spec 097 (8.1 to 8.5): the page a professional opens from the link their
 * business or partner sent, to connect their own Google Calendar. No account:
 * the token never reaches this page, the actions read it from the calendar's
 * cookie. `initial` is what the server read from the link: `check` when the
 * professional comes back from Google (`?vuelta=1`) or the account still has
 * to choose a calendar.
 *
 * Spec 100 (5.1 to 5.5): `target: "center"` is the owner opening the link of
 * the all-bookings calendar: the business's account, every booking with its
 * client, and choosing with nothing picked and the advice of one calendar just
 * for bookings. A calendar a professional uses is there, without being
 * choosable, with their name.
 */
export function CalendarConnect({
  target = "staff",
  staffName,
  businessName,
  expiresAt,
  initial,
}: {
  target?: CalendarTarget;
  staffName: string | null;
  businessName: string | null;
  expiresAt: string | null;
  initial: "offer" | "check" | "already";
}) {
  const t = useT();
  const [view, setView] = React.useState<View>(() =>
    initial === "check" ? { kind: "checking" } : initial === "already" ? { kind: "already" } : { kind: "offer", note: null },
  );
  // `start`, or the id of the calendar being saved.
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const heading = React.useRef<HTMLHeadingElement>(null);

  // When the page changes under the person, focus goes to its new heading,
  // not to the body (WCAG 2.4.3, 4.1.3). Not on arrival.
  const shown = React.useRef(view);
  React.useEffect(() => {
    if (shown.current === view) return;
    shown.current = view;
    heading.current?.focus();
  }, [view]);

  // Back from Google with the browser's back button: the page comes from the
  // cache as it was left, «Abriendo Google…» included.
  React.useEffect(() => {
    const back = (e: PageTransitionEvent) => {
      if (e.persisted) setBusy(null);
    };
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, []);

  const check = React.useCallback(async () => {
    const res = await settleAction(calendarRefreshAction());
    if (res.ok) setView(after(res.data));
    else setView(pageFor(res, "check") ?? { kind: "checkFailed", message: sentence(res, t) });
  }, [t]);

  // Once on arrival, even if the effect runs twice: each call counts against
  // the link's 10 a minute.
  const checked = React.useRef(false);
  React.useEffect(() => {
    if (initial !== "check" || checked.current) return;
    checked.current = true;
    void check();
  }, [initial, check]);

  async function start() {
    setError(null);
    setBusy("start");
    const res = await settleAction(calendarStartAction());
    if (res.ok) {
      // Leaving for Google: the button stays busy, so a second tap does not
      // create a second authorization.
      goTo(res.data.redirect_url);
      return;
    }
    setBusy(null);
    const page = pageFor(res, "start");
    if (page) setView(page);
    else setError(sentence(res, t));
  }

  async function choose(id: string) {
    setError(null);
    setBusy(id);
    const res = await settleAction(calendarChooseAction({ calendar_id: id }));
    setBusy(null);
    if (res.ok) {
      setView(after(res.data));
      return;
    }
    const page = pageFor(res, "check");
    if (page) setView(page);
    else setError(sentence(res, t));
  }

  function retry(what: Retry) {
    setError(null);
    if (what === "check") {
      setView({ kind: "checking" });
      void check();
    } else {
      setView({ kind: "offer", note: null });
      void start();
    }
  }

  const center = target === "center";
  const alert = error ? (
    <p role="alert" className="text-sm text-pretty text-destructive">
      {error}
    </p>
  ) : null;

  switch (view.kind) {
    case "checking":
      return (
        <section className="flex min-w-0 flex-col gap-6" aria-busy="true">
          <div className="flex min-w-0 flex-col gap-2">
            <h1 ref={heading} tabIndex={-1} className={HEADING}>
              {t("connect.calendar.checking")}
            </h1>
            <p className={BODY}>{t("connect.calendar.checking.body")}</p>
          </div>
          {/* The shape of the list that usually comes next. */}
          <div className="flex min-w-0 flex-col gap-2">
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
          </div>
        </section>
      );

    case "checkFailed":
      return (
        <ErrorState
          title={t("connect.calendar.checkFailed")}
          description={view.message}
          onRetry={() => retry("check")}
          retryLabel={t("connect.calendar.retry")}
        />
      );

    case "choose":
      return (
        <section className="flex min-w-0 flex-col gap-6">
          <div className="flex min-w-0 flex-col gap-2">
            <h1 ref={heading} tabIndex={-1} className={HEADING}>
              {t(center ? "connect.calendar.center.choose.title" : "connect.calendar.choose.title")}
            </h1>
            <p className={BODY}>{t(center ? "connect.calendar.center.choose.body" : "connect.calendar.choose.body")}</p>
          </div>
          {/* Nothing comes picked, not even the primary (5.3): each one is chosen with its own button. */}
          {center ? <Callout tone="info">{t("connect.calendar.center.choose.notice")}</Callout> : null}
          <ul
            aria-label={t("connect.calendar.choose.list")}
            className="flex min-w-0 flex-col divide-y divide-border rounded-md border border-border bg-card"
          >
            {view.calendars.map((c) => (
              <li key={c.id} className="flex min-w-0 items-center gap-3 px-4 py-3">
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className="text-sm font-medium break-words">{c.name}</span>
                  {c.primary ? <span className="text-xs text-muted-foreground">{t("connect.calendar.primary")}</span> : null}
                  {c.used_by ? (
                    <span className="text-xs break-words text-muted-foreground">
                      {c.used_by === USED_BY_CENTER ? t("connect.calendar.usedBy.center") : t("connect.calendar.usedBy", { name: c.used_by })}
                    </span>
                  ) : null}
                </div>
                {/* One calendar, one professional (043, 12.4): one already in use is not offered. */}
                {c.used_by ? null : (
                  <Button
                    size="sm"
                    variant="outline"
                    className="shrink-0"
                    onClick={() => void choose(c.id)}
                    disabled={busy !== null}
                    loading={busy === c.id}
                    aria-label={t("connect.calendar.use.aria", { name: c.name })}
                  >
                    {t("connect.calendar.use")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {alert}
          <Button variant="ghost" className="self-start" onClick={() => void start()} disabled={busy !== null} loading={busy === "start"}>
            {t("connect.calendar.otherAccount")}
          </Button>
        </section>
      );

    case "done":
      return <CalendarDone target={target} account={view.account} calendarName={view.calendarName} headingRef={heading} />;

    case "already":
      return (
        <Notice
          icon={CalendarCheck}
          headingRef={heading}
          title={
            center
              ? t("connect.calendar.center.already.title")
              : staffName
                ? t("connect.calendar.already.title.named", { name: staffName })
                : t("connect.calendar.already.title")
          }
          body={t("connect.calendar.already.body")}
        />
      );

    case "unavailable":
    case "disconnecting": {
      const unavailable = view.kind === "unavailable";
      return (
        <Notice
          icon={unavailable ? CloudOff : Hourglass}
          headingRef={heading}
          title={t(unavailable ? "connect.calendar.unavailable.title" : "connect.calendar.disconnecting.title")}
          body={t(unavailable ? "connect.calendar.unavailable.body" : "connect.calendar.disconnecting.body")}
          action={
            <Button variant="outline" onClick={() => retry(view.retry)}>
              {t("connect.calendar.retry")}
            </Button>
          }
        />
      );
    }

    case "dead":
      return (
        <EmptyState
          title={t(`connect.dead.${view.state}`)}
          description={t("connect.dead.body")}
          titleAs="h2"
          titleRef={heading}
          readonly
        />
      );

    case "offer":
      return (
        <section className="flex min-w-0 flex-col gap-6">
          <div className="flex min-w-0 flex-col gap-2">
            <h1 ref={heading} tabIndex={-1} className={HEADING}>
              {t(center ? "connect.calendar.center.title" : "connect.calendar.title")}
            </h1>
            {center ? (
              businessName ? (
                <p className={BODY}>{t("connect.calendar.center.for", { business: businessName })}</p>
              ) : null
            ) : (
              <ForWhom staffName={staffName} businessName={businessName} />
            )}
          </div>
          {view.note ? (
            <Callout tone="warning">
              {t(view.note === "noCalendars" ? "connect.calendar.noCalendars" : "connect.calendar.unfinished")}
            </Callout>
          ) : null}
          {center ? (
            // Spec 100 (5.1): the business's account, and every booking with its client's name.
            <ul className="flex min-w-0 list-disc flex-col gap-2 pl-5 text-sm text-pretty">
              <li className="font-medium">{t("connect.calendar.center.account")}</li>
              <li className="text-muted-foreground">{t("connect.calendar.center.shows")}</li>
              <li className="text-muted-foreground">{t("connect.calendar.center.mirror")}</li>
            </ul>
          ) : (
            <ul className="flex min-w-0 list-disc flex-col gap-2 pl-5 text-sm text-pretty">
              <li className="font-medium">{t("connect.calendar.personal")}</li>
              <li className="text-muted-foreground">{t("connect.calendar.reads")}</li>
              <li className="text-muted-foreground">{t("connect.calendar.writes")}</li>
            </ul>
          )}
          {expiresAt ? <Expiry iso={expiresAt} /> : null}
          {alert}
          <Button size="lg" onClick={() => void start()} disabled={busy !== null} aria-busy={busy === "start"}>
            {busy === "start" ? t("connect.calendar.starting") : t("connect.calendar.start")}
          </Button>
        </section>
      );
  }
}

/** «¡Listo!» with the account and the calendar (8.4). Also what a used link says when opened again. */
export function CalendarDone({
  target = "staff",
  account,
  calendarName,
  headingRef,
}: {
  target?: CalendarTarget;
  account: string | null;
  calendarName: string | null;
  headingRef?: React.Ref<HTMLHeadingElement>;
}) {
  const t = useT();
  const rows = [
    ["connect.calendar.done.account", account],
    ["connect.calendar.done.calendar", calendarName],
  ] as const;
  return (
    <section className="flex min-w-0 flex-col gap-4">
      <CheckCircle2 className="size-10 text-status-positive-text" aria-hidden="true" />
      <h1 ref={headingRef} tabIndex={-1} className={HEADING}>
        {t(target === "center" ? "connect.calendar.center.done.title" : "connect.calendar.done.title")}
      </h1>
      <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
        {rows.map(([label, value]) =>
          value ? (
            <React.Fragment key={label}>
              <dt className="text-muted-foreground">{t(label)}</dt>
              <dd className="min-w-0 font-medium break-words">{value}</dd>
            </React.Fragment>
          ) : null,
        )}
      </dl>
      <p className={BODY}>{t(target === "center" ? "connect.calendar.center.done.body" : "connect.calendar.done.body")}</p>
    </section>
  );
}

function ForWhom({ staffName, businessName }: { staffName: string | null; businessName: string | null }) {
  const t = useT();
  const text =
    staffName && businessName
      ? t("connect.calendar.for", { staff: staffName, business: businessName })
      : staffName
        ? t("connect.calendar.for.staff", { staff: staffName })
        : businessName
          ? t("connect.calendar.for.business", { business: businessName })
          : null;
  return text ? <p className={BODY}>{text}</p> : null;
}

const noSubscription = () => () => {};

/**
 * «El enlace caduca el …». The server does not know the person's zone, so it
 * says the day (in UTC); once in the browser, the day and hour of the phone.
 */
function Expiry({ iso }: { iso: string }) {
  const t = useT();
  const locale = useLocale();
  const when = React.useSyncExternalStore(
    noSubscription,
    () => formatDateTime(iso, locale),
    () => formatDate(iso, locale, { timeZone: "UTC" }),
  );
  const [before, rest] = t("connect.calendar.expires", { date: "\u0000" }).split("\u0000");
  return (
    <p className={BODY}>
      {before}
      <time dateTime={iso}>{when}</time>
      {rest}
    </p>
  );
}

/** A state that replaces the page, in the frame of the others: icon, heading, what to do. */
function Notice({
  icon: Icon,
  title,
  body,
  action,
  headingRef,
}: {
  icon: LucideIcon;
  title: string;
  body: string;
  action?: React.ReactNode;
  headingRef: React.Ref<HTMLHeadingElement>;
}) {
  return (
    <section className="flex min-w-0 flex-col gap-4">
      <span className="grid size-10 place-items-center rounded-full bg-muted text-muted-foreground">
        <Icon className="size-5" aria-hidden="true" />
      </span>
      <h1 ref={headingRef} tabIndex={-1} className={HEADING}>
        {title}
      </h1>
      <p className={BODY}>{body}</p>
      {action ? <div>{action}</div> : null}
    </section>
  );
}

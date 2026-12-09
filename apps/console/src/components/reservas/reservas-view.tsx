"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Plus, UserPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Alert, AlertDescription, Button, Callout, EmptyState, ErrorState, PageHeader, StatusDot, buttonVariants, cn } from "@nexus/ui";

import { getContactAction, reservasScreenAction } from "@/app/(console)/reservas/actions";
import { LITE_SETTINGS_ACTIONS } from "@/app/(console)/reservas/settings-actions";
import { useLocale, useT } from "@/i18n/client";
import type { Booking } from "@/lib/backend/reservas";
import { ActionError, keys, unwrap } from "@/lib/query";
import { settleAction } from "@/lib/settle-action";

import { BookingDetailSheet } from "./booking-detail";
import { CancelDialog } from "./cancel-dialog";
import { BlockDialog } from "./capacity/block-dialog";
import { CapacityAgenda } from "./capacity/capacity-agenda";
import { CapacityBookingDialog } from "./capacity/capacity-booking-dialog";
import { HourPanel } from "./capacity/hour-panel";
import { WalkinDialog } from "./capacity/walkin";
import { ReservasProvider, useReservas, useWords, type NewPrefill, type Overlay, type ReservasCtx, type ReservasData } from "./context";
import { formatMinutes, localClock, onePeriod } from "./model/dates";
import { reservasHref, type NewArrival, type ReservasUrl } from "./model/url-state";
import { SESSION_EXPIRED, kindOf, stayKey } from "./model/vocab";
import { isListed } from "./model/waitlist";
import { ServicesBookingDialog } from "./services/booking-dialog";
import { ServicesAgenda } from "./services/services-agenda";
import { signInHref, useSomethingOpen } from "./session";
import { ReservasSettingsActionsProvider } from "./settings/actions-context";
import { CapacitySettings } from "./settings/capacity-settings";
import { ServicesSettings } from "./settings/services-settings";
import { WaitlistTab } from "./waitlist/waitlist-tab";

export type ReservasInitial = {
  url: ReservasUrl;
  /** The server's clock, so «now» does not differ between server and browser on the first paint. */
  nowIso: string;
  /** `null` = the settings could not be read: without the mode there is no screen to paint. */
  data: ReservasData | null;
  /** The parts that failed (partial state). */
  errors: string[];
  hasInbox: boolean;
  /** `?booking={id}`: the booking to open on arrival (the Panel's link, T026). */
  booking?: string | null;
  /** `?new=1&contact={id}`: «Nueva reserva» to open on arrival (the Inbox's «Crear reserva», spec 086). */
  newBooking?: NewArrival | null;
  /**
   * The URL carried no `date`: the screen is the business's today, and a
   * re-read asks for today again instead of the first paint's day (spec 064,
   * 2.6). Absent, the screen stays on `url.date`.
   */
  followsToday?: boolean;
};

/** Spec 064 (2.6): how often the open screen reads again, while the tab is visible. */
const REFRESH_MS = 45_000;
/** Coming back to the tab reads at once, unless the read on screen is this recent. */
const FRESH_MS = 15_000;
/** Spec 064 (2.9): with no new read for this long, the screen says it may be out of date. */
const STALE_MS = 150_000;

const urlKey = (u: ReservasUrl) => [u.tab, u.view, u.period, u.date, u.staff ?? ""].join("|");

/**
 * Spec 064 (2.9): a read that comes back empty, or with a part that failed,
 * does not take away what the person had in front of them. The last whole read
 * of the same tab and period stays on screen, and `kept` says it is not fresh.
 * The first read has nothing to fall back on: it shows its error as before.
 */
function useLastGood(initial: ReservasInitial): { shown: ReservasInitial; kept: boolean } {
  const whole = initial.data !== null && initial.errors.length === 0;
  const [good, setGood] = React.useState<ReservasInitial | null>(whole ? initial : null);
  if (whole && good !== initial) setGood(initial);
  if (!whole && good && urlKey(good.url) === urlKey(initial.url)) return { shown: good, kept: true };
  return { shown: initial, kept: false };
}

/**
 * Spec 082 (R1.1, R1.2, R1.10): the screen reads from React Query. The first
 * paint is the page's read (`initialData`); every re-read goes through
 * `reservasScreenAction`, the same read, under `["reservas","screen",url]`.
 * When the server paints the page again with a newer read than the cache's
 * (a link, the back button), that read wins. `booking` stays the page's: a
 * re-read never opens a panel.
 */
/**
 * Spec 086 (UI-3): a re-read the action refused. `session`: the session expired
 * (`code: "session_expired"`; a 401 without it is a read that failed).
 * `access`: the client no longer has Reservas, or the person no longer has a
 * usable membership (403). `deniedAt` changes with every refused re-read.
 */
type Denied = "session" | "access" | null;

function useScreen(initial: ReservasInitial): {
  read: ReservasInitial;
  failed: boolean;
  denied: Denied;
  deniedAt: number;
  again: () => void;
} {
  const qc = useQueryClient();
  // Without a date on the URL the screen is «today», whatever day it was painted on.
  const follows = initial.followsToday === true;
  const key = keys.reservasScreen(urlKey(follows ? { ...initial.url, date: "today" } : initial.url));
  const q = useQuery({
    queryKey: key,
    queryFn: async () => unwrap(await settleAction(reservasScreenAction(follows ? { ...initial.url, date: null } : initial.url))),
    initialData: initial,
    initialDataUpdatedAt: () => Date.now(),
    staleTime: FRESH_MS,
    // `useAutoRefresh` says when: 45 s while visible, on coming back, on reconnecting.
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const cached = q.data;
  const newer = Date.parse(initial.nowIso) > Date.parse(cached.nowIso);
  React.useEffect(() => {
    if (newer) qc.setQueryData(key, initial);
  }, [newer, initial, qc, key]);
  const shown = newer ? initial : cached;
  const read = React.useMemo(
    () => ({ ...shown, booking: initial.booking ?? null, newBooking: initial.newBooking ?? null }),
    [shown, initial.booking, initial.newBooking],
  );
  const refetch = q.refetch;
  const again = React.useCallback(() => void refetch(), [refetch]);
  const error = q.error;
  const denied: Denied =
    error instanceof ActionError ? (error.code === SESSION_EXPIRED ? "session" : error.status === 403 ? "access" : null) : null;
  return { read, failed: q.isError, denied, deniedAt: q.errorUpdatedAt, again };
}

/**
 * Spec 064 (2.6 a 2.8), spec 082 (R1.8, R1.9): the screen reads again every
 * 45 s while the tab is visible, at once when it is seen again after a while,
 * and when the connection comes back. A re-read is React Query's, in the
 * background: an open dialog and what is typed in it stay, and nothing dims.
 * `read` is the server's instant of the read on screen: when it stops changing
 * for 150 s, the screen says so (`true`).
 */
function useAutoRefresh(read: string): boolean {
  const qc = useQueryClient();
  const readAt = React.useRef(0);
  const [overdue, setOverdue] = React.useState(false);
  const [seen, setSeen] = React.useState(read);
  if (seen !== read) {
    setSeen(read);
    setOverdue(false);
  }
  React.useEffect(() => {
    readAt.current = Date.now();
  }, [read]);
  React.useEffect(() => {
    const visible = () => document.visibilityState === "visible";
    // A read already on its way is enough: a tick does not start another.
    const again = () => void qc.invalidateQueries({ queryKey: keys.reservas }, { cancelRefetch: false });
    const tick = () => {
      if (Date.now() - readAt.current > STALE_MS) setOverdue(true);
      again();
    };
    const id = window.setInterval(() => {
      if (visible()) tick();
    }, REFRESH_MS);
    const ifOld = () => {
      if (visible() && Date.now() - readAt.current > FRESH_MS) tick();
    };
    document.addEventListener("visibilitychange", ifOld);
    window.addEventListener("online", ifOld);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", ifOld);
      window.removeEventListener("online", ifOld);
    };
  }, [qc]);
  return overdue;
}

/** «Now», ticking every 30 s from the server's instant. */
function useNow(iso: string): Date {
  const [now, setNow] = React.useState(() => new Date(iso));
  React.useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

/**
 * Reservas (spec 043, T022–T025): one screen, in the mode Auphere chose for
 * the client. The URL holds where it is; the server reads what it shows;
 * writes go through Server Actions and then read again. A status change is
 * painted at once and undone if the API says no. Spec 082: the reads live in
 * React Query, so a write, a notice of the live line and the 45 s pass all
 * re-read the same source.
 */
export function ReservasView({ initial }: { initial: ReservasInitial }) {
  const t = useT();
  const router = useRouter();
  const { read, failed, denied, deniedAt, again } = useScreen(initial);
  const { shown, kept } = useLastGood(read);
  const overdue = useAutoRefresh(read.nowIso);
  // Spec 086 (6.1): the session expired. With the agenda on screen, `Loaded`
  // decides (something may be open); without it there is nothing to lose: to
  // sign in, and back to this very address, query included.
  const expired = denied === "session" ? deniedAt : null;
  const bare = shown.data === null;
  React.useEffect(() => {
    if (expired !== null && bare) router.replace(signInHref());
  }, [expired, bare, router]);
  // Spec 086 (6.2, WCAG 2.4.3 and 4.1.3): when the notice replaces the agenda,
  // focus goes to its title instead of falling to the body.
  const noAccessTitle = React.useRef<HTMLHeadingElement>(null);
  React.useEffect(() => {
    if (denied === "access") noAccessTitle.current?.focus();
  }, [denied]);
  if (denied === "access") {
    // Spec 086 (6.2): Reservas was taken away. What was on screen goes, and it says so.
    return (
      <>
        <PageHeader title={t("reservas.title")} size="compact" />
        <EmptyState
          icon={Lock}
          title={t("reservas.noAccess.title")}
          titleAs="h2"
          titleRef={noAccessTitle}
          description={t("reservas.noAccess.body")}
          action={
            <Button variant="outline" nativeButton={false} render={<Link href="/" />}>
              {t("shell.notFound.home")}
            </Button>
          }
        />
      </>
    );
  }
  if (shown.data === null) {
    return (
      <>
        <PageHeader title={t("reservas.title")} size="compact" />
        <ErrorState title={t("reservas.error.title")} description={t("reservas.error.body")} onRetry={again} retryLabel={t("common.retry")} />
      </>
    );
  }
  // A re-read that failed outright keeps what is on screen, and says it may be old (R1.10).
  // Not on its way to sign in: there it is not old, it is about to leave.
  return <Loaded initial={shown} data={shown.data} stale={kept || overdue || (failed && denied === null)} expired={expired} />;
}

function Loaded({
  initial,
  data,
  stale,
  expired,
}: {
  initial: ReservasInitial;
  data: ReservasData;
  stale: boolean;
  /** When the last re-read was refused because the session expired (`null`: it was not). */
  expired: number | null;
}) {
  const raw = useT();
  // Spec 091: «… a la 1:30 p. m.» ends the sentence with the hour's own period.
  const t = React.useCallback<typeof raw>((key, vars) => onePeriod(raw(key, vars)), [raw]);
  const locale = useLocale();
  const router = useRouter();
  const qc = useQueryClient();
  const [pending, startTransition] = React.useTransition();
  const now = useNow(initial.nowIso);
  const settings = data.settings;
  const clock = localClock(now, settings.timezone);
  // A booking on the URL opens its panel on arrival; closing it takes it off the URL,
  // so a reload or the back button does not open it again.
  const linked = initial.booking ?? null;
  // Spec 086 (requisito 3): «Crear reserva» from the Inbox, decided once, on arrival.
  const [arrival] = React.useState(() =>
    planArrival(initial, data, linked, reservasHref(initial.url, {}, { today: clock.date, mode: settings.mode })),
  );
  const [overlay, setOverlay] = React.useState<Overlay | null>(() =>
    linked
      ? { kind: "detail", id: linked, booking: data.bookings?.items.find((b) => b.id === linked) ?? null }
      : arrival?.open
        ? { kind: "new", prefill: arrival.open }
        : null,
  );
  // Spec 086 (6.1, UI review): reading the Inbox's contact found the session expired.
  const [arrivalExpired, setArrivalExpired] = React.useState<number | null>(null);
  React.useEffect(() => {
    if (!arrival) return;
    // The link is read: off the address, so a reload or the back button does not open it again.
    const clean = () => router.replace(arrival.clean, { scroll: false });
    if (!arrival.fetch) {
      clean();
      return;
    }
    // «Nueva reserva» opened at once, with a placeholder for the contact. The
    // answer lands in that very dialog; one closed or replaced meanwhile was the
    // person's doing, and the late answer is dropped.
    let live = true;
    const land = (prefill: NewPrefill) =>
      setOverlay((now) => (now?.kind === "new" && now.prefill === arrival.open ? { kind: "new", prefill } : now));
    settleAction(getContactAction({ id: arrival.fetch })).then(
      (res) => {
        if (!live) return;
        if (!res.ok && res.code === SESSION_EXPIRED) {
          // Not «that contact is gone»: the session expired. The address keeps
          // the link, so signing in comes back to this contact; what is open
          // says so, and closing it goes to sign in (the flow of 6.1).
          setArrivalExpired(Date.now());
          land({});
          return;
        }
        clean();
        land(res.ok ? { contact: res.data } : { contactMissing: true });
      },
      () => {
        if (!live) return;
        clean();
        land({ contactMissing: true });
      },
    );
    return () => {
      live = false;
    };
  }, [arrival, router]);

  // Spec 086 (6.1): the session expired. With nothing open, to sign in and back
  // here. With a dialog, a sheet or a confirmation open (the overlay of the
  // context or one a screen holds itself), leaving would lose what is typed:
  // the screen stays, says so and offers the link; once it is all closed, it
  // goes to sign in as before.
  const lapsed = expired ?? arrivalExpired;
  const open = useSomethingOpen(lapsed !== null);
  const covered = lapsed !== null && (overlay !== null || open);
  const signIn = covered ? signInHref() : null;
  React.useEffect(() => {
    if (lapsed !== null && !covered) router.replace(signInHref());
  }, [lapsed, covered, router]);

  // Optimistic marks over what the server sent, tied to that read: a new read drops them.
  const base = data.bookings?.items;
  const [marked, setMarked] = React.useState<{ base: Booking[] | undefined; marks: Record<string, Partial<Booking>> }>({ base, marks: {} });
  const bookings = React.useMemo(() => {
    const marks = marked.base === base ? marked.marks : {};
    return (base ?? []).map((b) => (marks[b.id] ? { ...b, ...marks[b.id] } : b));
  }, [base, marked]);

  const ctx: ReservasCtx = React.useMemo(() => {
    const today = clock.date;
    const hrefCtx = { today, mode: settings.mode };
    return {
      data,
      settings,
      mode: settings.mode,
      kind: kindOf(settings),
      url: initial.url,
      today,
      nowMinutes: clock.minutes,
      now,
      locale,
      t,
      hasInbox: initial.hasInbox,
      bookings,
      href: (patch) => reservasHref(initial.url, patch, hrefCtx),
      go: (patch) => startTransition(() => router.push(reservasHref(initial.url, patch, hrefCtx), { scroll: false })),
      pending,
      // Spec 082 (R1.1, R1.2): the agenda and an open booking, both under `["reservas"]`.
      refresh: () => void qc.invalidateQueries({ queryKey: keys.reservas }),
      open: setOverlay,
      touch: (id, patch) =>
        setMarked((m) => {
          const marks = { ...(m.base === base ? m.marks : {}) };
          if (patch) marks[id] = patch;
          else delete marks[id];
          return { base, marks };
        }),
      signIn,
    };
  }, [data, settings, initial.url, initial.hasInbox, clock.date, clock.minutes, now, locale, t, base, bookings, pending, router, qc, signIn]);

  return (
    <ReservasProvider value={ctx}>
      {/* Spec 097 (T015): the pieces of Ajustes take the lite's actions from here. */}
      <ReservasSettingsActionsProvider value={LITE_SETTINGS_ACTIONS}>
        <Header />
        {signIn ? <SessionExpired href={signIn} /> : null}
        {settings.hours_missing ? <HoursMissing /> : null}
        {/* Always mounted, so a screen reader hears it when it appears (WCAG 4.1.3). */}
        <p role="status" data-slot="reservas-stale-live" className="sr-only">
          {stale ? t("reservas.stale") : ""}
        </p>
        {stale ? (
          <Alert role="none">
            <AlertDescription className="flex flex-wrap items-center gap-2">
              {t("reservas.stale")}
              <Button size="xs" variant="outline" onClick={ctx.refresh}>
                {t("common.retry")}
              </Button>
            </AlertDescription>
          </Alert>
        ) : null}
        {initial.errors.length > 0 ? (
          <Alert role="status">
            <AlertDescription className="flex flex-wrap items-center gap-2">
              {t("reservas.partial")}
              <Button size="xs" variant="outline" onClick={ctx.refresh}>
                {t("common.retry")}
              </Button>
            </AlertDescription>
          </Alert>
        ) : null}
        <Tabs />
        <div
          aria-busy={pending || undefined}
          className={cn("min-w-0 transition-opacity duration-(--duration-state)", pending && "opacity-60")}
        >
          {initial.url.tab === "waitlist" ? (
            <WaitlistTab />
          ) : initial.url.tab === "settings" ? (
            settings.mode === "services" ? (
              <ServicesSettings />
            ) : (
              <CapacitySettings />
            )
          ) : settings.mode === "services" ? (
            <ServicesAgenda />
          ) : (
            <CapacityAgenda />
          )}
        </div>
        <Overlays
          overlay={overlay}
          close={() => {
            if (linked) router.replace(ctx.href({}), { scroll: false });
            setOverlay(null);
          }}
        />
      </ReservasSettingsActionsProvider>
    </ReservasProvider>
  );
}

/**
 * What `?new=1&contact=` does on arrival (spec 086, requisito 3): `open`
 * «Nueva reserva» now and, with `fetch`, put the contact in it once read (it
 * opens with a placeholder meanwhile: `contactLoading`).
 * Without the Inbox the contact is not asked for, and nothing says why (§V);
 * an id that is not a contact (any more) opens it empty and says so. A booking
 * on the address, or a Servicios without a team or a catalog («Nueva reserva»
 * is off then), opens nothing. `clean` is the address without the link.
 */
function planArrival(
  initial: ReservasInitial,
  data: ReservasData,
  linked: string | null,
  clean: string,
): { clean: string; open: NewPrefill | null; fetch: string | null } | null {
  const wants = initial.newBooking;
  if (!wants) return null;
  const cannotBook = data.settings.mode === "services" && (!data.staff?.length || !data.services?.length);
  if (linked || cannotBook) return { clean, open: null, fetch: null };
  if (!initial.hasInbox) return { clean, open: {}, fetch: null };
  if (wants.contact) return { clean, open: { contactLoading: true }, fetch: wants.contact };
  return { clean, open: wants.missing ? { contactMissing: true } : {}, fetch: null };
}

function Header() {
  const { t, settings, mode, data, href, open } = useReservas();
  const words = useWords();
  const kind = kindOf(settings);
  const on = settings.waitlist.enabled;
  const state = t(on ? "reservas.waitlist.pill.on" : "reservas.waitlist.pill.off");
  const cannotBook = mode === "services" && (!data.staff?.length || !data.services?.length);
  const line =
    mode === "capacity" && settings.capacity
      ? t("reservas.header.capacityLine", {
          seats: settings.capacity.seats,
          unit: words.unit,
          stay: t(stayKey(kind)),
          duration: formatMinutes(settings.capacity.stay_minutes),
        })
      : undefined;
  return (
    <PageHeader
      title={t("reservas.title")}
      description={line}
      size="compact"
      actions={
        <>
          <Link
            href={href({ tab: "settings" })}
            aria-label={t("reservas.waitlist.pill.aria", { state })}
            className="inline-flex h-8 items-center gap-2 rounded-full border border-border px-3 text-sm whitespace-nowrap transition-colors duration-(--duration-hover) hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
          >
            <StatusDot tone={on ? "positive" : "muted"} />
            {state}
          </Link>
          {mode === "capacity" ? (
            <Button variant="outline" onClick={() => open({ kind: "walkin" })}>
              <UserPlus aria-hidden="true" />
              {t("reservas.walkin.open")}
            </Button>
          ) : null}
          <Button onClick={() => open({ kind: "new", prefill: {} })} disabled={cannotBook}>
            <Plus aria-hidden="true" />
            {t("reservas.new")}
          </Button>
        </>
      }
    />
  );
}

/** Spec 086 (6.1): the session expired while something was open. */
function SessionExpired({ href }: { href: string }) {
  const { t } = useReservas();
  return (
    <Callout
      tone="warning"
      title={t("reservas.session.title")}
      action={
        // A link, read as a link (it goes to another page), with the look of a button.
        <Link href={href} className={buttonVariants({ variant: "outline", size: "sm" })}>
          {t("reservas.session.signIn")}
        </Link>
      }
    >
      {t("reservas.session.body")}
    </Callout>
  );
}

function HoursMissing() {
  const { t, href } = useReservas();
  return (
    <Callout
      tone="warning"
      title={t("reservas.hoursMissing.title")}
      action={
        <Button size="sm" variant="outline" nativeButton={false} render={<Link href={href({ tab: "settings" })} />}>
          {t("reservas.hoursMissing.action")}
        </Button>
      }
    >
      {t("reservas.hoursMissing.body")}
    </Callout>
  );
}

function Tabs() {
  const { t, url, mode, data, href } = useReservas();
  const waiting = data.waitlist?.enabled ? data.waitlist.items.filter((w) => isListed(w)).length : null;
  const items = [
    { key: "agenda" as const, label: t(mode === "services" ? "reservas.tab.agenda.services" : "reservas.tab.agenda.capacity") },
    {
      key: "waitlist" as const,
      label: waiting !== null && waiting > 0 ? t("reservas.tab.waitlist.count", { count: waiting }) : t("reservas.tab.waitlist"),
    },
    { key: "settings" as const, label: t("reservas.tab.settings") },
  ];
  return (
    <nav aria-label={t("reservas.tabs.label")} className="min-w-0 overflow-x-auto border-b border-border">
      <ul className="flex min-w-max gap-1">
        {items.map((i) => {
          const current = url.tab === i.key;
          return (
            <li key={i.key}>
              <Link
                href={href({ tab: i.key })}
                aria-current={current ? "page" : undefined}
                className={cn(
                  "-mb-px inline-flex h-10 items-center border-b-2 px-3 text-sm whitespace-nowrap",
                  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
                  current ? "border-foreground font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {i.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function Overlays({ overlay, close }: { overlay: Overlay | null; close: () => void }) {
  const { mode } = useReservas();
  if (!overlay) return null;
  switch (overlay.kind) {
    case "detail":
      return <BookingDetailSheet key={overlay.id} id={overlay.id} initial={overlay.booking} onClose={close} />;
    case "new":
      return mode === "services" ? (
        <ServicesBookingDialog booking={null} prefill={overlay.prefill} onClose={close} />
      ) : (
        <CapacityBookingDialog booking={null} prefill={overlay.prefill} onClose={close} />
      );
    case "move":
      return mode === "services" ? (
        <ServicesBookingDialog booking={overlay.booking} prefill={{}} onClose={close} />
      ) : (
        <CapacityBookingDialog booking={overlay.booking} prefill={{}} onClose={close} />
      );
    case "cancel":
      return <CancelDialog booking={overlay.booking} onClose={close} />;
    case "walkin":
      return <WalkinDialog onClose={close} />;
    case "block":
      return <BlockDialog prefill={overlay.prefill} onClose={close} />;
    case "hour":
      return <HourPanel key={`${overlay.date}-${overlay.time}`} date={overlay.date} time={overlay.time} onClose={close} />;
  }
}

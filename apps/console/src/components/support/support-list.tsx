"use client";

import { Bug, CircleHelp, Lightbulb, ListTodo, Search } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Button, EmptyState, ErrorState, Input, PageHeader, SegmentedControl, Skeleton, cn } from "@nexus/ui";

import { listTicketsAction } from "@/app/(console)/soporte/actions";
import { useLocale, useT } from "@/i18n/client";
import type { TicketKind, TicketList, TicketListItem } from "@/lib/backend/support";
import { settleAction } from "@/lib/settle-action";

import { useSupport } from "./support-context";
import { kindKey, statusKey, whenText } from "./support-words";

const KIND_ICON: Record<TicketKind, React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>> = {
  bug: Bug,
  idea: Lightbulb,
  question: CircleHelp,
  task: ListTodo,
};

type Load = { state: "loading" } | { state: "error" } | { state: "ok"; data: TicketList };

/**
 * Spec 087, historia 3 (4.1, 4.2, 4.8): Soporte, the tickets of the whole team.
 * Abiertos and Resueltos is a glass segmented control, the only glass in the
 * view. Rows link to each ticket; one with an unread answer has the dot and a
 * heavier title. Every state is honest: ghost rows of the final height, empty
 * with its way out, error with retry.
 */
export function SupportList({ partnerName }: { partnerName: string }) {
  const t = useT();
  const locale = useLocale();
  const support = useSupport();
  const [state, setState] = React.useState<"open" | "resolved">("open");
  const [query, setQuery] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [load, setLoad] = React.useState<Load>({ state: "loading" });
  const [attempt, setAttempt] = React.useState(0);
  const counts = load.state === "ok" ? load.data.counts : null;

  React.useEffect(() => {
    const id = window.setTimeout(() => setDebounced(query.trim()), 250);
    return () => window.clearTimeout(id);
  }, [query]);

  React.useEffect(() => {
    let alive = true;
    void settleAction(listTicketsAction(debounced ? { state, q: debounced } : { state })).then((res) => {
      if (!alive) return;
      setLoad(res.ok ? { state: "ok", data: res.data } : { state: "error" });
    });
    return () => {
      alive = false;
    };
  }, [state, debounced, attempt, support?.sent]);

  const newTicket = support ? (
    <Button type="button" onClick={() => support.openNewTicket()}>
      {t("support.page.new")}
    </Button>
  ) : null;

  return (
    <div className="flex min-w-0 flex-col gap-6">
      <PageHeader title={t("support.page.title")} description={t("support.page.team", { partner: partnerName })} actions={newTicket} />
      <div className="flex min-w-0 flex-wrap items-center gap-3">
        <SegmentedControl
          aria-label={t("support.list.label")}
          value={state}
          onValueChange={(v) => setState(v)}
          options={[
            { value: "open", label: t("support.list.open"), count: counts?.open },
            { value: "resolved", label: t("support.list.resolved"), count: counts?.resolved },
          ]}
        />
        <label className="relative flex min-w-0 flex-1 items-center sm:max-w-72">
          <span className="sr-only">{t("support.list.search")}</span>
          <Search aria-hidden="true" className="pointer-events-none absolute left-3 size-4 text-muted-foreground" />
          <Input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("support.list.search")} className="pl-9" />
        </label>
      </div>

      {load.state === "loading" ? (
        <div role="status" aria-label={t("ui.loading")} className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex h-14 items-center gap-4 px-4">
              <Skeleton className="h-4 w-14" />
              <Skeleton className="h-4 min-w-0 flex-1" />
              <Skeleton className="h-5 w-28 rounded-full" />
            </div>
          ))}
        </div>
      ) : load.state === "error" ? (
        <ErrorState
          title={t("support.list.error.title")}
          description={t("support.list.error.body")}
          onRetry={() => setAttempt((n) => n + 1)}
          retryLabel={t("support.retry")}
        />
      ) : load.data.items.length === 0 ? (
        debounced ? (
          <EmptyState title={t("support.list.empty.search", { q: debounced })} />
        ) : (
          <EmptyState
            title={t(state === "open" ? "support.list.empty.open.title" : "support.list.empty.resolved.title")}
            description={state === "open" ? t("support.list.empty.open.body") : undefined}
            action={state === "open" ? newTicket : undefined}
          />
        )
      ) : (
        <ul aria-label={t("support.list.label")} className="flex min-w-0 flex-col divide-y divide-border rounded-lg border border-border">
          {load.data.items.map((item) => (
            <li key={item.ticket_ref} className="min-w-0">
              <TicketRow item={item} locale={locale} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function TicketRow({ item, locale }: { item: TicketListItem; locale: "es" | "en" }) {
  const t = useT();
  const Icon = KIND_ICON[item.kind];
  const opener =
    item.opened_by.kind === "companion"
      ? t("support.list.opened.companion")
      : item.opened_by.kind === "auphere"
        ? t("support.list.opened.auphere")
        : item.opened_by.is_me
          ? t("support.list.opened.me")
          : t("support.list.opened.person", { name: item.opened_by.name ?? "—" });
  const waiting = item.status === "waiting_on_partner";
  return (
    <Link
      href={`/soporte/${item.ticket_ref}`}
      className="flex min-h-14 min-w-0 flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
    >
      <span className="w-16 shrink-0 font-mono text-xs text-muted-foreground tabular-nums">{item.ticket_ref}</span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className={cn("flex min-w-0 items-center gap-2 text-sm text-pretty", item.unread && "font-semibold")}>
          {item.unread ? (
            <>
              <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-primary" />
              <span className="sr-only">{t("support.list.unread")}</span>
            </>
          ) : null}
          {/* Two lines before it cuts: on a phone one line is half a title. */}
          <span className="min-w-0 line-clamp-2 break-words">{item.title}</span>
        </span>
        <span className="flex min-w-0 flex-wrap items-center gap-x-1 text-xs text-muted-foreground">
          <Icon className="size-4" aria-hidden />
          <span>{t(kindKey(item.kind))}</span>
          {item.client_name ? <span>· {item.client_name}</span> : null}
          <span>· {opener}</span>
        </span>
      </span>
      <span
        className={cn(
          "shrink-0 rounded-full px-2 py-1 text-xs font-medium",
          waiting ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground",
        )}
      >
        {t(statusKey(item.kind, item.status))}
      </span>
      <span className="w-32 shrink-0 text-right text-xs text-muted-foreground max-sm:w-auto max-sm:text-left">
        {item.last_activity.kind === "reply" && item.last_activity.is_me
          ? `${t("support.list.activity.replyMine")} ${whenText(item.last_activity_at, locale)}`
          : item.last_activity.kind === "reply" && item.last_activity.by_name
            ? `${t("support.list.activity.reply", { name: item.last_activity.by_name })} ${whenText(item.last_activity_at, locale)}`
            : whenText(item.last_activity_at, locale)}
      </span>
    </Link>
  );
}

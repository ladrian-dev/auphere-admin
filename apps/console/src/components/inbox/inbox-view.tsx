"use client";

import { Bot, WifiOff } from "lucide-react";
import * as React from "react";

import { Alert, AlertDescription, Button, ConfirmDialog, Sheet, SheetContent, SheetTitle, ZoneNote, cn } from "@nexus/ui";

import {
  archiveReplyAction,
  createReplyAction,
  editReplyAction,
  giveBackAction,
  inboxCountsAction,
  listConversationsAction,
  loadOlderAction,
  markUnreadAction,
  openConversationAction,
  reopenAction,
  repliesAction,
  archiveChatAction,
  clearChatAction,
  commentPostAction,
  resolveAction,
  sendMessageAction,
  setNoteAction,
  setTagsAction,
  suggestedTagsAction,
  takeOverAction,
} from "@/app/(console)/inbox/actions";
import { useLocale, useT } from "@/i18n/client";
import type { ActionResult } from "@/lib/actions";
import type {
  InboxCounts,
  InboxDetail,
  InboxFilter,
  InboxPage,
  InboxThread,
  InboxThreadItem,
  SavedReply,
} from "@/lib/backend/inbox";
import { inboxAttachmentUrl } from "@/lib/inbox-urls";
import { settleAction } from "@/lib/settle-action";

import { Composer } from "./composer";
import { ContactPanel } from "./contact-panel";
import { CorrectionDialog } from "./correction-dialog";
import { ConversationList, INBOX_AGENT_FILTER_ID } from "./conversation-list";
import { composerMode, initialsOf, sendErrorOf, type SendError } from "./inbox-model";
import { InboxZoneProvider, inboxZone, type InboxBusiness } from "./inbox-zone";
import { reloadPage } from "./reload";
import type { RepliesApi } from "./saved-replies";
import { Thread, ThreadSkeleton } from "./thread";
import { ThreadHeader } from "./thread-header";
import { announceCounts, useInboxStream, type InboxEvent } from "./use-inbox-stream";

export type InboxInitial = {
  filter: InboxFilter;
  query: string;
  /** Spec 030: one agent's numbers only; `agents` is empty with one agent. */
  agent: string | null;
  /** Only this kind of channel (owner, 2026-11-01). */
  channel: string | null;
  agents: { id: string; name: string }[];
  page: InboxPage | null;
  selectedId: string | null;
  open: { detail: InboxDetail; thread: InboxThread } | null;
  replies: SavedReply[] | null;
  suggested: string[];
  /**
   * Spec 091 (T055): the business's zone and clock, from `liteMe().business`.
   * `null` when it could not be read: the Inbox paints in UTC and says it does
   * not know the zone (6.5). Never the browser's zone.
   */
  business?: InboxBusiness | null;
};

const PANEL_KEY = "nexus.inbox.panel";
const PANEL_EVENT = "nexus:inbox-panel";
/** When storage is blocked (private window, preview) the panel still toggles; it just won't remember. */
let panelMemory: boolean | null = null;

function readPanelPref(): boolean | null {
  try {
    const v = window.localStorage.getItem(PANEL_KEY);
    return v === "open" ? true : v === "closed" ? false : panelMemory;
  } catch {
    return panelMemory;
  }
}

function writePanelPref(open: boolean): void {
  panelMemory = open;
  try {
    window.localStorage.setItem(PANEL_KEY, open ? "open" : "closed");
  } catch {
    /* blocked storage: `panelMemory` carries it for this tab */
  }
  window.dispatchEvent(new Event(PANEL_EVENT));
}

function subscribePanel(onChange: () => void): () => void {
  window.addEventListener(PANEL_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(PANEL_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** Remembered choice, else open from 1280 px up (folded below, as designed). */
const panelSnapshot = () => readPanelPref() ?? window.innerWidth >= 1280;
const panelServerSnapshot = () => false;

/** The panel is a column beside the thread only when the Inbox itself has
 *  room — list (320) + thread (≥ 480) + panel (300). Otherwise a modal sheet:
 *  as an overlay it hid the thread's own buttons from a keyboard user (WCAG
 *  2.4.11), and a sheet traps and returns the focus. Measured on the Inbox,
 *  not the window: an open or folded sidebar changes the room at the same
 *  window width. */
const WIDE_PX = 1100;
const WIDE_FALLBACK = "(min-width: 1280px)";

function useWide(ref: React.RefObject<HTMLElement | null>): boolean {
  const [wide, setWide] = React.useState(() =>
    typeof window !== "undefined" && typeof ResizeObserver === "undefined"
      ? window.matchMedia(WIDE_FALLBACK).matches
      : false,
  );
  React.useEffect(() => {
    const el = ref.current;
    if (el && typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver((entries) => setWide((entries[0]?.contentRect.width ?? 0) >= WIDE_PX));
      observer.observe(el);
      return () => observer.disconnect();
    }
    // No ResizeObserver (very old browsers, tests): the window decides.
    const mql = window.matchMedia(WIDE_FALLBACK);
    const sync = () => setWide(mql.matches);
    mql.addEventListener("change", sync);
    return () => mql.removeEventListener("change", sync);
  }, [ref]);
  return wide;
}

function syncUrl(selectedId: string | null, filter: InboxFilter, query: string, agent: string | null, channel: string | null): void {
  const params = new URLSearchParams();
  if (selectedId) params.set("c", selectedId);
  if (filter !== "all") params.set("filter", filter);
  if (query.trim()) params.set("q", query.trim());
  if (agent) params.set("agent", agent);
  if (channel) params.set("channel", channel);
  const qs = params.toString();
  window.history.replaceState(null, "", qs ? `/inbox?${qs}` : "/inbox");
}

/** 401/403 from an action: the session expired or the Inbox was taken away —
 *  the page guard decides where this person belongs now. */
function guard<T>(r: ActionResult<T>): ActionResult<T> {
  if (!r.ok && (r.status === 401 || r.status === 403)) reloadPage();
  return r;
}

/**
 * The Bandeja de entrada (spec 030, US5–US10, US12). The list on the left
 * (320 px), the open conversation in the middle, the contact panel on the
 * right — folded by default under 1280 px and remembered per browser. On a
 * phone the list and the conversation take turns.
 *
 * Every read and write goes through Server Actions (the API decides, under
 * the client's RLS); the live stream only says WHAT changed and this view
 * re-reads it. A send appears at once (`useOptimistic`) and goes away if the
 * API refuses it, with the reason.
 */
export function InboxView({ initial }: { initial: InboxInitial }) {
  const t = useT();
  const locale = useLocale();
  const zone = React.useMemo(() => inboxZone(initial.business), [initial.business]);
  const [now, setNow] = React.useState(() => new Date());
  const [filter, setFilter] = React.useState<InboxFilter>(initial.filter);
  const [query, setQuery] = React.useState(initial.query);
  const [agent, setAgent] = React.useState<string | null>(initial.agent);
  const [channel, setChannel] = React.useState<string | null>(initial.channel);
  // What the client has: kept while a list loads, so the filter does not jump.
  const [channelKinds, setChannelKinds] = React.useState<string[]>(initial.page?.channel_kinds ?? []);
  const [confirming, setConfirming] = React.useState<"clear" | "delete" | null>(null);
  const [confirmError, setConfirmError] = React.useState<string | null>(null);
  const [page, setPage] = React.useState<InboxPage | null>(initial.page);
  const [listLoading, setListLoading] = React.useState(false);
  const [listFailed, setListFailed] = React.useState(initial.page === null);
  const [loadingMore, setLoadingMore] = React.useState(false);
  const [counts, setCounts] = React.useState<InboxCounts>(initial.page?.counts ?? { unread: 0, waiting: 0 });

  const [selectedId, setSelectedId] = React.useState<string | null>(initial.selectedId);
  const [detail, setDetail] = React.useState<InboxDetail | null>(initial.open?.detail ?? null);
  // Spec 047 (52.1): la respuesta del agente que se está corrigiendo.
  const [correcting, setCorrecting] = React.useState<InboxThreadItem | null>(null);
  const [items, setItems] = React.useState<InboxThreadItem[]>(initial.open?.thread.items ?? []);
  const [nextBefore, setNextBefore] = React.useState<string | null>(initial.open?.thread.next_before ?? null);
  const [threadLoading, setThreadLoading] = React.useState(false);
  const [threadFailed, setThreadFailed] = React.useState(Boolean(initial.selectedId && !initial.open));
  const [loadingOlder, setLoadingOlder] = React.useState(false);

  const [busy, setBusy] = React.useState(false);
  const [sendError, setSendError] = React.useState<SendError | "generic" | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);
  const [attaching, setAttaching] = React.useState<string | null>(null);
  const [replies, setReplies] = React.useState<SavedReply[] | null>(initial.replies);
  const [suggested, setSuggested] = React.useState<string[]>(initial.suggested);
  const panelPref = React.useSyncExternalStore(subscribePanel, panelSnapshot, panelServerSnapshot);
  const frame = React.useRef<HTMLDivElement>(null);
  // Spec 031 (R6.4): la clave de idempotencia del mensaje que se está
  // intentando enviar. Si el envío falla y la persona lo reintenta sin cambiar
  // el texto, se reutiliza: un reintento nunca manda dos WhatsApp.
  const lastAttempt = React.useRef<{ id: string; text: string; key: string } | null>(null);
  const wide = useWide(frame);
  // Below 1280 px the sheet is opened on purpose each time; it is not remembered.
  const [sheetOpen, setSheetOpen] = React.useState(false);
  const panelOpen = wide ? panelPref : sheetOpen;

  const [optimistic, addOptimistic] = React.useOptimistic(items, (state: InboxThreadItem[], item: InboxThreadItem) => [
    ...state,
    item,
  ]);
  const [, startTransition] = React.useTransition();
  const openId = detail?.id;
  const loadCommentPost = React.useCallback(
    async (messageId: string) => {
      if (!openId) return { ok: true as const, data: null };
      return settleAction(commentPostAction({ id: openId, messageId }));
    },
    [openId],
  );
  // The real message can arrive while the send still waits for its answer:
  // from then on the provisional copy is the same message twice (INC-60).
  const shown = React.useMemo(
    () =>
      optimistic.filter(
        (item) =>
          !(
            item.id.startsWith("pending-") &&
            items.some(
              (real) =>
                real.direction === "outbound" &&
                real.text === item.text &&
                Math.abs(Date.parse(real.at) - Date.parse(item.at)) < 60_000,
            )
          ),
      ),
    [optimistic, items],
  );

  // ── housekeeping ────────────────────────────────────────────────────
  React.useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(id);
  }, []);
  React.useEffect(() => announceCounts(counts), [counts]);
  React.useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(null), 4000);
    return () => window.clearTimeout(id);
  }, [notice]);

  // ── reads ───────────────────────────────────────────────────────────
  const latest = React.useRef({ filter, query, agent, channel, selectedId });
  latest.current = { filter, query, agent, channel, selectedId };

  /** `reset`: the filter or the search changed — the old rows are not an answer
   *  any more, so the list shows its loading (or its error). A background
   *  refresh that fails keeps what is on screen. */
  const refreshList = React.useCallback(async (reset = false) => {
    const { filter: f, query: q, agent: a, channel: c } = latest.current;
    if (reset) setPage(null);
    setListLoading(true);
    const r = guard(await settleAction(listConversationsAction({ filter: f, q: q.trim() || undefined, agent: a ?? undefined, channel: c ?? undefined })));
    setListLoading(false);
    if (r.ok) {
      setPage(r.data);
      setChannelKinds(r.data.channel_kinds);
      setCounts(r.data.counts);
      setListFailed(false);
    } else if (reset) {
      setListFailed(true);
    }
  }, []);

  const refreshOpen = React.useCallback(async (id: string, markRead: boolean) => {
    const r = guard(await settleAction(openConversationAction({ id, markRead })));
    if (latest.current.selectedId !== id) return;
    if (r.ok) {
      setDetail(r.data.detail);
      setItems(r.data.thread.items);
      setNextBefore(r.data.thread.next_before);
      setThreadFailed(false);
    } else {
      setThreadFailed(true);
    }
  }, []);

  const open = React.useCallback(
    async (id: string) => {
      setSelectedId(id);
      latest.current.selectedId = id;
      setSendError(null);
      setThreadLoading(true);
      setDetail(null);
      setItems([]);
      syncUrl(id, latest.current.filter, latest.current.query, latest.current.agent, latest.current.channel);
      await refreshOpen(id, true);
      setThreadLoading(false);
      setPage((p) => (p ? { ...p, items: p.items.map((c) => (c.id === id ? { ...c, unread: false } : c)) } : p));
      void refreshList();
    },
    [refreshOpen, refreshList],
  );

  // First paint with ?c= already loaded by the server: still mark it read.
  React.useEffect(() => {
    if (initial.selectedId && initial.open) void settleAction(openConversationAction({ id: initial.selectedId, markRead: true }));
  }, [initial.selectedId, initial.open]);

  // Filter now, search after a short pause.
  const firstRun = React.useRef(true);
  React.useEffect(() => {
    if (firstRun.current) {
      firstRun.current = false;
      return;
    }
    syncUrl(latest.current.selectedId, filter, query, agent, channel);
    const id = window.setTimeout(() => void refreshList(true), query ? 250 : 0);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refreshList reads the latest filter/query itself
  }, [filter, query, agent, channel]);

  // ── live ────────────────────────────────────────────────────────────
  const pendingList = React.useRef<number | null>(null);
  const pendingOpen = React.useRef<number | null>(null);
  const onEvent = React.useCallback(
    (e: InboxEvent) => {
      if (pendingList.current) window.clearTimeout(pendingList.current);
      pendingList.current = window.setTimeout(() => void refreshList(), 400);
      const current = latest.current.selectedId;
      if (current && e.conversation_id === current) {
        if (pendingOpen.current) window.clearTimeout(pendingOpen.current);
        pendingOpen.current = window.setTimeout(
          () => void refreshOpen(current, document.visibilityState === "visible"),
          250,
        );
      }
    },
    [refreshList, refreshOpen],
  );
  const live = useInboxStream(
    onEvent,
    () => {
      // A network blip settles as `unreachable`: that is what «Reconectando…»
      // already says. An older build does not get better by reconnecting:
      // `settleAction` has the tab offer to reload (AU-5).
      void settleAction(inboxCountsAction()).then(guard);
    },
    true,
    // Spec 082 (R3.10): back after a drop, what arrived meanwhile is read again.
    () => {
      void refreshList();
      const current = latest.current.selectedId;
      if (current) void refreshOpen(current, document.visibilityState === "visible");
    },
  );

  // ── writes ──────────────────────────────────────────────────────────
  async function control(r: ActionResult<InboxDetail>) {
    if (r.ok) {
      setDetail(r.data);
      setSendError(null);
    } else if (r.status === 412 && r.info && typeof r.info.conversation === "object" && r.info.conversation) {
      setDetail(r.info.conversation as InboxDetail);
      setNotice(t("inbox.stale"));
    } else {
      setNotice(t("inbox.error.action"));
    }
    if (detail) await refreshOpen(detail.id, false);
    void refreshList();
  }

  async function takeOver() {
    if (!detail) return;
    setBusy(true);
    await control(guard(await settleAction(takeOverAction({ id: detail.id, version: detail.control_version }))));
    setBusy(false);
  }
  async function giveBack() {
    if (!detail) return;
    setBusy(true);
    await control(guard(await settleAction(giveBackAction({ id: detail.id, version: detail.control_version }))));
    setBusy(false);
  }
  async function resolve() {
    if (!detail) return;
    setBusy(true);
    const r = guard(await settleAction(resolveAction({ id: detail.id })));
    if (r.ok) setNotice(t("inbox.toast.resolved"));
    await control(r);
    setBusy(false);
  }
  async function reopen() {
    if (!detail) return;
    setBusy(true);
    await control(guard(await settleAction(reopenAction({ id: detail.id }))));
    setBusy(false);
  }
  async function markUnread() {
    if (!detail) return;
    const id = detail.id;
    const r = guard(await settleAction(markUnreadAction({ id })));
    if (!r.ok) {
      setNotice(t("inbox.error.action"));
      return;
    }
    setNotice(t("inbox.toast.unread"));
    back();
    void refreshList();
  }
  async function clearChat() {
    if (!detail) return;
    setConfirmError(null);
    const r = guard(await settleAction(clearChatAction({ id: detail.id })));
    if (!r.ok) {
      setConfirmError(t("inbox.error.action"));
      return;
    }
    setConfirming(null);
    setNotice(t("inbox.toast.cleared"));
    await control(r);
  }
  async function deleteChat() {
    if (!detail) return;
    setConfirmError(null);
    const r = guard(await settleAction(archiveChatAction({ id: detail.id })));
    if (!r.ok) {
      setConfirmError(t("inbox.error.action"));
      return;
    }
    setConfirming(null);
    setNotice(t("inbox.toast.deleted"));
    back();
    void refreshList();
  }
  function back() {
    setSelectedId(null);
    latest.current.selectedId = null;
    setDetail(null);
    setItems([]);
    syncUrl(null, latest.current.filter, latest.current.query, latest.current.agent, latest.current.channel);
  }

  function send(text: string): Promise<boolean> {
    const id = detail?.id;
    if (!id) return Promise.resolve(false);
    const prev = lastAttempt.current;
    const idempotencyKey = prev && prev.id === id && prev.text === text ? prev.key : crypto.randomUUID();
    lastAttempt.current = { id, text, key: idempotencyKey };
    return new Promise((done) => {
      startTransition(async () => {
        addOptimistic({
          type: "message",
          id: `pending-${Date.now()}`,
          at: new Date().toISOString(),
          direction: "outbound",
          author: { kind: "member", name: null, is_me: true },
          text,
          media: null,
          delivery: "pending",
          failure_reason: null,
          kind: null,
          detail: null,
        });
        const r = guard(await settleAction(sendMessageAction({ id, text, idempotencyKey })));
        if (r.ok) {
          lastAttempt.current = null;
          setSendError(null);
          await refreshOpen(id, false);
          done(true);
        } else {
          setSendError(sendErrorOf(r.code));
          if (r.code) await refreshOpen(id, false);
          done(false);
        }
      });
    });
  }

  async function attach(file: File) {
    if (!detail) return;
    const id = detail.id;
    setAttaching(file.name);
    setSendError(null);
    try {
      const form = new FormData();
      form.set("file", file, file.name);
      const res = await fetch(inboxAttachmentUrl(id), { method: "POST", body: form });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { code?: string } } | null;
        setSendError(sendErrorOf(body?.detail?.code));
      }
    } catch {
      setSendError("generic");
    } finally {
      setAttaching(null);
      await refreshOpen(id, false);
    }
  }

  async function setTags(tags: string[]): Promise<boolean> {
    if (!detail) return false;
    const r = guard(await settleAction(setTagsAction({ id: detail.id, tags })));
    if (!r.ok) return false;
    setDetail((d) => (d ? { ...d, tags: r.data.tags } : d));
    const fresh = await settleAction(suggestedTagsAction());
    if (fresh.ok) setSuggested(fresh.data.tags);
    void refreshList();
    return true;
  }

  async function setNote(body: string): Promise<boolean> {
    if (!detail) return false;
    const r = guard(await settleAction(setNoteAction({ id: detail.id, body })));
    return r.ok;
  }

  const repliesApi: RepliesApi = {
    async create(reply) {
      const r = await settleAction(createReplyAction(reply));
      if (r.ok) await reloadReplies();
      return r.ok;
    },
    async edit(id, reply) {
      const r = await settleAction(editReplyAction({ id, ...reply }));
      if (r.ok) await reloadReplies();
      return r.ok;
    },
    async archive(id) {
      const r = await settleAction(archiveReplyAction({ id }));
      if (r.ok) await reloadReplies();
      return r.ok;
    },
  };
  async function reloadReplies() {
    const r = await settleAction(repliesAction());
    if (r.ok) setReplies(r.data);
  }

  async function more() {
    if (!page?.next_cursor) return;
    setLoadingMore(true);
    const r = await settleAction(listConversationsAction({
      filter,
      q: query.trim() || undefined,
      agent: agent ?? undefined,
      channel: channel ?? undefined,
      cursor: page.next_cursor,
    }));
    setLoadingMore(false);
    if (r.ok) setPage({ ...r.data, items: [...page.items, ...r.data.items] });
  }

  async function older() {
    if (!detail || !nextBefore) return;
    setLoadingOlder(true);
    const r = await settleAction(loadOlderAction({ id: detail.id, before: nextBefore }));
    setLoadingOlder(false);
    if (r.ok) {
      setItems((cur) => [...r.data.items, ...cur]);
      setNextBefore(r.data.next_before);
    }
  }

  function togglePanel() {
    if (wide) writePanelPref(!panelPref);
    else setSheetOpen((v) => !v);
  }

  /** Spec 045 (R6.2): the «N agentes activos» pill takes you to the agent filter.
   *  On a phone with a conversation open the list is hidden: back to it first. */
  function focusAgentFilter() {
    const open = (el: HTMLElement | null) => {
      if (!(el instanceof HTMLSelectElement)) return;
      el.focus();
      try {
        el.showPicker();
      } catch {
        /* no picker API (older browsers, tests): the focus is enough */
      }
    };
    const el = document.getElementById(INBOX_AGENT_FILTER_ID);
    if (el && el.getClientRects().length > 0) {
      open(el);
      return;
    }
    if (selectedId) back();
    // After the list is painted again.
    window.requestAnimationFrame(() => open(document.getElementById(INBOX_AGENT_FILTER_ID)));
  }

  // ── render ──────────────────────────────────────────────────────────
  const initials = detail ? initialsOf(detail.contact.name) : "·";
  return (
    <InboxZoneProvider zone={zone}>
      <div
        ref={frame}
        className="flex h-[calc(100svh-8rem)] min-h-[32rem] flex-col overflow-hidden rounded-md border border-border bg-card"
      >
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-4 py-2">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
              <h1 className="text-base font-semibold text-balance">{t("inbox.title")}</h1>
              {initial.agents.length > 1 ? (
                <button
                  type="button"
                  onClick={focusAgentFilter}
                  aria-controls={INBOX_AGENT_FILTER_ID}
                  title={initial.agents.map((a) => a.name).join(" · ")}
                  className="inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-primary/15 px-2 text-xs font-medium text-accent-foreground transition-colors duration-(--duration-fast) hover:bg-primary/25 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-reduce:transition-none"
                >
                  <Bot className="size-3" aria-hidden="true" />
                  {t("inbox.agents.active", { count: initial.agents.length })}
                </button>
              ) : null}
            </div>
            <p className="min-w-0 text-xs text-pretty text-muted-foreground">
              {initial.agents.length > 1 ? t("inbox.intro.many") : t("inbox.intro.one")}
            </p>
            {/* Spec 091 (6.3, 6.5): whose clock the hours follow, when it is not the reader's. */}
            <ZoneNote timeZone={zone.timeZone} language={locale} />
          </div>
          <span role="status" className="text-xs text-muted-foreground">
            {notice}
          </span>
          {live === "reconnecting" ? (
            <span role="status" className="flex items-center gap-1 text-xs text-status-warning-text" title={t("inbox.live.reconnecting.hint")}>
              <WifiOff className="size-3" aria-hidden="true" />
              {t("inbox.live.reconnecting")}
            </span>
          ) : null}
        </div>

        <div className="relative flex min-h-0 flex-1">
          <div className={cn("w-full shrink-0 border-border md:flex md:w-80 md:border-r", selectedId ? "hidden" : "flex")}>
            <ConversationList
              page={page}
              loading={listLoading}
              failed={listFailed}
              filter={filter}
              query={query}
              agent={agent}
              agents={initial.agents}
              counts={counts}
              selectedId={selectedId}
              now={now}
              loadingMore={loadingMore}
              onFilter={setFilter}
              onQuery={setQuery}
              onAgent={setAgent}
              channel={channel}
              channelKinds={channelKinds}
              onChannel={setChannel}
              onOpen={(id) => void open(id)}
              onMore={() => void more()}
              onRetry={() => void refreshList(true)}
              onClear={() => {
                setFilter("all");
                setQuery("");
                setAgent(null);
                setChannel(null);
              }}
            />
          </div>

          <section
            aria-label={detail ? detail.contact.name : t("inbox.thread")}
            className={cn("min-w-0 flex-1 flex-col", selectedId ? "flex" : "hidden md:flex")}
          >
            {!selectedId ? (
              <p className="m-auto max-w-xs p-6 text-center text-sm text-muted-foreground text-pretty">{t("inbox.pick")}</p>
            ) : threadFailed ? (
              <div className="m-auto flex max-w-sm flex-col items-center gap-3 p-6">
                <Alert variant="destructive" role="alert">
                  <AlertDescription>{t("inbox.thread.error")}</AlertDescription>
                </Alert>
                <Button type="button" variant="outline" onClick={() => selectedId && void open(selectedId)}>
                  {t("inbox.thread.retry")}
                </Button>
              </div>
            ) : !detail || threadLoading ? (
              <ThreadSkeleton label={t("inbox.thread.loading")} />
            ) : (
              <>
                <ThreadHeader
                  detail={detail}
                  initials={initials}
                  busy={busy}
                  panelOpen={panelOpen}
                  onBack={back}
                  onUnread={() => void markUnread()}
                  onResolve={() => void resolve()}
                  onReopen={() => void reopen()}
                  onTogglePanel={togglePanel}
                  onClearChat={() => {
                    setConfirmError(null);
                    setConfirming("clear");
                  }}
                  onDeleteChat={() => {
                    setConfirmError(null);
                    setConfirming("delete");
                  }}
                />
                <ConfirmDialog
                  open={confirming !== null}
                  onOpenChange={(o) => !o && setConfirming(null)}
                  destructive
                  title={confirming === "clear" ? t("inbox.clear.title") : t("inbox.delete.title")}
                  description={confirming === "clear" ? t("inbox.clear.body") : t("inbox.delete.body")}
                  confirmLabel={confirming === "clear" ? t("inbox.action.clear") : t("inbox.action.delete")}
                  cancelLabel={t("common.cancel")}
                  error={confirmError}
                  onConfirm={confirming === "clear" ? clearChat : deleteChat}
                />
                <Thread
                  items={shown}
                  hasOlder={Boolean(nextBefore)}
                  loadingOlder={loadingOlder}
                  contactId={detail.id}
                  contactInitials={initials}
                  now={now}
                  onOlder={() => void older()}
                  onCorrect={setCorrecting}
                  loadCommentPost={loadCommentPost}
                />
                <Composer
                  key={detail.id}
                  mode={composerMode(detail)}
                  busy={busy}
                  sendError={sendError}
                  replies={replies}
                  repliesApi={repliesApi}
                  attaching={attaching}
                  onTakeOver={() => void takeOver()}
                  onGiveBack={() => void giveBack()}
                  onReopen={() => void reopen()}
                  onSend={send}
                  onAttach={(f) => void attach(f)}
                />
              </>
            )}
          </section>

          {detail && wide && panelOpen && !threadLoading ? (
            <div className="flex w-75 shrink-0 border-l border-border">
              <ContactPanel
                detail={detail}
                initials={initials}
                suggested={suggested}
                now={now}
                onClose={togglePanel}
                onTags={setTags}
                onNote={setNote}
              />
            </div>
          ) : null}
          {detail && correcting ? (
            <CorrectionDialog key={correcting.id} conversationId={detail.id} message={correcting} onClose={() => setCorrecting(null)} />
          ) : null}
          {detail && !wide ? (
            <Sheet open={sheetOpen && !threadLoading} onOpenChange={(open) => setSheetOpen(open)}>
              <SheetContent side="right" showCloseButton={false} className="w-80 max-w-full gap-0 p-0">
                <SheetTitle className="sr-only">{t("inbox.panel")}</SheetTitle>
                <ContactPanel
                  detail={detail}
                  initials={initials}
                  suggested={suggested}
                  now={now}
                  onClose={() => setSheetOpen(false)}
                  onTags={setTags}
                  onNote={setNote}
                />
              </SheetContent>
            </Sheet>
          ) : null}
        </div>
      </div>
    </InboxZoneProvider>
  );
}

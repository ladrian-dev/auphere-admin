/**
 * The console's tabs agree on the Inbox's sound (spec 086, UI-4; criteria 6.3
 * and 6.4). Every tab hears the same live line, so without this a message
 * sounded once per open tab, and it sounded even while another tab had that
 * very conversation in front of the person.
 *
 * - **What each tab has in front.** Over `BroadcastChannel("nexus-inbox")` a
 *   tab says which conversation it has open and visible (or none): at once
 *   when that changes, and again every 10 s. Another tab trusts what it heard
 *   for 15 s, so a tab that died without a word stops counting on its own.
 * - **Who sounds.** One sound per `message_id`: the first tab that takes
 *   `navigator.locks.request("chime:"+id, {ifAvailable: true})` sounds, and
 *   keeps the lock a while, so the same message reaching another tab late
 *   finds it taken. Without Web Locks, a mark in `localStorage` with a short
 *   life does the same.
 * - **The 3 s between sounds** (spec 082, R3.3) holds across tabs: a tab that
 *   sounds says when.
 *
 * Without `BroadcastChannel` (the server, an old browser) a tab only knows
 * itself, as before this spec. Each `createTabSync()` is one tab: its own id,
 * channel and memory, so nothing here lives at module level.
 */
export const TAB_CHANNEL = "nexus-inbox";
/** A tab says again what it has in front this often… */
export const ANNOUNCE_MS = 10_000;
/** …and what it said counts for this long. */
export const ANNOUNCE_TTL_MS = 15_000;
/** How often a tab looks whether what it has in front changed (the Inbox moves with `replaceState`, which fires no event). */
const LOOK_MS = 1_000;
/** How long the tab that sounds a message keeps it: longer than the same event takes to reach every tab. */
export const CLAIM_HOLD_MS = 10_000;
/** The fallback's marks, `{message_id: until}`, pruned on every write. */
export const CLAIMS_KEY = "nexus.inbox.chimes";

export type TabMessage =
  /** `conversation`: the one this tab has open and visible, or `null`. */
  | { kind: "open"; tab: string; conversation: string | null }
  /** This tab sounded at `at` (epoch ms). */
  | { kind: "rang"; tab: string; at: number };

export type TabSync = {
  /** Another tab said, less than 15 s ago, that it has this conversation open and visible. */
  openElsewhere: (conversationId: string) => boolean;
  /** Ask for the sound of a message. `onWin` runs only in the one tab that gets it (now or a moment later). */
  claim: (messageId: string, onWin: () => void) => void;
  /** When some tab last sounded (epoch ms; 0 = never). */
  lastRing: () => number;
  /** This tab just sounded. */
  rang: (at: number) => void;
  stop: () => void;
};

type LockManagerLike = {
  request: (name: string, options: { ifAvailable: boolean }, cb: (lock: unknown) => unknown) => Promise<unknown>;
};

function locks(): LockManagerLike | null {
  const nav = typeof navigator === "undefined" ? undefined : (navigator as { locks?: LockManagerLike });
  return nav?.locks && typeof nav.locks.request === "function" ? nav.locks : null;
}

function newTabId(): string {
  try {
    return crypto.randomUUID();
  } catch {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  }
}

/** The fallback without Web Locks: `true` when this tab took the mark of `messageId`. */
function claimInStorage(messageId: string): boolean {
  try {
    const now = Date.now();
    const raw = window.localStorage.getItem(CLAIMS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    const marks: Record<string, number> = {};
    if (parsed && typeof parsed === "object") {
      for (const [id, until] of Object.entries(parsed as Record<string, unknown>)) {
        if (typeof until === "number" && until > now) marks[id] = until;
      }
    }
    if (marks[messageId] !== undefined) return false;
    marks[messageId] = now + CLAIM_HOLD_MS;
    window.localStorage.setItem(CLAIMS_KEY, JSON.stringify(marks));
    return true;
  } catch {
    // Blocked storage: this tab cannot ask the others, and sounds as it did before.
    return true;
  }
}

/**
 * One tab's half of the agreement. `openHere` says which conversation this tab
 * has open and visible right now (or `null`).
 */
export function createTabSync(openHere: () => string | null): TabSync {
  const tab = newTabId();
  const heard = new Map<string, { conversation: string; at: number }>();
  let last = 0;
  let stopped = false;

  const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(TAB_CHANNEL);
  const say = (msg: TabMessage) => {
    try {
      channel?.postMessage(msg);
    } catch {
      /* closed underneath us: nothing to tell */
    }
  };
  const onMessage = (e: MessageEvent) => {
    const msg = e.data as Partial<TabMessage> | null;
    if (!msg || typeof msg !== "object" || typeof msg.tab !== "string" || msg.tab === tab) return;
    if (msg.kind === "open") {
      if (typeof msg.conversation === "string") heard.set(msg.tab, { conversation: msg.conversation, at: Date.now() });
      else heard.delete(msg.tab);
    } else if (msg.kind === "rang" && typeof msg.at === "number") {
      last = Math.max(last, msg.at);
    }
  };
  channel?.addEventListener("message", onMessage);

  let said: string | null = null;
  let saidAt = 0;
  const announce = (force = false) => {
    if (!channel || stopped) return;
    const open = openHere();
    const now = Date.now();
    if (!force && open === said && now - saidAt < ANNOUNCE_MS) return;
    said = open;
    saidAt = now;
    say({ kind: "open", tab, conversation: open });
  };
  const onVisibility = () => announce();
  // Gone (or into the back/forward cache): it no longer has anything in front,
  // and what it said before no longer counts, so the next look says it again.
  const onHide = () => {
    said = null;
    say({ kind: "open", tab, conversation: null });
  };
  // Back from the back/forward cache: it says at once what it has in front,
  // instead of waiting for the next renewal.
  const onShow = () => announce(true);
  let look: ReturnType<typeof setInterval> | undefined;
  if (channel) {
    announce(true);
    look = setInterval(() => announce(), LOOK_MS);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", onHide);
    window.addEventListener("pageshow", onShow);
  }

  return {
    openElsewhere(conversationId) {
      const now = Date.now();
      for (const [id, seen] of heard) {
        if (now - seen.at >= ANNOUNCE_TTL_MS) heard.delete(id);
        else if (seen.conversation === conversationId) return true;
      }
      return false;
    },
    claim(messageId, onWin) {
      if (!messageId) {
        onWin();
        return;
      }
      const manager = locks();
      if (!manager) {
        if (claimInStorage(messageId)) onWin();
        return;
      }
      void manager
        .request(`chime:${messageId}`, { ifAvailable: true }, (lock) => {
          if (!lock) return undefined;
          onWin();
          // Held a while: the lock goes free when this settles.
          return new Promise<void>((resolve) => setTimeout(resolve, CLAIM_HOLD_MS));
        })
        .catch(() => undefined);
    },
    lastRing: () => last,
    rang(at) {
      last = Math.max(last, at);
      say({ kind: "rang", tab, at });
    },
    stop() {
      if (stopped) return;
      clearInterval(look);
      if (channel) {
        document.removeEventListener("visibilitychange", onVisibility);
        window.removeEventListener("pagehide", onHide);
        window.removeEventListener("pageshow", onShow);
        say({ kind: "open", tab, conversation: null });
        channel.removeEventListener("message", onMessage);
        channel.close();
      }
      stopped = true;
    },
  };
}

/**
 * Spec 082, Historia 3 — la Bandeja avisa esté donde esté la persona.
 *
 * Suena con cada mensaje que entra (3.1), no con los que salen, ni con la
 * conversación abierta y a la vista (3.2); una ráfaga, una vez cada 3 s (3.3);
 * apagado no suena (3.4). El título lleva el número (3.6).
 *
 * Spec 086 (UI-4, 6.3 y 6.4): con varias pestañas abiertas, cada mensaje suena
 * una sola vez, y no suena en ninguna si alguna lo tiene a la vista. Las
 * pestañas se hablan por un `BroadcastChannel("nexus-inbox")` y se reparten el
 * sonido con `navigator.locks` (o, sin él, una marca en `localStorage`). Aquí,
 * dos montajes hacen de dos pestañas, con un canal y unos cerrojos falsos
 * compartidos; los dos ven la misma dirección, así que «la otra pestaña tiene
 * la conversación a la vista» lo anuncia un par crudo en el canal.
 */
import { act, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const actions = vi.hoisted(() => ({ inboxCountsAction: vi.fn() }));
vi.mock("@/app/(console)/inbox/actions", () => actions);
// `playChime` sounds only where `canChime` says the browser lets it (a tab never touched does not).
const chime = vi.hoisted(() => {
  const canChime = vi.fn(() => true);
  return { canChime, playChime: vi.fn(() => canChime()) };
});
vi.mock("../chime", async (orig) => ({
  ...(await orig<typeof import("../chime")>()),
  playChime: chime.playChime,
  canChime: chime.canChime,
  armChime: () => () => undefined,
}));

const { FakeEventSource } = await import("@/components/inbox/__tests__/view-harness");
const { withQuery } = await import("@/test/query");
const { LiveStreamProvider } = await import("../live-stream");
const { InboxAlerts } = await import("../inbox-alerts");
const { setSoundOn, resetChimeForTests } = await import("../chime");
type TabMessage = import("../tab-sync").TabMessage;

let seq = 0;
/** A customer's message, each with its own `message_id` unless the test names one. */
const inbound = (id = "c1", message = `m${++seq}`) => ({ event: "message.new", conversation_id: id, direction: "inbound", message_id: message });

/** One tab: its own live line, its own `InboxAlerts`. */
function mount() {
  render(
    withQuery(
      <LiveStreamProvider enabled>
        <InboxAlerts />
      </LiveStreamProvider>,
    ),
  );
  return FakeEventSource.last!;
}

/**
 * The browser's `BroadcastChannel`, between the tabs of one test: a message
 * reaches every other open channel of the same name, never the sender, and
 * later (a task, not during `postMessage`).
 */
class FakeChannel {
  static open = new Set<FakeChannel>();
  private listeners = new Set<(e: MessageEvent) => void>();
  onmessage: ((e: MessageEvent) => void) | null = null;
  constructor(readonly name: string) {
    FakeChannel.open.add(this);
  }
  postMessage(data: unknown) {
    if (!FakeChannel.open.has(this)) throw new Error("InvalidStateError: closed");
    for (const peer of FakeChannel.open) {
      if (peer === this || peer.name !== this.name) continue;
      queueMicrotask(() => peer.deliver(structuredClone(data)));
    }
  }
  private deliver(data: unknown) {
    if (!FakeChannel.open.has(this)) return;
    const e = new MessageEvent("message", { data });
    this.onmessage?.(e);
    for (const fn of this.listeners) fn(e);
  }
  addEventListener(_: "message", fn: (e: MessageEvent) => void) {
    this.listeners.add(fn);
  }
  removeEventListener(_: "message", fn: (e: MessageEvent) => void) {
    this.listeners.delete(fn);
  }
  close() {
    FakeChannel.open.delete(this);
  }
}

/** A tab that is not one of the mounted ones (another window, or one that died): it only talks. */
function peer() {
  const ch = new FakeChannel("nexus-inbox");
  const heard: unknown[] = [];
  ch.addEventListener("message", (e) => heard.push(e.data));
  return { ch, heard, say: (msg: TabMessage) => ch.postMessage(msg) };
}

/**
 * `navigator.locks` as browsers do it: `ifAvailable` gives `null` when the name
 * is held, and the lock goes free the moment the callback's promise settles.
 */
function fakeLocks() {
  const held = new Set<string>();
  return {
    held,
    request(name: string, _opts: { ifAvailable: boolean }, cb: (lock: { name: string } | null) => unknown) {
      if (held.has(name)) return Promise.resolve().then(() => cb(null));
      held.add(name);
      return Promise.resolve()
        .then(() => cb({ name }))
        .finally(() => held.delete(name));
    },
  };
}

/** How many times it actually sounded (a `playChime` the browser refused does not count). */
const sounds = () => chime.playChime.mock.results.filter((r) => r.value === true).length;

/** Lets the microtasks (channel deliveries, lock grants) run, and `ms` of fake time pass. */
const settle = async (ms = 0) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date("2026-11-26T12:00:00Z"));
  chime.playChime.mockClear();
  chime.canChime.mockReset().mockReturnValue(true);
  seq = 0;
  FakeChannel.open.clear();
  vi.stubGlobal("BroadcastChannel", FakeChannel);
  actions.inboxCountsAction.mockReset().mockResolvedValue({ ok: true, data: { unread: 0, waiting: 0 } });
  vi.stubGlobal("EventSource", FakeEventSource);
  document.title = "Reservas · Auphere";
  window.history.replaceState(null, "", "/reservas");
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetChimeForTests();
  window.localStorage.clear();
});

describe("el sonido", () => {
  it("suena con un mensaje que entra, en cualquier pantalla (3.1)", () => {
    const es = mount();
    act(() => es.emit("message.new", inbound()));
    expect(chime.playChime).toHaveBeenCalledTimes(1);
  });

  it("no suena con un mensaje que sale (3.1)", () => {
    const es = mount();
    act(() => es.emit("message.new", { ...inbound(), direction: "outbound" }));
    act(() => es.emit("conversation.updated", { event: "conversation.updated", conversation_id: "c1" }));
    expect(chime.playChime).not.toHaveBeenCalled();
  });

  it("no suena si esa conversación está abierta y a la vista (3.2), sí si es otra", () => {
    window.history.replaceState(null, "", "/inbox?c=c1");
    const es = mount();
    act(() => es.emit("message.new", inbound("c1")));
    expect(chime.playChime).not.toHaveBeenCalled();
    act(() => es.emit("message.new", inbound("c2")));
    expect(chime.playChime).toHaveBeenCalledTimes(1);
  });

  it("una ráfaga suena una vez cada 3 s como mucho (3.3)", () => {
    const es = mount();
    act(() => {
      es.emit("message.new", inbound("c1"));
      es.emit("message.new", inbound("c2"));
      es.emit("message.new", inbound("c3"));
    });
    expect(chime.playChime).toHaveBeenCalledTimes(1);
    act(() => void vi.advanceTimersByTime(3100));
    act(() => es.emit("message.new", inbound("c4")));
    expect(chime.playChime).toHaveBeenCalledTimes(2);
  });

  it("apagado no suena (3.4)", () => {
    setSoundOn(false);
    const es = mount();
    act(() => es.emit("message.new", inbound()));
    expect(chime.playChime).not.toHaveBeenCalled();
  });
});

describe("varias pestañas (spec 086, UI-4)", () => {
  it("cada pestaña anuncia la conversación que tiene abierta y a la vista, y lo renueva cada 10 s (6.4)", async () => {
    window.history.replaceState(null, "", "/inbox?c=c1");
    const other = peer();
    mount();
    await settle();
    expect(other.heard).toContainEqual(expect.objectContaining({ kind: "open", conversation: "c1" }));
    other.heard.length = 0;
    await settle(10_000);
    expect(other.heard).toContainEqual(expect.objectContaining({ kind: "open", conversation: "c1" }));
    // Out of sight it is no longer open for anyone: said at once, not at the next renewal.
    other.heard.length = 0;
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await settle();
    expect(other.heard).toContainEqual(expect.objectContaining({ kind: "open", conversation: null }));
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  });

  it("con navigator.locks, un mensaje suena en una sola pestaña (6.3)", async () => {
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { locks: fakeLocks() }));
    const a = mount();
    const b = mount();
    act(() => {
      a.emit("message.new", inbound("c1", "m-1"));
      b.emit("message.new", inbound("c1", "m-1"));
    });
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
  });

  it("con navigator.locks, el mismo mensaje que llega tarde a otra pestaña tampoco suena (6.3)", async () => {
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { locks: fakeLocks() }));
    const a = mount();
    const b = mount();
    act(() => a.emit("message.new", inbound("c1", "m-1")));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
    // Past the 3 s between sounds, so only the claim on the message can keep it quiet.
    await settle(3_500);
    act(() => b.emit("message.new", inbound("c1", "m-1")));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
    // Another message, later, sounds again.
    act(() => b.emit("message.new", inbound("c2", "m-2")));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(2);
  });

  it("sin navigator.locks, una marca en localStorage hace lo mismo (6.3)", async () => {
    expect((navigator as { locks?: unknown }).locks).toBeUndefined();
    const a = mount();
    const b = mount();
    act(() => {
      a.emit("message.new", inbound("c1", "m-1"));
      b.emit("message.new", inbound("c1", "m-1"));
    });
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
    await settle(3_500);
    act(() => b.emit("message.new", inbound("c1", "m-1")));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
  });

  it("una pestaña que no puede sonar no se queda con el sonido (6.3)", async () => {
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { locks: fakeLocks() }));
    const a = mount();
    const b = mount();
    // The first tab was never touched: the browser does not let it sound. If it took
    // the message anyway, no tab would sound at all.
    chime.canChime.mockReturnValueOnce(false);
    act(() => {
      a.emit("message.new", inbound("c1", "m-1"));
      b.emit("message.new", inbound("c1", "m-1"));
    });
    await settle();
    expect(sounds()).toBe(1);
  });

  it("si otra pestaña tiene esa conversación abierta y a la vista, no suena en ninguna (6.4)", async () => {
    const other = peer();
    const a = mount();
    const b = mount();
    other.say({ kind: "open", tab: "other", conversation: "c1" });
    await settle();
    act(() => {
      a.emit("message.new", inbound("c1", "m-1"));
      b.emit("message.new", inbound("c1", "m-1"));
    });
    await settle();
    expect(chime.playChime).not.toHaveBeenCalled();
    // A message of another conversation sounds, once.
    act(() => {
      a.emit("message.new", inbound("c2", "m-2"));
      b.emit("message.new", inbound("c2", "m-2"));
    });
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
    // The other tab leaves it (or goes out of sight): it sounds again.
    await settle(3_500);
    other.say({ kind: "open", tab: "other", conversation: null });
    await settle();
    act(() => a.emit("message.new", inbound("c1", "m-3")));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(2);
  });

  it("un anuncio de visibilidad caduca a los 15 s (6.4)", async () => {
    const dead = peer();
    const a = mount();
    // A tab that said it had c1 open, and then died without a word.
    dead.say({ kind: "open", tab: "dead", conversation: "c1" });
    dead.ch.close();
    await settle();
    act(() => a.emit("message.new", inbound("c1")));
    await settle(14_000);
    act(() => a.emit("message.new", inbound("c1")));
    await settle();
    expect(chime.playChime).not.toHaveBeenCalled();
    await settle(1_100);
    act(() => a.emit("message.new", inbound("c1")));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
  });

  it("tras pagehide, lo que dijo ya no cuenta: la siguiente mirada (1 s) vuelve a anunciar lo que tiene abierto (6.4)", async () => {
    window.history.replaceState(null, "", "/inbox?c=c1");
    const other = peer();
    mount();
    await settle();
    expect(other.heard).toContainEqual(expect.objectContaining({ kind: "open", conversation: "c1" }));
    act(() => void window.dispatchEvent(new Event("pagehide")));
    await settle();
    expect(other.heard.at(-1)).toEqual(expect.objectContaining({ kind: "open", conversation: null }));
    other.heard.length = 0;
    // Still in front (a page kept alive): it says so again at the next look, not 10 s later.
    await settle(1_000);
    expect(other.heard).toContainEqual(expect.objectContaining({ kind: "open", conversation: "c1" }));
  });

  it("al volver de la caché de atrás/adelante (pageshow), anuncia al momento lo que tiene abierto (6.4)", async () => {
    window.history.replaceState(null, "", "/inbox?c=c1");
    const other = peer();
    mount();
    await settle();
    act(() => void window.dispatchEvent(new Event("pagehide")));
    await settle();
    other.heard.length = 0;
    act(() => void window.dispatchEvent(new Event("pageshow")));
    await settle();
    expect(other.heard).toContainEqual(expect.objectContaining({ kind: "open", conversation: "c1" }));
  });

  it("un mensaje sin message_id suena como antes", async () => {
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { locks: fakeLocks() }));
    const a = mount();
    act(() => a.emit("message.new", { event: "message.new", conversation_id: "c1", direction: "inbound" }));
    await settle();
    expect(chime.playChime).toHaveBeenCalledTimes(1);
  });
});

describe("el título", () => {
  it("empieza por «(N) » con mensajes sin leer, y sube con el aviso (3.6, 3.7)", async () => {
    actions.inboxCountsAction.mockResolvedValue({ ok: true, data: { unread: 2, waiting: 0 } });
    const es = mount();
    await waitFor(() => expect(document.title).toBe("(2) Reservas · Auphere"));
    actions.inboxCountsAction.mockResolvedValue({ ok: true, data: { unread: 3, waiting: 0 } });
    act(() => es.emit("message.new", inbound()));
    await act(async () => void vi.advanceTimersByTime(500));
    await waitFor(() => expect(document.title).toBe("(3) Reservas · Auphere"));
  });

  it("lo vuelve a poner cuando la navegación cambia el título", async () => {
    actions.inboxCountsAction.mockResolvedValue({ ok: true, data: { unread: 5, waiting: 0 } });
    mount();
    await waitFor(() => expect(document.title).toBe("(5) Reservas · Auphere"));
    document.title = "Bandeja · Auphere";
    await waitFor(() => expect(document.title).toBe("(5) Bandeja · Auphere"));
  });
});

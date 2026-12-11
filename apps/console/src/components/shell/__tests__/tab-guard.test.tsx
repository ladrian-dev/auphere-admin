import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LocaleProvider } from "@/i18n/client";

const h = vi.hoisted(() => ({ toast: vi.fn(), reload: vi.fn() }));
vi.mock("sonner", () => ({ toast: h.toast }));
vi.mock("@/lib/reload-page", () => ({ reloadPage: h.reload }));

const { UnrecognizedActionError } = await import("next/dist/client/components/unrecognized-action-error");
const { TabGuard } = await import("../tab-guard");
const { reportIfStaleBuild } = await import("@/lib/stale-build");

const KEY = "nexus-console.account";

function mount(account: string) {
  return render(
    <LocaleProvider locale="es">
      <TabGuard account={account} />
    </LocaleProvider>,
  );
}

/** What another tab does when it signs in as someone else: it writes, and this tab hears it. */
function anotherTabWrites(value: string) {
  window.localStorage.setItem(KEY, value);
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: KEY, newValue: value }));
  });
}

function comesBackToTheFront() {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

/**
 * AU-5 (2026-12-07): signing in as another account in one tab left the others
 * with the old frame and the new account's data, ending in errors «Reintentar»
 * could not fix; and a tab from an older build retried a Server Action that no
 * longer existed, every five minutes, for days.
 */
describe("TabGuard", () => {
  beforeEach(() => {
    window.localStorage.clear();
    h.toast.mockClear();
    h.reload.mockClear();
  });
  afterEach(() => {
    window.localStorage.clear();
  });

  it("writes who this page was drawn for", () => {
    mount("acc-a");
    expect(window.localStorage.getItem(KEY)).toBe("acc-a");
  });

  it("another tab signing in as someone else reloads this one", () => {
    mount("acc-a");
    anotherTabWrites("acc-b");
    expect(h.reload).toHaveBeenCalledTimes(1);
  });

  it("the same account in another tab reloads nothing", () => {
    mount("acc-a");
    anotherTabWrites("acc-a");
    expect(h.reload).not.toHaveBeenCalled();
  });

  it("a tab asleep while it changed reloads when it comes back to the front", () => {
    mount("acc-a");
    // Written while this tab heard nothing (frozen in the background).
    window.localStorage.setItem(KEY, "acc-b");
    comesBackToTheFront();
    expect(h.reload).toHaveBeenCalledTimes(1);
  });

  it("an older build offers to reload, once, also when the caller caught the error", () => {
    mount("acc-a");
    act(() => {
      expect(reportIfStaleBuild(new UnrecognizedActionError("Server Action not found"))).toBe(true);
    });
    expect(reportIfStaleBuild(new Error("network"))).toBe(false);
    expect(h.toast).toHaveBeenCalledTimes(1);
    const [text, options] = h.toast.mock.calls[0]!;
    expect(text).toBe("Hay una versión nueva de la consola. Recarga la página para seguir.");
    expect(options.id).toBe("nexus-console:stale-build");
    options.action.onClick();
    expect(h.reload).toHaveBeenCalledTimes(1);
  });
});

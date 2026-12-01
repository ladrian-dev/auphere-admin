import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { actionErrorText } from "@/lib/action-error";
import { recentFailedRequests, recordFailedRequest } from "@/lib/failed-requests";

/**
 * Spec 087 (1.8, research R15): the last failed requests the console saw, kept
 * in this tab only (`sessionStorage`), at most five and fifteen minutes old,
 * so a ticket can carry them. Never throws: a blocked storage just means none.
 */
describe("spec 087 — las últimas peticiones fallidas", () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-01T10:00:00Z"));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("guarda como mucho cinco, la más reciente primero, sin repetir", () => {
    for (const id of ["a", "b", "c", "d", "e", "f", "f"]) recordFailedRequest(id);
    expect(recentFailedRequests()).toEqual(["f", "e", "d", "c", "b"]);
  });

  it("olvida lo de hace más de quince minutos", () => {
    recordFailedRequest("old");
    vi.setSystemTime(new Date("2026-12-01T10:16:00Z"));
    recordFailedRequest("new");
    expect(recentFailedRequests()).toEqual(["new"]);
  });

  it("no rompe si el almacenamiento está bloqueado", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => recordFailedRequest("x")).not.toThrow();
    expect(recentFailedRequests()).toEqual([]);
  });

  it("actionErrorText apunta el id de un resultado fallido", () => {
    const t = (k: string) => k;
    actionErrorText({ ok: false, status: 502, message: "backend", requestId: "req_9" }, t as never);
    expect(recentFailedRequests()).toEqual(["req_9"]);
  });
});

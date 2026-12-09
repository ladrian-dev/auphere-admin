import { redirect } from "next/navigation";
import { describe, expect, it, vi } from "vitest";

import { run } from "../actions";
import { BackendError } from "../backend";

/**
 * AU-5 (2026-12-07): a Server Action never throws to the browser. An error
 * that reached it used to leave every `setBusy(true) … setBusy(false)` without
 * a `finally` busy for good.
 */
describe("run", () => {
  it("an API error keeps its status and code", async () => {
    const err = new BackendError(409, "https://api/console/x", { detail: { code: "stale_version", message: "stale" } }, "r1");
    await expect(run(async () => Promise.reject(err))).resolves.toMatchObject({ ok: false, status: 409, requestId: "r1" });
  });

  it("anything else answers 500 `unexpected` and leaves its line in the log, without the message", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const result = await run(async () => {
      throw Object.assign(new TypeError("fetch failed: https://api.internal/console/x?token=secret"), { cause: { code: "ECONNRESET" } });
    });
    expect(result).toEqual({ ok: false, status: 500, message: "unexpected error", code: "unexpected" });
    expect(log).toHaveBeenCalledTimes(1);
    const line = String(log.mock.calls[0]![0]);
    expect(JSON.parse(line)).toMatchObject({ event: "console.request_error", route_type: "action", cause_code: "ECONNRESET" });
    expect(line).not.toContain("secret");
    log.mockRestore();
  });

  it("redirect() still goes through: it is not a failure", async () => {
    await expect(run(async () => redirect("/login"))).rejects.toMatchObject({ digest: expect.stringContaining("NEXT_REDIRECT") });
  });
});

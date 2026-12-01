import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Spec 087 (1.8, research R15): the request id of a failed call reaches the
 * person's browser, so a ticket can say which requests failed. The API puts
 * `x-request-id` on every answer; before this spec the console dropped it.
 */
vi.mock("@/lib/env", () => ({ env: () => ({ NEXUS_BACKEND_URL: "http://api.test" }) }));
vi.mock("@/lib/jwt", () => ({
  mintServiceToken: async () => "svc",
  mintPrincipalToken: async () => "tok",
}));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));

const { callFor, BackendError } = await import("@/lib/backend");
const { run } = await import("@/lib/actions");
type CallPrincipal = Parameters<typeof callFor>[0];
const principal = { userId: "u", partnerId: "p", role: "owner" } as unknown as CallPrincipal;

describe("spec 087 — el id de la petición fallida", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(console, "warn").mockImplementation(() => {});
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("BackendError lo guarda", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: "boom" }), { status: 422, headers: { "x-request-id": "req_7f3a91c2" } }),
    );
    const err = await callFor(principal)("/console/me", { method: "POST", body: {} }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(BackendError);
    expect((err as InstanceType<typeof BackendError>).requestId).toBe("req_7f3a91c2");
  });

  it("run() lo devuelve en el resultado de error, y nada cuando la API no lo dio", async () => {
    fetchMock.mockResolvedValueOnce(new Response("{}", { status: 409, headers: { "x-request-id": "req_1" } }));
    const failed = await run(() => callFor(principal)("/console/x", { method: "POST", body: {} }));
    expect(failed).toMatchObject({ ok: false, status: 409, requestId: "req_1" });

    fetchMock.mockResolvedValueOnce(new Response("{}", { status: 409 }));
    const bare = await run(() => callFor(principal)("/console/x", { method: "POST", body: {} }));
    expect(bare).toMatchObject({ ok: false, requestId: null });
  });
});

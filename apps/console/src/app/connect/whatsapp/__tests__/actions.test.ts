import { beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({
  token: "",
  remove: vi.fn(),
  api: { channelSignupComplete: vi.fn() },
}));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "nx_owner_link" && h.token ? { name, value: h.token } : undefined),
    delete: h.remove,
    set: h.remove,
  }),
}));
vi.mock("@/lib/backend", () => ({ consoleService: h.api, BackendError: class extends Error {} }));

const { ownerConnectAction } = await import("../actions");

const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";

beforeEach(() => {
  vi.clearAllMocks();
  h.token = TOKEN;
});

describe("ownerConnectAction", () => {
  it("connects with the cookie's token and leaves the cookie alone", async () => {
    h.api.channelSignupComplete.mockResolvedValue({ status: "connected", display_phone_number: "+34 600 000 000" });

    const res = await ownerConnectAction({ code: "abc", waba_id: "W-1" });

    expect(res).toEqual({ ok: true, phone: "+34 600 000 000" });
    expect(h.api.channelSignupComplete).toHaveBeenCalledWith(TOKEN, { code: "abc", waba_id: "W-1" });
    // An action that changes a cookie makes Next paint the page again in its
    // answer; without the token that page says «Este enlace no existe» over
    // «¡Listo!» (bug enlace-del-dueno-no-existe-tras-conectar). It expires in an hour.
    expect(h.remove).not.toHaveBeenCalled();
  });
});

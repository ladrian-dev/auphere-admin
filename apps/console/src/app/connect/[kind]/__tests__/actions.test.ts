import { beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({
  token: "",
  remove: vi.fn(),
  api: { channelSignupMetaSocial: vi.fn(), channelSignupMetaSocialComplete: vi.fn() },
}));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "nx_owner_link_instagram" && h.token ? { name, value: h.token } : undefined),
    delete: h.remove,
    set: h.remove,
  }),
}));
vi.mock("@/lib/actions", () => ({
  run: async <T>(fn: () => Promise<T>) => ({ ok: true, data: await fn() }),
}));
vi.mock("@/lib/backend", () => ({ consoleService: h.api }));

const { ownerSocialCompleteAction, ownerSocialConnectAction } = await import("../actions");

const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";
const CONNECTED = { status: "connected", display_name: "@peluqueria", business_name: "Peluquería", nonce: null, accounts: [] };

beforeEach(() => {
  vi.clearAllMocks();
  h.token = TOKEN;
});

/**
 * An action that changes a cookie makes Next paint the page again in its
 * answer; without the token that page says «Este enlace no existe» over
 * «¡Listo!» (bug enlace-del-dueno-no-existe-tras-conectar). The cookie
 * expires in an hour, like the calendar's.
 */
describe("the owner's Instagram and Messenger link", () => {
  it("connects with the channel's cookie and leaves the cookie alone", async () => {
    h.api.channelSignupMetaSocial.mockResolvedValue(CONNECTED);

    const res = await ownerSocialConnectAction({ kind: "instagram", code: "CODE" });

    expect(res.ok && res.data.status).toBe("connected");
    expect(h.api.channelSignupMetaSocial).toHaveBeenCalledWith(TOKEN, "CODE");
    expect(h.remove).not.toHaveBeenCalled();
  });

  it("leaves the cookie alone after picking the account too", async () => {
    h.api.channelSignupMetaSocialComplete.mockResolvedValue(CONNECTED);

    const res = await ownerSocialCompleteAction({ kind: "instagram", nonce: "nonce-123", accountId: "17841" });

    expect(res.ok && res.data.display_name).toBe("@peluqueria");
    expect(h.remove).not.toHaveBeenCalled();
  });
});

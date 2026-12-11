import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { isSocialLinkKind, ownerLinkCookie } from "../../whatsapp/link-cookie";
import { GET } from "../[token]/route";

/**
 * Spec 097 (T030, requisito 8.1): el enlace del profesional aterriza en esta
 * ruta. El token pasa a la cookie del calendario y el navegador va a
 * `/connect/calendar` sin él: la dirección deja de enseñarlo.
 */
const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";

async function open(token: string) {
  const req = new NextRequest(new URL(`https://console.staging.auphere.com/connect/calendar/${token}`));
  return GET(req, { params: Promise.resolve({ token }) });
}

describe("el enlace del calendario", () => {
  it("guarda el token en su cookie y redirige con 303 a la página, sin el token", async () => {
    const res = await open(TOKEN);
    expect(res.status).toBe(303);
    expect(new URL(res.headers.get("location") ?? "").pathname).toBe("/connect/calendar");
    expect(res.headers.get("location")).not.toContain(TOKEN);
    expect(res.headers.get("referrer-policy")).toBe("no-referrer");
    expect(res.headers.get("cache-control")).toBe("no-store");
    const cookie = res.cookies.get("nx_owner_link_calendar");
    expect(cookie?.value).toBe(TOKEN);
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.path).toBe("/connect");
    expect(cookie?.maxAge).toBe(60 * 60);
    expect(cookie?.sameSite).toBe("lax");
  });

  it("con un token mal formado borra la cookie y no guarda nada", async () => {
    const res = await open("corto");
    expect(res.status).toBe(303);
    expect(new URL(res.headers.get("location") ?? "").pathname).toBe("/connect/calendar");
    const cookie = res.cookies.get("nx_owner_link_calendar");
    expect(cookie?.value ?? "").toBe("");
    expect(cookie?.path).toBe("/connect");
    expect(res.headers.get("set-cookie")).toMatch(/nx_owner_link_calendar=;.*(Max-Age=0|Expires=Thu, 01 Jan 1970)/i);
  });

  it("tiene su propia cookie y no es un canal de Meta", () => {
    expect(ownerLinkCookie("calendar")).toBe("nx_owner_link_calendar");
    expect(ownerLinkCookie("whatsapp")).toBe("nx_owner_link");
    expect(ownerLinkCookie("instagram")).toBe("nx_owner_link_instagram");
    expect(isSocialLinkKind("calendar")).toBe(false);
  });
});

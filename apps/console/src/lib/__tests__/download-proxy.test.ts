/**
 * Spec 103 (T020; requisitos 1.1 y 6.1, D5): el proxy de archivos pasa los
 * rangos. Sin `206`, Safari no reproduce un vídeo y Chrome no deja saltar.
 *
 * `pipe()` lo comparten los CSV, los recibos y los avatares: sin `Range`, la
 * respuesta es la de siempre.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ fetch: vi.fn() }));
vi.mock("@/lib/principal", () => ({
  resolvePrincipal: async () => ({ kind: "ok", principal: { kind: "client", modules: ["inbox"], role: "client" } }),
  can: () => true,
}));
vi.mock("@/lib/backend", () => ({ tokenFor: async () => "t" }));
vi.mock("@/lib/env", () => ({ env: () => ({ NEXUS_BACKEND_URL: "http://api.test" }) }));

const { proxyClientDownload } = await import("../download-proxy");

const PATH = "/console/lite/inbox/messages/m1/media";
const req = (headers: Record<string, string> = {}) => new Request("http://console.test/api/lite/inbox/media/m1", { headers });
const sent = () => new Headers((state.fetch.mock.calls[0]![1] as RequestInit).headers);

describe("proxyClientDownload · rangos (T020)", () => {
  beforeEach(() => {
    state.fetch.mockReset();
    vi.stubGlobal("fetch", state.fetch);
  });

  it("con `Range`, lo pasa a la API y devuelve el 206 con sus cabeceras", async () => {
    state.fetch.mockResolvedValue(
      new Response("0123456789", {
        status: 206,
        headers: {
          "content-type": "video/mp4",
          "content-range": "bytes 0-9/2400000",
          "accept-ranges": "bytes",
          "content-length": "10",
          "content-disposition": 'inline; filename="clip.mp4"',
        },
      }),
    );
    const res = await proxyClientDownload(req({ range: "bytes=0-9", "if-range": '"v1"' }), "inbox", PATH);
    expect(state.fetch).toHaveBeenCalledWith(`http://api.test${PATH}`, expect.anything());
    expect(sent().get("range")).toBe("bytes=0-9");
    expect(sent().get("if-range")).toBe('"v1"');
    expect(sent().get("authorization")).toBe("Bearer t");
    expect(res.status).toBe(206);
    expect(res.headers.get("content-range")).toBe("bytes 0-9/2400000");
    expect(res.headers.get("accept-ranges")).toBe("bytes");
    expect(res.headers.get("content-length")).toBe("10");
    expect(res.headers.get("content-type")).toBe("video/mp4");
    expect(res.headers.get("content-disposition")).toBe('inline; filename="clip.mp4"');
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(await res.text()).toBe("0123456789");
  });

  it("sin `Range`, no lo inventa y devuelve el 200 de siempre", async () => {
    state.fetch.mockResolvedValue(
      new Response("abc", { status: 200, headers: { "content-type": "image/jpeg", "accept-ranges": "bytes", "content-length": "3" } }),
    );
    const res = await proxyClientDownload(req(), "inbox", PATH);
    expect(sent().has("range")).toBe(false);
    expect(sent().has("if-range")).toBe(false);
    expect(res.status).toBe(200);
    expect(res.headers.get("accept-ranges")).toBe("bytes");
    expect(res.headers.get("content-length")).toBe("3");
  });

  it("un cuerpo comprimido no lleva su longitud: la del navegador sería otra", async () => {
    state.fetch.mockResolvedValue(
      new Response("abc", { status: 200, headers: { "content-type": "text/csv", "content-encoding": "gzip", "content-length": "99" } }),
    );
    const res = await proxyClientDownload(req(), "inbox", PATH);
    expect(res.status).toBe(200);
    expect(res.headers.get("content-length")).toBeNull();
  });

  it("un rango que no cabe es 416, con el tamaño que sí hay", async () => {
    state.fetch.mockResolvedValue(
      new Response(JSON.stringify({ detail: "Range not satisfiable" }), {
        status: 416,
        headers: { "content-type": "application/json", "content-range": "bytes */2400000" },
      }),
    );
    const res = await proxyClientDownload(req({ range: "bytes=9999999-" }), "inbox", PATH);
    expect(res.status).toBe(416);
    expect(res.headers.get("content-range")).toBe("bytes */2400000");
    expect(await res.json()).toEqual({ detail: "Range not satisfiable" });
  });
});

// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

const h = vi.hoisted(() => ({ access: null as unknown }));
vi.mock("@/lib/session", () => ({
  routeOperator: vi.fn(async () => h.access),
}));
vi.mock("@/lib/admin-token", () => ({ adminToken: () => "service-token" }));

const { POST } = await import("../uploads/route");
const { GET } = await import("../attachments/[id]/route");

/**
 * Spec 087 (T034; requisitos 2.4, 2.5, 8.8) — the two route handlers the panel
 * adds: one image up, one attachment down. Both name the operator, keep the
 * service token on the server, and the download carries `nosniff` and a
 * sandbox CSP (research R2).
 */

const OPERATOR = { id: "33333333-3333-4333-8333-333333333333", role: "admin", access: "ok" };
const ATTACHMENT = "55555555-5555-4555-8555-555555555555";
const fetchMock = vi.fn();

beforeEach(() => {
  h.access = OPERATOR;
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

function upload(file?: File): Request {
  const form = new FormData();
  if (file) form.set("file", file);
  return new Request("https://panel.test/api/tickets/uploads", { method: "POST", body: form });
}

const png = (bytes = 64) => new File([new Uint8Array(bytes)], "captura.png", { type: "image/png" });
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });

describe("POST /api/tickets/uploads", () => {
  it("without a session or without operate, answers what the guard says and calls nobody", async () => {
    h.access = Response.json({ error: "forbidden" }, { status: 403 });
    const res = await POST(upload(png()));
    expect(res.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards one image with the service token and the operator", async () => {
    fetchMock.mockResolvedValue(Response.json({ id: "u1", filename: "captura.png" }, { status: 201 }));
    const res = await POST(upload(png()));
    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ id: "u1", filename: "captura.png" });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toMatch(/\/admin\/tickets\/uploads$/);
    expect(init.method).toBe("POST");
    expect(init.headers).toMatchObject({ Authorization: "Bearer service-token", "X-Operator-Id": OPERATOR.id });
    expect((init.body as FormData).get("file")).toBeInstanceOf(File);
  });

  it("passes the API's refusal through", async () => {
    fetchMock.mockResolvedValue(Response.json({ detail: "unsupported_type" }, { status: 415 }));
    const res = await POST(upload(png()));
    expect(res.status).toBe(415);
    expect(await res.json()).toEqual({ detail: "unsupported_type" });
  });

  it("refuses no file, the wrong type or over 5 MB before calling the API", async () => {
    expect((await POST(upload())).status).toBe(400);
    expect((await POST(upload(new File(["<svg/>"], "a.svg", { type: "image/svg+xml" })))).status).toBe(415);
    expect((await POST(upload(png(5 * 1024 * 1024 + 1)))).status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("GET /api/tickets/attachments/[id]", () => {
  it("without a session, answers what the guard says", async () => {
    h.access = Response.json({ error: "unauthorized" }, { status: 401 });
    const res = await GET(new Request("https://panel.test"), ctx(ATTACHMENT));
    expect(res.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("an id that is not a uuid never reaches the API", async () => {
    const res = await GET(new Request("https://panel.test"), ctx("../../partners"));
    expect(res.status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("streams the bytes with nosniff, a sandbox CSP and no cache", async () => {
    fetchMock.mockResolvedValue(new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "Content-Type": "image/png" } }));
    const res = await GET(new Request("https://panel.test"), ctx(ATTACHMENT));
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Type")).toBe("image/png");
    expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(res.headers.get("Content-Security-Policy")).toBe("sandbox; default-src 'none'");
    expect(res.headers.get("Cache-Control")).toBe("private, no-store");
    expect(new Uint8Array(await res.arrayBuffer())).toEqual(new Uint8Array([137, 80, 78, 71]));
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toMatch(new RegExp(`/admin/tickets/attachments/${ATTACHMENT}$`));
    expect(init.headers).toMatchObject({ Authorization: "Bearer service-token", "X-Operator-Id": OPERATOR.id });
  });

  it("a type that is not an image goes down as bytes, not as a page", async () => {
    fetchMock.mockResolvedValue(new Response("<html>", { status: 200, headers: { "Content-Type": "text/html" } }));
    const res = await GET(new Request("https://panel.test"), ctx(ATTACHMENT));
    expect(res.headers.get("Content-Type")).toBe("application/octet-stream");
  });

  it("a deleted or unknown attachment is a 404", async () => {
    fetchMock.mockResolvedValue(Response.json({ detail: "Unknown attachment" }, { status: 404 }));
    const res = await GET(new Request("https://panel.test"), ctx(ATTACHMENT));
    expect(res.status).toBe(404);
  });
});

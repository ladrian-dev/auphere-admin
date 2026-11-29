import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ resolution: { kind: "anonymous" } as unknown }));
vi.mock("@/lib/principal", async () => ({
  can: (await import("@/lib/permissions")).can,
  resolvePrincipal: async () => state.resolution,
}));

const { GET } = await import("../route");

const partner = (role: string) => ({ kind: "ok", principal: { kind: "partner", role, modules: ["panel", "clients", "usage"] } });
const client = { kind: "ok", principal: { kind: "client", role: "client", modules: ["panel", "inbox"] } };

async function open(ref: string) {
  const res = await GET(new Request(`https://console.test/clients/${encodeURIComponent(ref)}/report`), { params: Promise.resolve({ ref }) });
  const to = new URL(res.headers.get("location") ?? "", "https://console.test");
  return { status: res.status, path: to.pathname, search: to.searchParams, href: `${to.pathname}${to.search}` };
}

/**
 * Spec 083, enmienda del 2026-11-27 (requisito 11.8, D22): la pestaña «Informe»
 * ya no existe; un enlace viejo lleva a Métricas con ese cliente elegido.
 *
 * Spec 086 (UI-6, 7.5): es un manejador de ruta y no una página, porque una
 * página pasa por el layout de la ficha del cliente, que exige `clients:read` y
 * mandaba a facturación al Panel antes de redirigir. Quien puede ver Métricas
 * (`usage:read`) llega a Métricas sin pasar por otra pantalla.
 */
describe("/clients/[ref]/report", () => {
  beforeEach(() => {
    state.resolution = partner("owner");
  });

  it("facturación, sin clients:read, llega a /usage?client=<ref> (7.5)", async () => {
    state.resolution = partner("billing");
    expect(await open("jemma-hair")).toMatchObject({ status: 303, href: "/usage?client=jemma-hair" });
  });

  it("cualquier rol con usage:read llega igual (7.5)", async () => {
    for (const role of ["owner", "admin", "builder", "analyst", "billing"]) {
      state.resolution = partner(role);
      expect((await open("jemma-hair")).href).toBe("/usage?client=jemma-hair");
    }
  });

  it("la referencia va codificada", async () => {
    expect((await open("café & co")).href).toBe("/usage?client=caf%C3%A9%20%26%20co");
    expect((await open("café & co")).search.get("client")).toBe("café & co");
  });

  it("sin sesión, a /login con la vuelta a esta dirección", async () => {
    state.resolution = { kind: "anonymous" };
    const to = await open("café & co");
    expect(to.path).toBe("/login");
    expect(to.search.get("from")).toBe("/clients/caf%C3%A9%20%26%20co/report");
  });

  it("sin usage:read (la persona de un cliente), a /", async () => {
    state.resolution = client;
    expect((await open("jemma-hair")).href).toBe("/");
  });

  it("sin membresía, suspendida o desactivada, a /no-access", async () => {
    for (const kind of ["no-membership", "suspended", "disabled"]) {
      state.resolution = { kind };
      expect((await open("jemma-hair")).href).toBe("/no-access");
    }
  });
});

import { beforeEach, describe, expect, it, vi } from "vitest";

const h = await vi.hoisted(async () => (await import("@/test/actions")).actionHarness());
const createService = vi.hoisted(() => vi.fn());
const updateService = vi.hoisted(() => vi.fn());
vi.mock("@/lib/principal", () => h.principalModule);
vi.mock("@/lib/backend", () => ({ ...h.backendModule, callFor: () => ({}) }));
vi.mock("next/cache", () => h.cacheModule);
vi.mock("@/lib/backend/business-sections", () => ({ businessSectionsApi: () => ({ createService, updateService }) }));

const { createServiceAction, updateServiceAction } = await import("../actions");

const LUCIA = "a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1";
const SVC = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";

/**
 * Spec 097 (T017; requisito 3.1): «Quién lo hace» llega a la API. Sin la clave en
 * el esquema de la acción, zod la quitaba y el servicio seguía con todo el equipo.
 */
describe("`staff` al guardar un servicio de Negocio", () => {
  beforeEach(() => vi.clearAllMocks());

  it("crear manda «todo el equipo» o la lista tal cual", async () => {
    h.setRole("builder");
    createService.mockResolvedValue({ revision: 3 });
    await createServiceAction({ ref: "demo", revision: 2, body: { name: "Barba", bookable: true, duration_min: 30, staff: "all" } });
    expect(createService).toHaveBeenLastCalledWith("demo", { name: "Barba", bookable: true, duration_min: 30, staff: "all" }, 2);
    await createServiceAction({ ref: "demo", revision: 2, body: { name: "Barba", staff: [LUCIA] } });
    expect(createService).toHaveBeenLastCalledWith("demo", { name: "Barba", staff: [LUCIA] }, 2);
  });

  it("editar manda solo lo que llega, `staff` incluido", async () => {
    h.setRole("builder");
    updateService.mockResolvedValue({ revision: 3 });
    await updateServiceAction({ ref: "demo", revision: 2, id: SVC, body: { staff: [LUCIA] } });
    expect(updateService).toHaveBeenCalledWith("demo", SVC, { staff: [LUCIA] }, 2);
  });

  it("lo que no es «all» ni una lista de identificadores no sale hacia la API", async () => {
    h.setRole("builder");
    await expect(createServiceAction({ ref: "demo", revision: 2, body: { name: "Barba", staff: "some" } })).rejects.toThrow();
    await expect(createServiceAction({ ref: "demo", revision: 2, body: { name: "Barba", staff: ["lucia"] } })).rejects.toThrow();
    expect(createService).not.toHaveBeenCalled();
  });

  it("el analista no escribe", async () => {
    h.setRole("analyst");
    const res = await createServiceAction({ ref: "demo", revision: 2, body: { name: "Barba", staff: "all" } });
    expect(res).toMatchObject({ ok: false, status: 403 });
    expect(createService).not.toHaveBeenCalled();
  });
});

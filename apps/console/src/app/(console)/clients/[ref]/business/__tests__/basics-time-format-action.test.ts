import { beforeEach, describe, expect, it, vi } from "vitest";

const h = await vi.hoisted(async () => (await import("@/test/actions")).actionHarness());
const putBasics = vi.hoisted(() => vi.fn());
vi.mock("@/lib/principal", () => h.principalModule);
vi.mock("@/lib/backend", () => ({ ...h.backendModule, callFor: () => ({}) }));
vi.mock("next/cache", () => h.cacheModule);
vi.mock("@/lib/backend/business-sections", () => ({ businessSectionsApi: () => ({ putBasics }) }));

const { saveBasicsAction } = await import("../actions");

/** Spec 091 (1.5): el «Formato de hora» de la ficha llega a la API; sin la clave en el
 * esquema de la acción, zod la quitaba y guardar «12 h» mandaba un cuerpo vacío. */
describe("«Formato de hora» al guardar los datos básicos", () => {
  beforeEach(() => vi.clearAllMocks());

  it.each(["country", "12h", "24h"] as const)("manda time_format «%s» tal cual", async (time_format) => {
    h.setRole("builder");
    putBasics.mockResolvedValueOnce({ revision: 5 });
    const res = await saveBasicsAction({ ref: "demo", revision: 4, body: { time_format } });
    expect(res.ok).toBe(true);
    expect(putBasics).toHaveBeenCalledWith("demo", { time_format }, 4);
  });

  it("un valor que no es de la lista no sale hacia la API", async () => {
    h.setRole("builder");
    await expect(saveBasicsAction({ ref: "demo", revision: 4, body: { time_format: "13h" } })).rejects.toThrow();
    expect(putBasics).not.toHaveBeenCalled();
  });
});

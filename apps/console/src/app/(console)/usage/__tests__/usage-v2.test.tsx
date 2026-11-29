import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { type MessageKey, t as translate } from "@/i18n/messages";

/**
 * Spec 086 (UI-5, 7.3 y 7.4): el selector de cliente de Métricas saca sus
 * opciones de `GET /console/usage/clients` (`usage:read`, facturación
 * incluida), no del resumen de dinero: si el resumen falla, el selector sigue
 * funcionando. Y el cliente de `?client=` está siempre entre las opciones, para
 * que el selector diga lo que se está viendo.
 */
const state = vi.hoisted(() => ({
  usageClients: vi.fn(),
  usageSummary: vi.fn(),
}));

vi.mock("@/i18n/server", () => ({
  getT: async () => ({ locale: "es", t: (key: MessageKey, vars?: Record<string, string | number>) => translate("es", key, vars) }),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/usage",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/backend", () => {
  class BackendError extends Error {}
  return {
    BackendError,
    callFor: () => ({}),
    backendFor: () => ({ usageClients: state.usageClients, attention: async () => ({ items: [], errors: [] }) }),
  };
});
vi.mock("@/lib/backend/money", () => ({
  moneyApi: () => ({
    usageSummary: state.usageSummary,
    usageDaily: async () => null,
    usageDetail: async () => null,
    getMigration: async () => null,
    listBags: async () => [],
  }),
}));
// The heavy children are not what this test is about; the selector (`SpendFilters`) stays real.
vi.mock("@/components/money/spend-by-day", async (orig) => ({
  ...(await orig<typeof import("@/components/money/spend-by-day")>()),
  SpendByDay: () => null,
}));
vi.mock("@/components/money/usage-clients-table", () => ({ UsageClientsTable: () => null }));
vi.mock("@/components/money/usage-detail", () => ({ UsageDetailPanel: () => null }));
vi.mock("@/components/money/request-balance", () => ({ SeedRequested: () => null }));
vi.mock("../buy-dialog", () => ({ BuyDialog: () => null }));

const { PartnerUsageV2 } = await import("../usage-v2");

const usd = (amount_micros: number) => ({ amount_micros, currency: "USD" as const });
function summary(clients: { ref: string; name: string | null }[]) {
  return {
    currency: "USD",
    since: "2026-11-01",
    until: "2026-11-30",
    available: usd(0),
    in_bags: usd(0),
    in_bags_approx: false,
    month_spend: usd(0),
    projected: usd(0),
    lines: [],
    clients: clients.map((c) => ({ ...c, bag: null, month_spent: usd(0), days_left: null, refill_up_to: null, empty: false })),
  };
}

const billing = {
  kind: "partner",
  role: "billing",
  modules: ["panel", "usage"],
  locale: "es",
  userId: "u-1",
  name: "Fina Cobro",
  email: "fina@demo.test",
  partnerName: "Demo",
  partnerSlug: "demo",
} as unknown as Parameters<typeof PartnerUsageV2>[0]["principal"];

async function paint(client?: string) {
  render(await PartnerUsageV2({ principal: billing, searchParams: client ? { client } : {} }));
  const select = screen.getByRole("combobox", { name: "Cliente" }) as HTMLSelectElement;
  const options = within(select)
    .getAllByRole("option")
    .map((o) => [(o as HTMLOptionElement).value, o.textContent]);
  return { select, options };
}

describe("Métricas · el selector de cliente (spec 086, UI-5)", () => {
  beforeEach(() => {
    state.usageClients.mockReset().mockResolvedValue({
      items: [
        { ref: "flor-y-encanto", name: "Flor y Encanto" },
        { ref: "jemma-hair", name: "Jemma Hair" },
      ],
    });
    state.usageSummary.mockReset().mockResolvedValue(summary([{ ref: "flor-y-encanto", name: "Flor" }]));
  });

  it("las opciones salen de los clientes del partner, no del resumen de dinero (7.3)", async () => {
    const { options } = await paint();
    expect(state.usageClients).toHaveBeenCalledTimes(1);
    expect(options).toEqual([
      ["", "Todos los clientes"],
      ["flor-y-encanto", "Flor y Encanto"],
      ["jemma-hair", "Jemma Hair"],
    ]);
  });

  it("si falla la lectura de dinero, el selector sigue funcionando (7.3)", async () => {
    state.usageSummary.mockRejectedValue(new Error("down"));
    const { select, options } = await paint("jemma-hair");
    expect(options.map(([ref]) => ref)).toEqual(["", "flor-y-encanto", "jemma-hair"]);
    expect(select.value).toBe("jemma-hair");
    // The money says it failed, without painting zeros.
    expect(screen.getByText("No pudimos leer tu saldo. Vuelve a intentarlo en un momento.")).toBeInTheDocument();
  });

  it("el cliente de la dirección está siempre entre las opciones, y elegido (7.4)", async () => {
    const { select, options } = await paint("nuevo-cliente");
    expect(options).toContainEqual(["nuevo-cliente", "nuevo-cliente"]);
    expect(select.value).toBe("nuevo-cliente");
  });

  it("si falla la lista de clientes, las opciones salen del resumen, como antes", async () => {
    state.usageClients.mockRejectedValue(new Error("404"));
    const { select, options } = await paint("flor-y-encanto");
    expect(options).toEqual([
      ["", "Todos los clientes"],
      ["flor-y-encanto", "Flor"],
    ]);
    expect(select.value).toBe("flor-y-encanto");
  });
});

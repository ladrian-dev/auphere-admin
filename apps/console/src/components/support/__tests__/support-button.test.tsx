import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";

vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/app/(console)/soporte/actions", () => ({
  openTicketAction: vi.fn(),
  discardUploadAction: vi.fn(),
  supportClientsAction: vi.fn(async () => ({ ok: true, data: [] })),
}));

const { SupportProvider } = await import("../support-context");
const { SupportButton } = await import("../support-button");

/**
 * Spec 087 (1.1, 1.2, 4.9; D3): los auriculares de la barra. Solo existe en la
 * consola de un partner (su proveedor); una persona de cliente no lo tiene.
 */
describe("spec 087 — el botón de Soporte", () => {
  it("fuera de la consola de un partner no se pinta (la ausencia se diseña)", () => {
    const { container } = render(
      <LocaleProvider locale="es">
        <SupportButton />
      </LocaleProvider>,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("en la consola de un partner abre «Nuevo ticket», y con algo sin leer lleva el punto y lo dice", async () => {
    const { rerender } = render(
      <LocaleProvider locale="es">
        <SupportProvider userId="u" build={null} shell="v1">
          <SupportButton />
        </SupportProvider>
      </LocaleProvider>,
    );
    const button = screen.getByRole("button", { name: "Soporte · cuéntanos un fallo o una idea" });
    expect(button.querySelector("[data-slot=support-unread]")).toBeNull();
    expect(await axeViolations(button)).toEqual([]);
    rerender(
      <LocaleProvider locale="es">
        <SupportProvider userId="u" build={null} shell="v1">
          <SupportButton unread />
        </SupportProvider>
      </LocaleProvider>,
    );
    const dotted = screen.getByRole("button", { name: "Soporte · tienes respuestas sin leer" });
    expect(dotted.querySelector("[data-slot=support-unread]")).not.toBeNull();
  });
});

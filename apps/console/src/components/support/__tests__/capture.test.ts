import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Spec 087 (3.1, 3.2, 3.4, 3.9): «Capturar esta pantalla». snapDOM se carga
 * solo al capturar; el diálogo y los avisos no salen en la imagen; lo marcado
 * `data-private` sale como un bloque, sin su texto; un fallo es un error que el
 * diálogo dice, sin tocar el borrador.
 */
const loaded = vi.hoisted(() => ({ count: 0 }));
const snap = vi.hoisted(() => ({
  calls: [] as { element: Element; options: Record<string, unknown> }[],
  fail: false,
}));

vi.mock("@zumer/snapdom", () => {
  loaded.count += 1;
  return {
    snapdom: async (element: Element, options: Record<string, unknown>) => {
      snap.calls.push({ element, options });
      if (snap.fail) throw new Error("foreignObject not supported");
      return { toBlob: async () => new Blob(["png"], { type: "image/png" }) };
    },
  };
});

const { CaptureFailed, captureView, maskPrivate } = await import("../capture");

describe("spec 087 — capturar esta pantalla", () => {
  beforeEach(() => {
    snap.calls.length = 0;
    snap.fail = false;
  });

  it("snapDOM no se carga hasta que se captura", async () => {
    expect(loaded.count).toBe(0);
    await captureView();
    expect(loaded.count).toBe(1);
  });

  it("captura lo que se ve, sin el diálogo ni los avisos, y tapa lo privado", async () => {
    const blob = await captureView();
    expect(blob.type).toBe("image/png");
    const { element, options } = snap.calls[0]!;
    expect(element).toBe(document.body);
    expect(options.clip).toBe("viewport");
    expect(options.excludeMode).toBe("remove");
    expect(options.exclude).toEqual(expect.arrayContaining(['[data-slot="dialog-content"]', '[data-slot="dialog-overlay"]']));
    const plugins = options.plugins as { name: string }[];
    expect(plugins.map((p) => p.name)).toContain("nexus-mask-private");
  });

  it("lo privado sale como un bloque del mismo largo, sin una letra del original", () => {
    const clone = document.createElement("div");
    clone.innerHTML = `
      <p>Panel</p>
      <span data-private>+34 600 123 456</span>
      <div data-private><b>Lola</b> Mento <img src="x.png" alt="foto"></div>`;
    maskPrivate(clone);
    const [phone, person] = Array.from(clone.querySelectorAll<HTMLElement>("[data-private]"));
    expect(phone!.textContent).toBe("█".repeat("+34 600 123 456".length));
    expect(person!.textContent).not.toMatch(/Lola|Mento/);
    expect(person!.querySelector("img")!.style.visibility).toBe("hidden");
    expect(phone!.style.color).toBe(phone!.style.backgroundColor);
    expect(clone.querySelector("p")!.textContent).toBe("Panel");
  });

  it("si el navegador no puede, es un error que se puede decir", async () => {
    snap.fail = true;
    await expect(captureView()).rejects.toBeInstanceOf(CaptureFailed);
  });
});

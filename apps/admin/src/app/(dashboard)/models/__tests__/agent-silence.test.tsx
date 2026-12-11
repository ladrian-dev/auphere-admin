import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";
import type { AgentSilence } from "@/lib/backend-models";

const h = vi.hoisted(() => ({ set: vi.fn(), success: vi.fn(), refresh: vi.fn() }));
vi.mock("../actions", () => ({
  setAgentSilenceAction: (...a: unknown[]) => h.set(...a),
}));
vi.mock("sonner", () => ({ toast: { success: h.success, error: vi.fn() } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: h.refresh }) }));

const { AgentSilenceCard, AgentSilenceSkeleton } = await import("../agent-silence");

/**
 * Spec 102 (T043; requisitos 4.6 y 4.7; plan D4) — Plataforma › Modelos, junto al
 * modelo por defecto: el modo de la decisión de callar, para todos los negocios.
 * Tres modos explicados en palabras, quién lo cambió y cuándo, el aviso de que
 * encenderlo en producción exige haber pasado la evaluación (CE-001), y una
 * confirmación solo al encenderlo. Y los cinco estados.
 */

const OFF: AgentSilence = { mode: "off", set_by: null, set_at: null };
const CHANGE_ERROR = "La API no reconoce ese modo. Recarga la página y vuelve a elegir.";

beforeEach(() => {
  for (const fn of Object.values(h)) fn.mockReset();
});

const card = (data: AgentSilence | null = OFF) => render(<AgentSilenceCard data={data} />);
const group = () => screen.getByRole("radiogroup", { name: "Modo" });
const radio = (name: string) => within(group()).getByRole("radio", { name }) as HTMLInputElement;
const save = () => screen.getByRole("button", { name: "Guardar el modo" });

describe("el modo de callar (4.6)", () => {
  it("enseña los tres modos explicados en palabras, con el de ahora elegido; pasa axe", async () => {
    const { container } = card();
    expect(screen.getByRole("heading", { name: "Callar ante un cierre" })).toBeTruthy();
    expect(screen.getByText("Todos los negocios")).toBeTruthy();
    expect(within(group()).getAllByRole("radio").map((r) => r.getAttribute("value"))).toEqual(["off", "shadow", "on"]);
    expect(radio("Apagado")).toHaveAccessibleDescription("El agente responde como hoy.");
    expect(radio("Observación")).toHaveAccessibleDescription(/Decide y lo registra, pero responde/);
    expect(radio("Encendido")).toHaveAccessibleDescription(/Calla ante un cierre/);
    expect(radio("Apagado").checked).toBe(true);
    // Sin otro elegido no hay nada que guardar.
    expect(save()).toBeDisabled();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("avisa de que encenderlo en producción exige la evaluación, y de cuándo lo ven los workers", () => {
    card();
    const card_ = screen.getByRole("region", { name: "Callar ante un cierre" });
    expect(card_.textContent).toMatch(/En producción, solo se enciende si la evaluación \(CE-001\) supera su umbral/);
    expect(card_.textContent).toMatch(/Si no, se queda en Observación/);
    expect(card_.textContent).toMatch(/Los agentes lo aplican en 5 minutos como mucho/);
  });

  it("vacío: nadie lo cambió, está en el modo por defecto", () => {
    card();
    expect(screen.getByText(/Ahora: Apagado, el modo por defecto\. Nadie lo ha cambiado desde el panel\./)).toBeTruthy();
  });

  it("dice quién lo cambió y cuándo", () => {
    card({ mode: "shadow", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" });
    expect(radio("Observación").checked).toBe(true);
    expect(screen.getByText(/Ahora: Observación, lo cambió luis@auphere\.com el 11 dic 2026\./)).toBeTruthy();
  });

  it("parcial: con quién pero sin fecha, lo dice sin fecha", () => {
    card({ mode: "on", set_by: "operator:luis@auphere.com", set_at: null });
    expect(screen.getByText(/Ahora: Encendido, lo cambió luis@auphere\.com\./)).toBeTruthy();
  });
});

describe("cambiarlo", () => {
  it.each([
    ["shadow", "Observación", OFF],
    ["off", "Apagado", { mode: "on", set_by: null, set_at: null } as AgentSilence],
  ])("pasar a %s guarda sin confirmación", async (mode, label, data) => {
    h.set.mockResolvedValue({ ok: true, data: { mode, set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" } });
    card(data);
    await userEvent.click(radio(label));
    await userEvent.click(save());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(h.set).toHaveBeenCalledWith(mode);
    await waitFor(() => expect(h.success).toHaveBeenCalledWith(`El modo de callar pasó a ${label}`));
    expect(h.refresh).toHaveBeenCalled();
  });

  it("encenderlo pide confirmación, con el aviso de la evaluación", async () => {
    h.set.mockResolvedValue({ ok: true, data: { mode: "on", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" } });
    card();
    await userEvent.click(radio("Encendido"));
    await userEvent.click(save());
    let dialog = await screen.findByRole("dialog");
    expect(h.set).not.toHaveBeenCalled();
    expect(within(dialog).getByRole("heading", { name: "¿Encender la decisión de callar?" })).toBeTruthy();
    expect(dialog.textContent).toMatch(/todos los negocios/);
    expect(dialog.textContent).toMatch(/CE-001/);
    expect(await axeViolations(dialog)).toEqual([]);

    // Cancelar no guarda nada.
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(h.set).not.toHaveBeenCalled();

    await userEvent.click(save());
    dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Encender" }));
    expect(h.set).toHaveBeenCalledWith("on");
    await waitFor(() => expect(h.success).toHaveBeenCalledWith("El modo de callar pasó a Encendido"));
    expect(h.refresh).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("si la API lo rechaza, lo dice en palabras junto al botón", async () => {
    h.set.mockResolvedValue({ ok: false, error: CHANGE_ERROR });
    card();
    await userEvent.click(radio("Observación"));
    await userEvent.click(save());
    expect(await screen.findByRole("alert")).toHaveTextContent(CHANGE_ERROR);
    expect(h.success).not.toHaveBeenCalled();
    expect(h.refresh).not.toHaveBeenCalled();
    // Se puede volver a intentar.
    expect(save()).toBeEnabled();
  });

  it("si encenderlo falla, lo dice en el diálogo y no lo cierra", async () => {
    h.set.mockResolvedValue({ ok: false, error: "La API respondió 500." });
    card();
    await userEvent.click(radio("Encendido"));
    await userEvent.click(save());
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Encender" }));
    await waitFor(() => expect(within(dialog).getByRole("alert")).toHaveTextContent("La API respondió 500."));
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(h.success).not.toHaveBeenCalled();
  });

  it("mientras guarda, el botón lo dice y no se puede pulsar otra vez", async () => {
    let resolve: (v: unknown) => void = () => {};
    h.set.mockReturnValue(new Promise((r) => (resolve = r)));
    card();
    await userEvent.click(radio("Observación"));
    await userEvent.click(save());
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    resolve({ ok: true, data: { mode: "shadow", set_by: null, set_at: null } });
    await waitFor(() => expect(h.refresh).toHaveBeenCalled());
  });
});

describe("los cinco estados", () => {
  it("cargando", () => {
    render(<AgentSilenceSkeleton />);
    expect(screen.getByRole("status", { name: "Cargando el modo de callar" })).toBeTruthy();
  });

  it("error al leer, con «Reintentar» y sin controles", async () => {
    card(null);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("No se pudo leer el modo de callar");
    expect(alert).toHaveTextContent("Los agentes siguen con el modo que tenían.");
    expect(screen.queryByRole("radiogroup")).toBeNull();
    await userEvent.click(within(alert).getByRole("button", { name: "Reintentar" }));
    expect(h.refresh).toHaveBeenCalled();
  });
});

/** Gates del workspace: títulos equilibrados y textos largos que se parten a 360 px. */
describe("textos largos", () => {
  const EMAIL = "operator:luis.adrian.matos.gonzalez.operaciones@auphere-agency-consulting.com";

  it("el correo de quien lo cambió se parte y el título se equilibra", () => {
    card({ mode: "shadow", set_by: EMAIL, set_at: "2026-12-11T09:00:00Z" });
    expect(screen.getByText(/lo cambió luis\.adrian/).className).toMatch(/wrap-anywhere/);
    expect(screen.getByRole("heading", { name: "Callar ante un cierre" }).className).toMatch(/text-balance/);
  });
});

/**
 * La tarjeta es la misma instancia mientras la página se refresca
 * (`router.refresh()` conserva el estado del cliente): lo marcado tiene que
 * seguir al modo que llega, no al que había al montarla.
 */
describe("lo marcado sigue al modo de ahora", () => {
  const ON: AgentSilence = { mode: "on", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" };

  it("tras un error de lectura, «Reintentar» trae el modo y queda marcado ese", () => {
    const { rerender } = card(null);
    rerender(<AgentSilenceCard data={ON} />);
    expect(radio("Encendido").checked).toBe(true);
    expect(radio("Apagado").checked).toBe(false);
    expect(save()).toBeDisabled();
  });

  it("si otro operador lo cambió y la página se refresca, enseña el modo nuevo", () => {
    const { rerender } = card(OFF);
    rerender(<AgentSilenceCard data={{ mode: "shadow", set_by: "operator:ana@auphere.com", set_at: "2026-12-11T09:00:00Z" }} />);
    expect(radio("Observación").checked).toBe(true);
    expect(save()).toBeDisabled();
  });

  it("al guardar, lo elegido sigue marcado hasta que llega el refresco, y después no queda nada por guardar", async () => {
    h.set.mockResolvedValue({ ok: true, data: { mode: "shadow", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" } });
    const { rerender } = card(OFF);
    await userEvent.click(radio("Observación"));
    await userEvent.click(save());
    await waitFor(() => expect(h.refresh).toHaveBeenCalled());
    // Antes de que el refresco traiga el modo, no vuelve a «Apagado».
    expect(radio("Observación").checked).toBe(true);
    rerender(<AgentSilenceCard data={{ mode: "shadow", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" }} />);
    expect(radio("Observación").checked).toBe(true);
    expect(save()).toBeDisabled();
  });

  it("si después otro operador lo devuelve al modo de antes, no resucita lo que se eligió y ya se guardó", async () => {
    h.set.mockResolvedValue({ ok: true, data: { mode: "shadow", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" } });
    const { rerender } = card(OFF);
    await userEvent.click(radio("Observación"));
    await userEvent.click(save());
    await waitFor(() => expect(h.refresh).toHaveBeenCalled());
    rerender(<AgentSilenceCard data={{ mode: "shadow", set_by: "operator:luis@auphere.com", set_at: "2026-12-11T09:00:00Z" }} />);
    rerender(<AgentSilenceCard data={{ mode: "off", set_by: "operator:ana@auphere.com", set_at: "2026-12-11T10:00:00Z" }} />);
    expect(radio("Apagado").checked).toBe(true);
    expect(save()).toBeDisabled();
  });

  it("cancelar la confirmación deja «Encendido» elegido y sin guardar, para volver a intentarlo", async () => {
    card();
    await userEvent.click(radio("Encendido"));
    await userEvent.click(save());
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(radio("Encendido").checked).toBe(true);
    expect(save()).toBeEnabled();
    expect(screen.getByText(/Ahora: Apagado/)).toBeTruthy();
  });

  it("parcial: un modo que el panel aún no conoce sale con su nombre, sin ninguno marcado ni nada que guardar", () => {
    card({ mode: "canary" as AgentSilence["mode"], set_by: null, set_at: null });
    expect(screen.getByText(/Ahora: canary\./)).toBeTruthy();
    expect(within(group()).getAllByRole("radio").every((r) => !(r as HTMLInputElement).checked)).toBe(true);
    expect(save()).toBeDisabled();
  });
});

/** Gates del workspace: teclado, foco visible, 24×24, movimiento reducido y tema oscuro. */
describe("teclado, foco y objetivos", () => {
  it("con el teclado: Tab llega al modo marcado y las flechas cambian de modo", async () => {
    card();
    await userEvent.tab();
    expect(document.activeElement).toBe(radio("Apagado"));
    await userEvent.keyboard("{ArrowDown}");
    expect(radio("Observación").checked).toBe(true);
    expect(document.activeElement).toBe(radio("Observación"));
    await userEvent.tab();
    expect(document.activeElement).toBe(save());
    expect(save()).toBeEnabled();
  });

  it("al cancelar la confirmación, el foco vuelve a «Guardar el modo»", async () => {
    card();
    await userEvent.click(radio("Encendido"));
    await userEvent.click(save());
    const dialog = await screen.findByRole("dialog");
    // El foco empieza en lo menos peligroso.
    await waitFor(() => expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "Cancelar" })));
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(save()));
  });

  it("cada modo es un objetivo de toda la fila (≥24 px), con anillo de foco de 2 px y sin animación con movimiento reducido", () => {
    card();
    for (const name of ["Apagado", "Observación", "Encendido"]) {
      const option = radio(name).closest("label");
      expect(option).not.toBeNull();
      const cls = option!.className;
      // La fila entera es la etiqueta del radio: pulsarla lo marca.
      expect(cls).toMatch(/\bmin-h-6\b/);
      expect(cls).toMatch(/\bp-3\b/);
      expect(cls).toMatch(/has-\[:focus-visible\]:outline-2/);
      expect(cls).toMatch(/has-\[:focus-visible\]:outline-ring/);
      expect(cls).toMatch(/motion-reduce:transition-none/);
    }
  });

  it("pulsar el texto de un modo lo marca, no solo el círculo", async () => {
    card();
    await userEvent.click(screen.getByText("Observación"));
    expect(radio("Observación").checked).toBe(true);
  });

  it("oscuro: pasa axe con el tema oscuro y todo color es un token que cambia con él", async () => {
    const { container } = render(
      <div data-theme="dark">
        <AgentSilenceCard data={OFF} />
      </div>,
    );
    expect(await axeViolations(container)).toEqual([]);
    const classes = [...container.querySelectorAll("[class]")].map((el) => el.getAttribute("class") ?? "").join(" ");
    expect(classes).not.toMatch(/\[#|rgb\(|oklch\(|\b(?:bg|text|border|ring|outline)-(?:slate|gray|zinc|neutral|stone|white|black)\b/);
    expect(classes).not.toMatch(/\bdark:/);
  });
});

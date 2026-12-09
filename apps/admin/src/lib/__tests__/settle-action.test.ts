import { redirect } from "next/navigation";
import { beforeEach, describe, expect, it, vi } from "vitest";

const toast = vi.hoisted(() => ({ error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const { UnrecognizedActionError } = await import("next/dist/client/components/unrecognized-action-error");
const { settleAction } = await import("../settle-action");

/**
 * Bug panel-sin-settle-action (2026-12-09): lo que falla antes de llegar al
 * servidor no puede dejar un botón del panel ocupado. Es el `settleAction` de
 * la consola (AU-5) con el fallo del panel, `{ ok: false, error }`.
 */
describe("settleAction (panel)", () => {
  beforeEach(() => toast.error.mockClear());

  it("devuelve lo que contestó la acción, sea cual sea", async () => {
    const ok = { ok: true as const, data: { id: "x" } };
    const failed = { ok: false as const, error: "Ya existe.", code: "conflict" };
    expect(await settleAction(Promise.resolve(ok))).toBe(ok);
    expect(await settleAction(Promise.resolve(failed))).toBe(failed);
  });

  it("sin respuesta es un fallo con una frase para el operador, no una excepción", async () => {
    expect(await settleAction(Promise.reject(new TypeError("Failed to fetch")))).toEqual({
      ok: false,
      error: "No se pudo hablar con el servidor. Inténtalo de nuevo.",
      code: "unreachable",
      info: { cause: "Failed to fetch" },
    });
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("una pestaña de un despliegue anterior: «stale_build» y un único aviso para recargar", async () => {
    const res = await settleAction(Promise.reject(new UnrecognizedActionError("Server Action not found")));
    expect(res).toMatchObject({ ok: false, code: "stale_build", error: "El panel se actualizó. Recarga la página." });
    expect(toast.error).toHaveBeenCalledTimes(1);
    const [, opts] = toast.error.mock.calls[0];
    // Un solo aviso aunque fallen varias llamadas: el mismo id.
    expect(opts).toMatchObject({ id: "admin-stale-build", action: { label: "Recargar" } });
  });

  it("con otro vocabulario de fallos (el login), quien llama dice qué es", async () => {
    const signIn = Promise.reject(new TypeError("Failed to fetch")) as Promise<{ error: string | null }>;
    const res = await settleAction(signIn, (failure) => ({ error: failure.error }));
    expect(res).toEqual({ error: "No se pudo hablar con el servidor. Inténtalo de nuevo." });
  });

  it("el control de Next (redirect) sigue su camino", async () => {
    let thrown: unknown;
    try {
      redirect("/login");
    } catch (err) {
      thrown = err;
    }
    await expect(settleAction(Promise.reject(thrown))).rejects.toBe(thrown);
  });
});

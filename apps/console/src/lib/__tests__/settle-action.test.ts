import { redirect } from "next/navigation";
import { afterEach, describe, expect, it, vi } from "vitest";

const { UnrecognizedActionError } = await import("next/dist/client/components/unrecognized-action-error");
const { settleAction } = await import("../settle-action");

/** AU-5 (2026-12-08): lo que falla antes de llegar al servidor no puede dejar un botón ocupado. */
describe("settleAction", () => {
  afterEach(() => vi.restoreAllMocks());

  it("devuelve lo que contestó la acción, sea cual sea", async () => {
    const ok = { ok: true as const, data: { id: "x" } };
    const failed = { ok: false as const, status: 409, message: "conflict", code: "link_pending_exists" };
    expect(await settleAction(Promise.resolve(ok))).toBe(ok);
    expect(await settleAction(Promise.resolve(failed))).toBe(failed);
  });

  it("sin respuesta (red, despliegue, una página de error del borde) es un fallo, no una excepción", async () => {
    // El mensaje es una frase para una persona, en el idioma de la página: hay pantallas que lo enseñan tal cual.
    expect(await settleAction(Promise.reject(new TypeError("Failed to fetch")))).toEqual({
      ok: false,
      status: 0,
      message: "No se pudo hablar con el servidor.",
      code: "unreachable",
      info: { cause: "Failed to fetch" },
    });
    expect(await settleAction(Promise.reject(new Error("An unexpected response was received from the server.")))).toMatchObject({
      ok: false,
      code: "unreachable",
    });
  });

  it("una pestaña de un despliegue anterior: fallo «stale_build» y la pestaña ofrece recargar", async () => {
    const offered = vi.fn();
    window.addEventListener("nexus-console:stale-build", offered);
    const res = await settleAction(Promise.reject(new UnrecognizedActionError("Server Action not found")));
    window.removeEventListener("nexus-console:stale-build", offered);
    expect(res).toMatchObject({ ok: false, status: 0, code: "stale_build" });
    expect(offered).toHaveBeenCalledTimes(1);
  });

  it("en una página en inglés, la frase va en inglés", async () => {
    document.documentElement.lang = "en";
    try {
      expect(await settleAction(Promise.reject(new TypeError("Failed to fetch")))).toMatchObject({ message: "Could not reach the server." });
    } finally {
      document.documentElement.lang = "";
    }
  });

  it("con otro vocabulario de fallos (los formularios de entrada), quien llama dice qué es", async () => {
    const signIn = Promise.reject(new TypeError("Failed to fetch")) as Promise<{ ok: true } | { ok: false; reason: "invalid" | "error" }>;
    const res = await settleAction(signIn, () => ({ ok: false as const, reason: "error" as const }));
    expect(res).toEqual({ ok: false, reason: "error" });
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

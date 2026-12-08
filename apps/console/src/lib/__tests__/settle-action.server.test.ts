// @vitest-environment node
import { describe, expect, it } from "vitest";

import { settleAction } from "../settle-action";

/** AU-5 (2026-12-08): la regla de lint también pide envolver la llamada de un componente de servidor. */
describe("settleAction en el servidor", () => {
  it("deja pasar el error tal cual: no hay botón que liberar ni idioma de página", async () => {
    const err = new Error("backend down");
    await expect(settleAction(Promise.reject(err))).rejects.toBe(err);
  });

  it("devuelve lo que contestó la acción", async () => {
    const ok = { ok: true as const };
    expect(await settleAction(Promise.resolve(ok))).toBe(ok);
  });
});

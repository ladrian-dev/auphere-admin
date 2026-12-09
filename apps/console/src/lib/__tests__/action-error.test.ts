import { describe, expect, it } from "vitest";

import { actionErrorText } from "../action-error";

const t = (key: string) => `<${key}>`;

describe("actionErrorText", () => {
  it("a 403 is 'you cannot', never the backend's word", () => {
    expect(actionErrorText({ ok: false, status: 403, message: "forbidden" }, t)).toBe("<common.forbidden>");
    expect(actionErrorText({ ok: false, status: 401, message: "no session" }, t)).toBe("<common.forbidden>");
  });
  it("our failures read as 'try again'", () => {
    expect(actionErrorText({ ok: false, status: 503, message: "upstream timeout at 10.0.0.3" }, t)).toBe("<common.error.backend>");
    expect(actionErrorText({ ok: false, status: 0, message: "" }, t)).toBe("<common.error.backend>");
  });
  it("the API's raw JSON never reaches a person", () => {
    const raw = 'backend 422 https://api/x: {"detail":{"code":"something_new"}}';
    expect(actionErrorText({ ok: false, status: 422, message: raw, code: "something_new" }, t)).toBe("<common.error.invalid>");
  });
  it("the gate and a refused change have their sentence", () => {
    expect(actionErrorText({ ok: false, status: 409, message: "backend 409", code: "gate_blocked" }, t)).toBe("<common.error.gate_blocked>");
    expect(actionErrorText({ ok: false, status: 422, message: "backend 422", code: "spec_invalid" }, t)).toBe("<common.error.spec_invalid>");
    expect(actionErrorText({ ok: false, status: 422, message: "backend 422", code: "tool_in_use" }, t)).toBe("<common.error.tool_in_use>");
  });
  // Bug `mensaje-del-servidor-en-pantalla` (2026-12-09): `message` is the API's
  // `detail`, a sentence for developers and in English («Unknown agent», «file
  // exceeds 10 MB», «Thread is archived»). It used to pass through on a plain
  // 4xx, and some 43 screens showed it. A 4xx says what kind of refusal it was.
  it.each([
    [400, "Bad request", "common.error.invalid"],
    [422, "file exceeds 10 MB", "common.error.invalid"],
    [404, "Unknown agent", "common.error.gone"],
    [410, "Link expired", "common.error.gone"],
    [409, "Thread is archived", "common.error.conflict"],
    [409, "key is already revoked", "common.error.conflict"],
    [412, "version mismatch", "common.error.stale"],
    [413, "Payload too large", "common.error.tooLarge"],
    [429, "rate limited", "common.error.slowDown"],
    [418, "I'm a teapot", "common.error.backend"],
  ])("a %i never shows the API's detail", (status, message, key) => {
    expect(actionErrorText({ ok: false, status, message }, t)).toBe(`<${key}>`);
  });
});

/**
 * Spec 047, enmienda del 2026-10-30 (T228; `contracts/console-api.md` §11
 * «Códigos nuevos»): los códigos nuevos llegan a pantallas que usan esta
 * función (la barra de guardar de antes, el alta de agente de antes). La
 * frase la escribe la consola, nunca el `detail` de la API.
 */
describe("actionErrorText · solo lo que tenemos", () => {
  it("cada código nuevo con su frase, aunque la API mande otra cosa en `message`", () => {
    expect(actionErrorText({ ok: false, status: 409, message: "structured agent", code: "structured_agent" }, t)).toBe("<common.error.structured_agent>");
    expect(actionErrorText({ ok: false, status: 410, message: "gone", code: "seed_template_retired" }, t)).toBe("<common.error.seed_template_retired>");
    expect(actionErrorText({ ok: false, status: 422, message: "gone", code: "seed_template_retired" }, t)).toBe("<common.error.seed_template_retired>");
    expect(actionErrorText({ ok: false, status: 503, message: "facts", code: "facts_unavailable" }, t)).toBe("<common.error.facts_unavailable>");
  });

  it("dice dónde se conecta lo que no se conecta aquí, sin enseñar el código", () => {
    const text = actionErrorText({ ok: false, status: 409, message: "x", code: "connect_from_reservas" }, ((key: string) => key) as never);
    expect(text).toBe("common.error.connect_from_reservas");
  });
});

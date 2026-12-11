import path from "node:path";

import { RuleTester } from "eslint";
import nextTs from "eslint-config-next/typescript";
import { describe } from "vitest";

import plugin from "@nexus/ui/eslint";

// AU-5 (2026-12-08): la regla que pide `settleAction` en cada llamada a una acción desde el navegador.
// Lee los módulos de verdad: `@/app/(console)/keys/actions` empieza por "use server", `@/lib/backend` no.
const parser = nextTs.find((c) => c.languageOptions?.parser)!.languageOptions!.parser;
const filename = path.resolve(__dirname, "../../components/keys/zz-rule-fixture.tsx");

// ESLint's RuleTester drives vitest's describe/it itself, so `run` is called at suite level.
const tester = new RuleTester({
  languageOptions: { parser, parserOptions: { ecmaFeatures: { jsx: true } } },
});

const ACTIONS = 'import { createKeyAction, revokeKeyAction } from "@/app/(console)/keys/actions";\n';
const SETTLE = 'import { settleAction } from "@/lib/settle-action";\n';

const options = [{ srcDir: path.resolve(__dirname, "../..") }];

describe("nexus-ui/settle-server-actions", () => {
  tester.run("settle-server-actions", plugin.rules["settle-server-actions"], {
    valid: [
      { filename, options, code: `${ACTIONS}${SETTLE}async function f() { const res = await settleAction(createKeyAction({ name: "x" })); }` },
      // Pasarla como valor (un formulario, una prop) no es llamarla: la envuelve quien la llame.
      { filename, options, code: `${ACTIONS}const props = { action: createKeyAction };` },
      // Un módulo que no es "use server" no es una acción.
      { filename, options, code: 'import { consoleService } from "@/lib/backend";\nasync function f() { await consoleService.me("t"); }' },
      // Una acción que llama a otra corre en el servidor: no hay navegador que la corte.
      { filename, options, code: `"use server";\n${ACTIONS}export async function both() { await createKeyAction({}); }` },
      { filename, options, code: `${ACTIONS}${SETTLE}async function f(x?: typeof revokeKeyAction) { await settleAction((x ?? revokeKeyAction)({ id: "k" })); }` },
    ],
    invalid: [
      {
        filename,
        options,
        code: `${ACTIONS}async function f() { const res = await createKeyAction({ name: "x" }); }`,
        errors: [{ messageId: "unsettled" }],
        output: `${ACTIONS}${SETTLE.trimEnd()}\nasync function f() { const res = await settleAction(createKeyAction({ name: "x" })); }`,
      },
      {
        // Ya importada: solo envuelve. Y también a través de `??`.
        filename,
        options,
        code: `${ACTIONS}${SETTLE}async function f(x?: typeof revokeKeyAction) { await (x ?? revokeKeyAction)({ id: "k" }); }`,
        errors: [{ messageId: "unsettled" }],
        output: `${ACTIONS}${SETTLE}async function f(x?: typeof revokeKeyAction) { await settleAction((x ?? revokeKeyAction)({ id: "k" })); }`,
      },
      {
        filename,
        options,
        code: `import * as keys from "@/app/(console)/keys/actions";\n${SETTLE}function f() { void keys.revokeKeyAction({ id: "k" }).then(() => null); }`,
        errors: [{ messageId: "unsettled" }],
        output: `import * as keys from "@/app/(console)/keys/actions";\n${SETTLE}function f() { void settleAction(keys.revokeKeyAction({ id: "k" })).then(() => null); }`,
      },
      {
        // La importación va con las demás `@/`, antes de las relativas.
        filename,
        options,
        code: `${ACTIONS}import { local } from "./local";\nasync function f() { await revokeKeyAction({ id: local }); }`,
        errors: [{ messageId: "unsettled" }],
        output: `${ACTIONS}${SETTLE}import { local } from "./local";\nasync function f() { await settleAction(revokeKeyAction({ id: local })); }`,
      },
    ],
  });
});

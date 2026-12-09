import path from "node:path";

import nexusUi from "@nexus/ui/eslint";
import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  nexusUi.configs.recommended,
  // AU-5 (2026-12-08): from the browser a Server Action can reject before it
  // reaches the server; `settleAction` turns that into `{ ok: false }`. The
  // rule lives in `@nexus/ui/eslint`, shared with the operator panel.
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["**/__tests__/**", "**/*.test.{ts,tsx}"],
    rules: { "nexus-ui/settle-server-actions": ["error", { srcDir: path.join(import.meta.dirname, "src") }] },
  },
  // Bug mensaje-del-servidor-en-pantalla (2026-12-09): a failed action's
  // `message` is the API's `detail`, a sentence for developers in English, for
  // logs (`ActionResult`). Some 43 screens showed it to partners. What a
  // screen says comes from `actionErrorText(res, t)` or its own sentence.
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["**/__tests__/**", "**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: "MemberExpression[property.name='message'][object.type='Identifier'][object.name=/^(res|result|gone|failure|answer)$/]",
          message: "A failed action's `message` is the API's detail, for logs: say it with `actionErrorText(res, t)` or the screen's own sentence.",
        },
        {
          selector: "CallExpression[callee.object.name='toast'] > MemberExpression.arguments[property.name='message']",
          message: "A toast never shows an error's `message`: say it with `actionErrorText(res, t)` or the screen's own sentence.",
        },
        {
          selector: "CallExpression[callee.object.name='toast'] > ObjectExpression > Property[key.name='description'] > MemberExpression.value[property.name='message']",
          message: "A toast never shows an error's `message`: say it with `actionErrorText(res, t)` or the screen's own sentence.",
        },
        {
          selector: "CallExpression[callee.name=/^set[A-Z]/] > MemberExpression.arguments[property.name='message']",
          message: "An error's `message` never reaches the screen: say it with `actionErrorText(res, t)` or the screen's own sentence.",
        },
      ],
    },
  },
  // Lo que deja Playwright al correr: el informe HTML trae su propio bundle
  // minificado y son 3 000 avisos que tapan los de verdad. Están en
  // `.gitignore` desde siempre; faltaba decírselo también al linter, y solo
  // se nota cuando alguien corre el e2e antes que el lint.
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    "drizzle/**",
    "e2e/.report/**",
    "test-results/**",
  ]),
]);

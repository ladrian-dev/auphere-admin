import path from "node:path";

import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

/**
 * Bug mensaje-del-servidor-en-pantalla (2026-12-09): a failed action's
 * `message` is the API's `detail`, for logs. The lint stops it reaching a
 * person; `verify.sh lint` runs it over `src`. This pins the rule's shapes
 * against the console's own config.
 */
const ROOT = path.resolve(__dirname, "../../..");
const FILE = path.join(ROOT, "src/components/example/failure.tsx");

async function restricted(code: string): Promise<number> {
  const eslint = new ESLint({ cwd: ROOT });
  const [result] = await eslint.lintText(code, { filePath: FILE });
  return (result?.messages ?? []).filter((m) => m.ruleId === "no-restricted-syntax").length;
}

const HEAD = `
declare const toast: { error: (text: string, opts?: { description?: string }) => void };
declare const res: { ok: false; status: number; message: string };
declare const err: Error;
declare function setError(text: string): void;
declare function actionErrorText(r: unknown, t: unknown): string;
declare const t: unknown;
`;

describe("the console never shows a failed action's message", () => {
  it.each([
    ["a toast", "toast.error(res.message);"],
    ["a toast's description", 'toast.error("x", { description: err.message });'],
    ["an error state", "setError(err.message);"],
    ["any read of a result's message", "const text = res.message;"],
  ])("rejects %s", async (_what, line) => {
    expect(await restricted(`${HEAD}${line}\nexport {};\n`)).toBeGreaterThan(0);
  });

  it("lets the translated sentence through", async () => {
    expect(await restricted(`${HEAD}toast.error(actionErrorText(res, t));\nexport {};\n`)).toBe(0);
  });
});

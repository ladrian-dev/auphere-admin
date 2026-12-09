import path from "node:path";

import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

/**
 * Bug panel-sin-settle-action (2026-12-09): every Server Action the panel
 * calls from the browser goes through `settleAction`, and the lint says so.
 * `verify.sh lint` runs it over `src`; this pins that the rule is on, as an
 * error, and off in the tests (which call actions directly, on purpose).
 */
const ROOT = path.resolve(__dirname, "../..");

async function severity(file: string): Promise<unknown> {
  const config = await new ESLint({ cwd: ROOT }).calculateConfigForFile(path.join(ROOT, file));
  const rule = config?.rules?.["nexus-ui/settle-server-actions"];
  return Array.isArray(rule) ? rule[0] : rule;
}

describe("nexus-ui/settle-server-actions in the panel", () => {
  it("is an error for the panel's code", async () => {
    expect(await severity("src/app/(dashboard)/tenants/new/wizard-form.tsx")).toBe(2);
  });

  it("is off in the tests", async () => {
    expect(await severity("src/app/(dashboard)/tenants/new/__tests__/wizard-form.test.tsx")).toBeUndefined();
  });
});

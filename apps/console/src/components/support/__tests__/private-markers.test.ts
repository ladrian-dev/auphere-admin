import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

/**
 * Spec 087 (3.2, research R11): what paints an end customer's words, phone or
 * name in the partner's console carries `data-private`, so «Capturar esta
 * pantalla» covers it. Read from the source on purpose: a refactor that drops
 * the attribute fails here, before a screenshot leaks a phone.
 */
const SRC = join(__dirname, "..", "..", "..");
const MARKED: [string, string][] = [
  ["components/schedules/run-thread.tsx", "{run.answer}"],
  ["components/schedules/run-thread.tsx", "{run.instruction}"],
  ["components/builder/agent-improvements.tsx", "{ text: item.test.first_message }"],
  ["components/builder/copilot-panel.tsx", "{citation.excerpt}"],
  ["components/clients/access/client-people-card.tsx", "{who}"],
  ["app/(console)/clients/[ref]/layout.tsx", "{client.health.display_phone_number}</span>"],
];

describe("spec 087 — lo privado lleva su marca", () => {
  it.each(MARKED)("%s marca %s", (file, needle) => {
    const source = readFileSync(join(SRC, file), "utf8");
    const at = source.indexOf(needle);
    expect(at, `no encuentro ${needle}`).toBeGreaterThan(-1);
    const tagStart = source.lastIndexOf("<", at);
    expect(source.slice(tagStart, at)).toContain("data-private");
  });
});

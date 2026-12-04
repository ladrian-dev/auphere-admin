import { readFileSync } from "node:fs";
import { join } from "node:path";

import { BANNER, emit } from "./_write.mts";

/**
 * Spec 091 (research D12, T008, R1.4): the app says a business's hours with the
 * console's own formatter, not a second rule. `packages/ui/src/lib/clock.ts` is
 * copied verbatim (comments included) to `src/lib/clock.gen.ts`; `--check`
 * fails the day the source changes and the copy does not.
 *
 * The app does not depend on `@nexus/ui`, so the source must stand alone: an
 * import or a re-export in it would not resolve here, and this fails loudly
 * instead of copying something that cannot build.
 */
const root = join(import.meta.dirname, "..");
const SOURCE = "packages/ui/src/lib/clock.ts";
const source = readFileSync(join(root, "../..", SOURCE), "utf8");

if (/^\s*import[\s{*"']/m.test(source) || /^\s*export\s+(?:\*|\{[^}]*\})\s*from\s/m.test(source)) {
  throw new Error(`${SOURCE}: it imports or re-exports a module; the app copies it verbatim and has no @nexus/ui`);
}

emit(join(root, "src/lib/clock.gen.ts"), `${BANNER}// Source: ${SOURCE} · generator: scripts/gen-clock.mts\n\n${source}`);

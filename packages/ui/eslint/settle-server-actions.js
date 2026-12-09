/**
 * nexus-ui/settle-server-actions — a Server Action called from the browser goes
 * through `settleAction(...)` (AU-5, 2026-12-08; shared with the operator panel
 * on 2026-12-09, bug panel-sin-settle-action).
 *
 * `run()` keeps what fails inside the action, on the server, as `{ ok: false }`.
 * What fails before it gets there (no network, an error page from the edge, a
 * tab from an older deployment) rejects the promise in the browser, and a
 * `setBusy(true) … setBusy(false)` stays busy for good. `settleAction` turns
 * that into `{ ok: false, status: 0 }`, which the caller's `!res.ok` branch
 * already handles.
 *
 * A Server Action is whatever is imported from a module that starts with
 * `"use server"`. Checked: every call of such an import (named, default or
 * through a namespace) in a module that is not itself `"use server"` nor
 * `server-only`. Not checked: an action handed over as a value (`<form
 * action>`, `useActionState`, a prop); whoever receives it and calls it wraps
 * it by hand.
 *
 * The fix wraps the call and adds `import { settleAction } from
 * "@/lib/settle-action"`: each Next app keeps its own `settleAction`, because
 * what a failure looks like is the app's (`docs/console.md`, `docs/admin.md`).
 *
 * Option `srcDir` (required): the absolute path the app's `@/` alias points
 * at, so `@/app/…/actions` can be read to see whether it is `"use server"`.
 * Not in `recommended`: only the Next apps have Server Actions.
 */

import fs from "node:fs";
import path from "node:path";

const CANDIDATES = ["", ".ts", ".tsx", "/index.ts", "/index.tsx"];
const SETTLE = "settleAction";
const SETTLE_IMPORT = `import { ${SETTLE} } from "@/lib/settle-action";`;
const USE_SERVER_RE = /^(?:\s|\/\/[^\n]*\n|\/\*[\s\S]*?\*\/)*["']use server["']/;

/** file → { mtimeMs, server } */
const cache = new Map();

function isServerModule(file) {
  let stat;
  try {
    stat = fs.statSync(file);
  } catch {
    return false;
  }
  if (!stat.isFile()) return false;
  const hit = cache.get(file);
  if (hit && hit.mtimeMs === stat.mtimeMs) return hit.server;
  const server = USE_SERVER_RE.test(fs.readFileSync(file, "utf8"));
  cache.set(file, { mtimeMs: stat.mtimeMs, server });
  return server;
}

/** The `"use server"` module `source` points at, seen from `filename`, or null. */
function serverModule(source, filename, srcDir) {
  let base;
  if (source.startsWith("@/")) base = path.join(srcDir, source.slice(2));
  else if (source.startsWith("./") || source.startsWith("../")) base = path.resolve(path.dirname(filename), source);
  else return null;
  for (const ext of CANDIDATES) {
    if (isServerModule(base + ext)) return base + ext;
  }
  return null;
}

function hasDirective(program, value) {
  for (const stmt of program.body) {
    if (stmt.type !== "ExpressionStatement" || typeof stmt.directive !== "string") break;
    if (stmt.directive === value) return true;
  }
  return false;
}

function isSettled(call) {
  const parent = call.parent;
  return (
    parent?.type === "CallExpression" &&
    parent.callee.type === "Identifier" &&
    parent.callee.name === SETTLE &&
    parent.arguments[0] === call
  );
}

/** @type {import("eslint").Rule.RuleModule} */
const settleServerActions = {
  meta: {
    type: "problem",
    fixable: "code",
    docs: { description: "Call Server Actions from the browser through settleAction()" },
    schema: [
      {
        type: "object",
        properties: { srcDir: { type: "string" } },
        required: ["srcDir"],
        additionalProperties: false,
      },
    ],
    messages: {
      unsettled:
        "Call the Server Action `{{name}}` through settleAction(…): from the browser it can reject before it reaches the server, and the caller's !res.ok branch never runs (AU-5).",
    },
  },
  create(context) {
    const sourceCode = context.sourceCode;
    const filename = context.filename;
    const srcDir = context.options[0]?.srcDir;
    if (!srcDir) throw new Error("nexus-ui/settle-server-actions needs { srcDir }: the folder the app's @/ alias points at");
    return {
      Program(program) {
        if (hasDirective(program, "use server")) return;
        const imports = program.body.filter((s) => s.type === "ImportDeclaration");
        if (imports.some((s) => s.source.value === "server-only")) return;
        const settleImported = imports.some((s) =>
          s.specifiers.some((sp) => sp.local.name === SETTLE && s.importKind !== "type"),
        );
        const report = (call, name) => {
          context.report({
            node: call,
            messageId: "unsettled",
            data: { name },
            fix(fixer) {
              const fixes = [fixer.insertTextBefore(call, `${SETTLE}(`), fixer.insertTextAfter(call, ")")];
              // Every fix carries the import until there is one: ESLint applies one of them in the
              // first pass and the rest, without it, in the next.
              if (!settleImported) {
                // With the other `@/` imports, before the relative ones.
                const absolute = imports.filter((s) => !String(s.source.value).startsWith("."));
                const anchor = absolute[absolute.length - 1] ?? imports[imports.length - 1];
                fixes.push(fixer.insertTextAfter(anchor, `\n${SETTLE_IMPORT}`));
              }
              return fixes;
            },
          });
        };

        for (const decl of imports) {
          if (decl.importKind === "type") continue;
          if (!serverModule(String(decl.source.value), filename, srcDir)) continue;
          for (const spec of decl.specifiers) {
            if (spec.type === "ImportSpecifier" && spec.importKind === "type") continue;
            for (const variable of sourceCode.getDeclaredVariables(spec)) {
              for (const ref of variable.references) {
                const id = ref.identifier;
                if (spec.type === "ImportNamespaceSpecifier") {
                  const member = id.parent;
                  const call = member?.parent;
                  if (member?.type === "MemberExpression" && member.object === id && call?.type === "CallExpression" && call.callee === member && !isSettled(call)) {
                    report(call, `${id.name}.${sourceCode.getText(member.property)}`);
                  }
                  continue;
                }
                // `x(…)`, and also `(injected ?? x)(…)` or `(cond ? x : y)(…)`: the call is the one to settle.
                let callee = id;
                while (
                  (callee.parent?.type === "LogicalExpression" && (callee.parent.left === callee || callee.parent.right === callee)) ||
                  (callee.parent?.type === "ConditionalExpression" && callee.parent.test !== callee)
                ) {
                  callee = callee.parent;
                }
                const call = callee.parent;
                if (call?.type === "CallExpression" && call.callee === callee && !isSettled(call)) report(call, id.name);
              }
            }
          }
        }
      },
    };
  },
};

export default settleServerActions;

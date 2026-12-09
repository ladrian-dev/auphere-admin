import "server-only";

import { createHash } from "node:crypto";

import type { PrincipalResolution } from "./principal-access";

/**
 * Who a page was drawn for, as `TabGuard` compares it between tabs (AU-5):
 * the kind of person, the user and the membership — a partner owner who is
 * also a client person is two accounts. Hashed, so `localStorage` holds no id
 * and no address; it only needs to tell two accounts apart.
 */
export function tabAccount(resolution: PrincipalResolution): string {
  const raw =
    resolution.kind === "ok"
      ? `${resolution.principal.kind}:${resolution.principal.userId}:${resolution.principal.membershipId}`
      : resolution.kind;
  return createHash("sha256").update(raw).digest("base64url").slice(0, 22);
}

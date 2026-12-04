/**
 * Spec 088 (T072): every closed code of contracts/admin-api.md has the
 * operator's words, and the panel's proposed reference is the API's.
 */
import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { BackendError } from "@/lib/backend";
import { toCodedFailure } from "@/lib/action-result";

import {
  PARTNER_MOVE_ERRORS,
  assignRefusalText,
  blockerText,
  closedParts,
  isTransient,
  moveWords,
  partnerLabels,
  refusalBlockers,
  refusalText,
  repairText,
  slugifyRef,
} from "../partner-move";

const CODES = [
  "partner_required",
  "move_requires_preview",
  "use_move",
  "ref_taken",
  "destination_full",
  "destination_inactive",
  "client_archived",
  "destination_legacy_billing",
  "workflow_packs",
  "membership_from_partner_wallet",
  "same_partner",
  "no_partner",
  "invalid_ref",
  "preview_stale",
  "move_blocked",
  "payment_partner_changed",
  "forbidden",
  "repair_requires_move",
  "other_partner_bag",
  "other_partner_client_access",
  "other_partner_people",
  "client_busy",
  "fx_unavailable",
] as const;

describe("the words of a partner move (spec 088)", () => {
  it.each(CODES)("%s has a sentence, never the bare code", (code) => {
    const words = PARTNER_MOVE_ERRORS[code];
    expect(words).toBeTruthy();
    expect(words).not.toContain(code);
    expect(words).toMatch(/\.$/);
  });

  it("names the partners when it knows them", () => {
    const words = moveWords({ from: "Lumen Partners", to: "orilla" });
    expect(words.destination_full).toContain("orilla");
    expect(words.workflow_packs).toContain("Lumen Partners");
  });

  it("an unknown blocker or repair still gets a sentence, not its code", () => {
    expect(blockerText("something_new")).not.toContain("something_new");
    expect(repairText("something_new")).not.toContain("something_new");
  });

  it("a coded refusal of the API comes out in words", () => {
    const e = new BackendError(409, "/admin/tenants/t1/billing", { detail: { code: "partner_required" } });
    expect(toCodedFailure(e, PARTNER_MOVE_ERRORS)).toEqual({
      ok: false,
      error: PARTNER_MOVE_ERRORS.partner_required,
      code: "partner_required",
    });
  });
});

describe("slugifyRef mirrors the API's slugify_ref", () => {
  it.each([
    ["Barbería Faro", "barberia-faro"],
    ["Panadería Brisa", "panaderia-brisa"],
    ["  ¡Spa & Lirio!  ", "spa-lirio"],
    ["Ñandú Café", "nandu-cafe"],
    ["!!!", "cliente"],
    ["", "cliente"],
  ])("%s → %s", (name, ref) => {
    expect(slugifyRef(name)).toBe(ref);
  });

  it("is never longer than 60 and never ends in a dash", () => {
    const ref = slugifyRef(`${"a".repeat(59)} b`);
    expect(ref.length).toBeLessThanOrEqual(60);
    expect(ref.endsWith("-")).toBe(false);
  });
});

describe("partnerLabels tells apart partners whose names differ only in case (spec 088, UI audit)", () => {
  // Invented ids: the label carries the first 8 characters.
  const ID1 = "1a2b3c4d-1111-4111-8111-111111111111";
  const ID2 = "5e6f7a8b-2222-4222-8222-222222222222";
  const ID3 = "9c0d1e2f-3333-4333-8333-333333333333";
  const ID4 = "3a4b5c6d-4444-4444-8444-444444444444";
  const p = (id: string, name: string) => ({ id, name });

  it("names that differ are said as they are", () => {
    const labels = partnerLabels([p(ID1, "Lumen Partners"), p(ID2, "Orilla")]);
    expect(labels.get(ID1)).toBe("Lumen Partners");
    expect(labels.get(ID2)).toBe("Orilla");
  });

  it("names equal but for case or surrounding spaces carry the start of their id, «name · 1a2b3c4d»", () => {
    const labels = partnerLabels([p(ID1, "Orilla"), p(ID2, "orilla"), p(ID3, " ORILLA "), p(ID4, "Orilla - DEMO")]);
    expect(labels.get(ID1)).toBe("Orilla · 1a2b3c4d");
    expect(labels.get(ID2)).toBe("orilla · 5e6f7a8b");
    expect(labels.get(ID3)).toBe("ORILLA · 9c0d1e2f");
    // The rule is literal: a suffix already tells it apart.
    expect(labels.get(ID4)).toBe("Orilla - DEMO");
  });
});

describe("the refusals of the review (spec 088): a repair that is a move, and what passes", () => {
  it("the passing ones say to try again, never the generic text", () => {
    expect(PARTNER_MOVE_ERRORS.client_busy).toBe("El cliente está en otra operación. Vuelve a intentarlo en unos segundos.");
    expect(PARTNER_MOVE_ERRORS.fx_unavailable).toBe("No hay tipo de cambio ahora mismo. Vuelve a intentarlo más tarde.");
    expect(isTransient("client_busy")).toBe(true);
    expect(isTransient("fx_unavailable")).toBe(true);
    expect(isTransient("same_partner")).toBe(false);
    expect(isTransient(undefined)).toBe(false);
  });

  it("repair_requires_move says it is done with the move, then each reason it brings, in order", () => {
    const text = refusalText("repair_requires_move", ["other_partner_bag", "other_partner_people"]);
    expect(text.startsWith(PARTNER_MOVE_ERRORS.repair_requires_move)).toBe(true);
    expect(PARTNER_MOVE_ERRORS.repair_requires_move).toMatch(/traslado/);
    expect(text).toBe(
      [
        PARTNER_MOVE_ERRORS.repair_requires_move,
        PARTNER_MOVE_ERRORS.other_partner_bag,
        PARTNER_MOVE_ERRORS.other_partner_people,
      ].join(" "),
    );
    expect(text).not.toContain(PARTNER_MOVE_ERRORS.other_partner_client_access);
  });

  it("only repair_requires_move takes its reasons: a move_blocked notice is followed by a fresh preview", () => {
    expect(refusalText("move_blocked", ["destination_full"])).toBe(PARTNER_MOVE_ERRORS.move_blocked);
    expect(refusalText("client_busy")).toBe(PARTNER_MOVE_ERRORS.client_busy);
  });

  it("reads the reasons of the API's body, and nothing from anything else", () => {
    const body = { detail: { code: "repair_requires_move", blockers: [{ code: "other_partner_bag" }, { code: 7 }, null] } };
    expect(refusalBlockers(body)).toEqual(["other_partner_bag"]);
    expect(refusalBlockers({ detail: "repair_requires_move" })).toEqual([]);
    expect(refusalBlockers({ detail: { code: "x", blockers: "no" } })).toEqual([]);
    expect(refusalBlockers(null)).toEqual([]);
  });
});

describe("closedParts says what was closed, as the move's notice does", () => {
  it("in the singular and the plural, leaving out what is zero", () => {
    expect(closedParts({ api_keys: 1, machines: 2, signup_links: 0 })).toEqual([
      "1 clave de API revocada",
      "2 máquinas desenlazadas",
    ]);
    expect(closedParts({ api_keys: 2, machines: 1, signup_links: 1 })).toEqual([
      "2 claves de API revocadas",
      "1 máquina desenlazada",
      "1 enlace de alta revocado",
    ]);
    expect(closedParts({ api_keys: 0, machines: 0, signup_links: 3 })).toEqual(["3 enlaces de alta revocados"]);
  });

  it("says the client's people too, when it is given them", () => {
    expect(closedParts({ people: 2, invitations: 1, phones: 1 })).toEqual([
      "2 personas sin acceso",
      "1 invitación anulada",
      "1 teléfono cerrado",
    ]);
  });

  it("nothing closed is nothing to say", () => {
    expect(closedParts({ api_keys: 0, machines: 0, signup_links: 0 })).toEqual([]);
    expect(closedParts({})).toEqual([]);
  });
});

describe("assignRefusalText: assigning or repairing a partner is not a move (spec 088)", () => {
  it("a move_blocked answer says only its reasons, never that nothing was moved", () => {
    const text = assignRefusalText("move_blocked", ["ref_taken", "destination_full"], { to: "Orilla" });
    expect(text).toBe(
      [moveWords({ to: "Orilla" }).ref_taken, moveWords({ to: "Orilla" }).destination_full].join(" "),
    );
    expect(text).not.toContain(PARTNER_MOVE_ERRORS.move_blocked);
  });

  it("without reasons it still says something of its own", () => {
    const text = assignRefusalText("move_blocked", []);
    expect(text).toBeTruthy();
    expect(text).not.toContain(PARTNER_MOVE_ERRORS.move_blocked);
  });

  it("any other code is said as refusalText says it", () => {
    expect(assignRefusalText("partner_required")).toBe(PARTNER_MOVE_ERRORS.partner_required);
    expect(assignRefusalText("repair_requires_move", ["other_partner_bag"])).toBe(
      refusalText("repair_requires_move", ["other_partner_bag"]),
    );
  });
});

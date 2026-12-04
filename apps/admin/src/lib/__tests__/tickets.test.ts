import { describe, expect, it } from "vitest";

import {
  contextRows,
  inboxFilters,
  inboxHref,
  initials,
  isTicketRef,
  slaCell,
  slaLine,
  span,
  statusWord,
  usd,
} from "../tickets";

/** Spec 087 — the words and formats the panel's tickets share. */

const NOW = Date.parse("2026-12-01T10:00:00Z");

describe("span", () => {
  it.each([
    [30_000, "1 min"],
    [18 * 60_000, "18 min"],
    [110 * 60_000, "1 h 50 min"],
    [2 * 3_600_000, "2 h"],
    [12 * 3_600_000 + 5 * 60_000, "12 h"],
    [28 * 3_600_000, "1 d 4 h"],
    [48 * 3_600_000, "2 d"],
  ])("%i ms → %s", (ms, text) => expect(span(ms)).toBe(text));
});

describe("slaCell (7.5)", () => {
  const at = (ms: number) => new Date(NOW + ms).toISOString();
  it("the time left, overdue, paused, the due date or a dash", () => {
    expect(slaCell({ sla: { state: "running", due_at: at(18 * 60_000) }, due_on: null }, NOW).text).toBe("Vence en 18 min");
    expect(slaCell({ sla: { state: "overdue", due_at: at(-2 * 3_600_000) }, due_on: null }, NOW)).toMatchObject({ text: "Vencido 2 h", tone: "danger" });
    expect(slaCell({ sla: { state: "paused", due_at: null }, due_on: null }, NOW).text).toBe("En pausa");
    expect(slaCell({ sla: { state: "none", due_at: null }, due_on: "2026-12-15" }, NOW).text).toBe("15 dic");
    expect(slaCell({ sla: { state: "none", due_at: null }, due_on: null }, NOW).text).toBe("—");
  });

  it("the properties line: the first answer once given", () => {
    const base = { sla: { state: "none" as const, due_at: null }, due_on: null, kind: "bug" as const, opened_at: "2026-11-30T09:12:00Z" };
    expect(slaLine({ ...base, first_response_at: "2026-11-30T09:51:00Z" }, NOW)).toBe("1.ª respuesta en 39 min");
    expect(slaLine({ ...base, kind: "idea", first_response_at: null }, NOW)).toBe("Sin reloj (ideas y tareas)");
  });
});

describe("words (5.1, 5.2)", () => {
  it("the team's words, feminine for ideas", () => {
    expect(["new", "in_progress", "blocked", "waiting_on_partner", "resolved", "closed"].map((s) => statusWord("bug", s))).toEqual([
      "Nuevo",
      "En curso",
      "Bloqueado",
      "Esperando al partner",
      "Resuelto",
      "Cerrado",
    ]);
    expect(["new", "under_review", "planned", "shipped", "declined", "closed"].map((s) => statusWord("idea", s))).toEqual([
      "Nueva",
      "En valoración",
      "Planificada",
      "Disponible",
      "Descartada",
      "Cerrada",
    ]);
  });

  it("initials and money", () => {
    expect(initials("Laura Martín")).toBe("LM");
    expect(initials("Diego")).toBe("D");
    expect(usd(9640)).toBe("96,40 USD");
    expect(usd(null)).toBe("—");
  });
});

describe("the inbox's address", () => {
  it("keeps only what the API accepts (it answers 422 to the rest)", () => {
    expect(
      inboxFilters({
        view: "mine",
        kind: "spam",
        partner_id: "not-a-uuid",
        priority: "urgent",
        assignee: "../x",
        label: " WhatsApp ",
        q: "  AU-13 ",
        status: "open",
      }),
    ).toEqual({ view: "mine", priority: "urgent", label: "whatsapp", q: "AU-13" });
    expect(inboxFilters({ assignee: "none" })).toEqual({ assignee: "none" });
  });

  it("builds links in one order, without the default view", () => {
    expect(inboxHref({ view: "open", q: "x" })).toBe("/tickets?q=x");
    expect(inboxHref({ priority: "high" }, { view: "waiting" })).toBe("/tickets?view=waiting&priority=high");
    expect(inboxHref({ kind: "bug", view: "mine" }, { view: undefined, kind: "idea" })).toBe("/tickets?kind=idea");
  });

  it("a ticket ref is AU-n and nothing else", () => {
    expect(isTicketRef("AU-134")).toBe(true);
    for (const bad of ["AU-", "au-1", "AU-1/notes", "../AU-1", "AU-1 ", 134]) expect(isTicketRef(bad)).toBe(false);
  });
});

describe("contextRows (8.9)", () => {
  it("every value is text, known keys first with their names", () => {
    expect(contextRows({ zeta: { a: 1 }, role: "owner", path: "/clients", failed_request_ids: ["a", "b"], empty: "" })).toEqual([
      { key: "path", label: "Página", text: "/clients" },
      { key: "role", label: "Rol", text: "owner" },
      { key: "failed_request_ids", label: "Peticiones fallidas", text: "a, b" },
      { key: "zeta", label: "zeta", text: '{"a":1}' },
    ]);
  });
});

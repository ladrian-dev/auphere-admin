import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({ revalidatePath: vi.fn() }));

const h = vi.hoisted(() => ({
  patchTicket: vi.fn(),
  replyTicket: vi.fn(),
  addTicketNote: vi.fn(),
  createTicket: vi.fn(),
}));
vi.mock("@/lib/session", () => ({
  requireOperator: vi.fn(async () => ({ id: "33333333-3333-4333-8333-333333333333", role: "admin", access: "ok" })),
}));
vi.mock("@/lib/backend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/backend")>();
  return { ...actual, backend: h };
});

const { BackendError } = await import("@/lib/backend");
const { addTicketNoteAction, createTicketAction, patchTicketAction, replyTicketAction } = await import("../actions");

/**
 * Spec 087 (T037) — the panel's ticket actions. Every call runs with the
 * service token, so a ref or an id is checked before it becomes part of a
 * backend path, and only the fields of the contract travel.
 */

const UPLOAD = "66666666-6666-4666-8666-666666666666";

beforeEach(() => {
  for (const fn of Object.values(h)) fn.mockReset();
  h.patchTicket.mockResolvedValue({});
  h.replyTicket.mockResolvedValue({});
  h.addTicketNote.mockResolvedValue({});
  h.createTicket.mockResolvedValue({ ticket_ref: "AU-140" });
});

describe("a ref that is not AU-n never reaches a path", () => {
  it.each(["../partners/x", "AU-1/notes", "au-1", "", "AU-"])("%s", async (ref) => {
    expect((await patchTicketAction(ref, { status: "resolved" })).ok).toBe(false);
    expect((await replyTicketAction(ref, "hola", [])).ok).toBe(false);
    expect((await addTicketNoteAction(ref, "nota")).ok).toBe(false);
    expect(h.patchTicket).not.toHaveBeenCalled();
    expect(h.replyTicket).not.toHaveBeenCalled();
    expect(h.addTicketNote).not.toHaveBeenCalled();
  });
});

describe("patchTicketAction", () => {
  it("forwards only the contract's fields, with the operator", async () => {
    const r = await patchTicketAction("AU-134", { status: "resolved", priority: "high", evil: "x" } as never);
    expect(r).toEqual({ ok: true, data: null });
    expect(h.patchTicket).toHaveBeenCalledWith("AU-134", { status: "resolved", priority: "high" }, "33333333-3333-4333-8333-333333333333");
  });

  it("refuses an assignee that is not a uuid, a hide, and a link that is not https", async () => {
    expect((await patchTicketAction("AU-1", { assignee_operator_id: "../x" })).ok).toBe(false);
    expect((await patchTicketAction("AU-1", { partner_visible: false as never })).ok).toBe(false);
    expect((await patchTicketAction("AU-1", { shipped_url: "javascript:alert(1)" })).ok).toBe(false);
    expect(h.patchTicket).not.toHaveBeenCalled();
    expect((await patchTicketAction("AU-1", { assignee_operator_id: null })).ok).toBe(true);
  });

  it("says a refused move in words", async () => {
    h.patchTicket.mockRejectedValue(new BackendError(409, "u", { detail: "invalid transition: bug:closed->new" }));
    const r = await patchTicketAction("AU-1", { status: "new" });
    expect(r).toEqual({ ok: false, error: "Ese cambio no se puede hacer desde el estado actual." });
  });
});

describe("replyTicketAction and addTicketNoteAction", () => {
  it("send the text and the images", async () => {
    await replyTicketAction("AU-134", "  Hola, Marta  ", [UPLOAD]);
    expect(h.replyTicket).toHaveBeenCalledWith("AU-134", "Hola, Marta", [UPLOAD], "33333333-3333-4333-8333-333333333333");
    await addTicketNoteAction("AU-134", "Se lo paso a Diego");
    expect(h.addTicketNote).toHaveBeenCalledWith("AU-134", "Se lo paso a Diego", "33333333-3333-4333-8333-333333333333");
  });

  it("refuse an empty text, a bad image id or more than five images", async () => {
    expect((await replyTicketAction("AU-1", "   ", [])).ok).toBe(false);
    expect((await replyTicketAction("AU-1", "hola", ["../x"])).ok).toBe(false);
    expect((await replyTicketAction("AU-1", "hola", Array(6).fill(UPLOAD))).ok).toBe(false);
    expect((await addTicketNoteAction("AU-1", " ")).ok).toBe(false);
    expect(h.replyTicket).not.toHaveBeenCalled();
    expect(h.addTicketNote).not.toHaveBeenCalled();
  });

  it("a reply to a hidden ticket says why", async () => {
    h.replyTicket.mockRejectedValue(new BackendError(409, "u", { detail: "ticket_hidden" }));
    expect(await replyTicketAction("AU-1", "hola", [])).toEqual({ ok: false, error: "El partner no ve este ticket: no se le puede responder." });
  });
});

describe("createTicketAction", () => {
  it("creates and answers the new ref", async () => {
    const r = await createTicketAction({ kind: "task", title: "Rotar la clave", body: "Hoy", partner_visible: false });
    expect(r).toEqual({ ok: true, data: { ticket_ref: "AU-140" } });
  });

  it("never shows a ticket without a partner, nor takes a bad partner id", async () => {
    expect((await createTicketAction({ kind: "task", title: "T", body: "B", partner_visible: true })).ok).toBe(false);
    expect((await createTicketAction({ kind: "bug", title: "T", body: "B", partner_id: "x", partner_visible: false })).ok).toBe(false);
    expect((await createTicketAction({ kind: "nope" as never, title: "T", body: "B", partner_visible: false })).ok).toBe(false);
    expect(h.createTicket).not.toHaveBeenCalled();
  });
});

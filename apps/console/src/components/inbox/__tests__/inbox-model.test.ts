import { describe, expect, it } from "vitest";

import { checkAttachment, composerMode, dayLabel, initialsOf, sendErrorOf, waitingFor, withDaySeparators } from "../inbox-model";
import { ME, NOW, detail, message } from "./fixtures";

/** Spec 030: the decisions the Inbox must not get wrong, without rendering. */
describe("composerMode", () => {
  it("offers what is possible, never a box that cannot send", () => {
    expect(composerMode(detail({ state: "resolved" }))).toEqual({ kind: "resolved" });
    expect(composerMode(detail({ state: "waiting", waiting_reason: "Pide un reembolso" }))).toEqual({
      kind: "waiting",
      reason: "Pide un reembolso",
      code: null,
    });
    // Spec 056 (7.1): the column's code travels with it, so the composer reads the table first.
    expect(composerMode(detail({ state: "waiting", waiting_reason: "agent_unpublished", waiting_code: "agent_unpublished" }))).toMatchObject({
      code: "agent_unpublished",
    });
    expect(composerMode(detail({ state: "agent" }))).toEqual({ kind: "agent" });
    expect(composerMode(detail({ state: "person", assignee: { kind: "member", name: "Luis", is_me: false } }))).toEqual({
      kind: "other",
      name: "Luis",
    });
    expect(composerMode(detail({ state: "person", assignee: ME }))).toEqual({ kind: "mine", blocked: null });
  });

  it("says when the agent can no longer answer", () => {
    expect(composerMode(detail({ state: "agent", window: { open: false, closes_at: null } }))).toEqual({
      kind: "agent",
      windowClosed: true,
    });
  });

  it("Instagram or Messenger with Human Agent: after 24 h the agent cannot, a person can until the end (049, 7.3)", () => {
    const until = "2026-11-27T10:00:00Z";
    expect(
      composerMode(detail({ state: "agent", channel: { kind: "instagram", connected: true }, window: { open: true, closes_at: until, agent_open: false } })),
    ).toEqual({ kind: "agent", personUntil: until });
    expect(
      composerMode(detail({ state: "agent", channel: { kind: "instagram", connected: true }, window: { open: true, closes_at: until, agent_open: true } })),
    ).toEqual({ kind: "agent" });
  });

  it("says why WhatsApp would refuse a send", () => {
    expect(composerMode(detail({ state: "person", assignee: ME, window: { open: false, closes_at: null } }))).toEqual({
      kind: "mine",
      blocked: "window_closed",
    });
    expect(
      composerMode(detail({ state: "person", assignee: ME, channel: { kind: "whatsapp", connected: false } })),
    ).toEqual({ kind: "mine", blocked: "channel_disconnected" });
  });

  it("maps the API's send codes and nothing else", () => {
    expect(sendErrorOf("window_closed")).toBe("window_closed");
    expect(sendErrorOf("not_assigned_to_you")).toBe("not_assigned_to_you");
    expect(sendErrorOf("something_new")).toBe("generic");
    expect(sendErrorOf(null)).toBe("generic");
  });
});

describe("checkAttachment (R10.3)", () => {
  const MB = 1024 * 1024;
  it("takes JPEG/PNG up to 5 MB and PDF up to 16 MB", () => {
    expect(checkAttachment({ type: "image/jpeg", size: 5 * MB })).toEqual({ ok: true });
    expect(checkAttachment({ type: "image/png", size: 5 * MB + 1 })).toEqual({ ok: false, reason: "size", maxMb: 5 });
    expect(checkAttachment({ type: "application/pdf", size: 16 * MB })).toEqual({ ok: true });
    expect(checkAttachment({ type: "application/pdf", size: 16 * MB + 1 })).toEqual({ ok: false, reason: "size", maxMb: 16 });
  });
  it("refuses anything else by type", () => {
    expect(checkAttachment({ type: "image/gif", size: 10 })).toEqual({ ok: false, reason: "type" });
    expect(checkAttachment({ type: "", size: 10 })).toEqual({ ok: false, reason: "type" });
  });
});

describe("days and people", () => {
  // Spec 091: the business's zone (here Madrid's), never the process's.
  const zone = { timeZone: "Europe/Madrid" };

  it("reads today, yesterday and a date", () => {
    expect(dayLabel("2026-10-08T09:00:00Z", NOW, "es", zone).kind).toBe("today");
    expect(dayLabel("2026-10-07T09:00:00Z", NOW, "es", zone).kind).toBe("yesterday");
    const d = dayLabel("2026-09-20T09:00:00Z", NOW, "es", zone);
    expect(d).toEqual({ kind: "date", text: "20 de septiembre" });
    expect(dayLabel("2025-09-20T09:00:00Z", NOW, "es", zone)).toEqual({ kind: "date", text: "20 de septiembre de 2025" });
  });

  it("puts a separator wherever the day changes", () => {
    const rows = withDaySeparators(
      [
        message({ id: "a", at: "2026-10-07T10:00:00Z" }),
        message({ id: "b", at: "2026-10-07T11:00:00Z" }),
        message({ id: "c", at: "2026-10-08T09:00:00Z" }),
      ],
      zone,
    );
    expect(rows.map((r) => r.kind)).toEqual(["day", "item", "item", "day", "item"]);
  });

  it("makes initials from names, not from phone numbers", () => {
    expect(initialsOf("Ana Torres")).toBe("AT");
    expect(initialsOf("ana")).toBe("A");
    expect(initialsOf("+54 9 11")).toBe("·");
    expect(initialsOf(null)).toBe("·");
  });
});

/** Spec 045 (R3.1): how long a conversation has waited for a person, as the row says it. */
describe("waitingFor", () => {
  const ago = (ms: number) => new Date(NOW.getTime() - ms).toISOString();
  const MIN = 60_000;

  it("counts minutes, then hours, then days — whole ones, never rounded up", () => {
    expect(waitingFor(ago(12 * MIN), NOW)).toEqual({ unit: "min", n: 12 });
    expect(waitingFor(ago(59 * MIN + 59_000), NOW)).toEqual({ unit: "min", n: 59 });
    expect(waitingFor(ago(60 * MIN), NOW)).toEqual({ unit: "h", n: 1 });
    expect(waitingFor(ago(3 * 60 * MIN + 20 * MIN), NOW)).toEqual({ unit: "h", n: 3 });
    expect(waitingFor(ago(24 * 60 * MIN), NOW)).toEqual({ unit: "d", n: 1 });
    expect(waitingFor(ago(3 * 24 * 60 * MIN), NOW)).toEqual({ unit: "d", n: 3 });
  });

  it("under a minute —or a clock a little ahead— is «just now», never a negative wait", () => {
    expect(waitingFor(ago(30_000), NOW)).toEqual({ unit: "now", n: 0 });
    expect(waitingFor(ago(-90_000), NOW)).toEqual({ unit: "now", n: 0 });
  });

  it("a date it cannot read says nothing", () => {
    expect(waitingFor("not-a-date", NOW)).toBeNull();
  });
});

import { render, screen, within } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ZoneNote } from "@nexus/ui";

import { timeLabel as auditTime, dayLabel as auditDay } from "@/components/audit/audit-model";
import { improvementWeek } from "@/components/builder/agent-improvements";
import { AgentPerformancePanel } from "@/components/builder/agent-performance";
import { shiftsText } from "@/components/business/sections/hours-model";
import { partnerMonthLabel } from "@/components/clients/v2/client-v2-model";
import { conversation, detail, message, page } from "@/components/inbox/__tests__/fixtures";
import { InboxViewRef, renderInbox, resetActions } from "@/components/inbox/__tests__/view-harness";
import { ConversationRow } from "@/components/inbox/conversation-row";
import { clock, dayLabel, listTime, untilLabel, withDaySeparators } from "@/components/inbox/inbox-model";
import { InboxZoneProvider } from "@/components/inbox/inbox-zone";
import { Thread } from "@/components/inbox/thread";
import { runsOutDate } from "@/components/lite/lite-model";
import { momentText } from "@/components/metrics/metrics-model";
import { BudgetBar } from "@/components/playground/budget-bar";
import { todayIn } from "@/components/business/sections/special-dates-section";
import { LocaleProvider } from "@/i18n/client";

vi.mock("@/app/(console)/inbox/actions", async () => (await import("@/components/inbox/__tests__/view-harness")).a);
vi.mock("@/components/inbox/reload", () => ({ reloadPage: vi.fn() }));
InboxViewRef.current = (await import("@/components/inbox/inbox-view")).InboxView;

/**
 * Spec 091, T049 (requisitos 6.1–6.5): the screens count the business's day and
 * say its hours in its format, whatever zone the browser (or the server) is in.
 *
 * The clock: 01:30 UTC on 4 December, 9:30 p. m. of the 3rd in Caracas and
 * 02:30 of the 4th in Madrid. Every instant below falls on a different day, or a
 * different hour, depending on the zone that reads it.
 */
const NOW = new Date("2026-12-04T01:30:00Z");
const CARACAS = { timeZone: "America/Caracas", clock: "12h" as const };
const MADRID_24 = { timeZone: "Europe/Madrid", clock: "24h" as const };
/** 9:15 p. m. of the 3rd in Caracas; the 4th in UTC and in Madrid. */
const AT_NIGHT = "2026-12-04T01:15:00Z";

const original = process.env.TZ;

/** Puts the process back as it came: an unset TZ stays unset (not the string «undefined»). */
function restoreZone() {
  if (original === undefined) delete process.env.TZ;
  else process.env.TZ = original;
}

/** Runs the block with the process (the «browser», or the server) in `zone`. */
function inZone(zone: string) {
  beforeEach(() => {
    process.env.TZ = zone;
    // The switch must take: otherwise a parity test is green for nothing.
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(zone);
  });
  afterEach(restoreZone);
}

function withLocale(node: React.ReactNode, locale: "es" | "en" = "es") {
  return <LocaleProvider locale={locale}>{node}</LocaleProvider>;
}

describe.each(["Europe/Madrid", "UTC"])("091 screens, with the browser in %s", (browser) => {
  inZone(browser);

  describe("inbox-model, in the business's zone and format (6.2)", () => {
    it("clock: the hour of Caracas, in 12 h; 24 h where the business says so", () => {
      expect(clock(AT_NIGHT, "es", CARACAS)).toBe("9:15 p. m.");
      expect(clock(AT_NIGHT, "en", CARACAS)).toBe("9:15 PM");
      expect(clock(AT_NIGHT, "es", MADRID_24)).toBe("02:15");
    });

    it("dayLabel: the day is Caracas's, not the browser's", () => {
      // 7 p. m. of the 3rd in Caracas: today there; in UTC it was yesterday.
      expect(dayLabel("2026-12-03T23:00:00Z", NOW, "es", CARACAS)).toEqual({ kind: "today" });
      // 10 p. m. of the 2nd in Caracas: yesterday there.
      expect(dayLabel("2026-12-03T02:00:00Z", NOW, "es", CARACAS)).toEqual({ kind: "yesterday" });
      // 11:30 p. m. of the 1st in Caracas (the 2nd in UTC and in Madrid).
      expect(dayLabel("2026-12-02T03:30:00Z", NOW, "es", CARACAS)).toEqual({ kind: "date", text: "1 de diciembre" });
    });

    it("listTime: today's hour in the business's format", () => {
      expect(listTime(AT_NIGHT, NOW, "es", CARACAS)).toEqual({ kind: "time", text: "9:15 p. m." });
      expect(listTime("2026-12-03T02:00:00Z", NOW, "es", CARACAS)).toEqual({ kind: "yesterday" });
    });

    it("untilLabel: the day and hour of Caracas", () => {
      expect(untilLabel("2026-12-05T02:00:00Z", "es", CARACAS)).toBe("viernes, 4 de diciembre, 10:00 p. m.");
    });

    it("withDaySeparators: one day in Caracas is one separator; its midnight, two", () => {
      const sameDay = withDaySeparators(
        [message({ id: "a", at: "2026-12-03T22:30:00Z" }), message({ id: "b", at: AT_NIGHT })],
        CARACAS,
      );
      expect(sameDay.filter((r) => r.kind === "day")).toHaveLength(1);
      const acrossMidnight = withDaySeparators(
        [message({ id: "c", at: "2026-12-04T03:50:00Z" }), message({ id: "d", at: "2026-12-04T04:10:00Z" })],
        CARACAS,
      );
      expect(acrossMidnight.filter((r) => r.kind === "day")).toHaveLength(2);
    });

    it("without a zone it does not guess one: UTC, and the screen says so (6.5)", () => {
      expect(clock(AT_NIGHT, "es", { timeZone: null })).toBe("01:15");
      expect(clock(AT_NIGHT, "es", { timeZone: "" })).toBe("01:15");
      expect(dayLabel("2026-12-03T23:00:00Z", NOW, "es", { timeZone: null })).toEqual({ kind: "yesterday" });
    });
  });

  describe("the Inbox paints Caracas, and says it (6.2, 6.3, 6.5)", () => {
    beforeEach(resetActions);

    it("the list and the thread say the hour of Caracas", () => {
      render(
        withLocale(
          <InboxZoneProvider zone={CARACAS}>
            <ConversationRow conversation={conversation({ last_message: { ...conversation().last_message!, at: AT_NIGHT } })} selected={false} onOpen={() => {}} now={NOW} />
            <Thread items={[message({ id: "x", at: AT_NIGHT })]} hasOlder={false} loadingOlder={false} contactInitials="AT" now={NOW} onOlder={() => {}} />
          </InboxZoneProvider>,
        ),
      );
      expect(screen.getAllByText("9:15 p. m.").length).toBeGreaterThanOrEqual(2);
      expect(within(screen.getByRole("log")).getByText("Hoy")).toBeInTheDocument();
    });

    it("with the business in Caracas, the header says «Hora de Caracas»", () => {
      renderInbox({ business: { timezone: "America/Caracas", clock: "12h" } });
      expect(screen.getByText("Hora de Caracas")).toBeInTheDocument();
    });

    it("without the business's zone, the Inbox says it does not know it", () => {
      renderInbox({ business: null, page: page([conversation({ last_message: { ...conversation().last_message!, at: AT_NIGHT } })]) });
      expect(screen.getByText("No sabemos la zona del negocio: horas en UTC")).toBeInTheDocument();
      expect(screen.queryByText(/Hora de/)).not.toBeInTheDocument();
    });

    it("an open conversation's thread uses the zone too", () => {
      renderInbox({
        business: { timezone: "America/Caracas", clock: "12h" },
        selectedId: detail().id,
        open: { detail: detail({ contact: { ...detail().contact, first_message_at: "2026-12-02T03:30:00Z" } }), thread: { items: [message({ at: AT_NIGHT })], next_before: null } },
      });
      expect(screen.getAllByText(/9:15 p\. m\./).length).toBeGreaterThanOrEqual(1);
    });
  });

  describe("ZoneNote (6.3, 6.4)", () => {
    it("says the zone only when it is not the browser's", () => {
      const { unmount } = render(<ZoneNote timeZone="America/Caracas" language="es" />);
      expect(screen.getByText("Hora de Caracas")).toBeInTheDocument();
      unmount();
      render(<ZoneNote timeZone={browser} language="es" />);
      expect(screen.queryByText(/^Hora/)).not.toBeInTheDocument();
    });

    it("the server does not paint it: no first paint that is then corrected", () => {
      expect(renderToString(<ZoneNote timeZone="America/Caracas" language="es" />)).toBe("");
    });

    it("an unknown zone is said everywhere, also on the server", () => {
      expect(renderToString(<ZoneNote timeZone={null} language="es" />)).toContain("No sabemos la zona del negocio: horas en UTC");
      expect(renderToString(<ZoneNote timeZone={null} language="en" />)).toContain("Business time zone unknown: times in UTC");
    });
  });

  describe("the rest of the screens (6.1, 6.2)", () => {
    it("the audit of a client: its hour and its day, in its format", () => {
      expect(auditTime(AT_NIGHT, "America/Caracas", "es", "12h")).toBe("9:15 p. m.");
      expect(auditDay(AT_NIGHT, NOW, "America/Caracas", "es", { today: "hoy", yesterday: "ayer" })).toBe("hoy");
    });

    it("metrics: when the report was made, in the client's zone and format", () => {
      expect(momentText(AT_NIGHT, "America/Caracas", "es", "12h")).toBe("3 dic 2026, 9:15 p. m.");
      expect(momentText(AT_NIGHT, "Europe/Madrid", "es", "24h")).toBe("4 dic 2026, 02:15");
    });

    it("lite: «runs out on» names the month only when it is not the business's", () => {
      // Still the 3rd of December in Caracas: the 15th is this month.
      expect(runsOutDate("2026-12-15", "es", NOW, "America/Caracas")).toBe("martes 15");
      // On the 30th of November in Caracas (1 December in UTC), the 15th of December is next month.
      expect(runsOutDate("2026-12-15", "es", new Date("2026-12-01T02:00:00Z"), "America/Caracas")).toBe("martes, 15 de diciembre");
    });

    it("agent performance: each conversation starts at the business's hour, and the list says whose", () => {
      const item = {
        id: "00000000-0000-4000-8000-00000000c001",
        started_at: AT_NIGHT,
        last_activity_at: AT_NIGHT,
        channel_type: "whatsapp",
        duration_seconds: 60,
        messages_count: 2,
        outcome: "resolved_without_person" as const,
        in_progress: false,
        handoff_reason: null,
        spent: null,
      };
      render(
        withLocale(
          <AgentPerformancePanel
            refId="r"
            agentId="a"
            performance={null}
            conversations={{ items: [item], next_cursor: null }}
            zone={CARACAS}
            actions={{ load: vi.fn(), more: vi.fn() }}
          />,
        ),
      );
      expect(screen.getByText("3 dic 2026, 9:15 p. m.")).toBeInTheDocument();
      expect(screen.getByText("Hora de Caracas")).toBeInTheDocument();
    });

    it("the ficha's hours (read mode) in the business's clock; 24 h byte for byte as before", () => {
      const shifts = [
        { open: "09:00", close: "14:00" },
        { open: "16:00", close: "24:00" },
      ];
      expect(shiftsText(shifts, "(día siguiente)", { clock: "12h", language: "es" })).toBe("9:00 a. m. – 2:00 p. m. · 4:00 p. m. – 12:00 a. m.");
      expect(shiftsText([{ open: "22:00", close: "06:00" }], "(día siguiente)", { clock: "12h", language: "es" })).toBe("10:00 p. m. – 6:00 a. m. (día siguiente)");
      expect(shiftsText(shifts, "(día siguiente)", { clock: "24h", language: "es" })).toBe("09:00 – 14:00 · 16:00 – 24:00");
      expect(shiftsText(shifts, "(día siguiente)")).toBe("09:00 – 14:00 · 16:00 – 24:00");
    });

    it("the special dates' «today» is the business's, never the browser's; without a zone, UTC", () => {
      expect(todayIn("America/Caracas", NOW)).toBe("2026-12-03");
      expect(todayIn(null, NOW)).toBe("2026-12-04");
    });
  });
});

describe("091 calendar days that must not move (6.1)", () => {
  // West of UTC is where a date read as midnight UTC slips to the day before.
  inZone("America/Mexico_City");

  it("agent-improvements: the week of a suggestion is its Monday, not the Sunday before", () => {
    expect(improvementWeek("2026-11-30", "es")).toBe("30 nov 2026");
  });

  it("budget-bar: the partner's test budget resets on the 1st, in UTC and labelled", () => {
    render(
      withLocale(
        <BudgetBar budget={{ used: 10, cap: 100, remaining: 90, percent: 10, exhausted: false, period: "2026-08", resets_at: "2026-09-01T00:00:00Z" }} />,
      ),
    );
    expect(screen.getByText(/1 sept 2026 \(UTC\)/)).toBeInTheDocument();
    expect(screen.queryByText(/31 ago/)).not.toBeInTheDocument();
  });

  it("usage-v2: the partner's month is the API's (UTC), labelled — not the browser's", () => {
    // 20:00 of 30 November in Mexico City is already 1 December in UTC.
    expect(partnerMonthLabel(new Date("2026-12-01T02:00:00Z"), "es")).toBe("1 dic (UTC)");
    expect(partnerMonthLabel(new Date("2026-11-20T12:00:00Z"), "es")).toBe("1–20 nov (UTC)");
  });
});

describe("091 server render (6.4)", () => {
  function html(): string {
    return renderToString(
      withLocale(
        <InboxZoneProvider zone={CARACAS}>
          <ConversationRow conversation={conversation({ last_message: { ...conversation().last_message!, at: AT_NIGHT } })} selected={false} onOpen={() => {}} now={NOW} />
          <Thread
            items={[message({ id: "a", at: "2026-12-03T22:30:00Z" }), message({ id: "b", at: AT_NIGHT })]}
            hasOlder={false}
            loadingOlder={false}
            contactInitials="AT"
            now={NOW}
            onOlder={() => {}}
          />
          <ZoneNote timeZone="America/Caracas" language="es" />
        </InboxZoneProvider>,
      ),
    );
  }

  it("TZ=UTC and TZ=Europe/Madrid give the same HTML, already in Caracas's hour", () => {
    process.env.TZ = "UTC";
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe("UTC");
    const utc = html();
    process.env.TZ = "Europe/Madrid";
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe("Europe/Madrid");
    const madrid = html();
    restoreZone();
    expect(madrid).toBe(utc);
    expect(utc).toContain("9:15 p. m.");
    expect(utc).not.toContain("Hora de Caracas");
  });
});

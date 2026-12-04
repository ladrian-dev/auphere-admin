import { render, screen } from "@testing-library/react-native";

import type { Conversation, ThreadItem } from "@/api/endpoints";
import { t as translate, type T } from "@/i18n/t";
import { phoneZone, type BizClock } from "@/lib/biz-clock";

/**
 * Spec 091 (T050, R6.1, R6.2, R6.5): the app's screens say the business's day
 * and hours, in its zone and its format, also from a phone in another zone.
 * The reference moment: 01:30 UTC of 4 December, 9:30 p. m. of 3 December in
 * Caracas. Nothing of the business's evening falls into «mañana» or «ayer».
 * Jest runs here in Europe/Madrid and in CI in UTC: either way the phone's
 * day is already the 4th.
 */
const mockMe = { current: undefined as unknown };
jest.mock("@/api/endpoints", () => ({ endpoints: { setTags: jest.fn(), setNote: jest.fn() } }));
const mockDetail = { current: {} as Record<string, unknown> };
jest.mock("@/api/hooks", () => ({
  useConversation: () => mockDetail.current,
  useSuggestedTags: () => ({ data: { tags: [] } }),
  useMe: () => ({ data: mockMe.current }),
}));
jest.mock("@/ui/online", () => ({ useOnline: () => true }));
jest.mock("expo-router", () => ({ useLocalSearchParams: () => ({ id: "c1" }), router: { back: jest.fn(), navigate: jest.fn() } }));
const mockConfig = { current: undefined as unknown };
jest.mock("@/api/reservas-hooks", () => ({
  useHasReservas: () => mockConfig.current !== undefined,
  useReservasConfig: () => ({ data: mockConfig.current }),
  useBizToday: () => "2026-12-03",
}));
jest.mock("expo-glass-effect", () => ({ isLiquidGlassAvailable: () => false }));
jest.mock("@tanstack/react-query", () => ({ useQueryClient: () => ({ setQueryData: jest.fn(), invalidateQueries: jest.fn() }) }));
jest.mock("@/features/inbox/thread/media", () => ({ mediaUrl: (id: string) => `http://api/m/${id}`, mediaHeaders: async () => ({}) }));
jest.mock("expo-image", () => ({ Image: () => null }));

const { toConfig } = require("@/api/reservas") as typeof import("@/api/reservas");
const { joinedWhen } = require("@/features/reservas/waitlist") as typeof import("@/features/reservas/waitlist");
const { historyTime } = require("@/features/reservas/sheet") as typeof import("@/features/reservas/sheet");
const { ReservasBody } = require("@/features/reservas/body") as typeof import("@/features/reservas/body");
const { dayGroupOf, dayLabel, inboxEntries, rowTime, withDaySeparators } = require("@/features/inbox/model") as typeof import("@/features/inbox/model");
const { MessageBubble } = require("@/features/inbox/thread/bubble") as typeof import("@/features/inbox/thread/bubble");
const { untilLabel } = require("@/features/inbox/thread/control") as typeof import("@/features/inbox/thread/control");
const { creditRunway, localToday } = require("@/lib/panel-model") as typeof import("@/lib/panel-model");
const { homeTiles } = require("@/features/home/tiles") as typeof import("@/features/home/tiles");
const Contacto = require("@/app/conversacion/[id]/contacto").default as () => React.JSX.Element;

const es: T = (k, v) => translate("es", k, v);
const en: T = (k, v) => translate("en", k, v);

const CARACAS = "America/Caracas";
const NOW = new Date("2026-12-04T01:30:00Z");
const h12: BizClock = { timeZone: CARACAS, clock: "12h", known: true };
const h24: BizClock = { timeZone: CARACAS, clock: "24h", known: true };

beforeEach(() => {
  mockMe.current = undefined;
  mockConfig.current = undefined;
});

describe("the waitlist and a booking's history (R6.2)", () => {
  it("«hoy, 9:15 p. m.» for who joined at 9:15 p. m. of Caracas", () => {
    expect(joinedWhen("2026-12-04T01:15:00Z", "2026-12-03", CARACAS, { clock: "12h", language: "es" }, es)).toBe("hoy, 9:15 p. m.");
    expect(joinedWhen("2026-12-04T01:15:00Z", "2026-12-03", CARACAS, { clock: "12h", language: "en" }, en)).toBe("today, 9:15 PM");
    expect(joinedWhen("2026-12-04T01:15:00Z", "2026-12-03", CARACAS, { clock: "24h", language: "es" }, es)).toBe("hoy, 21:15");
    expect(joinedWhen("2026-12-03T01:15:00Z", "2026-12-03", CARACAS, { clock: "12h", language: "es" }, es)).toBe("ayer");
  });

  it("a booking's history in the business's day and format", () => {
    const style = { clock: "12h", language: "es" } as const;
    expect(historyTime("2026-12-04T01:15:00Z", CARACAS, "2026-12-03", es, style)).toMatch(/9:15 p\. m\.$/);
    expect(historyTime("2026-12-04T01:15:00Z", CARACAS, "2026-12-03", es, style)).not.toMatch(/4/);
  });
});

describe("Reservas without a zone (R6.5)", () => {
  const settings = { mode: "services", currency: "USD", business_hours: {}, version: 1 };

  it("never a fixed zone: the phone's, and it says it does not know the business's", () => {
    const c = toConfig({ ...settings, timezone: "" }, [], [], null);
    expect(c.timezone).not.toBe("America/Santiago");
    expect(c.timezone).toBe(phoneZone());
    expect(c.zoneUnknown).toBe(true);
    expect(toConfig({ ...settings, timezone: CARACAS }, [], [], null).zoneUnknown).toBeUndefined();
  });

  it("the screen says so, once, above what it shows", async () => {
    await render(
      <ReservasBody state="ready" demo={false} offlineSince={null} partial={false} zoneUnknown onRetry={jest.fn()} t={es}>
        <></>
      </ReservasBody>,
    );
    expect(screen.getByText("No sabemos la zona horaria del negocio. Las horas van en la de este teléfono.")).toBeTruthy();
  });

  it("with the zone, nothing is said", async () => {
    await render(
      <ReservasBody state="ready" demo={false} offlineSince={null} partial={false} onRetry={jest.fn()} t={es}>
        <></>
      </ReservasBody>,
    );
    expect(screen.queryByText(/zona horaria/)).toBeNull();
  });
});

describe("the Bandeja's days, in the business's zone (R6.2)", () => {
  // 6:00 p. m. of the 3rd in Caracas; 11:00 p. m. of the 3rd in Madrid, the 3rd in UTC — either way the phone's «ayer» now.
  const evening = "2026-12-03T22:00:00Z";

  it("this evening is today, not yesterday", () => {
    expect(dayGroupOf(evening, NOW, CARACAS)).toBe("today");
    expect(dayLabel(evening, NOW, CARACAS, "es", es)).toBe("Hoy");
    expect(dayLabel("2026-12-03T03:00:00Z", NOW, CARACAS, "es", es)).toBe("Ayer");
    expect(dayLabel("2026-11-20T15:00:00Z", NOW, CARACAS, "es", es)).toBe("20 de noviembre");
  });

  it("a row's time in the business's format; the week from its Monday", () => {
    expect(rowTime(evening, NOW, h12, "es", es)).toBe("6:00 p. m.");
    expect(rowTime(evening, NOW, h24, "es", es)).toBe("18:00");
    expect(rowTime(evening, NOW, h12, "en", en)).toBe("6:00 PM");
    // Monday 30 November, 10:00 p. m. in Caracas (Tuesday 1 in UTC).
    expect(dayGroupOf("2026-12-01T02:00:00Z", NOW, CARACAS)).toBe("week");
    expect(rowTime("2026-12-01T02:00:00Z", NOW, h12, "es", es)).toBe("lun");
    expect(rowTime("2026-11-20T15:00:00Z", NOW, h12, "es", es)).toBe("20 nov");
  });

  it("the list puts this evening under «Hoy»", () => {
    const conv = { id: "a", state: "agent", assignee: null, last_message: { at: evening } } as unknown as Conversation;
    expect(inboxEntries([conv], NOW, CARACAS, { pinWaiting: false }).map((e) => e.key)).toEqual(["h-today", "a"]);
  });

  it("the thread changes day where the business does", () => {
    const item = (id: string, at: string) => ({ type: "message", id, at }) as ThreadItem;
    // 11:00 p. m. of the 2nd and 1:00 a. m. of the 3rd in Caracas: both the 3rd in UTC.
    const rows = withDaySeparators([item("a", "2026-12-03T03:00:00Z"), item("b", "2026-12-03T05:00:00Z")], CARACAS);
    expect(rows.filter((r) => r.kind === "day")).toHaveLength(2);
  });
});

describe("the conversation (R6.2)", () => {
  const msg = (o: Partial<ThreadItem>): ThreadItem =>
    ({
      type: "message",
      id: "m1",
      at: "2026-12-04T01:15:00Z",
      direction: "inbound",
      author: { kind: "contact", name: "Ana", is_me: false },
      text: "Hola",
      media: null,
      delivery: null,
      failure_reason: null,
      kind: null,
      detail: null,
      ...o,
    }) as ThreadItem;

  it("a message's time is the business's, in its format", async () => {
    await render(<MessageBubble item={msg({})} biz={h12} t={es} locale="es" onOpen={jest.fn()} />);
    expect(screen.getByText("9:15 p. m.")).toBeTruthy();
    expect(screen.getByLabelText(/9:15 p\. m\./)).toBeTruthy();
  });

  it("a time before the next part keeps one stop for the screen reader («p. m.», never «p. m..»)", async () => {
    await render(<MessageBubble item={msg({ direction: "outbound", author: { kind: "member", name: "Luis", is_me: true }, delivery: "read" })} biz={h12} t={es} locale="es" onOpen={jest.fn()} />);
    const label = String(screen.getByLabelText(/9:15 p\. m\./).props.accessibilityLabel);
    expect(label).not.toMatch(/m\.\./);
    expect(label).toMatch(/9:15 p\. m\. \S/);
  });

  it("in 24 h, as the screens said", async () => {
    await render(<MessageBubble item={msg({})} biz={h24} t={es} locale="es" onOpen={jest.fn()} />);
    expect(screen.getByText("21:15")).toBeTruthy();
  });

  it("until when a person can answer, on the business's clock", () => {
    expect(untilLabel("2026-11-27T10:00:00Z", "es", h12)).toBe("viernes, 27 de noviembre, 6:00 a. m.");
    expect(untilLabel("2026-11-27T10:00:00Z", "en", h24)).toBe("Friday, November 27, 06:00");
  });
});

describe("the contact sheet (R6.2)", () => {
  const detail = {
    id: "c1",
    state: "person",
    assignee: { kind: "member", name: null, is_me: true },
    agent: { id: "a1", name: "Recepción" },
    control_version: 2,
    window: { open: true, closes_at: null },
    channel: { kind: "whatsapp", connected: true },
    // The evening of the 3rd in Caracas: the 4th in UTC and in Madrid.
    contact: { name: "Ana López", handle: "+58 412 111 2222", first_message_at: "2026-12-04T01:00:00Z", conversations: 1 },
    summary: null,
    waiting_reason: null,
    tags: [],
    note: { body: "", updated_at: null },
    activity: [{ kind: "takeover", at: "2026-12-04T01:00:00Z", actor: { kind: "member", name: null, is_me: true }, detail: null }],
  };

  it("the first message and the activity on the business's day and clock", async () => {
    mockMe.current = { business: { timezone: CARACAS, clock: "12h", hours: null, hours_label: null } };
    mockDetail.current = { data: detail, isError: false, refetch: jest.fn() };
    await render(<Contacto />);
    expect(screen.getByText("3 de diciembre de 2026")).toBeTruthy();
    expect(screen.getByText(/^3 dic\.? · 9:00 p\. m\.$/)).toBeTruthy();
  });

  it("the next reservation's time in the business's format", async () => {
    mockMe.current = { business: { timezone: CARACAS, clock: "12h", hours: null, hours_label: null } };
    mockConfig.current = { timezone: CARACAS, clock: "12h" };
    const next = { id: "r9", starts_at: "2026-12-04T21:00:00Z", local: { date: "2026-12-04", start: "17:00", end: "17:45" }, status: "confirmed", service_name: "Corte", party_size: null };
    mockDetail.current = { data: { ...detail, contact: { ...detail.contact, next_booking: next } }, isError: false, refetch: jest.fn() };
    await render(<Contacto />);
    expect(screen.getByRole("button", { name: "Próxima reserva. Mañana a las 5:00 p. m. · Corte" })).toBeTruthy();
  });
});

describe("Inicio and Consumo: the business's month (R6.1)", () => {
  it("today and the days left in the month, on the business's calendar", () => {
    // Monday 30 November, 9:30 p. m. in Caracas; already 1 December in UTC and in Madrid.
    const now = new Date("2026-12-01T01:30:00Z");
    expect(localToday(now, CARACAS)).toBe("2026-11-30");
    expect(creditRunway(1000, 30, now, CARACAS)?.monthLeft).toBe(1);
    expect(creditRunway(1000, 30, now, "UTC")?.monthLeft).toBe(31);
  });

  it("the month's tile names the business's month", () => {
    const now = new Date("2026-12-01T01:30:00Z");
    const home = { spend_month: { total_cents: 1200, currency: "USD" }, attention: [], errors: [] } as unknown as Parameters<typeof homeTiles>[0]["home"];
    const tiles = homeTiles({ home, modules: ["usage"], today: null, counts: null, contact: null, t: es, locale: "es", now, timeZone: CARACAS, onUsage: jest.fn() });
    expect(tiles.find((x) => x.key === "month")?.sub).toMatch(/noviembre/);
  });
});

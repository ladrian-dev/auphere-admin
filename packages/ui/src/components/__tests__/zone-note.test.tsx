import { render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";

import { formatDate, formatDateTime, formatTime, isTimeZone, zoneOrUtc } from "../../lib/format";
import { ZoneNote, zoneCity } from "../zone-note";

const original = process.env.TZ;
afterEach(() => {
  // An unset TZ stays unset: assigning `undefined` would write the string «undefined».
  if (original === undefined) delete process.env.TZ;
  else process.env.TZ = original;
});

function browserIn(zone: string) {
  process.env.TZ = zone;
  expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(zone);
}

/** 9:15 p. m. of 3 December in Caracas; the 4th in UTC and in Madrid. */
const AT = "2026-12-04T01:15:00Z";

/** Spec 091, T054 (6.2–6.5): the formatters take the business's zone and clock. */
describe("format with the business's zone and clock", () => {
  it.each(["UTC", "Europe/Madrid", "America/Mexico_City"])("gives the same text with the process in %s", (zone) => {
    browserIn(zone);
    expect(formatTime(AT, "es", { timeZone: "America/Caracas", clock: "12h" })).toBe("9:15 p. m.");
    expect(formatTime(AT, "en", { timeZone: "America/Caracas", clock: "12h" })).toBe("9:15 PM");
    expect(formatTime(AT, "es", { timeZone: "Europe/Madrid", clock: "24h" })).toBe("02:15");
    expect(formatDateTime(AT, "es", { timeZone: "America/Caracas", clock: "12h" })).toBe("3 dic 2026, 9:15 p. m.");
    expect(formatDateTime(AT, "en", { timeZone: "America/Caracas", clock: "12h" })).toBe("Dec 3, 2026, 9:15 PM");
    expect(formatDate(AT, "es", { timeZone: "America/Caracas" })).toBe("3 dic 2026");
    // A calendar day stays itself in UTC.
    expect(formatDate("2026-11-30", "es", { timeZone: "UTC" })).toBe("30 nov 2026");
  });

  it("a missing clock reads as 24 h; an unknown zone paints in UTC", () => {
    expect(formatTime(AT, "es", { timeZone: "America/Caracas" })).toBe("21:15");
    expect(formatTime(AT, "es", { timeZone: null, clock: "12h" })).toBe("1:15 a. m.");
    expect(formatTime(AT, "es", { timeZone: "Mars/Olympus" })).toBe("01:15");
    expect(zoneOrUtc("")).toBe("UTC");
    expect(zoneOrUtc(" America/Caracas ")).toBe("America/Caracas");
    expect(isTimeZone("Mars/Olympus")).toBe(false);
  });

  it("without options, as it always was (the admin panel relies on it)", () => {
    browserIn("UTC");
    expect(formatDateTime(AT, "es")).toBe(new Intl.DateTimeFormat("es", { dateStyle: "medium", timeStyle: "short" }).format(new Date(AT)));
    expect(formatDate(AT, "es")).toBe("4 dic 2026");
    expect(formatTime(null)).toBe("—");
    expect(formatDateTime("not a date", "es", { timeZone: "UTC" })).toBe("—");
  });

  it("no hour carries a non-breaking or narrow space", () => {
    expect(formatDateTime(AT, "en", { timeZone: "America/Caracas", clock: "12h" })).not.toMatch(/[  ]/);
  });
});

describe("ZoneNote (6.3–6.5)", () => {
  it("names the zone's city", () => {
    expect(zoneCity("America/Caracas")).toBe("Caracas");
    expect(zoneCity("America/Argentina/Buenos_Aires")).toBe("Buenos Aires");
    expect(zoneCity("Etc/UTC")).toBeNull();
  });

  it("says «Hora de Caracas» to a browser in Madrid, and nothing to one in Caracas", () => {
    browserIn("Europe/Madrid");
    const { unmount } = render(<ZoneNote timeZone="America/Caracas" language="es" />);
    expect(screen.getByText("Hora de Caracas")).toBeInTheDocument();
    unmount();
    browserIn("America/Caracas");
    const { container } = render(<ZoneNote timeZone="America/Caracas" language="es" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("in English, and for a business in UTC", () => {
    browserIn("Europe/Madrid");
    render(
      <>
        <ZoneNote timeZone="America/Caracas" language="en" />
        <ZoneNote timeZone="UTC" language="es" />
      </>,
    );
    expect(screen.getByText("Caracas time")).toBeInTheDocument();
    expect(screen.getByText("Hora UTC")).toBeInTheDocument();
  });

  it("the server paints no note for a known zone (no flicker) and always says an unknown one", () => {
    browserIn("Europe/Madrid");
    expect(renderToString(<ZoneNote timeZone="America/Caracas" language="es" />)).toBe("");
    expect(renderToString(<ZoneNote timeZone={null} language="es" />)).toContain("No sabemos la zona del negocio: horas en UTC");
    expect(renderToString(<ZoneNote timeZone="Mars/Olympus" language="en" />)).toContain("Business time zone unknown: times in UTC");
  });

  it("the caller's words win", () => {
    browserIn("Europe/Madrid");
    render(<ZoneNote timeZone="America/Caracas" language="es" messages={{ zone: "Horario de {city}" }} />);
    expect(screen.getByText("Horario de Caracas")).toBeInTheDocument();
  });
});

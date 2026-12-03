"use client";

import { Globe } from "lucide-react";
import * as React from "react";

import type { ClockLanguage } from "../lib/clock";
import { isTimeZone } from "../lib/format";
import { cn } from "../lib/utils";

/**
 * The words the note says on its own, in `language` (like `TimeField`, the
 * words are ours). `{city}` is the zone's city: «Caracas», «Buenos Aires».
 */
export type ZoneNoteMessages = { zone: string; utc: string; unknown: string };

const MESSAGES: Record<ClockLanguage, ZoneNoteMessages> = {
  es: { zone: "Hora de {city}", utc: "Hora UTC", unknown: "No sabemos la zona del negocio: horas en UTC" },
  en: { zone: "{city} time", utc: "UTC time", unknown: "Business time zone unknown: times in UTC" },
};

const UTC_NAMES = new Set(["UTC", "ETC/UTC", "ETC/UCT", "UCT", "GMT", "ETC/GMT", "ETC/ZULU", "ZULU", "UNIVERSAL", "ETC/UNIVERSAL"]);

/** «America/Argentina/Buenos_Aires» → «Buenos Aires»; `null` for UTC and its aliases. */
export function zoneCity(timeZone: string): string | null {
  const zone = timeZone.trim();
  if (UTC_NAMES.has(zone.toUpperCase())) return null;
  return (zone.split("/").pop() ?? zone).replaceAll("_", " ");
}

/** The zone as `Intl` resolves it, so that two names of one zone compare equal. */
function canonical(timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-US", { timeZone: timeZone.trim() }).resolvedOptions().timeZone;
  } catch {
    return timeZone.trim();
  }
}

const subscribe = () => () => {};
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const serverZone = () => null;

export type ZoneNoteProps = Omit<React.ComponentProps<"span">, "children"> & {
  /** The business's zone, as the API sends it. `null` or empty: it is not known. */
  timeZone: string | null | undefined;
  /** The language of the note's own words. */
  language: ClockLanguage;
  messages?: Partial<ZoneNoteMessages>;
};

/**
 * Whose clock the hours on screen follow (spec 091, T054; requisitos 6.3–6.5).
 *
 * - **A known zone** says «Hora de Caracas», and only to someone whose browser is
 *   in another zone. The server does not know the reader's zone, so it paints
 *   nothing and the note appears after hydration: the hours themselves are
 *   already the business's on the server (6.4), only the note is added.
 * - **An unknown zone** (missing, empty or not a zone) is said always, on the
 *   server too: the hours are in UTC and the screen does not pretend otherwise
 *   (6.5).
 */
function ZoneNote({ timeZone, language, messages, className, ...props }: ZoneNoteProps) {
  const words = { ...MESSAGES[language], ...messages };
  const known = isTimeZone(timeZone);
  const browser = React.useSyncExternalStore(subscribe, browserZone, serverZone);
  let text: string | null;
  if (!known) text = words.unknown;
  else if (browser === null || canonical(browser) === canonical(timeZone)) text = null;
  else {
    const city = zoneCity(timeZone);
    text = city === null ? words.utc : words.zone.replace("{city}", city);
  }
  if (text === null) return null;
  return (
    <span
      {...props}
      data-slot="zone-note"
      data-zone={known ? "known" : "unknown"}
      className={cn("inline-flex min-w-0 items-center gap-1 text-xs text-pretty text-muted-foreground", className)}
    >
      <Globe aria-hidden="true" className="size-3 shrink-0" />
      <span className="min-w-0">{text}</span>
    </span>
  );
}

export { ZoneNote };

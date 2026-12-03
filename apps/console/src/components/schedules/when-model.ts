import { timeSaid, wallTime, type ClockFormat, type ClockLanguage } from "@nexus/ui/lib/clock";

/**
 * El cuándo de una rutina, en un sitio que no es de nadie (spec 082).
 *
 * Vive aparte de la lista y del panel porque lo usan los dos, y uno de ellos
 * es un componente de cliente: una constante exportada desde un módulo con
 * `"use client"` llega al servidor como una referencia, no como el array —que
 * es exactamente lo que rompió la pantalla la primera vez que se corrió.
 */

/** Lunes 0, como la API. JavaScript cuenta desde el domingo, y esa resta es la
 *  que pone un informe un día antes. */
export const WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;

/**
 * La hora de una rutina es **la del negocio**, no la de quien mira: un partner
 * en Madrid que viera «13:00» en una rutina de las nueve de Santiago leería
 * una hora que no existe en ninguna parte. La cabecera de la pantalla dice de
 * qué zona se habla; esto la respeta.
 */
export function atTheBusiness(iso: string, timezone: string, locale: string, clock: ClockFormat): string {
  const at = new Date(iso);
  const zone = knownZone(timezone);
  const day = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: zone }).format(at);
  // Spec 091 (1.4): la hora, en el formato del negocio y con nuestras palabras;
  // `Intl` la diría en 12 o 24 h según el idioma de quien mira.
  const wall = wallTime(at, zone);
  return `${day}, ${timeSaid(wall.hour, wall.minute, { clock: known(clock), language: languageOf(locale) })}`;
}

/** `09:00:00` es lo que guarda la base; `09:00` es el valor de un campo. */
export function hhmm(time: string): string {
  return time.slice(0, 5);
}

/** `21:30:00` → «9:30 p. m.» o «21:30»: la hora de la rutina, para leerla (spec 091). */
export function hhmmLabel(time: string, locale: string, clock: ClockFormat): string {
  const m = /^([01]\d|2[0-3]):([0-5]\d)/.exec(time);
  return m ? timeSaid(Number(m[1]), Number(m[2]), { clock: known(clock), language: languageOf(locale) }) : time;
}

/** Sin `clock` (una API de antes de la 091), 24 h, como se leía. */
function known(clock: ClockFormat | undefined): ClockFormat {
  return clock === "12h" ? "12h" : "24h";
}

function languageOf(locale: string): ClockLanguage {
  return locale.toLowerCase().startsWith("en") ? "en" : "es";
}

/** Una zona que el navegador no conoce no tumba la pantalla: UTC, como el servidor. */
function knownZone(timezone: string): string {
  try {
    new Intl.DateTimeFormat("en", { timeZone: timezone });
    return timezone;
  } catch {
    return "UTC";
  }
}

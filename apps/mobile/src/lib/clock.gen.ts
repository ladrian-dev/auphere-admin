// GENERATED — do not edit. Source and generator named below; run `pnpm gen`.
// Source: packages/ui/src/lib/clock.ts · generator: scripts/gen-clock.mts

/**
 * Cómo se dice una hora del negocio — spec 091 (research D12, contracts/clock.md).
 *
 * Espejo escrito a mano de `nexus_api.services.business.clock` (Python). Una sola
 * semántica: las dos implementaciones pasan los mismos vectores
 * (`clock-vectors.json`), y una deriva sale en rojo en pytest, vitest o jest.
 *
 * - Se guarda y viaja en 24 h («HH:MM» o instantes con zona). Aquí solo cambia lo
 *   que se lee.
 * - 24 h: «15:00», «de 09:00 a 17:30», como hoy. `rangeSaid` repite el cierre tal
 *   como llega («24:00» y «00:00» siguen siendo distintos).
 * - 12 h: «3:00 p. m.» / «3:00 PM», sin cero a la izquierda; mediodía «12:00 p. m.»,
 *   medianoche «12:00 a. m.» (también un cierre a las 24:00); «a la» solo con la 1.
 * - Espacios normales (U+0020). Las palabras son nuestras: `Intl` solo da números
 *   (`wallTime`, con `hourCycle: "h23"`), porque ICU cambia con la versión y
 *   Hermes no siempre trae los mismos datos.
 *
 * Sin imports ni tipos del DOM: `apps/mobile/scripts/gen-clock.mts` lo copia tal
 * cual a la app (`src/lib/clock.gen.ts`), que no depende de `@nexus/ui`.
 * El formato (`clock`) lo decide el servidor y llega de la API: el front nunca
 * mira el país.
 */

export type ClockFormat = "12h" | "24h";
export type ClockLanguage = "es" | "en";
export type ClockStyle = { clock: ClockFormat; language: ClockLanguage };
export type ZonedClockStyle = ClockStyle & { timeZone: string };
/** Un instante: un `Date`, milisegundos o un ISO con su desfase («…Z», «…-04:00»). */
export type Instant = Date | string | number;
/** La hora de pared en una zona. `weekday`: 0 es lunes y 6 domingo, como en Python. */
export type WallTime = { year: number; month: number; day: number; hour: number; minute: number; weekday: number };

const WEEKDAYS: Record<ClockLanguage, readonly string[]> = {
  es: ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
  en: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
};
const MARKS: Record<ClockLanguage, readonly [string, string]> = { es: ["a. m.", "p. m."], en: ["AM", "PM"] };

const pad = (n: number): string => String(n).padStart(2, "0");

// ── una hora ────────────────────────────────────────────────────────────────

/**
 * `(15, 0)` → «3:00 p. m.», «3:00 PM» o «15:00». Admite `(24, 0)`, el cierre a
 * medianoche: «24:00» en 24 h y «12:00 a. m.» en 12 h.
 */
export function timeSaid(hh: number, mm: number, { clock, language }: ClockStyle): string {
  const whole = Number.isInteger(hh) && Number.isInteger(mm);
  if (!(whole && ((hh >= 0 && hh <= 23 && mm >= 0 && mm <= 59) || (hh === 24 && mm === 0)))) {
    throw new RangeError(`hour out of range: ${hh}:${mm}`);
  }
  if (clock === "24h") return `${pad(hh)}:${pad(mm)}`;
  const [am, pm] = MARKS[language];
  return `${hh % 12 || 12}:${pad(mm)} ${hh % 24 < 12 ? am : pm}`;
}

function hhmm(raw: string): [number, number] {
  if (!/^[0-9]{2}:[0-9]{2}$/.test(raw)) throw new RangeError(`expected HH:MM, got ${JSON.stringify(raw)}`);
  return [Number(raw.slice(0, 2)), Number(raw.slice(3))];
}

/**
 * `("09:00", "17:30")` → «de 9:00 a. m. a 5:30 p. m.» (12 h) o «de 09:00 a 17:30»
 * (24 h). En inglés, «9:00 AM to 5:30 PM» y «from 09:00 to 17:30». El cierre
 * puede ser «24:00».
 */
export function rangeSaid(start: string, end: string, style: ClockStyle): string {
  const [ah, am] = hhmm(start);
  const [bh, bm] = hhmm(end);
  const a = timeSaid(ah, am, style);
  const b = timeSaid(bh, bm, style);
  if (style.language === "en") return style.clock === "12h" ? `${a} to ${b}` : `from ${a} to ${b}`;
  return `de ${a} a ${b}`;
}

// ── un instante ─────────────────────────────────────────────────────────────

/**
 * Un ISO sin hora o sin desfase («2026-12-04», «2026-12-04T15:00:00») se leería en
 * UTC o en la zona del proceso: como un `datetime` sin zona en Python, no vale.
 */
function toDate(at: Instant): Date {
  if (typeof at === "string" && !/[T ][0-9]{2}:[0-9]{2}.*(?:Z|[+-][0-9]{2}(?::?[0-9]{2})?)$/i.test(at.trim())) {
    throw new RangeError(`an instant needs its offset: ${JSON.stringify(at)}`);
  }
  const d = at instanceof Date ? at : new Date(at);
  if (Number.isNaN(d.getTime())) throw new RangeError(`not an instant: ${String(at)}`);
  return d;
}

const FORMATS = new Map<string, Intl.DateTimeFormat>();

function wallFormat(timeZone: string): Intl.DateTimeFormat {
  const cached = FORMATS.get(timeZone);
  if (cached) return cached;
  const options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    hourCycle: "h23",
  };
  let format: Intl.DateTimeFormat;
  try {
    format = new Intl.DateTimeFormat("en-US", { ...options, timeZone: timeZone.trim() || "UTC" });
  } catch {
    // Una zona inválida no rompe la pantalla: UTC, como el servidor.
    format = new Intl.DateTimeFormat("en-US", { ...options, timeZone: "UTC" });
  }
  FORMATS.set(timeZone, format);
  return format;
}

/** La hora de pared de `at` en `timeZone` (IANA); una zona inválida cae en UTC. */
export function wallTime(at: Instant, timeZone: string): WallTime {
  const parts = wallFormat(timeZone).formatToParts(toDate(at));
  const get = (type: string): number => Number(parts.find((p) => p.type === type)?.value);
  const year = get("year");
  const month = get("month");
  const day = get("day");
  const weekday = (new Date(Date.UTC(year, month - 1, day)).getUTCDay() + 6) % 7;
  return { year, month, day, hour: get("hour") % 24, minute: get("minute"), weekday };
}

/**
 * «hoy», «mañana» o «el viernes 4», con los días cortados en la zona del negocio.
 * `now` es el momento de enviar o de pintar.
 */
export function daySaid(at: Instant, now: Instant, { language, timeZone }: { language: ClockLanguage; timeZone: string }): string {
  const a = wallTime(at, timeZone);
  const n = wallTime(now, timeZone);
  const days = Math.round((Date.UTC(a.year, a.month - 1, a.day) - Date.UTC(n.year, n.month - 1, n.day)) / 86_400_000);
  if (days === 0) return language === "en" ? "today" : "hoy";
  if (days === 1) return language === "en" ? "tomorrow" : "mañana";
  const weekday = WEEKDAYS[language][a.weekday] ?? "";
  return language === "en" ? `on ${weekday} ${a.day}` : `el ${weekday} ${a.day}`;
}

/**
 * «hoy a las 4:00 p. m.», «mañana a la 1:15 p. m.», «el viernes 4 a las 10:00».
 * «a la» solo con la 1 en 12 h; en 24 h, siempre «a las».
 */
export function whenSaid(at: Instant, now: Instant, style: ZonedClockStyle): string {
  const local = wallTime(at, style.timeZone);
  const day = daySaid(at, now, style);
  const said = timeSaid(local.hour, local.minute, style);
  if (style.language === "en") return `${day} at ${said}`;
  const article = style.clock === "12h" && local.hour % 12 === 1 ? "a la" : "a las";
  return `${day} ${article} ${said}`;
}

// ── leer una hora escrita ───────────────────────────────────────────────────

/** Lo que separa las partes: el espacio normal y los que escribe ICU o un móvil. */
const SPACES = /[\t\n\v\f\r \u00a0\u2007\u2009\u202f]+/g;
/** Igual en Python: solo ASCII, `[0-9]` y el espacio U+0020. */
const SAID =
  /^([0-9]{1,2})(?::([0-9]{2}))?(?: ?(h|a\.? ?m\.?|p\.? ?m\.?|de la mañana|de la manana|de la madrugada|de la tarde|de la noche|del mediodía|del mediodia))?$/;
const AM = new Set(["de la mañana", "de la manana", "de la madrugada"]);
const PM = new Set(["de la tarde", "del mediodía", "del mediodia"]);

/**
 * Una hora escrita → «HH:MM» (24 h), o `null` si no lo es o no se sabe.
 *
 * - Con «a. m.», «pm», «de la tarde», «de la noche», «del mediodía»…: la hora va
 *   de 1 a 12; «12 a. m.» y «12 de la noche» son las 00:00.
 * - Con dos puntos o con «h» («15:00», «9:30», «15h»): reloj de 24 h.
 * - Sola: «15» y «0» se entienden; de 1 a 12 no dice mañana o tarde y da `null`
 *   (el campo pregunta «¿mañana o tarde?»).
 */
export function parseTimeSaid(text: string): string | null {
  const nfc = typeof text.normalize === "function" ? text.normalize("NFC") : text;
  const s = nfc.toLowerCase().replace(SPACES, " ").replace(/^ +| +$/g, "");
  const m = SAID.exec(s);
  if (!m) return null;
  let hh = Number(m[1]);
  const minutes = m[2];
  const mark = m[3];
  const mm = minutes === undefined ? 0 : Number(minutes);
  if (mm > 59) return null;
  if (mark === undefined || mark === "h") {
    if (hh > 23) return null;
    if (mark === undefined && minutes === undefined && hh >= 1 && hh <= 12) return null;
  } else {
    if (hh < 1 || hh > 12) return null;
    if (mark.startsWith("a") || AM.has(mark)) hh = hh === 12 ? 0 : hh;
    else if (mark.startsWith("p") || PM.has(mark)) hh = hh === 12 ? 12 : hh + 12;
    else hh = hh === 12 ? 0 : hh + 12; // «de la noche»: las 12 son la medianoche
  }
  return `${pad(hh)}:${pad(mm)}`;
}

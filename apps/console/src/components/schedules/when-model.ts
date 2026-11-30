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
export function atTheBusiness(iso: string, timezone: string, locale: string): string {
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: timezone,
  }).format(new Date(iso));
}

/** `09:00:00` es lo que guarda la base; `09:00` es lo que se lee. */
export function hhmm(time: string): string {
  return time.slice(0, 5);
}

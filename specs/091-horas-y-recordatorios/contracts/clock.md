# Contrato: cómo se dice una hora

Una sola semántica con dos implementaciones del mismo contrato:
- **Python:** `nexus_api.services.business.clock`.
- **TS:** `@nexus/ui` `lib/clock.ts`, que se copia a la app como `clock.gen.ts`.

Las dos se comprueban contra `packages/ui/src/lib/clock-vectors.json`. Los vectores de abajo son el mínimo que ese archivo debe llevar.

## Entradas

- `clock`: `"12h" | "24h"`. Lo decide **solo** `business_clock(country, chosen=time_format)` en el servidor: el formato elegido en la ficha si lo hay, si no el del país (research D1). El front lo recibe de la API.
- `language`: `"es" | "en"` (`business_language(country)`).
- `zone`: nombre IANA del negocio. Toda conversión de un instante se hace en esa zona.

## `time_said(hh, mm)` / `timeSaid`

| clock | language | 00:00 | 01:05 | 09:30 | 12:00 | 15:00 | 23:59 |
|---|---|---|---|---|---|---|---|
| 12h | es | `12:00 a. m.` | `1:05 a. m.` | `9:30 a. m.` | `12:00 p. m.` | `3:00 p. m.` | `11:59 p. m.` |
| 12h | en | `12:00 AM` | `1:05 AM` | `9:30 AM` | `12:00 PM` | `3:00 PM` | `11:59 PM` |
| 24h | es/en | `00:00` | `01:05` | `09:30` | `12:00` | `15:00` | `23:59` |

- En 12 h, la hora va sin cero a la izquierda y los minutos siempre con dos cifras.
- «a. m.» y «p. m.» llevan espacios normales (U+0020) entre las partes. Nada de U+00A0 ni U+202F.
- En 24 h, la salida es la de hoy (`%H:%M`), byte a byte.

## `range_said(a, b)` / `rangeSaid`

| clock | language | 09:00–17:30 | 22:00–24:00 |
|---|---|---|---|
| 12h | es | `de 9:00 a. m. a 5:30 p. m.` | `de 10:00 p. m. a 12:00 a. m.` |
| 12h | en | `9:00 AM to 5:30 PM` | `10:00 PM to 12:00 AM` |
| 24h | es | `de 09:00 a 17:30` | `de 22:00 a 24:00` |

- En 24 h, los rangos salen como hoy (`_WORDS["shift"]`), incluido «24:00».
- En 12 h, el cierre a medianoche es «12:00 a. m.»; nunca «0:00».

## `day_said(at, now)` y `when_said(at, now)`

`at` y `now` se pasan a la zona del negocio antes de comparar días. `now` es el momento de **enviar** (4.2).

| Caso | `when_said` (12h es) | `when_said` (24h es) |
|---|---|---|
| mismo día, 16:00 | `hoy a las 4:00 p. m.` | `hoy a las 16:00` |
| día siguiente, 13:15 | `mañana a la 1:15 p. m.` | `mañana a las 13:15` |
| otro día (vie 4), 10:00 | `el viernes 4 a las 10:00 a. m.` | `el viernes 4 a las 10:00` |
| 23:59 → cita 00:30 del día siguiente | `mañana a las 12:30 a. m.` | `mañana a las 00:30` |
| 12h en, mismo día, 16:00 | `today at 4:00 PM` | — |

- **«a la» frente a «a las».** «a la» solo cuando se dice la 1 en 12 h. En 24 h siempre «a las», como hoy.
- **Encaje en las plantillas.** `render_text` conserva su arreglo « de el » → « del ». La salida de `when_said` encaja en los dos cuerpos aprobados: «Te esperamos {{cuando}} en…» y «…tu reserva {{cuando}} en…».

## `parse_time_said(text)` / `parseTimeSaid`

Devuelve `"HH:MM"` (24 h) o `null`. Aceptan:

| Entrada | Salida |
|---|---|
| `3pm`, `3 pm`, `3 PM`, `3:00pm`, `3:00 p. m.`, `3:00 p.m.`, `3 de la tarde` | `15:00` |
| `15:00`, `15h`, `15` | `15:00` |
| `12 a. m.`, `12am` | `00:00` |
| `12 p. m.`, `12 del mediodía` | `12:00` |
| `9 de la mañana`, `9am` | `09:00` |
| `8 de la noche` | `20:00` |
| `3` (sin indicación) | `null`: el campo pide «¿mañana o tarde?» |
| `25:00`, `3:75`, `abc` | `null` |

El agente no usa este analizador: lee el modelo (research D4). Lo usa el `TimeField` de la consola (2.2).

**Lo que decide el `TimeField`, no el analizador** (decidido al implementar, 2026-12-03):
- **Horas con dos puntos y sin a. m./p. m.** `parseTimeSaid("3:00")` da `03:00`, porque en 24 h «10:30» y «12:00» tienen que leerse tal cual. En un negocio de **12 h**, el `TimeField` pregunta «¿mañana o tarde?» ante cualquier hora de 1:00 a 12:59 escrita sin a. m./p. m. ni «de la tarde»; en uno de 24 h la acepta como está.
- **«24:00».** El analizador no lo acepta (horas 0–23). El `TimeField` del cierre de un turno lleva `allowEndOfDay`: entonces «24:00», «12:00 a. m.» y «medianoche» dan `24:00`, y lo muestra como «12:00 a. m.» en 12 h y «24:00» en 24 h. Sin esa marca, «24:00» no vale.
- **Una sola forma de elegir la hora** (AU-4, 2026-12-07). El `TimeField` también es una lista: al hacer clic, con su galón o con ↓ abre las horas del día cada `step` minutos, en el formato del negocio y con la actual centrada; al escribir, la lista se queda con la hora que se está escribiendo (lo decide el mismo lector). `step` es obligatorio: 30 en los horarios, 15 en los turnos de Aforo y en las rutinas. Un cierre (`allowEndOfDay`) ofrece de un paso a «24:00», sin repetir la medianoche del principio. Sustituye a los desplegables de `timeOptions` del lite (horario del equipo y turnos de Aforo) y al `<input type="time">` del alta de cliente del panel, que muestra 24 h porque el cliente aún no tiene país. Se queda como desplegable «Sin avisos de noche»: elige entre unas pocas horas en punto que fija el servidor, y la API no acepta minutos ahí.

# Modelo de datos: Horas del negocio y recordatorios configurables

**Spec**: [spec.md](spec.md) · **Investigación**: [research.md](research.md)

Una migración, con el siguiente número libre al fusionar (hoy la 0249: la 0248 es de la 088). No crea tablas. Toda columna nueva va en tablas que ya tienen `tenant_id` con RLS `ENABLE + FORCE` (`reservation_settings`, `reservation_outbox`, `reservation_events` y `business_profiles`), y no se añade ninguna FK.

## 1. `reservation_settings` (existe; una fila por negocio)

| Columna | Tipo | Nula | Por defecto en la base | Regla | Requisito |
|---|---|---|---|---|---|
| `first_notice_enabled` | boolean | no | `true` | — | 5.1, 5.11 |
| `first_notice_hours` | smallint | no | `24` | `BETWEEN 12 AND 72` | 5.1 |
| `second_notice_enabled` | boolean | no | `false` | — | 5.1, 5.11 |
| `second_notice_hours` | smallint | no | `6` | `BETWEEN 2 AND 12` | 5.1 |
| `quiet_from_hour` | smallint | no | `21` | `BETWEEN 18 AND 23` | 5.1, 5.6 |
| `quiet_until_hour` | smallint | no | `8` | `BETWEEN 5 AND 11` | 5.1, 5.6 |

- **CHECK nuevos:** `ck_reservation_settings_first_hours`, `ck_reservation_settings_second_hours`, `ck_reservation_settings_second_before_first` (`second_notice_hours < first_notice_hours`), `ck_reservation_settings_quiet_from` y `ck_reservation_settings_quiet_until`.
  - La API rechaza antes con 422 y `field` (5.1). El CHECK es la red.
- **Por defecto.**
  - Base: `false` para el segundo aviso. Las filas que ya existen quedan con el primer aviso a 24 h, el segundo apagado y la franja de 21 a 8 (5.11).
  - `apply_defaults`: `second_notice_enabled = true` al activar Reservas en Servicios (clientes nuevos).
- **Lo que no cambia:**
  - `confirm_enabled` (pedir confirmación a las pendientes);
  - `reminder_enabled` (recordar a las confirmadas y, sin confirmación, a las pendientes);
  - `confirm_when` y `release_unconfirmed` (Aforo).
- **La franja sin avisos** (`quiet_from_hour`, `quiet_until_hour`) son horas en punto en la zona del negocio. Con esos márgenes siempre cruza la medianoche: una hora local `h` está dentro si `h >= quiet_from_hour or h < quiet_until_hour`. No hay columna para apagarla (Luis). Solo la lee Servicios.
- **`version`** sube con cada cambio, como hoy.
- **Aislamiento.** La RLS ya alcanza la fila por `tenant_id` (garantía 1). Las columnas nuevas no son de otro negocio ni lo nombran.

## 2. `reservation_outbox` (existe; la cola de avisos)

| Columna | Tipo | Nula | Regla | Requisito |
|---|---|---|---|---|
| `notice` | smallint | sí | `notice IS NULL OR notice IN (1, 2)` | 5.3 |
| `for_starts_at` | timestamptz | sí | `(notice IS NULL) = (for_starts_at IS NULL)` | 5.9 |
| `send_at` | timestamptz | sí | `(notice IS NULL) = (send_at IS NULL)` | 5.6, 5.14 |

- `send_at` es la hora del aviso, ya movida al final de la franja si caía dentro (research D11, paso 3). El remitente la usa antes de cada intento (paso 7).

`skip_reason` (`String(40)`, ya existe, sin CHECK) guarda los motivos nuevos; no hace falta columna.

- **Claves de una sola vez** (`dedupe_key`, único con `tenant_id`, ya existe): `notice1:{reservation_id}:{epoch}` y `notice2:{reservation_id}:{epoch}`.
  - `epoch` es `int(starts_at.timestamp())` en el momento de decidir.
  - Caben en `String(160)`.
- **Cuentan como primer aviso** (5.12): las claves de antes, `ask:{id}:auto` y `reminder:{id}`, en cualquier estado. No se migran ni se reescriben.
- **Estados.** Una decisión de no enviar se inserta ya `skipped`, con `skip_reason`. El remitente solo toma `pending`, así que nunca sale.
- **`NOTICE_SKIP_REASONS`**: `booked_after` (hecha o movida después; el momento de moverla sale del último evento `moved`), `under_one_hour`, `night` (caía en la franja y a su final ya no daba tiempo), `next_to_second`, `asked_by_hand` y `late` (no salió en sus 15 minutos, o llegó a la franja sin salir; 5.6, 5.14). El código `night` se queda por corto; el texto dice «franja».
  - `mark_skipped` sigue escribiendo `notify_failed` para los fallos de envío de hoy (`no_phone`, `no_template`, `opted_out`).
  - Para estos seis motivos escribe `notice_skipped`: son decisiones, no fallos.
  - La app 1.3.1, ya publicada, no pinta los tipos de evento que no conoce (`sheet.tsx`, `default: return null`), así que `notice_skipped` no le rompe nada hasta la versión nueva.
  - `stale` ya existe y no deja evento. En Servicios se usa también cuando `for_starts_at` ya no es la hora de la reserva. En Aforo no (5.13): la fila sale con la hora nueva, la clave sigue siendo `ask:{id}:auto` y una reserva movida no se vuelve a pedir; solo cambian la petición a mano (5.8) y el aviso tarde (5.14).
- **`OUTBOX_KINDS` no cambia:** un aviso sigue siendo `ask_confirmation` o `reminder`, y `notice` dice cuál de los dos es.

## 3. `reservation_events` (existe; el historial)

- **`EVENT_KINDS` gana `notice_skipped`.** El CHECK `ck_reservation_events_kind` se reescribe en la migración.
- **`data` de los eventos de avisos automáticos gana `notice`:**
  - `notice_skipped`: `{notice, why}`;
  - `reminder_sent` y `notified`: `{kind, via, notice}`;
  - `confirmation_requested`, cuando el actor es el sistema: `{notice}`.
- **Las peticiones a mano** siguen escribiendo `confirmation_requested` con `actor_kind` de persona. Es lo que lee la regla `asked_by_hand`.

## 4. `Country` (código, no base): `services/business/profile.py`

| Campo | Tipo | Por defecto | Valor nuevo |
|---|---|---|---|
| `clock` | `Literal["12h", "24h"]` | `"24h"` | `"12h"` en los 23 países de CLDR: `US, CA, MX, GT, SV, HN, NI, CR, PA, CU, DO, PR, CO, VE, EC, PE, BO, CL, AR, UY, PY, GR, CY` |

Es de plataforma: no pertenece a ningún negocio ni lleva datos de clientes. Los 23 ya están en la tabla; solo cambia su línea (research D1).

## 4b. `business_profiles` (existe; la ficha, una fila por negocio)

| Columna | Tipo | Nula | Por defecto | Regla | Requisito |
|---|---|---|---|---|---|
| `time_format` | varchar(3) | sí | `NULL` | `time_format IS NULL OR time_format IN ('12h','24h')` | 1.5, 1.6 |

- **`NULL` es «Según el país»**, y así quedan todas las filas que ya existen: el despliegue no elige por nadie. En la API viaja como `"country"`, porque en `BasicsIn` un `None` significa «no viene» ([contracts/api-fields.md](contracts/api-fields.md)).
- **CHECK nuevo:** `ck_business_profiles_time_format`.
- **Se escribe solo** desde `set_business_clock` (research D9), que recompila y publica `PROMOTE_CHANNEL` (1.7). El barrido de una sola escritura (T060) lo cubre igual que a `.timezone`.
- **Aislamiento.** `business_profiles` ya tiene `tenant_id` con RLS forzada (garantía 1).

## 5. Valores que se calculan y no se guardan

- **`BusinessClock`** (`zone_name`, `clock`, `language`): sale de `tenants.timezone`, `business_profiles.country` y `business_profiles.time_format` (`business_clock(country, chosen=time_format)`). Lo lleva el `AgentBundle` del worker, que lo cachea y lo suelta con `PROMOTE_CHANNEL`.
- **`clock`** en las respuestas de la API (ver [contracts/api-fields.md](contracts/api-fields.md)).
- **`notice_plan`** (por reserva y por aviso): `due`, `send_at` (movido al final de la franja si hace falta), `will_send` y `why`. Es una función pura que no se guarda; lo que queda es su fila en la cola.

## 6. Transiciones de un aviso

```text
                (now ≥ send_at, reserva viva, sin fila para esta clave)
reserva ──────────────────────────────────────────────────────────────▶ decisión
                                                                         │
           ┌────────────── will_send ────────────────────────────────────┤
           ▼                                                             ▼
   fila pending (notice, for_starts_at, send_at)          fila skipped (skip_reason)
           │                                                  + evento notice_skipped
           │ remitente, antes de cada intento                 + log reservas.notice.skipped
           ├── now > send_at + 15 min, o en la franja (Servicios) ──▶ skipped(late) + notice_skipped
           ├── for_starts_at ≠ starts_at  ──▶ skipped(stale)
           ├── enviado (compose al enviar) ──▶ sent  + reminder_sent | notified {notice}
           └── 3 errores                  ──▶ failed + notify_failed
```

Una reserva movida tiene claves nuevas: el aviso de la hora nueva se decide desde cero (5.9).

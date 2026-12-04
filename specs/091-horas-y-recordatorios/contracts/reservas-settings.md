# Contrato: ajustes de los avisos de Reservas

Ruta que ya existe y sirve a la consola y a la app: `GET` y `PATCH /console/lite/reservas/settings`.
- Mismo `lite_scope("reservas")`, mismo `If-Match` → 412 y mismo error 422 `{"code": "invalid", "field", "message"}`.
- No hay permiso nuevo (aclaración 3).

## `SettingsOut`: campos nuevos

```jsonc
{
  // … lo de hoy: mode, timezone, confirmation {enabled, when}, reminder_enabled, release_unconfirmed, version …
  "clock": "12h",
  "notices": {
    "first":  {"enabled": true, "hours": 24, "min": 12, "max": 72},
    "second": {"enabled": true, "hours": 6,  "min": 2,  "max": 12},
    "quiet":  {"from": 21, "until": 8, "from_min": 18, "from_max": 23, "until_min": 5, "until_max": 11}
  }
}
```

- `min`, `max` y los márgenes de `quiet` salen del servidor, para que la consola y la app no copien los márgenes.
- `quiet` es la **franja sin avisos** (5.1, 5.6), en horas en punto de la zona del negocio. No tiene `enabled`: no se apaga. La consola y la app la pintan con `timeSaid` en el formato del negocio («de 9:00 p. m. a 8:00 a. m.»).
- En Aforo, `notices` no aparece (constitución §V: la ausencia se diseña). Aforo sigue con `confirmation.when`.

## `SettingsPatchIn`: campos nuevos

```jsonc
{"notices": {"first": {"enabled": false}, "second": {"hours": 4}, "quiet": {"until": 7}}}
```

- Cada subcampo es opcional: se cambia solo lo que viene. `_In` sigue con `extra="forbid"`.

| Entrada | Respuesta |
|---|---|
| `first.hours` fuera de 12–72 | 422 `field: "notices.first.hours"`, «El primer aviso va entre 12 y 72 horas antes.» |
| `second.hours` fuera de 2–12 | 422 `field: "notices.second.hours"`, «El segundo aviso va entre 2 y 12 horas antes.» |
| `second.hours >= first.hours`, con los dos valores ya aplicados | 422 `field: "notices.second.hours"`, «El segundo aviso tiene que salir más cerca de la cita que el primero.» |
| `quiet.from` fuera de 18–23 | 422 `field: "notices.quiet.from"`, «La franja sin avisos empieza entre las 6:00 p. m. y las 11:00 p. m.» (horas en el formato del negocio) |
| `quiet.until` fuera de 5–11 | 422 `field: "notices.quiet.until"`, «La franja sin avisos termina entre las 5:00 a. m. y las 11:00 a. m.» |
| `quiet.enabled` o cualquier otro subcampo | 422 por `extra="forbid"`: la franja no se apaga |
| `notices` en Aforo | 422 `field: "notices"`, «En Aforo los avisos se eligen con la confirmación.» |
| horas no enteras | 422, como cualquier tipo inválido |

## Historial de una reserva (5.10)

Eventos que la consola y la app pintan:

| Evento | `data` | Consola (es) |
|---|---|---|
| `confirmation_requested` (sistema) | `{notice: 1}` | «Primer aviso: se pidió confirmación» |
| `reminder_sent` | `{kind, via, notice: 2}` | «Segundo aviso enviado» |
| `notified` | `{kind, via, notice}` | «Aviso enviado» + cuál |
| `notice_skipped` | `{notice: 1, why: "booked_after"}` | «Primer aviso no enviado: la reserva se hizo o se movió después» |
| | `why: "under_one_hour"` | «… faltaba menos de 1 hora» |
| | `why: "night"` | «… caía en la franja sin avisos y a su final ya no daba tiempo» |
| | `why: "next_to_second"` | «… habría salido pegado al segundo» |
| | `why: "asked_by_hand"` | «… el equipo ya lo había pedido a mano» |
| | `why: "late"` | «… su hora ya había pasado (aviso encendido o cambiado después, o envío retrasado) o llegó a la franja sin avisos» |

Un evento sin `notice` (lo anterior al despliegue) se pinta como hoy.

## Log para Auphere (aclaración 5)

`reservas.notice.skipped` lleva `tenant_id`, `reservation_id`, `notice` y `why`. No lleva teléfono, nombre ni texto (garantía 6, `test_6_logs_carry_tenant_id`).

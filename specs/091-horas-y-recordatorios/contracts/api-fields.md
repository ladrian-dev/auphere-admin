# Contrato: `clock` y la zona en las respuestas de la API

**Regla (1.4, 1.6, D7).** Toda respuesta que hoy da la zona de **un** negocio da también su `clock`, el efectivo: el elegido en la ficha si lo hay, si no el del país. El front no deduce el formato del país ni del idioma.

```jsonc
"timezone": "America/Caracas",   // como hoy: tenants.timezone es NOT NULL
"clock": "12h" | "24h"            // nuevo
```

`clock` es **aditivo** y `timezone` no cambia de tipo: ninguna respuesta pierde campos y la app 1.3.1 ya publicada sigue leyendo lo mismo. «No la sabe» (6.5) es cosa del front: una pantalla que no recibe zona en su respuesta lo dice en vez de suponer una (research D7). En la app y en la consola lite, `clock` llega por `/console/lite/*`, así que hay que regenerar `apps/mobile/src/api/openapi.json` y `schema.gen.ts`.

| Respuesta | Ruta | Consumidores | Cambio |
|---|---|---|---|
| `LiteBusinessOut` | `GET /console/lite/me` (`business`) | consola lite, app | + `clock` |
| `SettingsOut` (Reservas) | `GET/PATCH /console/lite/reservas/settings` | consola, app | + `clock`; + `notices` y la franja de [reservas-settings.md](reservas-settings.md) |
| `ClientDetailV2` | `GET /console/clients/{ref}` | consola del partner | + `clock` |
| `ClientSummary` / `ClientRowV2` | listas de clientes del partner | consola del partner | + `timezone` (si falta) + `clock` |
| `Basics` (ficha) | `GET /console/clients/{ref}/business/basics` | consola del partner | + `clock` (el que manda), + `clock_example` («3:00 p. m.»), + `country_clock` (el del país) y + `time_format` (`"country"`, `"12h"` o `"24h"`, editable), para 1.5 y 1.6 |
| `SchedulePage` | `GET /console/clients/{ref}/schedules` | consola | + `clock` |
| sesión del Playground | rutas de `agent-quality` | consola | + `clock` |
| informe del cliente | `client-report` | consola | + `clock` |
| `Tenant` (panel) | `GET /admin/tenants/{id}` | panel de admin | + `clock` |

## La ficha (1.5, 1.6, 1.7)

La sección de datos básicos muestra, junto al país y la zona, un selector «Formato de hora» con tres opciones y el ejemplo de la elegida:

| Opción | `time_format` | Ejemplo con país VE | Ejemplo con país ES |
|---|---|---|---|
| Según el país (por defecto) | `"country"` (en la base, `NULL`) | «Según el país (12 h): 3:00 p. m.» | «Según el país (24 h): 15:00» |
| 12 h | `"12h"` | «3:00 p. m.» | «3:00 p. m.» |
| 24 h | `"24h"` | «15:00» | «15:00» |

- La etiqueta de «Según el país» lleva entre paréntesis el formato que da el país hoy (`country_clock`), para que cambiar el país no sorprenda. Sin país, «Según el país (24 h)».
- **Escritura:** el `PUT /console/clients/{ref}/business/basics` que ya existe (`BasicsIn`) acepta `time_format: "country" | "12h" | "24h"`. `"country"` guarda `NULL`; no mandarlo no cambia nada, porque en `BasicsIn` un `None` es «no viene». Otro valor da 422 `field: "time_format"`. Mismos permisos que hoy editan la ficha; no hay permiso nuevo.
- **Efecto (1.7):** al guardar, `set_business_clock` escribe la columna, recompila el horario del prompt sin versión nueva ni pasada de pruebas y publica `PROMOTE_CHANNEL`. La respuesta devuelve `clock` y `clock_example` ya recalculados.
- **Historial:** el cambio queda en la auditoría de la ficha como cualquier otro campo de `Basics`.

## Listas que mezclan negocios en el panel de admin (6.2, aclaración 4)

Las listas del panel que mezclan negocios no reciben `clock`: pintan en UTC 24 h, con el rótulo «UTC» en la cabecera de la columna. Son, por ejemplo, la lista de negocios, la cola de evaluación, los cobros de partners y los tickets. `lib/tickets.ts` deja de fijar `Europe/Madrid`.

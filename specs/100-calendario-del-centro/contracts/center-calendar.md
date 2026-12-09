# Contrato: el calendario del centro

**Reglas comunes**

- **Respuestas:** ninguna devuelve `tenant_id`, la identidad del proveedor (`connection_id`, `connection_user_id`) ni datos de clientes finales.
- **Códigos de error:** son nuestros, nunca el texto del proveedor.
- **Estado del centro:** usa `CalendarStatus` (`lite/reservas_schemas.py`), el mismo de un profesional:
  - `status`: `none`, `pending`, `connected`, `needs_calendar`, `needs_reauth` o `error`;
  - `calendar_name`: solo en la consola del cliente;
  - `account`, `last_sync_at`, `last_error` y `link` (`{expires_at, created_by}`);
  - `business_busy`: siempre `false` en el centro.
  - `last_error`, además de los códigos de hoy: `slow`, cuando una pasada entera del centro no pudo avanzar en su tope de tiempo.

## La lectura gana un campo

`SettingsOut` gana `center_calendar: CalendarStatus`, en los dos modos. Lo leen:
- la lite, en `GET /console/lite/reservas/settings`;
- el partner, en `GET /console/clients/{ref}/reservas/settings`;
- la app, que solo regenera su esquema.

En la del partner, `calendar_name` va siempre nulo (097, 11.3).

## Consola del partner — `/console/clients/{ref}/reservas`

Usan `client_scope`, como el resto de la 097.
- **Lectura:** `clients:read`.
- **Escritura:** `clients:write`. El analista recibe 403.
- **Actor de auditoría:** `console:<correo>`.
- **Errores comunes:**
  - 404: el cliente no es de este partner, igual que uno inventado;
  - 409 `not_configured`: Reservas sin ajustes.

### `POST /center-calendar/link`
- **Cuerpo:** vacío.
- **201** `{url, expires_at}`. La dirección es `{console}/connect/calendar/{token}` y se enseña una sola vez.
- **409** `calendar_already_connected`: hay una conexión que funciona (4.4).
- **409** `calendar_disconnecting`: se está desconectando.
- **409** `calendar_unavailable`: el proveedor no está configurado (4.7).
- **Efecto:** anula el enlace vivo anterior del centro (4.2) y audita `reservations.center_calendar_link_created`.

### `DELETE /center-calendar/link`
- **204:** anula el enlace vivo. Si no hay ninguno, también 204. Audita `…_link_revoked` cuando había uno.

### `DELETE /center-calendar`
- **204:** desconecta (7.1). Audita `…_disconnected`, con la cuenta.
- **404:** no hay calendario del centro.

### `POST /center-calendar/refresh`
- **200** `CalendarStatus`: corre la parte del centro de la pasada, con un freno de 5 s (`reservas:center:refresh:{tenant}`).

**No hay** lista de calendarios ni elegir para el partner (6.4).

## Consola del cliente — `/console/lite/reservas`

- **Permisos:** los de los calendarios de los profesionales.
- **Actor de auditoría:** `client:<correo>`.
- **El partner recibe 403**, como en toda la lite.

### `POST /center-calendar/connect`
- **Cuerpo:** `{share?: bool}`.
- **200** `{redirect_url}`: «Ir a Google», como la de un profesional. La vuelta es `/reservas?tab=settings&calendar_return=center`.
- **422** `use_calendar_link`: se mandó `share: true`; para mandarlo está el enlace (097, 7.5).
- **409** `calendar_already_connected`, `calendar_disconnecting` o `calendar_unavailable`, como arriba.

### `POST /center-calendar/link` y `DELETE /center-calendar/link`
- Como las del partner. «Copiar enlace» da este mismo enlace.

### `POST /center-calendar/refresh`
- Como la del partner.

### `GET /center-calendar/calendars`
- **200** `{items: [{id, name, primary, used_by}]}`: los calendarios de la cuenta en los que se puede escribir. `used_by` es el nombre del profesional que lo usa, o nulo.
- **409** `calendar_not_connected`: la conexión no está activa.

### `PUT /center-calendar`
- **Cuerpo:** `{calendar_id: str | null}`. `null` desconecta.
- **200** `CalendarStatus`. Audita `…_chosen`, o `…_disconnected` con `null`.
- **409** `{code: "calendar_in_use", used_by}`: lo usa un profesional (6.1).
- **422** `unknown_calendar`: no es de la cuenta conectada (6.2).

## Cambio en las rutas de los profesionales

- `PUT /console/lite/reservas/staff/{id}/calendar` y `PUT /console/channel-signup/{token}/calendar` (enlace de profesional) responden **409** `{code: "calendar_in_use", used_by: "center"}` si el calendario es el del centro.
- La pantalla dice «lo usa el calendario del centro».

## Página pública — `/console/channel-signup/{token}`

Las mismas rutas de la 097, que despachan por el canal del enlace.

### `GET /{token}`
- **200** `LinkInfoOut`, con `channel: "calendar_center"`, `business_name`, `expires_at` y `state`.
- Para este canal no lleva `staff_name`.
- Usado, anulado o caducado: el `state` correspondiente, sin datos del negocio (097, 8.5 y 8.7).

### `POST /{token}/calendar/start`
- **200** `{redirect_url}`: crea la autorización con la identidad `tenant_<slug>_center`. La vuelta es `/connect/calendar?vuelta=1`.

### `POST /{token}/calendar/refresh`
- **200** `{status, account, calendars}`. `calendars` es `[{id, name, primary, used_by}]` y solo se devuelve en la conexión que empezó este enlace (097, T045).
- En el centro, `status` es `needs_calendar` aunque el principal sea elegible (5.3).

### `PUT /{token}/calendar`
- **Cuerpo:** `{calendar_id}`.
- **200:** el enlace queda usado. Audita `…_link_used`, con la cuenta, y `…_chosen`.
- **409** `calendar_in_use` con `used_by`; **422** `unknown_calendar`.
- **409** `calendar_not_started_here`: la conexión no la empezó este enlace.

## La página de la consola — `/connect/calendar`

El mismo `route.ts` (token a la cookie `nx_owner_link_calendar`, redirección 303) y la misma página. Con `channel: "calendar_center"` cambian dos cosas:
- **Los textos:** el título y la explicación del requisito 5.1.
- **Elegir calendario:**
  - la lista no trae ninguno marcado de antemano;
  - un aviso recomienda un calendario solo para reservas;
  - los calendarios con `used_by` salen deshabilitados, con «Lo usa ‹nombre›».

# Contrato: la página pública del enlace del calendario

Las rutas públicas cuelgan de `/console/channel-signup/{token}`, como las de las specs 040 y 085:
- solo las atiende la credencial de servicio de la consola (`require_console_service()`);
- admiten 10 llamadas por minuto y token;
- releen el enlace con `FOR UPDATE`.

Lo que hacen corre bajo `tenant_scoped_session(link.tenant_id)`. El actor de auditoría es `link:{id}`.

**Estados de un enlace** (de `link_state`): `valid`, `used`, `revoked`, `expired` y `unknown`.
- Un token que no existe: 404 `link_unknown`, sin ningún dato del negocio.
- Usado, anulado o caducado: 410 `link_{estado}`.
- Ninguna de las rutas de abajo llama al proveedor con un enlace que no está `valid` (spec 13.3).

## `GET /console/channel-signup/{token}` (existe)

Con un enlace de calendario devuelve `LinkInfoOut` con:
- `channel: "calendar"`;
- `state`, `expires_at` y `business_name`;
- `staff_name`;
- `calendar`: `{status, account}`. `status` es el de `CalendarStatus` de la lite (`none`, `pending`, `connected`, `needs_calendar`, `needs_reauth`, `error`), y `account` solo va cuando está conectada.

**No cae** a la configuración de WhatsApp.

## `POST /console/channel-signup/{token}/calendar/start`

- **Cuerpo:** vacío.
- **200** `{redirect_url}`: llama a `calendar_sync.start_connection` para el profesional del enlace, con la vuelta a `{console}/connect/calendar?vuelta=1`. Audita `reservations.calendar_connect_started`.
- **409:**
  - `calendar_already_connected`: el profesional ya tiene una conexión que funciona. La página lo dice y el enlace no se consume.
  - `calendar_disconnecting`.
  - `calendar_unavailable`: el proveedor no está configurado o no responde.
- **404/410:** los estados del enlace.

## `POST /console/channel-signup/{token}/calendar/refresh`

- **Cuerpo:** vacío.
- **200** `{status, account, calendars?}`. Hace la pasada del profesional (`sync_tenant(only=staff_id)`, con el tope de 25 s de la lite) y devuelve el estado.
  - Con `connected`, el enlace queda usado y audita `reservations.calendar_link_used` con la cuenta.
  - Con `needs_calendar`, trae `calendars: [{id, name, primary}]` de esa cuenta.
  - Si al abrir el enlace la fila ya está en `needs_calendar` (conectó y le falta elegir), la página llama a `refresh` y va directa a elegir, sin pasar por Google.
- **409** `calendar_unavailable`: la pasada no contestó a tiempo.
- **404/410:** los estados del enlace. Una página abierta después de usar el enlace recibe 410 `link_used` y enseña «ya está» con la cuenta, que `GET /{token}` sigue dando.

## `PUT /console/channel-signup/{token}/calendar`

- **Cuerpo:** `{calendar_id: str 1..256}`. `null` está prohibido: desde la página no se desconecta.
- **200** `{status: "connected", account, calendar_name}`: llama a `calendar_sync.choose_calendar`, deja el enlace usado y audita `reservations.calendar_changed` y `reservations.calendar_link_used`.
- **409** `calendar_in_use` `{staff}`: lo usa otro profesional (043, 12.4).
- **422** `unknown_calendar`: no es de esa cuenta (043, 12.5).
- **404/410:** los estados del enlace.

## Consola (Next.js)

### `GET /connect/calendar/{token}` (`app/connect/calendar/[token]/route.ts`)

Pone la cookie `nx_owner_link_calendar`, con `path=/connect`, una hora y la forma del token comprobada. Después redirige con 303 a `/connect/calendar`, con `no-referrer` y `no-store`. El token deja de verse en la dirección.

### `/connect/calendar` (`app/connect/calendar/page.tsx`)

Lee la cookie, pide `GET /{token}` y enseña uno de estos estados:

| Estado | Qué enseña |
|---|---|
| vigente, sin conectar | Para quién es, que use su cuenta personal y cuándo caduca. Botón «Conectar con Google» |
| `?vuelta=1` | «Comprobando…» mientras llama a `refresh`; después, uno de los de abajo |
| elegir | La lista de calendarios y «Usar este» |
| conectado / usado | «Listo»: la cuenta y el calendario |
| ya conectado (409) | Que ese profesional ya tiene calendario y que hable con quien le mandó el enlace |
| usado, anulado o caducado | Cuál de las tres, y que pida otro a quien se lo mandó |
| no disponible | Que conectar Google no está disponible ahora; el enlace sigue valiendo |
| sin cookie o token desconocido | La página de enlace desconocido de la 040, sin datos |

Las llamadas de la página son acciones de servidor con la credencial de servicio (`consoleService`), y en el navegador van por `settleAction`.

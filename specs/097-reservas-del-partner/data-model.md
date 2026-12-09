# Modelo de datos: el partner deja las reservas del cliente listas

No hay tablas nuevas. Cambia una tabla y se añade un enlace entre el calendario y su enlace.

## `channel_signup_links` (existe desde la migración 0160)

Pertenece a un cliente (`tenant_id`). **Sigue sin RLS, a propósito**: la página pública solo conoce el token (spec 040). Lo que se hace con el enlace corre después bajo `tenant_scoped_session(tenant_id del enlace)`.

| Campo | Hoy | Con la 097 |
|---|---|---|
| `channel` | CHECK `IN ('whatsapp','instagram','messenger')` | Añade `'calendar'` |
| `mode` | CHECK por canal (0244) | Añade `'google_calendar'`, solo con `channel = 'calendar'` |
| `staff_id` | — | **Nuevo.** UUID opcional. FK compuesta `(tenant_id, staff_id)` → `reservation_staff (tenant_id, id)`, `ON DELETE CASCADE` |
| `agent_id` | Opcional | Siempre `NULL` con `channel = 'calendar'` |
| `channel_id` | El canal que conectó el dueño | Siempre `NULL` con `channel = 'calendar'` |

**Migración `0251_calendar_signup_links`** (cabeza actual: `0250_client_partner_move`):
- amplía `ck_channel_signup_links_channel` y `ck_channel_signup_links_mode`, y añade `'google_calendar'` a `ck_channel_signup_links_mode_per_channel`;
- añade `staff_id` con su FK compuesta;
- crea `ck_channel_signup_links_calendar_staff`: `(channel = 'calendar') = (staff_id IS NOT NULL)`, y con `channel = 'calendar'` también `agent_id IS NULL`;
- crea `uq_channel_signup_links_one_live_calendar ON (tenant_id, staff_id) WHERE consumed_at IS NULL AND revoked_at IS NULL AND staff_id IS NOT NULL`;
- la vuelta atrás borra antes los enlaces de calendario y después restaura las restricciones de 0244.

**Ciclo de vida de un enlace de calendario:**
- **vigente:** sin usar, sin anular y sin caducar;
- **usado:** `consumed_at`, cuando la conexión de su profesional queda conectada con calendario (research D5), sea al volver a la página o en la pasada del worker;
- **anulado:** `revoked_at`, en cuatro casos:
  - el partner o el cliente lo anulan;
  - se crea otro para el mismo profesional;
  - se archiva el profesional;
  - se mueve el cliente de partner (`_live_signups`);
- **caducado:** `expires_at` pasado, a los 7 días (`CHANNEL_SIGNUP_LINK_TTL`).

**Regla de creación:**
- Crear un enlace de calendario anula los vivos del mismo profesional y los caducados sin anular, para que no choquen con el índice.
- No toca los enlaces de canales.
- Y al revés: crear uno de canal no toca los de calendario.

## `reservation_staff_calendars` (existe, spec 043)

Una columna nueva (enmienda del 2026-12-09, T045, `/cso`): **`connection_started_by TEXT NULL`**, quién empezó la conexión que la fila tiene ahora (`link:{id}`, `console:<correo>`, `client:<correo>`). La escribe `start_connection`; la vuelta atrás (`_give_back`) la borra. Va en la misma migración 0251.

Tres cambios de comportamiento:
- La conexión que empieza desde un enlace sigue usando `previous_*` y la vuelta atrás de una hora (043, 12.9). La hora cuenta desde que el profesional pulsa «Conectar con Google», no desde que se creó el enlace.
- Cuando una fila pasa de esperando a conectada con calendario, el enlace vivo de su profesional queda **usado** si `connection_started_by` es ese enlace, y **anulado** si no (`reservations.calendar_link_closed`), en la misma transacción.
- La página de un enlace solo lista calendarios y elige para la conexión que él empezó (decisión 4; contracts/calendar-link.md). Si el enlace que la empezó se anula, la pasada suelta la autorización a medias.

## Auditoría (`audit_log` del cliente)

| Acción | Actor | Objetivo | Datos |
|---|---|---|---|
| `channel.signup_link.created` (existe) | `console:<correo>` o `client:<correo>` | el enlace | `channel: calendar`, `staff_id` |
| `channel.signup_link.revoked` (existe) | quien lo anuló, o `system` al archivar | el enlace | `channel: calendar` |
| `reservations.calendar_link_used` (nueva) | `link:{id}` | `reservation_staff:{id}` | `staff`, `account` |
| `reservations.calendar_link_closed` (nueva, T045) | quien empezó la conexión que entró (`console:`/`client:`), o `system:reservas_calendar` | `reservation_staff:{id}` | `staff`, `account` |
| `reservations.calendar_connect_started` (existe) | `link:{id}` desde la página pública | `reservation_staff:{id}` | `staff` |
| `reservations.calendar_disconnected` (existe) | `console:<correo>` o `client:<correo>` | `reservation_staff:{id}` | `staff`, `account` |
| `reservations.calendar_changed` (existe) | `link:{id}` o `client:<correo>` | `reservation_staff:{id}` | `staff` |
| Cambios de ajustes, profesionales y bloqueos | `console:<correo>` | el objeto | los que ya audita la lite |

La auditoría del calendario sale de la ruta de la lite y pasa al servicio compartido (research D2). Así las dos consolas y la página pública auditan igual.

## Lo que ve cada uno

| Dato | Partner | Cliente (consola y app) | Página pública |
|---|---|---|---|
| Profesional: nombre, correo, horario, servicios | Sí | Sí | Solo el nombre |
| Cuenta conectada (correo de Google) | Sí | Sí | Sí, al terminar |
| Lista de calendarios de la cuenta | **No** | Sí | Sí, para elegir |
| Enlace vivo: caduca, quién lo pidió | Sí | Sí | Cuándo caduca |
| Identidad del proveedor (`connection_id`, `staff_user_id`) | No | No | No |
| Reservas, agenda, lista de espera | **No** | Sí | No |
